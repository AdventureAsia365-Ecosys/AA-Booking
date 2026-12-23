"""AA-1361 (bk-084; PR-33 steps 4, 5, 7, decision A) without a database: which per-booking invoice a confirmed booking
needs on a day (deposit on confirm, balance before the balance date, one full invoice for a late booking), the run on
a scripted connection (issue, draft after a void, blocked by the configuration, a failure) and the schedule. The same
flows on PostgreSQL: tests/integration/test_aa1361_booking_invoices.py. Names are invented."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest

from app.agency_billing import booking_invoices as bi
from app.agency_billing import invoices
from app.errors import Conflict
from app.jobs.kinds import EXPECTED_SECONDS
from app.jobs.queue import Job
from app.pricing import policy_params
from tests.unit.fakes import POLICY_SEED, ScriptedConn
from tests.unit.test_b2b_hold_flow import CASE, confirm, confirm_conn, hold_row
from tests.unit.test_b2b_hold_flow import HOLD as CONFIRMED_HOLD


@pytest.fixture(autouse=True)
def _no_sale_recheck(sale_dmc_off: None) -> None:
    """AA-1466: this file's fake connections do not answer the sale re-checks (conftest ``sale_dmc_off``)."""


T1 = uuid.UUID("00000000-0000-4000-8000-000000000a61")
HOLD = "61000000-0000-4000-8000-000000000001"
INV = "61000000-0000-4000-8000-0000000000f1"
TERMS = {"deposit_pct": Decimal("0.3000"), "balance_days_before_departure": 30, "settlement_due_days": 14}
CONFIRMED = date(2027, 3, 1)  # a Monday
DEPOSIT_DUE = date(2027, 3, 4)  # 3 business days later


def booking(**over: Any) -> bi.Booking:
    base = {"hold_id": HOLD, "tenant_id": T1, "trip_case_code": "TC-000361", "proposal_ref": "PR-61",
            "currency": "USD", "total": Decimal("1000.00"), "confirmed_on": CONFIRMED,
            "departure": date(2027, 6, 1), "deposit_due": DEPOSIT_DUE}  # fmt: skip
    base.update(over)
    return bi.Booking(**base)


def nxt(b: bi.Booking, billed: dict[str, Decimal], today: date, terms: dict[str, Any] = TERMS) -> Any:
    out = bi.next_invoice(b, billed, terms, today)
    return None if out is None else (out.role, out.amount, out.due_date)


# ── Which invoice, when ──────────────────────────────────────────────────────


def test_deposit_on_confirm_then_the_balance_before_the_balance_date() -> None:
    b = booking()  # departs 2027-06-01: balance due 2027-05-02, its invoice issued 2027-04-18
    assert nxt(b, {}, CONFIRMED) == ("deposit", Decimal("300.00"), DEPOSIT_DUE)
    deposit = {"deposit": Decimal(300)}
    assert nxt(b, deposit, date(2027, 4, 17)) is None
    assert nxt(b, deposit, date(2027, 4, 18)) == ("balance", Decimal("700.00"), date(2027, 5, 2))
    assert nxt(b, {**deposit, "balance": Decimal(700)}, date(2027, 5, 1)) is None
    # a run that comes late never sets a due date before the issue day
    assert nxt(b, deposit, date(2027, 5, 10)) == ("balance", Decimal("700.00"), date(2027, 5, 10))


def test_a_late_booking_gets_one_full_invoice_due_before_departure() -> None:
    # Linear "done when": a booking 20 days out gets one full invoice, due before departure.
    b = booking(departure=date(2027, 3, 21))
    assert nxt(b, {}, CONFIRMED) == ("full", Decimal("1000.00"), DEPOSIT_DUE)
    # inside the balance invoice window but before the balance date: due on the later of the two dates
    b = booking(departure=date(2027, 4, 10))  # balance due 2027-03-11, issued 2027-02-25 (before the confirm)
    assert nxt(b, {}, CONFIRMED) == ("full", Decimal("1000.00"), date(2027, 3, 11))
    # departure tomorrow: due today at the latest; departure unknown: due with the deposit
    assert nxt(booking(departure=date(2027, 3, 2)), {}, CONFIRMED) == ("full", Decimal("1000.00"), CONFIRMED)
    assert nxt(booking(departure=None), {}, CONFIRMED) == ("full", Decimal("1000.00"), DEPOSIT_DUE)
    assert nxt(b, {"full": Decimal(1000)}, CONFIRMED) is None


