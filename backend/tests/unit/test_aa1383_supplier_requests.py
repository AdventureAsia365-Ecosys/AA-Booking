"""AA-1383 (bk-085; owner meeting of 04/12/2026, decision D4a = A + C), without a database (PostgreSQL proof:
``tests/integration/test_aa1383_supplier_requests.py``).

- a tour priced by hand asks its operating DMC for the whole tour (one item, the party split, the room set-up), in the
  same one request per supplier as the DMC's other items; such a tour without a DMC tells the staff once per line;
- the guard: no traveller identity reaches a supplier (the item fields, the e-mail view, the e-mail text and the job
  payload carry the group size, ages bands, dates and services only, never what the agency typed);
- the cadence: reminders at the first and second policy hours, never at or after the due time, then the overdue alert;
  every value is a Pricing > Policy parameter;
- the price (review finding): a tour priced by hand with no supplier cost on file never re-prices the agency when its
  DMC confirms at a new net (that net is the tour's first net, already inside the hand sell price).

Names, places and references are invented.
"""

from __future__ import annotations

import dataclasses
import json
import re
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest

from app import mailer
from app.b2b import final_quote as fq
from app.b2b import supplier_request_mail as srm
from app.b2b import supplier_request_plan as plan
from app.b2b import supplier_requests as sr
from app.pricing import policy_params_supplier_requests as params
from app.pricing.policy_guides import GUIDES
from app.pricing.policy_params import PARAMS
from app.settings import Settings
from tests.unit.fakes import POLICY_FRAGMENT, ScriptedConn, policy_rows

D = date(2027, 6, 14)
NOW = datetime(2027, 6, 1, 9, 0, tzinfo=UTC)
SUP = "11111111-1111-4111-8111-111111111383"
PLAN = "22222222-2222-4222-8222-222222221383"
PLAN2 = "33333333-3333-4333-8333-333333331383"
REQ = "55555555-5555-4555-8555-555555551383"
# What an agency might type into its own references: never shown to a supplier.
TRAVELLER = ("Marlow Quennell", "marlow.quennell@example.test", "+44 7700 900123")
SETTINGS = Settings(database_url="postgresql://u@h/db", environment="dev", ses_from_address="noreply@x.test",
                    staff_notify_email="staff@x.test")  # fmt: skip
HAND = "AS plan_id, tp.source_id"  # the HAND_ITEMS_SQL read
IDENTITY = re.compile(r"(name|e-?mail|phone|passport|nationality|birth|traveller_?id)", re.IGNORECASE)


def _hand_row(**kw: Any) -> dict[str, Any]:
    row = {
        "line_no": 1, "line_ref": "L1", "service_date": D, "pax_adult": 2, "pax_child": 1, "pax_infant": 1,
        "rooms": json.dumps([{"occupancy": "double", "count": 1}]), "net_cost_usd": Decimal("812.5"),
        "plan_id": PLAN, "source_id": "tour-1383", "supplier_id": SUP,
    }  # fmt: skip
    return {**row, **kw}


# ── a tour priced by hand asks its DMC ───────────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_a_hand_priced_tour_is_one_item_for_its_operating_dmc() -> None:
    conn = ScriptedConn().on(HAND, [_hand_row()])
    conn.on("FROM catalog.v_tour", [{"source_id": "tour-1383", "title": "Invented Lotus Valley 4D"}])
    (item,) = await sr.quote_items(conn, "q1")
    assert (item.supplier_id, item.trip_plan_id, item.room_type_id, item.service_id) == (SUP, PLAN, None, None)
    assert (item.nights, item.quantity, item.pax, item.party) == (1, 1, 4, (2, 1, 1))
    assert (item.net, item.currency, item.part_nos) == (Decimal("812.50"), "USD", ())
    assert plan.describe(item) == (
        "Invented Lotus Valley 4D: tour starting 14 Jun 2027, 4 travellers (2 adults, 1 child, 1 infant) (1 double)"
    )
    no_net = sr.item_from_tour(_hand_row(net_cost_usd=Decimal("0"), rooms=[]), {})
    assert (no_net.net, no_net.currency, no_net.label, no_net.rooms) == (None, None, "Tour", None)


