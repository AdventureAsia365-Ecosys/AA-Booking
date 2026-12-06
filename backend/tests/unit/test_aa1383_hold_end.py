"""AA-1383 (bk-088): a supplier request ends with its agency hold, without a database (PostgreSQL proof:
tests/integration/test_aa1383_hold_end.py).

- :func:`app.b2b.supplier_request_hold_end.withdraw_for_hold`: each request it finds is cancelled with the reason and
  the actor, audited, pushed to the agency feed; the DMC gets the withdrawn e-mail only when the request e-mail had
  reached it, the staff a notice only when the DMC had confirmed; an unknown reason is refused.
- The three callers: an agency release (``hold_released``; a release past expiry ``hold_expired``), the expiry job
  (``hold_expired``) and a booking cancel (``booking_cancelled``).
- The withdrawn e-mail (``bk_supplier_request_mail`` with ``notice = 'withdrawn'``): only for a cancelled request,
  never touches ``mail_status``, a refused one tells the staff once; a bad notice in the payload is a permanent error.
- A10e-8 (root ADR 0006a): the E2E staff identity withdraws a request only of a synthetic supplier and agency, with no
  body; other identities never.

All names are invented."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import pytest

from app import mailer
from app.auth import e2e_staff, e2e_staff_bodies
from app.b2b import expiry, holds
from app.b2b import supplier_request_hold_end as hold_end
from app.b2b import supplier_request_mail as srm
from app.jobs.queue import Job
from app.jobs.worker import PermanentError
from app.settings import Settings
from tests.unit.fakes import ScriptedConn
from tests.unit.test_aa911_preview_cap import IDENTITY_SELECT, auth
from tests.unit.test_aa1091_e2e_pricing_pair import CHECKER, MAKER, _client, _detail, _staff_calls
from tests.unit.test_aa1355_e2e_supplier_answer import GUARD, STAFF, _row, _token

HOLD = "61616161-6161-4161-8161-616161611383"
REQ = "62626262-6262-4262-8262-626262621383"
REQ2 = "63636363-6363-4363-8363-636363631383"
FIND = "FOR UPDATE OF r"  # HOLD_REQUESTS_SQL
CANCEL = "SET status = 'cancelled', cancelled_at = now(), cancelled_by = $2, cancel_reason = $3"
SETTINGS = Settings(database_url="postgresql://u@h/db", environment="dev", ses_from_address="noreply@x.test",
                    staff_notify_email="staff@x.test")  # fmt: skip
NOW = datetime(2027, 3, 1, 9, tzinfo=UTC)


def _req(rid: str, code: str, *, status: str = "open", mail: str = "sent", confirmed: bool = False) -> dict[str, Any]:
    return {"id": rid, "code": code, "status": status, "mail_status": mail, "was_confirmed": confirmed,
            "supplier_name": "Invented Heron DMC"}  # fmt: skip


@pytest.fixture(autouse=True)
def dev(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "dev")


# ── withdraw_for_hold ────────────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_each_request_is_cancelled_audited_and_pushed() -> None:
    rows = [_req(REQ, "SR-001383"), _req(REQ2, "SR-001384", status="confirmed", mail="no_email", confirmed=True)]
    conn = ScriptedConn().on(FIND, rows)
    codes = await hold_end.withdraw_for_hold(
        conn, HOLD, reason="hold_released", actor_type="system", actor_ref="m2m:crm-it"
    )
    assert codes == ["SR-001383", "SR-001384"]
    assert conn.sql(FIND) == [(HOLD,)]
    assert conn.sql(CANCEL) == [(REQ, "m2m:crm-it", "hold_released"), (REQ2, "m2m:crm-it", "hold_released")]
    audits = conn.sql("INSERT INTO booking.audit_logs")
    assert [a[3] for a in audits] == ["supplier_request.withdrawn"] * 2
    assert json.loads(audits[0][7]) == {"status": "cancelled", "reason": "hold_released", "hold_id": HOLD}
    assert json.loads(audits[1][6]) == {"status": "confirmed"}
    assert len(conn.sql("INSERT INTO booking.outbox")) == 2  # line.supplier_status for each


@pytest.mark.asyncio
async def test_the_dmc_hears_only_when_the_request_e_mail_reached_it() -> None:
    rows = [_req(REQ, "SR-001383", mail="sent"), *(_req(f"{REQ[:-1]}{n}", f"SR-00139{n}", mail=m)
            for n, m in enumerate(("queued", "failed", "no_email")))]  # fmt: skip
    conn = ScriptedConn().on(FIND, rows)
    await hold_end.withdraw_for_hold(conn, HOLD, reason="hold_expired", actor_type="system", actor_ref="system:x")
    (job,) = conn.sql("INSERT INTO booking.job")
    assert job[0] == srm.sr.MAIL_KIND
    assert json.loads(job[1]) == {"request_id": REQ, "reminder": 0, "notice": "withdrawn"}
    assert f"{srm.sr.MAIL_KIND}:{REQ}:withdrawn" in job
    assert conn.sql("INSERT INTO booking.notifications") == []  # nobody had confirmed


@pytest.mark.asyncio
async def test_a_confirmed_request_also_tells_the_staff() -> None:
    conn = ScriptedConn().on(FIND, [_req(REQ, "SR-001383", status="confirmed_new_net", confirmed=True)])
    await hold_end.withdraw_for_hold(conn, HOLD, reason="booking_cancelled", actor_type="staff", actor_ref="cog:s1")
    (note,) = conn.sql("INSERT INTO booking.notifications")
    assert note[1] == hold_end.HOLD_ENDED_TYPE and "SR-001383" in note[2] and "cancelled the booking" in note[2]
    assert json.loads(note[6]) == {"code": "SR-001383", "reason": "booking_cancelled"}


@pytest.mark.asyncio
async def test_nothing_found_writes_nothing_and_an_unknown_reason_is_refused() -> None:
    conn = ScriptedConn()
    assert await hold_end.withdraw_for_hold(conn, HOLD, reason="hold_expired", actor_type="system", actor_ref="x") == []
    assert [sql for sql, _ in conn.calls if "FOR UPDATE OF r" not in sql] == []
    with pytest.raises(ValueError, match="reason"):
        await hold_end.withdraw_for_hold(conn, HOLD, reason="staff_withdrawn", actor_type="system", actor_ref="x")


def test_the_query_keeps_what_another_hold_or_a_newer_quote_needs() -> None:
    sql = " ".join(hold_end.HOLD_REQUESTS_SQL.split())
    assert "status IN ('open', 'confirmed', 'confirmed_new_net')" in sql
    assert "booking.b2b_final_quotes WHERE hold_id = $1::uuid" in sql  # the provisional quotes of the hold
    assert "o.status IN ('active', 'confirmed')" in sql and "o.id <> h.id" in sql  # another live hold
    assert "q.created_at > h.created_at" in sql  # a re-check priced after this hold


# ── the callers ──────────────────────────────────────────────────────────────────────────────────────────────────


def _hold_row(status: str, stored: str) -> dict[str, Any]:
    return {"id": HOLD, "status": status, "stored_status": stored}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "stored", "reason"),
    [("active", "active", "hold_released"), ("expired", "active", "hold_expired"), ("released", "released", None)],
)
async def test_a_release_ends_the_requests(
    monkeypatch: pytest.MonkeyPatch, status: str, stored: str, reason: str | None
) -> None:
    seen: list[tuple[str, str, str, str]] = []

    async def fake_find(conn: Any, caller: Any, hold_id: str, *, lock: bool = False) -> dict[str, Any]:
        return _hold_row(status, stored)

    async def fake_withdraw(conn: Any, hold_id: str, *, reason: str, actor_type: str, actor_ref: str) -> list[str]:
        seen.append((hold_id, reason, actor_type, actor_ref))
        return []

    monkeypatch.setattr(holds, "_find", fake_find)
    monkeypatch.setattr(hold_end, "withdraw_for_hold", fake_withdraw)
    caller = holds.Caller(partner_id="p1", tenant_id="t1", client_id="crm-it")
    await holds.release_hold(ScriptedConn(), caller, HOLD)
    assert seen == ([(HOLD, reason, "system", "m2m:crm-it")] if reason else [])


@pytest.mark.asyncio
async def test_the_expiry_job_ends_the_requests_of_each_expired_hold(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[tuple[str, str, str]] = []

    async def fake_withdraw(conn: Any, hold_id: str, *, reason: str, actor_type: str, actor_ref: str) -> list[str]:
        seen.append((hold_id, reason, actor_ref))
        return []

    monkeypatch.setattr(hold_end, "withdraw_for_hold", fake_withdraw)
    conn = ScriptedConn().on("SET status = 'expired', expired_at = now()", [{"id": HOLD}, {"id": REQ2}])
    assert await expiry.expire_due(conn, batch=5) == 2
    actor = "system:bk_b2b_hold_expire"
    assert seen == [(HOLD, "hold_expired", actor), (REQ2, "hold_expired", actor)]


# ── the withdrawn e-mail ─────────────────────────────────────────────────────────────────────────────────────────


def _mail_conn(status: str = "cancelled", email: str | None = "res@heron-dmc.test") -> ScriptedConn:
    row = {"id": REQ, "code": "SR-001383", "status": status, "due_at": NOW, "reminder_count": 1,
           "supplier_name": "Invented Heron DMC", "supplier_email": email}  # fmt: skip
    conn = ScriptedConn().on("AS supplier_email FROM booking.supplier_requests r", row)
    return conn.on("SELECT DISTINCT ON (i.item_no)", [{"description": "Invented river tour: 3 travellers"}])


@pytest.mark.asyncio
async def test_the_withdrawn_e_mail_goes_once_and_leaves_the_mail_status() -> None:
    sent: list[mailer.Message] = []

    async def send(message: mailer.Message) -> str:
        sent.append(message)
        return "m9"

    conn = _mail_conn()
    out = await srm.run_mail(conn, SETTINGS, send, REQ, 0, "withdrawn")
    assert out == {"outcome": "sent", "request": "SR-001383", "notice": "withdrawn", "ref": "m9"}
    (message,) = sent
    assert message.to == "staff@x.test" and message.subject == "[dev] Withdrawn: booking request SR-001383"
    assert "no longer needs" in message.text and "Invented river tour" in message.html
    assert "answer by" not in message.text
    assert conn.sql("SET mail_status") == []  # the request e-mail's status is not this notice's
    assert (await srm.run_mail(_mail_conn("open"), SETTINGS, send, REQ, 0, "withdrawn"))["outcome"] == "skipped"
    assert len(sent) == 1


@pytest.mark.asyncio
async def test_a_refused_or_unsendable_withdrawn_e_mail_tells_the_staff() -> None:
    async def refuse(message: mailer.Message) -> str:
        raise mailer.MailError("MessageRejected", "no", permanent=True)

    async def throttle(message: mailer.Message) -> str:
        raise mailer.MailError("Throttling", "slow", permanent=False)

    for conn, reason in ((_mail_conn(), "e-mail refused: MessageRejected"), (_mail_conn(email=None), "no_email")):
        out = await srm.run_withdrawn(conn, SETTINGS, refuse, REQ)
        assert out["outcome"] == "not_sent" and out["reason"] == reason
        (note,) = conn.sql("INSERT INTO booking.notifications")
        assert note[1] == srm.WITHDRAWN_FAILED_TYPE and json.loads(note[6])["reminder_key"] == "mail:withdrawn"
    with pytest.raises(mailer.MailError):
        await srm.run_withdrawn(_mail_conn(), SETTINGS, throttle, REQ)


@pytest.mark.asyncio
async def test_the_handler_refuses_an_unknown_notice() -> None:
    handle = srm.build_mail_handler(SETTINGS, client_factory=lambda region: None)  # type: ignore[arg-type,return-value]
    job = Job(id="j1", kind=srm.sr.MAIL_KIND, payload={"request_id": REQ, "reminder": 0, "notice": "cancelled"},
              attempt=1, max_attempts=5)  # fmt: skip
    with pytest.raises(PermanentError, match="notice"):
        await handle(ScriptedConn(), job)  # type: ignore[arg-type]
    assert hold_end.NOTICE == srm.WITHDRAWN


# ── A10e-8: the E2E staff identity withdraws a synthetic request ─────────────────────────────────────────────────

ROUTE = e2e_staff.SUPPLIER_REQUEST_WITHDRAW[1]


def _post(email: str, conn: ScriptedConn, body: Any = None) -> Any:
    from tests.staff_tokens import LocalCis  # noqa: PLC0415 — as the A10e-7 tests

    cis = LocalCis()
    with _client(cis, conn) as c:
        kw = {} if body is None else {"json": body}
        return c.post(f"/booking/b2b-desk/supplier-requests/{REQ}/withdraw", headers=auth(_token(cis, email)), **kw)


def test_the_withdraw_is_a_record_checked_write_of_the_staff_identity_only() -> None:
    who = {email for email, w in e2e_staff.E2E_WRITERS.items() if e2e_staff.SUPPLIER_REQUEST_WITHDRAW in w.writes}
    assert who == {STAFF}
    assert ROUTE in e2e_staff.RECORD_CHECKED
    assert e2e_staff.BODY_CHECKS[e2e_staff.SUPPLIER_REQUEST_WITHDRAW] is e2e_staff_bodies.no_body
    assert not any(e2e_staff.SUPPLIER_REQUEST_WITHDRAW in w.grants for w in e2e_staff.E2E_WRITERS.values())


@pytest.mark.asyncio
async def test_the_withdraw_check_is_the_answer_check() -> None:
    conn = ScriptedConn().on(GUARD, True)
    assert await e2e_staff.is_synthetic_record(conn, ROUTE, {"ref": "sr-001383"}, None) is True
    [(sql, args)] = conn.calls
    assert sql.endswith("WHERE r.code = $1") and args == ("SR-001383", MAKER)
    assert "t.is_synthetic IS TRUE" in sql and "LIKE 'SYNTHETIC%'" in sql


@pytest.mark.parametrize("email", [MAKER, CHECKER])
def test_other_identities_never_withdraw(email: str) -> None:
    from tests.unit.test_aa1355_e2e_supplier_answer import GROUPS  # noqa: PLC0415

    assert email in GROUPS
    conn = ScriptedConn()
    r = _post(email, conn)
    assert (r.status_code, r.json()["detail"]) == (403, "e2e_read_only")
    assert conn.calls == []


def test_a_body_is_403_before_any_db_access() -> None:
    conn = ScriptedConn()
    r = _post(STAFF, conn, body={"reason": "cleanup"})
    assert (r.status_code, r.json()["detail"]) == (403, "e2e_read_only")
    assert conn.calls == []


@pytest.mark.parametrize("synthetic", [False, None])
def test_a_real_request_is_refused_before_the_staff_sync(synthetic: Any) -> None:
    conn = ScriptedConn().on(GUARD, synthetic).on(IDENTITY_SELECT, _row(STAFF))
    r = _post(STAFF, conn)
    assert (r.status_code, r.json()["detail"]) == (403, "e2e_synthetic_only")
    assert _staff_calls(conn) == [] and len(conn.calls) == 1


def test_a_synthetic_request_reaches_the_route() -> None:
    conn = ScriptedConn().on(GUARD, True).on(IDENTITY_SELECT, _row(STAFF))
    r = _post(STAFF, conn)
    detail = _detail(r)
    assert detail != "forbidden", r.text  # b2b_desk.write of the sales role
    assert not isinstance(detail, str) or not detail.startswith("e2e_"), r.text
    flat = [sql for sql, _ in conn.calls]
    assert len(flat) > flat.index(_staff_calls(conn)[0]) + 1