def test_zero_deposit_waits_for_one_full_invoice_and_a_voided_deposit_is_billed_again() -> None:
    zero = {**TERMS, "deposit_pct": Decimal(0)}
    assert nxt(booking(), {}, CONFIRMED, zero) is None
    assert nxt(booking(), {}, date(2027, 4, 18), zero) == ("full", Decimal("1000.00"), date(2027, 5, 2))
    # the deposit voided after its balance was billed: the rest again, as a deposit
    assert nxt(booking(), {"balance": Decimal(700)}, date(2027, 4, 20)) == (
        "deposit", Decimal("300.00"), date(2027, 4, 20))  # fmt: skip
    assert nxt(booking(), {"balance": Decimal(1000)}, date(2027, 4, 20)) is None


def test_per_tour_terms_and_the_line() -> None:
    tour = {**TERMS, "deposit_pct": Decimal("0.5"), "balance_days_before_departure": 45}
    assert nxt(booking(), {}, CONFIRMED, tour) == ("deposit", Decimal("500.00"), DEPOSIT_DUE)
    assert bi.balance_dates(date(2027, 6, 1), TERMS) == (date(2027, 5, 2), date(2027, 4, 18))
    assert bi.balance_dates(None, TERMS) == (None, None)
    line = bi.line_for(booking(), bi.Next("deposit", Decimal(300), DEPOSIT_DUE))
    assert line == {"line_role": "deposit", "source_hold_id": HOLD, "quantity": Decimal(1),
                    "unit_price": Decimal(300),
                    "description": "Deposit: TC-000361 (PR-61), departs 2027-06-01"}  # fmt: skip
    assert bi.invoice_key(HOLD, "full") == f"booking:{HOLD}:full"


def test_the_deposit_due_days_are_a_finance_policy_value() -> None:
    param = policy_params.PARAMS[bi.DUE_DAYS_KEY]
    assert (param.type, param.group, param.section) == (policy_params.INTEGER, policy_params.FINANCE, "agency_billing")
    assert (param.minimum, param.maximum) == (Decimal(0), Decimal(10))  # the SQL b2b_answer_due bound
    assert param.used_by == "app.agency_billing.booking_invoices"
    assert POLICY_SEED[bi.DUE_DAYS_KEY] == "3"
    assert EXPECTED_SECONDS[bi.KIND] == 300


# ── The run on a scripted connection ─────────────────────────────────────────


def row(**over: Any) -> dict[str, Any]:
    base = {"hold_id": HOLD, "tenant_id": T1, "trip_case_code": "TC-000361", "proposal_ref": "PR-61",
            "currency": "USD ", "total_b2b_price": Decimal(1000), "confirmed_on": CONFIRMED,
            "departure": date(2027, 6, 1), "deposit_due": DEPOSIT_DUE, "plan_id": None,
            "refunded": None}  # fmt: skip
    base.update(over)
    return base


def run_conn(*, rows: list[dict[str, Any]] | None = None, voided: bool = False, terms: Any = None) -> ScriptedConn:
    c = ScriptedConn()
    c.on("SELECT current_date", CONFIRMED)
    c.on("FROM booking.settings WHERE key", '"Asia/Ho_Chi_Minh"')
    c.on("FROM booking.b2b_holds h", [row()] if rows is None else rows)
    c.on("SELECT status FROM booking.b2b_holds WHERE id", "confirmed")
    c.on("FROM booking.b2b_cancellations WHERE hold_id", False)
    c.on("FROM booking.billing_terms", {"id": "t", "party_tenant_id": None, **TERMS} if terms is None else terms)
    # what is billed = the lines this run wrote (role, amount), so the run's loop sees its own invoices
    c.on(
        "GROUP BY line_role",
        lambda *_: [{"line_role": a[3], "amount": a[10]} for a in c.sql("INSERT INTO booking.agency_invoice_line")],
    )
    c.on("status = 'void')", voided)
    c.on("FROM booking.tax_rule", None)
    c.on("INSERT INTO booking.agency_invoice (", INV)
    c.on("coalesce(max(line_no), 0) FROM", 0)
    c.on("SELECT tax_rate FROM", Decimal(0))
    c.on("coalesce(sum(amount), 0) FROM booking.agency_invoice_line", Decimal(300))
    return c


