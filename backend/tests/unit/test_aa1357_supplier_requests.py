"""AA-1357 (bk-081): supplier requests before the agency quotes, without a database (PostgreSQL proof:
``tests/integration/test_aa1357_supplier_requests.py``).

- the plan: consecutive hotel nights of one line merge into one stay, a gap or another party does not; one group per
  supplier; the fingerprint ignores order, price and line numbers; the supplier text;
- the request writer: a new request is sent (mail job, audit), a live one is reused, an unasked one superseded (staff
  told when it held a confirmation); answers are checked and answered once;
- the e-mail job (staff inbox outside prod, no address, refused, retried) and the reminder run (reminder, overdue, a
  lowered maximum), the schedule hook.
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import pytest

from app import mailer
from app.b2b import supplier_request_desk as desk_requests
from app.b2b import supplier_request_mail as srm
from app.b2b import supplier_request_plan as plan
from app.b2b import supplier_requests as sr
from app.b2b.errors import B2BError
from app.errors import Conflict, Invalid, NotFound
from app.jobs.queue import Job
from app.jobs.worker import PermanentError
from app.pricing import policy_params_supplier_requests as params
from app.pricing.policy_params import PARAMS
from app.settings import Settings
from tests.unit.fakes import POLICY_FRAGMENT, ScriptedConn, policy_rows

D = date(2027, 5, 12)
NOW = datetime(2027, 5, 1, 9, 0, tzinfo=UTC)
SUP = "11111111-1111-4111-8111-111111111111"
SUP2 = "22222222-2222-4222-8222-222222222222"
ROOM = "33333333-3333-4333-8333-333333333333"
SERVICE = "44444444-4444-4444-8444-444444444444"
REQ = "55555555-5555-4555-8555-555555555555"


def _item(**kw: Any) -> plan.Item:
    base: dict[str, Any] = {
        "supplier_id": SUP, "line_no": 1, "line_ref": "L1", "part_nos": (1,), "room_type_id": ROOM,
        "service_id": None, "service_date": D, "nights": 1, "quantity": 1, "pax": 2,
        "rooms": ({"occupancy": "double", "count": 1},), "net": Decimal("40"), "currency": "USD",
        "label": "Hanoi Emerald - Deluxe",
    }  # fmt: skip
    return plan.Item(**{**base, **kw})


# ── the plan ─────────────────────────────────────────────────────────────────────────────────────────────────────


def test_consecutive_nights_of_one_room_merge_into_one_stay() -> None:
    nights = [_item(part_nos=(n,), service_date=D + timedelta(days=n - 1)) for n in (1, 2, 3)]
    (stay,) = plan.merge_nights(reversed(nights))
    assert (stay.nights, stay.part_nos, stay.net, stay.end_date) == (3, (1, 2, 3), Decimal("120"), D + timedelta(3))
    assert plan.describe(stay) == "Hanoi Emerald - Deluxe: 1 room (1 double), 3 nights from 12 May 2027"


def test_a_tour_stay_merges_across_the_day_parts_between_its_nights() -> None:
    def night(part: int, day: int) -> plan.Item:
        return _item(part_nos=(part,), service_date=D + timedelta(days=day))

    def transfer(part: int, day: int) -> plan.Item:
        return _item(room_type_id=None, service_id=SERVICE, rooms=None, label="Transfer", supplier_id=SUP2,
                     part_nos=(part,), service_date=D + timedelta(days=day))  # fmt: skip

    parts = [night(1, 0), transfer(2, 0), night(3, 1), transfer(4, 1), night(5, 2)]
    merged = plan.merge_nights(parts)
    stays = [x for x in merged if x.room_type_id]
    assert len(stays) == 1 and (stays[0].nights, stays[0].part_nos) == (3, (1, 3, 5))
    assert [x.part_nos for x in merged] == [(1, 3, 5), (2,), (4,)]  # back in line and date order
    assert plan.describe(stays[0]).endswith("3 nights from 12 May 2027")


def test_a_gap_another_party_or_a_service_does_not_merge() -> None:
    gap = [_item(), _item(part_nos=(2,), service_date=D + timedelta(days=2))]
    party = [_item(), _item(part_nos=(2,), service_date=D + timedelta(days=1), pax=3)]
    service = [
        _item(room_type_id=None, service_id=SERVICE, rooms=None, label="Pick-up"),
        _item(room_type_id=None, service_id=SERVICE, rooms=None, label="Pick-up", part_nos=(2,),
              service_date=D + timedelta(days=1)),
    ]  # fmt: skip
    assert [len(plan.merge_nights(x)) for x in (gap, party, service)] == [2, 2, 2]
    unpriced = plan.merge_nights([_item(net=None), _item(part_nos=(2,), service_date=D + timedelta(days=1))])
    assert unpriced[0].net is None and unpriced[0].nights == 2


def test_one_group_per_supplier_and_a_price_free_fingerprint() -> None:
    a, b = _item(), _item(supplier_id=SUP2, line_no=2, line_ref="L2")
    assert plan.by_supplier([a, b, a]) == {SUP: [a, a], SUP2: [b]}
    cheaper = _item(net=Decimal("1"), line_no=7, line_ref="other")
    assert plan.fingerprint([a, b]) == plan.fingerprint([b, a]) == plan.fingerprint([cheaper, b])
    assert plan.fingerprint([a]) != plan.fingerprint([_item(pax=3)])
    assert len(plan.fingerprint([a])) == 64


def test_the_supplier_text_of_a_service_and_of_rooms() -> None:
    service = _item(room_type_id=None, service_id=SERVICE, rooms=None, label="Airport pick-up", quantity=2)
    assert plan.describe(service) == "Airport pick-up: 12 May 2027, 2 pax, quantity 2"
    rooms = _item(quantity=2, rooms=({"occupancy": "twin", "count": 2},), nights=1)
    assert plan.describe(rooms) == "Hanoi Emerald - Deluxe: 2 rooms (2 twin), 1 night from 12 May 2027"
    assert len(plan.describe(_item(label="x" * 900))) == plan.DESCRIPTION_MAX


def test_the_timings_are_policy_parameters() -> None:
    for key in params.KEYS:
        assert PARAMS[key].section == "operations" and PARAMS[key].group == "pricing"
    # AA-1355 (root ADR 0024): the answer time is the AA default of a DMC contract rule, read through app.terms.
    assert PARAMS[params.ANSWER_HOURS].used_by == "app.terms.registry"


# ── reading a quote ──────────────────────────────────────────────────────────────────────────────────────────────


def _part_row(**kw: Any) -> dict[str, Any]:
    row = {
        "line_no": 1, "line_ref": "L1", "part_no": 1, "room_type_id": ROOM, "service_id": None, "supplier_id": SUP,
        "service_date": D, "nights": 1, "quantity": 1, "pax": 2, "rooms": json.dumps([{"occupancy": "double"}]),
        "net_amount": Decimal("40.00"), "net_currency": "USD", "label": None,
    }  # fmt: skip
    return {**row, **kw}


def _line_row(**kw: Any) -> dict[str, Any]:
    row = {
        "line_no": 2, "line_ref": "L2", "room_type_id": None, "service_id": SERVICE, "supplier_id": SUP2,
        "service_date": D, "nights": 1, "pax": 3, "rooms": [], "net_cost_usd": Decimal("12.3456"), "label": "Boat",
    }  # fmt: skip
    return {**row, **kw}


@pytest.mark.asyncio
async def test_quote_items_read_the_tour_parts_and_the_own_lines() -> None:
    conn = ScriptedConn()
    conn.on("FROM booking.b2b_quote_line_parts p", [_part_row(), _part_row(part_no=2, service_date=D + timedelta(1))])
    hotel = _line_row(line_no=3, line_ref="L3", room_type_id=ROOM, service_id=None, nights=2, net_cost_usd=None,
                      rooms=[{"occupancy": "double", "count": 2}], label="Hotel")  # fmt: skip
    conn.on("WITH l AS (", [_line_row(), hotel])
    items = await sr.quote_items(conn, "q1")
    assert [(x.line_ref, x.nights, x.quantity, x.label) for x in items] == [
        ("L1", 2, 1, "Service"),
        ("L2", 1, 1, "Boat"),
        ("L3", 2, 2, "Hotel"),
    ]
    assert items[1].net == Decimal("12.35") and items[1].currency == "USD" and items[1].rooms is None
    assert items[2].net is None and items[2].currency is None


# ── writing requests ─────────────────────────────────────────────────────────────────────────────────────────────


def _writer(*, live: bool = False, superseded: list[dict[str, Any]] | None = None) -> ScriptedConn:
    conn = ScriptedConn()
    conn.on("FROM booking.b2b_quote_line_parts p", [_part_row()])
    conn.on("WITH l AS (", [_line_row()])
    conn.on("AND status IN ('open', 'confirmed', 'confirmed_new_net') FOR UPDATE",
            {"id": REQ, "code": "SR-000007"} if live else None)  # fmt: skip
    conn.on("INSERT INTO booking.supplier_requests", {"id": REQ, "code": "SR-000008"})
    conn.on("SET status = 'cancelled', cancelled_at = $4", superseded or [])
    conn.on("FROM booking.v_supplier_request_lines WHERE quote_id",
            [{"line_ref": "L1", "supplier_state": "waiting", "due_at": NOW},
             {"line_ref": "L2", "supplier_state": "confirmed", "due_at": NOW}])  # fmt: skip
    return conn


@pytest.mark.asyncio
async def test_a_new_request_is_sent_with_its_due_time_and_reminder() -> None:
    conn = _writer()
    states = await sr.open_for_quote(conn, partner_id="p", proposal_ref="crm-line:1", quote_id="q1", actor="m2m:x",
                                     now=NOW)  # fmt: skip
    assert states == {"L1": {"state": "waiting", "due_at": NOW}, "L2": {"state": "confirmed", "due_at": None}}
    inserts = conn.sql("INSERT INTO booking.supplier_requests")
    assert [(a[2], a[6], a[7], a[8]) for a in inserts] == [
        (SUP, NOW + timedelta(hours=24), 24, NOW + timedelta(hours=12)),
        (SUP2, NOW + timedelta(hours=24), 24, NOW + timedelta(hours=12)),
    ]
    assert len(conn.sql("INSERT INTO booking.supplier_request_items")) == 2
    jobs = conn.sql("INSERT INTO booking.job")
    assert [a[0] for a in jobs] == [sr.MAIL_KIND, sr.MAIL_KIND]
    assert json.loads(jobs[0][1]) == {"request_id": REQ, "reminder": 0}
    assert conn.sql("SET status = 'cancelled', cancelled_at = $4")[0][2] == [REQ, REQ]


@pytest.mark.asyncio
async def test_a_live_request_is_reused_and_a_confirmed_one_superseded_tells_staff() -> None:
    gone = [{"id": "r9", "code": "SR-000009", "was_confirmed": True}, {"id": "r8", "code": "SR-000010",
            "was_confirmed": False}]  # fmt: skip
    conn = _writer(live=True, superseded=gone)
    await sr.open_for_quote(conn, partner_id="p", proposal_ref="crm-line:1", quote_id="q2", actor="m2m:x", now=NOW)
    assert conn.sql("INSERT INTO booking.supplier_requests") == []
    assert conn.sql("INSERT INTO booking.job") == []
    notes = conn.sql("INSERT INTO booking.notifications")
    assert len(notes) == 1 and notes[0][1] == sr.SUPERSEDED_TYPE


@pytest.mark.asyncio
async def test_a_concurrent_quote_that_made_the_request_first_is_reused() -> None:
    conn = _writer()
    seen: list[int] = []

    def live(*_: Any) -> Any:
        seen.append(1)
        return None if len(seen) % 2 else {"id": "other", "code": "SR-000011"}

    conn.on("AND status IN ('open', 'confirmed', 'confirmed_new_net') FOR UPDATE", live)
    conn.on("INSERT INTO booking.supplier_requests", None)
    await sr.open_for_quote(conn, partner_id="p", proposal_ref="r", quote_id="q", actor="a", now=NOW)
    assert conn.sql("INSERT INTO booking.job") == []
    assert {a[0] for a in conn.sql("INSERT INTO booking.supplier_request_items")} == {"other"}


@pytest.mark.asyncio
async def test_missing_timings_refuse_the_quote_before_it_is_priced() -> None:
    rows = [r for r in policy_rows() if r["param_key"] != params.ANSWER_HOURS]
    conn = ScriptedConn().on(POLICY_FRAGMENT, lambda *_: rows)
    with pytest.raises(B2BError) as err:
        await sr.require_timings(conn, NOW)
    assert err.value.error == "unavailable"
    await sr.require_timings(ScriptedConn(), NOW)


@pytest.mark.asyncio
async def test_attach_sets_each_line_state() -> None:
    conn = _writer()
    ctx = SimpleNamespace(pool=conn, partner_id="p", caller=SimpleNamespace(client_id="crm"))
    quote = {"quote_id": "q1", "lines": [{"line_ref": "L1"}, {"line_ref": "L9"}]}
    out = await sr.attach_to_quote(ctx, "crm-line:1", quote)
    assert [x["supplier_request"] for x in out["lines"]] == [{"state": "waiting", "due_at": NOW}, None]


# ── staff answers ────────────────────────────────────────────────────────────────────────────────────────────────


def _found(status: str = "open", reminders: int = 0) -> ScriptedConn:
    row = {"id": REQ, "code": "SR-000007", "status": status, "supplier_name": "Red River DMC",
           "reminder_count": reminders}  # fmt: skip
    return ScriptedConn().on("FROM booking.supplier_requests r JOIN booking.suppliers s", row)


def test_answer_values_are_checked() -> None:
    assert sr._answer_values("confirmed", " RR-1 ", None, None, None) == ("RR-1", None, None, None)
    assert sr._answer_values("declined", None, None, None, "sold_out") == (None, None, None, "sold_out")
    assert sr._answer_values("confirmed_new_net", "RR", Decimal("10.005"), "vnd", None) == (
        "RR", Decimal("10.00"), "VND", None)  # fmt: skip
    bad = [
        ("maybe", "R", None, None, None),
        ("declined", None, None, None, "late"),
        ("confirmed", " ", None, None, None),
        ("confirmed_new_net", "R", None, "USD", None),
        ("confirmed_new_net", "R", Decimal(1), "US", None),
    ]
    for args in bad:
        with pytest.raises(Invalid):
            sr._answer_values(*args)


@pytest.mark.asyncio
async def test_an_answer_is_recorded_once_and_reaches_the_feed() -> None:
    conn = _found().on("INSERT INTO booking.outbox", [{"line_ref": "L1"}])
    out = await sr.answer(conn, "staff-1", "sr-000007", outcome="confirmed", supplier_ref="RR-1")
    assert out == {"code": "SR-000007", "status": "confirmed", "events": 1, "final_quotes": 0, "auto_accepted": 0}
    assert conn.sql("SET status = $2, answered_at = now()")[0][:4] == (REQ, "confirmed", "staff-1", "RR-1")
    # AA-1411: a cancelled request takes no answer; an answered one may change until a confirmed booking holds it.
    with pytest.raises(Conflict) as closed:
        await sr.answer(_found("cancelled"), "staff-1", REQ, outcome="confirmed", supplier_ref="RR-1")
    assert closed.value.code == "supplier_request_closed"
    booked = _found("declined").on("AS passed_on", {"booked": True, "passed_on": False, "moved_on": False})
    with pytest.raises(Conflict) as locked:
        await sr.answer(booked, "staff-1", REQ, outcome="confirmed", supplier_ref="RR-1")
    assert locked.value.code == "supplier_answer_locked" and booked.sql("SET status = $2") == []
    free = _found("declined").on("AS passed_on", {"booked": False, "passed_on": False, "moved_on": False})
    assert (await sr.answer(free, "staff-1", REQ, outcome="confirmed", supplier_ref="RR-1"))["status"] == "confirmed"
    # AA-1411 review: a declined request whose case moved on (alternatives, re-quote, hold ended) takes none.
    moved = _found("declined").on("AS passed_on", {"booked": False, "passed_on": False, "moved_on": True})
    with pytest.raises(Conflict) as gone:
        await sr.answer(moved, "staff-1", REQ, outcome="confirmed", supplier_ref="RR-1")
    assert gone.value.code == "supplier_request_moved_on" and moved.sql("SET status = $2") == []


@pytest.mark.asyncio
async def test_withdraw_and_remind_now() -> None:
    conn = _found("confirmed")
    assert (await sr.withdraw(conn, "staff-1", REQ))["status"] == "cancelled"
    with pytest.raises(Conflict):
        await sr.withdraw(_found("declined"), "staff-1", REQ)
    conn = _found()
    assert await sr.remind_now(conn, "staff-1", "SR-000007") == {"code": "SR-000007", "status": "open"}
    assert conn.sql("SET next_reminder_at = now()") == [(REQ,)]
    with pytest.raises(Conflict):
        await sr.remind_now(_found("cancelled"), "staff-1", REQ)
    # AA-1358: past the policy's maximum (6 in the seed) "remind now" says so instead of doing nothing.
    capped = _found(reminders=6)
    with pytest.raises(Conflict) as exc:
        await sr.remind_now(capped, "staff-1", REQ)
    assert exc.value.code == "reminder_limit" and exc.value.extra == {"reminder_count": 6, "max_reminders": 6}
    assert capped.sql("SET next_reminder_at = now()") == []


@pytest.mark.asyncio
async def test_find_list_and_detail() -> None:
    with pytest.raises(NotFound):
        await sr.find(ScriptedConn(), "SR-404")
    conn = _found().on("SELECT DISTINCT ON (i.item_no)", [{"item_no": 1}])
    assert (await sr.detail(conn, REQ))["items"] == [{"item_no": 1}]
    listed = ScriptedConn().on("WHERE (r.status = 'open' AND r.due_at <= now())", [{"code": "SR-000007"}])
    assert await desk_requests.list_requests(listed, status="overdue", limit=5) == [{"code": "SR-000007"}]
    with pytest.raises(Invalid):
        await desk_requests.list_requests(ScriptedConn(), status="bogus", limit=5)


# ── the e-mail and the reminder run ──────────────────────────────────────────────────────────────────────────────

SETTINGS = Settings(database_url="postgresql://u@h/db", environment="dev", ses_from_address="noreply@x.test",
                    staff_notify_email="staff@x.test")  # fmt: skip


def _mail_conn(status: str = "open", email: str | None = "sales@rr.test") -> ScriptedConn:
    row = {"id": REQ, "code": "SR-000007", "status": status, "due_at": NOW, "reminder_count": 0,
           "supplier_name": "Red River DMC", "supplier_email": email}  # fmt: skip
    conn = ScriptedConn().on("AS supplier_email FROM booking.supplier_requests r", row)
    return conn.on("SELECT DISTINCT ON (i.item_no)", [{"description": "Deluxe: 1 room, 1 night from 12 May 2027"}])


@pytest.mark.asyncio
async def test_the_request_goes_to_the_staff_inbox_outside_prod() -> None:
    sent: list[mailer.Message] = []

    async def send(message: mailer.Message) -> str:
        sent.append(message)
        return "m1"

    conn = _mail_conn()
    out = await srm.run_mail(conn, SETTINGS, send, REQ, 0)
    assert out == {"outcome": "sent", "request": "SR-000007", "reminder": 0, "redirected": True}
    assert sent[0].to == "staff@x.test" and sent[0].subject.startswith("[dev] Booking request SR-000007")
    assert "Test copy" in sent[0].text and "Deluxe" in sent[0].html
    prod = Settings(database_url="postgresql://u@h/db", environment="prod", ses_from_address="noreply@x.test")
    await srm.run_mail(_mail_conn(), prod, send, REQ, 2)
    assert sent[1].to == "sales@rr.test" and sent[1].subject.startswith("Reminder: booking request")
    assert "Test copy" not in sent[1].text


@pytest.mark.asyncio
async def test_unsent_requests_tell_the_staff_and_errors_retry() -> None:
    async def refuse(_: mailer.Message) -> str:
        raise mailer.MailError("MessageRejected", "no", permanent=True)

    async def throttle(_: mailer.Message) -> str:
        raise mailer.MailError("Throttling", "slow", permanent=False)

    assert (await srm.run_mail(_mail_conn("confirmed"), SETTINGS, refuse, REQ, 0))["outcome"] == "skipped"
    conn = _mail_conn(email=None)
    assert (await srm.run_mail(conn, SETTINGS, refuse, REQ, 0))["reason"] == "no_email"
    assert conn.sql("INSERT INTO booking.notifications")
    refused = await srm.run_mail(_mail_conn(), SETTINGS, refuse, REQ, 0)
    assert refused["reason"] == "e-mail refused: MessageRejected"
    with pytest.raises(mailer.MailError):
        await srm.run_mail(_mail_conn(), SETTINGS, throttle, REQ, 0)
    with pytest.raises(PermanentError):
        await srm.run_mail(ScriptedConn(), SETTINGS, refuse, REQ, 0)
    unset = Settings(database_url="postgresql://u@h/db", environment="dev", ses_from_address="noreply@x.test")
    assert srm._reason(unset, "a@b.test").startswith("STAFF_NOTIFY_EMAIL")
    assert srm._reason(Settings(database_url="postgresql://u@h/db"), "a@b.test") == "SES_FROM_ADDRESS not set"


@pytest.mark.asyncio
async def test_the_mail_handler_checks_its_payload() -> None:
    handle = srm.build_mail_handler(SETTINGS, client_factory=lambda _region: object())
    bad = ({}, {"request_id": "x"}, {"request_id": REQ, "reminder": -1}, {"request_id": REQ, "reminder": True})
    for payload in bad:
        job = Job(id="j", kind=sr.MAIL_KIND, payload=payload, attempt=1, max_attempts=5)
        with pytest.raises(PermanentError):
            await handle(ScriptedConn(), job)
    job = Job(id="j", kind=sr.MAIL_KIND, payload={"request_id": REQ}, attempt=1, max_attempts=5)
    assert (await handle(_mail_conn("cancelled"), job))["outcome"] == "skipped"
    assert set(srm.build_handlers(SETTINGS)) == {sr.MAIL_KIND, sr.TICK_KIND}


def _tick_conn(reminders: list[dict[str, Any]], overdue: list[dict[str, Any]], **policy: str) -> ScriptedConn:
    conn = ScriptedConn().on(POLICY_FRAGMENT, lambda *_: policy_rows(**policy))
    conn.on("WHERE r.status = 'open' AND r.next_reminder_at <= $1", reminders)
    return conn.on("WHERE r.status = 'open' AND r.overdue_notified_at IS NULL", overdue)


@pytest.mark.asyncio
async def test_the_reminder_run_reminds_and_flags_overdue() -> None:
    row = {"id": REQ, "code": "SR-000007", "reminder_count": 0, "sent_at": NOW - timedelta(hours=24), "due_at": NOW,
           "supplier_name": "Red River DMC"}  # fmt: skip
    conn = _tick_conn([row, {**row, "reminder_count": 5}], [row])
    assert await srm.run_tick(conn, NOW) == {"reminded": 2, "overdue": 1}
    updates = conn.sql("SET reminder_count = $2")
    # AA-1383: a late first reminder schedules no other one at or after the due time; the 6th is the last anyway
    assert updates == [(REQ, 1, NOW, None), (REQ, 6, NOW, None)]
    assert [json.loads(a[1])["reminder"] for a in conn.sql("INSERT INTO booking.job")] == [1, 6]
    assert conn.sql("SET overdue_notified_at = $2") == [(REQ, NOW)]
    lowered = _tick_conn([{**row, "reminder_count": 3}], [], supplier_request_max_reminders="2")
    assert await srm.run_tick(lowered, NOW) == {"reminded": 0, "overdue": 0}
    assert lowered.sql("SET next_reminder_at = NULL") == [(REQ,)]
    assert await srm.handle_tick(_tick_conn([], []), Job(id="j", kind=sr.TICK_KIND, payload={}, attempt=1,
                                                          max_attempts=3)) == {"reminded": 0, "overdue": 0}  # fmt: skip


@pytest.mark.asyncio
async def test_the_hook_queues_a_run_only_when_due() -> None:
    hook = srm.TickSchedule(now=lambda: NOW)
    assert await hook(ScriptedConn().on("FROM booking.supplier_requests WHERE status = 'open'", False)) is None
    conn = ScriptedConn().on("FROM booking.supplier_requests WHERE status = 'open'", True)
    conn.on("INSERT INTO booking.job", "job-1")
    assert await hook(conn) == "job-1"
    assert conn.sql("INSERT INTO booking.job")[0][2] == "bk_supplier_request_tick:20270501T0900"