@pytest.mark.asyncio
async def test_the_tour_joins_the_dmcs_other_items_in_one_request() -> None:
    part = {
        "line_no": 2, "line_ref": "L2", "part_no": 1, "room_type_id": None,
        "service_id": "44444444-4444-4444-8444-444444441383", "supplier_id": SUP, "service_date": D, "nights": 1,
        "quantity": 1, "pax": 2, "rooms": None, "net_amount": Decimal("30"), "net_currency": "USD", "label": "Boat",
    }  # fmt: skip
    conn = ScriptedConn().on("FROM booking.b2b_quote_line_parts p", [part]).on(HAND, [_hand_row()])
    conn.on("AND status IN ('open', 'confirmed', 'confirmed_new_net') FOR UPDATE", None)
    conn.on("INSERT INTO booking.supplier_requests", {"id": REQ, "code": "SR-001383"})
    await sr.open_for_quote(conn, partner_id="p", proposal_ref="ref", quote_id="q1", actor="m2m:x", now=NOW)
    assert len(conn.sql("INSERT INTO booking.supplier_requests")) == 1  # one request, one e-mail for the DMC
    assert len(conn.sql("INSERT INTO booking.job")) == 1
    items = conn.sql("INSERT INTO booking.supplier_request_items")
    assert sorted((a[3], a[16]) for a in items) == [("L1", PLAN), ("L2", None)]
    assert conn.sql("INSERT INTO booking.notifications") == []


def test_the_fingerprint_of_a_tour_follows_its_party() -> None:
    tour = sr.item_from_tour(_hand_row(), {})
    other_split = dataclasses.replace(tour, party=(3, 0, 1))  # same 4 travellers, another split: asked again
    assert plan.fingerprint([tour]) != plan.fingerprint([other_split])
    assert plan.fingerprint([tour]) != plan.fingerprint([dataclasses.replace(tour, trip_plan_id=PLAN2)])
    assert plan.fingerprint([tour]) == plan.fingerprint([dataclasses.replace(tour, net=Decimal("1"), line_no=9)])


@pytest.mark.asyncio
async def test_a_hand_priced_tour_without_a_dmc_tells_the_staff_once_per_line() -> None:
    conn = ScriptedConn().on(HAND, [_hand_row(supplier_id=None, plan_id=PLAN2, line_no=3)])
    await sr.open_for_quote(conn, partner_id="p", proposal_ref="ref", quote_id="q7", actor="m2m:x", now=NOW)
    assert conn.sql("INSERT INTO booking.supplier_requests") == []
    (note,) = conn.sql("INSERT INTO booking.notifications")
    _recipient, kind, title, _message, entity_type, entity_id, data = note
    assert (kind, entity_type, entity_id) == (sr.NO_SUPPLIER_TYPE, "trip_plan", PLAN2)
    assert "no operating DMC" in title
    assert json.loads(data) == {"quote_id": "q7", "line_no": 3, "reminder_key": "no_supplier:q7:3"}
    assert await sr.quote_items(conn, "q7") == []  # nothing to ask: the confirm gate reads it as unaskable


@pytest.mark.asyncio
async def test_an_unreadable_catalog_leaves_the_label_tour() -> None:
    conn = ScriptedConn().on(HAND, [_hand_row()])
    conn.on("FROM catalog.v_tour", TimeoutError("catalog slow"))
    (item,) = await sr.quote_items(conn, "q1")
    assert item.label == "Tour"


# ── the guard: no traveller identity reaches a supplier ──────────────────────────────────────────────────────────


def test_no_item_field_holds_traveller_identity() -> None:
    fields = tuple(f.name for f in dataclasses.fields(plan.Item))
    assert fields == plan.SUPPLIER_FIELDS
    assert [f for f in fields if IDENTITY.search(f) and f != "label"] == []
    # AA-1411: plus the answer link (a random token, never a field of the request).
    assert srm.MAIL_VIEW_KEYS == ("code", "due", "items", "reminder", "link")


@pytest.mark.parametrize("ref", TRAVELLER)
def test_what_the_agency_typed_never_reaches_the_supplier_text(ref: str) -> None:
    """The agency's line reference is free text; a traveller's name, e-mail or phone typed there stays in Booking."""
    tour = sr.item_from_tour(_hand_row(line_ref=ref[:64]), {"tour-1383": "Invented Lotus Valley 4D"})
    view = srm.mail_view("SR-001383", "15 Jun 2027 09:00 (UTC)", [plan.describe(tour)], 0)
    text = srm.render_text(view) + srm.render_html(view)
    assert ref not in text and ref.split()[0] not in text
    assert "4 travellers (2 adults, 1 child, 1 infant)" in text and "14 Jun 2027" in text