@pytest.mark.asyncio
async def test_run_issues_the_deposit_invoice(monkeypatch: pytest.MonkeyPatch) -> None:
    issued: list[tuple[str, str, date]] = []

    async def issue(conn: Any, ref: str, actor: str, *, due_date: date) -> dict[str, Any]:
        issued.append((ref, actor, due_date))
        return {}

    monkeypatch.setattr(invoices, "issue", issue)
    c = run_conn()
    job = Job(id="j1", kind=bi.KIND, payload={"trigger": "confirm", "hold_id": HOLD}, attempt=1, max_attempts=3)
    out = await bi.HANDLERS[bi.KIND](c, job)
    assert (out["bookings"], out["invoiced"], out["issued"], out["drafted"], out["blocked"]) == (1, 1, 1, 0, {})
    assert out["deposit_due_days"] == 3 and out["day"] == "2027-03-01"
    assert issued == [(INV, bi.ACTOR, DEPOSIT_DUE)]
    [args] = c.sql("INSERT INTO booking.agency_invoice (")
    assert args[:4] == (str(T1), CONFIRMED, date(2027, 6, 2), "USD")
    assert args[6:9] == ("job:j1", f"booking:{HOLD}:deposit", HOLD)
    # no supplier contract sets terms: the AA default, kept on the invoice (decision D4c, staff only)
    assert json.loads(args[9]) == {
        "source": "aa_default", "label": "AA default", "deposit_pct": "30.00", "deposit_due_on": "2027-03-04",
        "balance_days_before_departure": 30, "balance_due_on": "2027-05-02", "deposit_pct_set_by": None,
        "deposit_due_set_by": None, "balance_set_by": None}  # fmt: skip
    [line] = c.sql("INSERT INTO booking.agency_invoice_line")
    assert line[3] == "deposit" and line[6] == HOLD and line[10] == Decimal("300.00")
    # the hold filter and the policy reach the booking read
    assert c.sql("FROM booking.b2b_holds h")[0] == (HOLD, 3, "Asia/Ho_Chi_Minh")


@pytest.mark.asyncio
async def test_after_a_void_the_role_comes_back_as_a_draft(monkeypatch: pytest.MonkeyPatch) -> None:
    async def issue(*_: Any, **__: Any) -> None:
        raise AssertionError("never issued after a void")

    monkeypatch.setattr(invoices, "issue", issue)
    out = await bi.run(run_conn(voided=True), hold_id=None, actor="job:j2")
    assert (out["issued"], out["drafted"]) == (0, 1)


@pytest.mark.asyncio
async def test_blocked_not_due_and_failed(monkeypatch: pytest.MonkeyPatch) -> None:
    async def refuse(*_: Any, **__: Any) -> None:
        raise Conflict("no_billing_entity", "set a default billing entity first")

    monkeypatch.setattr(invoices, "issue", refuse)
    out = await bi.run(run_conn(), hold_id=None, actor="job:j3")
    assert out["blocked"] == {"no_billing_entity": 1} and (out["issued"], out["blocked_bookings"]) == (0, 1)

    not_due = run_conn(rows=[row()]).on("GROUP BY line_role", [{"line_role": "deposit", "amount": Decimal(300)}])
    out = await bi.run(not_due, hold_id=None, actor="job:j4")
    assert (out["not_due"], out["issued"]) == (1, 0) and not not_due.sql("INSERT INTO booking.agency_invoice (")

    gone = run_conn().on("SELECT status FROM booking.b2b_holds WHERE id", "released")
    assert (await bi.run(gone, hold_id=None, actor="job:j5"))["not_due"] == 1

    with pytest.raises(bi.BookingInvoicesFailed):
        await bi.run(run_conn(terms=False).on("FROM booking.billing_terms", RuntimeError("down")), hold_id=None,
                     actor="job:j6")  # fmt: skip


@pytest.mark.asyncio
async def test_no_terms_blocks_the_booking() -> None:
    c = run_conn().on("FROM booking.billing_terms", None)
    out = await bi.run(c, hold_id=None, actor="job:j7")
    assert out["blocked"] == {"no_terms": 1}


@pytest.mark.asyncio
async def test_a_booking_found_late_gets_deposit_and_balance_in_one_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    issued: list[date] = []

    async def issue(conn: Any, ref: str, actor: str, *, due_date: date) -> None:
        issued.append(due_date)

    monkeypatch.setattr(invoices, "issue", issue)
    c = run_conn(rows=[row(departure=date(2027, 4, 10), confirmed_on=date(2027, 1, 4), deposit_due=date(2027, 1, 7))])
    out = await bi.run(c, hold_id=None, actor="job:j8")  # today 2027-03-01: the balance invoice day (02-25) passed
    assert (out["invoiced"], out["issued"]) == (1, 2)
    assert [a[3] for a in c.sql("INSERT INTO booking.agency_invoice_line")] == ["deposit", "balance"]
    assert issued == [CONFIRMED, date(2027, 3, 11)]  # the deposit due day had passed: due on the issue day


# S307 (Linear "done when", second bullet): a booking that departs 20 days after AA confirms it, under the seeded AA
# default terms (bk-041: 30 % deposit, balance 30 days before departure, invoice due 14 days; bk-084: deposit due 3
# business days), whatever the weekday of the confirm: ONE full invoice for the whole total, never a deposit and a
# balance, due on the deposit due day (the balance date already passed), before departure.
@pytest.mark.parametrize("weekday", range(7))
def test_twenty_days_out_is_one_full_invoice_on_every_weekday(weekday: int) -> None:
    confirmed = date(2027, 3, 1 + weekday)  # 2027-03-01 is a Monday
    due = bi.Booking(**{**booking().__dict__, "confirmed_on": confirmed, "departure": confirmed + timedelta(days=20),
                        "deposit_due": confirmed + timedelta(days=5)})  # fmt: skip
    out = nxt(due, {}, confirmed)
    assert out == ("full", Decimal("1000.00"), confirmed + timedelta(days=5))
    assert out[2] < due.departure
    assert nxt(due, {"full": Decimal(1000)}, confirmed) is None  # nothing more, ever
    for later in (confirmed + timedelta(days=d) for d in (1, 7, 19)):
        assert nxt(due, {"full": Decimal(1000)}, later) is None


def test_twenty_days_out_under_stricter_dmc_terms_is_still_one_full_invoice() -> None:
    """Decision D4c: a DMC whose contract asks the balance 14 days before departure (and the terms' 14 invoice days)
    makes the balance invoice day fall before the confirm: still one full invoice, due before departure."""
    dmc = {**TERMS, "deposit_pct": Decimal("0.5"), "balance_days_before_departure": 14}
    b = booking(departure=CONFIRMED + timedelta(days=20))
    assert nxt(b, {}, CONFIRMED, dmc) == ("full", Decimal("1000.00"), CONFIRMED + timedelta(days=6))


@pytest.mark.asyncio
async def test_run_issues_one_full_invoice_for_a_booking_twenty_days_out(monkeypatch: pytest.MonkeyPatch) -> None:
    issued: list[date] = []

    async def issue(conn: Any, ref: str, actor: str, *, due_date: date) -> None:
        issued.append(due_date)

    monkeypatch.setattr(invoices, "issue", issue)
    c = run_conn(rows=[row(departure=CONFIRMED + timedelta(days=20))])
    out = await bi.run(c, hold_id=HOLD, actor="job:j20")
    assert (out["invoiced"], out["issued"]) == (1, 1)
    [line] = c.sql("INSERT INTO booking.agency_invoice_line")
    assert (line[3], line[10]) == ("full", Decimal("1000.00"))
    assert [a[7] for a in c.sql("INSERT INTO booking.agency_invoice (")] == [f"booking:{HOLD}:full"]
    assert issued == [DEPOSIT_DUE] and DEPOSIT_DUE < CONFIRMED + timedelta(days=20)
    again = run_conn(rows=[row(departure=CONFIRMED + timedelta(days=20))]).on(
        "GROUP BY line_role", [{"line_role": "full", "amount": Decimal(1000)}]
    )
    assert (await bi.run(again, hold_id=HOLD, actor="job:j21"))["not_due"] == 1