@pytest.mark.asyncio
async def test_the_e_mail_and_the_job_payload_carry_no_traveller_identity() -> None:
    sent: list[mailer.Message] = []

    async def send(message: mailer.Message) -> str:
        sent.append(message)
        return "m1"

    row = {"id": REQ, "code": "SR-001383", "status": "open", "due_at": NOW, "reminder_count": 0,
           "supplier_name": "Invented Lotus DMC", "supplier_email": "res@lotus-dmc.test"}  # fmt: skip
    conn = ScriptedConn().on("AS supplier_email FROM booking.supplier_requests r", row)
    tour = sr.item_from_tour(_hand_row(), {})
    conn.on("SELECT DISTINCT ON (i.item_no)", [{"description": plan.describe(tour)}])
    await srm.run_mail(conn, SETTINGS, send, REQ, 0)
    (message,) = sent
    for text in (message.subject, message.text, message.html):
        assert all(ref not in text for ref in TRAVELLER)
    assert "4 travellers" in message.text
    # the job that sends it names the request and the reminder number only
    writer = ScriptedConn().on(HAND, [_hand_row()])
    writer.on("INSERT INTO booking.supplier_requests", {"id": REQ, "code": "SR-001383"})
    await sr.open_for_quote(writer, partner_id="p", proposal_ref=TRAVELLER[0], quote_id="q1", actor="a", now=NOW)
    (job,) = writer.sql("INSERT INTO booking.job")
    assert json.loads(job[1]) == {"request_id": REQ, "reminder": 0}


# ── the cadence ──────────────────────────────────────────────────────────────────────────────────────────────────


def test_the_cadence_values_are_maker_checker_policy_parameters_with_guides() -> None:
    for key in (*params.CADENCE_KEYS, params.ANSWER_HOURS):
        assert PARAMS[key].section == "operations" and PARAMS[key].group == "pricing"
        assert {"en", "vi"} <= set(GUIDES[key])
    assert PARAMS[params.SECOND_REMINDER_HOURS].used_by == "app.b2b.supplier_request_mail"
    seeded = {r["param_key"]: r["value"] for r in policy_rows()}
    assert [seeded[k] for k in (params.ANSWER_HOURS, params.FIRST_REMINDER_HOURS, params.SECOND_REMINDER_HOURS)] == [
        "24", "12", "20",
    ]  # fmt: skip


@pytest.mark.parametrize(
    ("n", "first", "second", "every", "hours"),
    [(1, 12, 20, 8, 12), (2, 12, 20, 8, 20), (3, 12, 20, 8, 28), (2, 12, 10, 8, 20), (4, 6, 10, 4, 18)],
)
def test_reminder_offsets(n: int, first: int, second: int, every: int, hours: int) -> None:
    assert srm.reminder_offset(n, first, second, every) == hours


def test_next_reminder_never_falls_at_or_after_the_due_time() -> None:
    sent = NOW
    row = {"sent_at": sent, "due_at": sent + timedelta(hours=24)}
    seeded = (12, 20, 8, 6)
    assert srm.next_reminder(row, 1, sent + timedelta(hours=12), seeded) == sent + timedelta(hours=20)
    assert srm.next_reminder(row, 2, sent + timedelta(hours=20), seeded) is None  # 28 h is past the due time
    late = sent + timedelta(hours=19, minutes=59)
    assert srm.next_reminder(row, 1, sent + timedelta(hours=21), seeded) is None  # late run: now + 8 h is past due
    assert srm.next_reminder({**row, "due_at": sent + timedelta(hours=48)}, 2, sent + timedelta(hours=20),
                             seeded) == sent + timedelta(hours=28)  # fmt: skip
    assert srm.next_reminder(row, 6, late, seeded) is None  # the most reminders reached
    assert srm.next_reminder(row, 1, sent + timedelta(hours=2), seeded) == sent + timedelta(hours=20)  # remind now


@pytest.mark.asyncio
async def test_a_request_is_reminded_at_12_and_20_hours_then_flagged_overdue() -> None:
    sent = NOW
    base = {"id": REQ, "code": "SR-001383", "sent_at": sent, "due_at": sent + timedelta(hours=24),
            "supplier_name": "Invented Lotus DMC"}  # fmt: skip

    def tick(reminders: list[dict[str, Any]], overdue: list[dict[str, Any]]) -> ScriptedConn:
        conn = ScriptedConn().on(POLICY_FRAGMENT, lambda *_: policy_rows())
        conn.on("WHERE r.status = 'open' AND r.next_reminder_at <= $1", reminders)
        return conn.on("WHERE r.status = 'open' AND r.overdue_notified_at IS NULL", overdue)

    at12 = sent + timedelta(hours=12)
    first = tick([{**base, "reminder_count": 0}], [])
    assert await srm.run_tick(first, at12) == {"reminded": 1, "overdue": 0}
    assert first.sql("SET reminder_count = $2") == [(REQ, 1, at12, sent + timedelta(hours=20))]
    at20 = sent + timedelta(hours=20)
    second = tick([{**base, "reminder_count": 1}], [])
    assert await srm.run_tick(second, at20) == {"reminded": 1, "overdue": 0}
    assert second.sql("SET reminder_count = $2") == [(REQ, 2, at20, None)]
    keys = [json.loads(a[6])["reminder_key"] for a in first.sql("INSERT INTO booking.notifications")]
    keys += [json.loads(a[6])["reminder_key"] for a in second.sql("INSERT INTO booking.notifications")]
    assert keys == ["reminder:1", "reminder:2"]
    at24 = sent + timedelta(hours=24)
    due = tick([], [base])
    assert await srm.run_tick(due, at24) == {"reminded": 0, "overdue": 1}
    (note,) = due.sql("INSERT INTO booking.notifications")
    assert note[1] == srm.OVERDUE_TYPE