# ── Queueing ─────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_confirm_queues_one_run_per_hold_and_the_schedule_one_per_day() -> None:
    c = ScriptedConn([("INSERT INTO booking.job", "job-1")])
    assert await bi.enqueue_for_hold(c, HOLD) == "job-1"
    [args] = c.sql("INSERT INTO booking.job")
    assert args[0] == bi.KIND and HOLD in args[1] and args[2] == f"{bi.KIND}:confirm:{HOLD}"

    c = ScriptedConn([("INSERT INTO booking.job", "job-2")])
    hook = bi.BookingInvoiceSchedule(now=lambda: datetime(2027, 3, 1, 2, tzinfo=UTC))
    assert await hook(c) == "job-2"
    assert await hook(c) is None
    assert [a[2] for a in c.sql("INSERT INTO booking.job")] == [f"{bi.KIND}:2027-03-01"]


@pytest.mark.asyncio
async def test_the_confirm_queues_the_run_in_its_transaction_and_a_replay_does_not() -> None:
    """PR-33 step 4: the deposit invoice run for this hold is queued with the confirm (key per hold)."""
    conn = confirm_conn()
    await confirm(conn)
    [args] = conn.sql("INSERT INTO booking.job")
    assert args[0] == bi.KIND and f'"hold_id": "{CONFIRMED_HOLD}"' in args[1]
    assert args[2] == f"{bi.KIND}:confirm:{CONFIRMED_HOLD}"
    replay = confirm_conn(hold_row(status="confirmed", trip_case_id=CASE))
    await confirm(replay, idempotency_key="another-key")
    assert not replay.sql("INSERT INTO booking.job")


# ── Cancelled booking ────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_a_cancel_voids_the_unpaid_booking_invoices(monkeypatch: pytest.MonkeyPatch) -> None:
    """The reviewer case: a booking cancelled in the free window must not keep an open deposit invoice (reminders,
    credit stop). Issued + unpaid -> void, a draft -> deleted, one with a payment -> kept for finance."""
    done: list[tuple[str, str, str]] = []

    async def void(_conn: Any, ref: str, reason: str, actor: str) -> dict[str, Any]:
        if ref == "inv-paid":
            raise Conflict("invoice_has_payments", "an invoice with an approved payment is not voided")
        done.append(("void", ref, actor))
        assert reason == bi.CANCEL_VOID_REASON and len(reason) <= 500
        return {}

    async def delete_draft(_conn: Any, ref: str, actor: str) -> None:
        done.append(("delete", ref, actor))

    monkeypatch.setattr(invoices, "void", void)
    monkeypatch.setattr(invoices, "delete_draft", delete_draft)
    rows = [{"id": "inv-dep", "status": "issued"}, {"id": "inv-paid", "status": "issued"},
            {"id": "inv-draft", "status": "draft"}]  # fmt: skip
    conn = ScriptedConn().on("FROM booking.agency_invoice WHERE source_hold_id", rows)
    out = await bi.release_cancelled(conn, HOLD)  # type: ignore[arg-type]
    assert out == {"voided": 1, "deleted": 1, "kept": 1}
    assert done == [("void", "inv-dep", bi.ACTOR), ("delete", "inv-draft", bi.ACTOR)]
    assert conn.sql("status IN ('draft', 'issued')") == [(HOLD,)]
    assert await bi.release_cancelled(ScriptedConn(), HOLD) == {"voided": 0, "deleted": 0, "kept": 0}  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_the_cancel_releases_the_booking_invoices_in_its_transaction(monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.unit.test_b2b_commercial import HOLD as CANCEL_HOLD
    from tests.unit.test_b2b_commercial import cancel, cancel_conn

    seen: list[str] = []

    async def release(_conn: Any, hold_id: str) -> dict[str, int]:
        seen.append(hold_id)
        return {"voided": 1, "deleted": 0, "kept": 0}

    monkeypatch.setattr(bi, "release_cancelled", release)
    await cancel(cancel_conn(), dry_run=True)
    assert seen == []  # a preview changes nothing
    await cancel(cancel_conn())
    assert seen == [CANCEL_HOLD]