@pytest.mark.asyncio
async def test_no_first_reminder_when_it_would_not_fall_before_the_due_time() -> None:
    conn = ScriptedConn().on(POLICY_FRAGMENT, lambda *_: policy_rows(supplier_request_first_reminder_hours="24"))
    conn.on(HAND, [_hand_row()])
    conn.on("INSERT INTO booking.supplier_requests", {"id": REQ, "code": "SR-001383"})
    await sr.open_for_quote(conn, partner_id="p", proposal_ref="ref", quote_id="q1", actor="a", now=NOW)
    (insert,) = conn.sql("INSERT INTO booking.supplier_requests")
    assert insert[8] is None


# ── the price: an unpriced hand tour never re-prices the agency ──────────────────────────────────────────────────

HOLD = "66666666-6666-4666-8666-666666661383"
QUOTE = "77777777-7777-4777-8777-777777771383"
REQ2 = "88888888-8888-4888-8888-888888881383"
USD_BASIS = fq.QuoteBasis(currency="USD", rate=None, margin=Decimal("0.20"), card_fee_pct=Decimal("0"))


def _new_net_row(request_id: str, line_no: int, net: str | None, plan_id: str | None, new_net: str) -> dict[str, Any]:
    return {"line_no": line_no, "item_no": 1, "net_amount": Decimal(net) if net else None,
            "net_currency": "USD" if net else None, "request_id": request_id, "new_net_amount": Decimal(new_net),
            "new_net_currency": "USD", "answered_at": NOW, "trip_plan_id": plan_id}  # fmt: skip


def test_a_request_holding_an_unpriced_hand_tour_is_left_out_whole() -> None:
    """The DMC's one new net covers the tour and its other items: it cannot be split, so the request is left out; a
    hand tour priced with a net, and every other request, still re-price."""
    unpriced_tour = _new_net_row(REQ, 1, None, PLAN, "1300")
    same_dmc_hotel = {**_new_net_row(REQ, 2, "100", None, "1300"), "item_no": 2}
    priced_tour = _new_net_row(REQ2, 3, "812.50", PLAN2, "900")
    rows = [unpriced_tour, same_dmc_hotel, priced_tour]
    assert fq.unpriced_tour_requests(rows) == {REQ}
    assert fq.repriceable(rows) == [priced_tour]
    assert fq.repriceable([priced_tour]) == [priced_tour]


def test_without_the_guard_the_zero_net_rule_would_add_the_dmcs_whole_net_on_top() -> None:
    """Why the request is left out: the zero-net line rule adds the margin-loaded change to the hand price, which
    already covers the DMC's cost (1,500 + 1,200 x 1.2 = 2,940 for a tour the agency was quoted 1,500)."""
    price, _ = fq.final_line_price(Decimal("1500"), Decimal("0"), Decimal("1200"), Decimal("0"), USD_BASIS)
    assert price >= Decimal("2900")


@pytest.mark.asyncio
async def test_a_dmc_confirming_an_unpriced_hand_tour_at_a_new_net_keeps_the_agency_price(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Hand price 1,500 USD, no supplier cost on file, the DMC confirms a 1,200 USD net: no final quote, the hold
    keeps the price the agency held (and so no free-cancel right either)."""

    async def all_said_yes(*_: Any) -> bool:
        return True

    monkeypatch.setattr(fq, "ready", all_said_yes)
    hold = {"id": HOLD, "partner_id": "p", "quote_id": QUOTE, "status": "active", "live_status": "active",
            "expires_at": NOW + timedelta(days=2), "proposal_ref": "ref"}  # fmt: skip
    conn = ScriptedConn().on("FROM booking.b2b_holds fh WHERE fh.id", hold)
    tour = _new_net_row(REQ, 1, None, PLAN, "1200")
    conn.on("WHERE i.quote_id = $1::uuid AND r.status = 'confirmed_new_net'", [tour])
    line = {"line_no": 1, "line_ref": "L1", "b2b_price": Decimal("1500"), "net_cost_usd": Decimal("0"),
            "agency_discount_pct": Decimal("0")}  # fmt: skip
    conn.on("FROM booking.b2b_quote_lines WHERE quote_id", [line])
    assert await fq.settle_hold(conn, HOLD, "staff:desk", NOW) is None
    assert not conn.sql("INSERT INTO booking.b2b_quotes")
    assert not conn.sql("UPDATE booking.b2b_holds SET quote_id")
    assert not conn.sql("INSERT INTO booking.b2b_final_quotes")
