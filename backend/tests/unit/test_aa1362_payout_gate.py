"""AA-1362 (bk-086) the supplier payout gate without a database: a deposit payout waits for the agency deposit, a
balance or full payout for the whole agency amount; a bill with no agency booking is never held; the payout is
refused with the reason (409) and the bill detail turns Pay off and explains it; an early payout is asked by one admin,
approved by another (maker-checker, audited, notified), withdrawn before that; a bill's kind is a fact of the bill and
a new bill takes the contract's due day. The SQL and the DB rules run in tests/integration/test_aa1362_payout_gate.py
and test_bk086_schema.py. All names are invented."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pytest

from app.auth.staff import Staff
from app.errors import Conflict, Forbidden, Invalid
from app.ops import early_payout, lifecycle, payout_gate
from app.ops import supplier_bills as bills
from tests.unit.fakes import ScriptedConn

ADMIN = Staff("a-1", None, "Admin One", "admin", True, "admin")
ADMIN2 = Staff("a-2", None, "Admin Two", "admin", True, "admin")
MAKER = Staff("c-1", None, "Contracting One", "contracting", True, "reviewer")
BILL_ID = "00000000-0000-4000-8000-0000000f1362"
SUP_ID = "00000000-0000-4000-8000-0000000a1362"
SB_ID = "00000000-0000-4000-8000-0000000b1362"
HOLD = "00000000-0000-4000-8000-0000000c1362"
TODAY = date(2027, 1, 10)
IDEM = "it1362-replay-0001"

BILL_ROW = "FROM booking.supplier_bills b JOIN booking.suppliers s"
HOLDS = "JOIN booking.supplier_bookings sb ON it.supplier_booking_id = sb.id"
AGENCY = "FROM booking.agency_invoice_line l JOIN booking.agency_invoice i"
AUDIT = "INSERT INTO booking.audit_logs"
UPDATE_BILL = "UPDATE booking.supplier_bills SET early_payout"
INSERT_PAYOUT = "INSERT INTO booking.supplier_payouts"
NOTIFY = "VALUES ('staff', NULL, $1"


def bill_row(**over: Any) -> dict[str, Any]:
    return {
        "id": BILL_ID, "code": "BIL-001362", "supplier_id": SUP_ID, "supplier_name": "Saltmarsh Junks",
        "trip_case_id": None, "trip_case_code": "TC-001362", "trip_case_channel": "b2b", "bill_number": "SJ-9",
        "currency": "USD", "amount": "300.00", "issue_date": TODAY, "due_date": TODAY + timedelta(days=10),
        "status": "approved", "notes": None, "document_file_id": None, "created_by": MAKER.cis_user_id,
        "created_by_name": "Contracting One", "facts_edited_by": MAKER.cis_user_id, "facts_edited_by_name": None,
        "approved_by": "c-2", "approved_by_name": "Checker", "approved_at": None, "paid_at": None,
        "cancelled_by": None, "cancelled_by_name": None, "cancelled_at": None, "cancel_reason": None,
        "created_at": None, "updated_at": None, "paid_amount": "0.00", "balance": "300.00", "live_payouts": 0,
        "line_count": 1, "lines_amount": "300.00", "overdue": False, "departure_id": None,
        "departure_start_date": None, "fx_rate_per_usd": None, "fx_as_of": None, "bill_kind": "deposit",
        "early_payout_requested_by": None, "early_payout_requested_at": None, "early_payout_reason": None,
        "early_payout_approved_by": None, "early_payout_approved_at": None, "early_payout_owner_self": False,
        **over,
    }  # fmt: skip


PAYOUT = {
    "id": "00000000-0000-4000-8000-0000000e1362", "code": "SPO-001362", "bill_id": BILL_ID, "amount": "90.00",
    "currency": "USD", "method": "bank_transfer", "paid_on": TODAY, "reference": "TT-77", "note": None,
    "evidence_file_id": None, "state": "live", "recorded_by": "a-1", "recorded_by_name": "Admin One",
    "recorded_at": None, "voided_by": None, "voided_by_name": None, "voided_at": None, "void_reason": None,
}  # fmt: skip


def line(role: str, status: str, number: str | None = "AAT-2027-000001", amount: str = "100.00") -> dict[str, Any]:
    return {"hold_id": HOLD, "line_role": role, "status": status, "number": number, "due_date": TODAY,
            "amount": Decimal(amount)}  # fmt: skip


def conn_for(bill: dict[str, Any], agency: list[dict[str, Any]], holds: bool = True) -> ScriptedConn:
    return (
        ScriptedConn()
        .on(BILL_ROW, bill)
        .on(HOLDS, [{"hold_id": HOLD, "trip_case_code": "TC-001362"}] if holds else [])
        .on(AGENCY, agency)
        .on(INSERT_PAYOUT, "00000000-0000-4000-8000-0000000e1362")
        .on("SELECT status FROM booking.supplier_bills WHERE id", "approved")
        .on("WHERE o.id = $1::uuid", PAYOUT)
    )


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch: pytest.MonkeyPatch) -> None:
    async def tz(conn: Any) -> str:
        return "Asia/Ho_Chi_Minh"

    async def today(conn: Any, zone: str) -> date:
        return TODAY

    monkeypatch.setattr(lifecycle, "ops_timezone", tz)
    monkeypatch.setattr(lifecycle, "ops_today", today)


def audits(conn: ScriptedConn) -> list[str]:
    return [args[3] for args in conn.sql(AUDIT)]


# ── The rule (pure) ──────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("paid", "need", "ok"),
    [
        ((), "deposit", False),
        (("deposit",), "deposit", True),
        (("full",), "deposit", True),
        (("deposit",), "balance", False),
        (("deposit", "balance"), "balance", True),
        (("full",), "balance", True),
        (("balance",), "deposit", False),
    ],
)
def test_the_matching_agency_payment(paid: tuple[str, ...], need: str, ok: bool) -> None:
    assert payout_gate.agency_paid(paid, need) is ok


def test_evaluate_states_and_message() -> None:
    holds = [{"hold_id": HOLD, "trip_case_code": "TC-001362"}]
    assert payout_gate.evaluate("deposit", [], [], False).state == "not_applicable"
    assert payout_gate.evaluate("deposit", holds, [line("deposit", "paid")], False).state == "open"
    blocked = payout_gate.evaluate("full", holds, [line("deposit", "paid"), line("balance", "issued")], False)
    assert (blocked.state, blocked.reason, blocked.need) == ("blocked", "agency_balance_unpaid", "balance")
    assert "TC-001362" in blocked.message and "AAT-2027-000001 issued" in blocked.message
    assert blocked.holds[0]["paid"] is False and len(blocked.holds[0]["invoices"]) == 2
    none_yet = payout_gate.evaluate("deposit", holds, [], False)
    assert "no invoice yet" in none_yet.message and none_yet.reason == "agency_deposit_unpaid"
    released = payout_gate.evaluate("deposit", holds, [], True)
    assert released.state == "released" and not released.blocks


# Review S305: a cancelled agency booking is settled by its cancellation fee, whatever the bill's kind.
@pytest.mark.parametrize(
    ("lines", "fee", "ok"),
    [
        ([], "0.00", True),  # cancelled free of charge before any invoice: nothing is owed
        ([], "50.00", False),  # the monthly settlement has not billed the fee yet
        ([("deposit", "paid", "100.00")], "50.00", True),  # the paid deposit covers the fee: no fee line ever
        ([("deposit", "paid", "30.00")], "50.00", False),  # the rest of the fee waits for its line
        ([("deposit", "paid", "30.00"), ("cancellation_fee", "issued", "20.00")], "50.00", False),
        ([("deposit", "paid", "30.00"), ("cancellation_fee", "paid", "20.00")], "50.00", True),
        ([("deposit", "paid", "100.00"), ("cancellation_fee", "draft", "-50.00")], "50.00", True),  # a credit
        ([("deposit", "issued", "100.00"), ("cancellation_fee", "paid", "-50.00")], "50.00", False),  # kept unpaid
    ],
)
def test_a_cancelled_booking_is_settled_by_its_fee(lines: list[tuple[str, str, str]], fee: str, ok: bool) -> None:
    rows = [line(role, status, amount=amount) for role, status, amount in lines]
    assert payout_gate.cancel_settled(rows, Decimal(fee)) is ok


def test_a_cancelled_booking_opens_any_bill_kind_once_its_fee_is_paid() -> None:
    holds = [{"hold_id": HOLD, "trip_case_code": "TC-001362"}]
    paid = [line("deposit", "paid", amount="30.00"), line("cancellation_fee", "paid", amount="20.00")]
    for kind in ("deposit", "balance", "full"):
        gate = payout_gate.evaluate(kind, holds, paid, False, {HOLD: Decimal("50.00")})
        assert gate.state == "open" and gate.holds[0]["cancelled"] is True
    unpaid = [line("deposit", "paid", amount="30.00"), line("cancellation_fee", "issued", amount="20.00")]
    gate = payout_gate.evaluate("full", holds, unpaid, False, {HOLD: Decimal("50.00")})
    assert (gate.state, gate.reason) == ("blocked", "agency_cancellation_fee_unpaid")
    assert "cancellation fee of TC-001362" in gate.message and "full amount" not in gate.message
    other = {"hold_id": "00000000-0000-4000-8000-0000000d1362", "trip_case_code": "TC-001363"}
    mixed = payout_gate.evaluate("full", [*holds, other], unpaid, False, {HOLD: Decimal("50.00")})
    assert mixed.reason == "agency_balance_unpaid"  # a live booking unpaid too: the usual reason


@pytest.mark.asyncio
async def test_the_supplier_cancellation_charge_is_paid_once_the_agency_settled_its_fee() -> None:
    cancelled = [{"hold_id": HOLD, "fee": Decimal("50.00")}]
    paid = [line("deposit", "paid", amount="30.00"), line("cancellation_fee", "paid", amount="20.00")]
    conn = conn_for(bill_row(bill_kind="full"), paid).on("FROM booking.b2b_cancellations c", cancelled)
    await bills.record_payout(conn, ADMIN, BILL_ID, pay_body(), IDEM)
    assert len(conn.sql(INSERT_PAYOUT)) == 1
    unpaid = [line("deposit", "paid", amount="30.00")]
    conn = conn_for(bill_row(bill_kind="full"), unpaid).on("FROM booking.b2b_cancellations c", cancelled)
    with pytest.raises(Conflict) as err:
        await bills.record_payout(conn, ADMIN, BILL_ID, pay_body(), IDEM)
    assert err.value.code == "agency_cancellation_fee_unpaid" and conn.sql(INSERT_PAYOUT) == []


def test_kind_values() -> None:
    assert payout_gate.kind(None) == "full" and payout_gate.kind("balance") == "balance"
    with pytest.raises(Invalid):
        payout_gate.kind("advance")
    assert payout_gate.kind_change({"notes": "x"}) == {} and payout_gate.kind_change({"bill_kind": "deposit"}) == {
        "bill_kind": "deposit"
    }


# ── The payout ───────────────────────────────────────────────────────────────


def pay_body(**over: Any) -> dict[str, Any]:
    return {"amount": Decimal("90.00"), "method": "bank_transfer", "paid_on": TODAY, "reference": "TT-77", **over}


@pytest.mark.asyncio
async def test_a_payout_waits_for_the_agency_deposit() -> None:
    conn = conn_for(bill_row(), [line("deposit", "issued")])
    with pytest.raises(Conflict) as err:
        await bills.record_payout(conn, ADMIN, BILL_ID, pay_body(), IDEM)
    assert err.value.code == "agency_deposit_unpaid" and "deposit" in err.value.message
    assert err.value.extra["payout_gate"]["state"] == "blocked" and conn.sql(INSERT_PAYOUT) == []


@pytest.mark.asyncio
async def test_a_payout_goes_once_the_agency_paid_and_an_early_one_is_flagged() -> None:
    conn = conn_for(bill_row(), [line("deposit", "paid")])
    await bills.record_payout(conn, ADMIN, BILL_ID, pay_body(), IDEM)
    assert len(conn.sql(INSERT_PAYOUT)) == 1
    early = bill_row(early_payout_requested_by="a-2", early_payout_reason="deal", early_payout_approved_by="a-3")
    conn = conn_for(early, [])
    await bills.record_payout(conn, ADMIN, BILL_ID, pay_body(), IDEM)
    [audit] = [a for a in conn.sql(AUDIT) if a[3] == "supplier_payout.recorded"]
    assert '"early_payout": true' in str(audit)


@pytest.mark.asyncio
async def test_a_bill_with_no_agency_booking_is_never_held() -> None:
    conn = conn_for(bill_row(bill_kind="full"), [], holds=False)
    await bills.record_payout(conn, ADMIN, BILL_ID, pay_body(), IDEM)
    assert len(conn.sql(INSERT_PAYOUT)) == 1


@pytest.mark.asyncio
async def test_the_detail_explains_the_gate_and_offers_the_early_payout() -> None:
    out = await bills.detail(conn_for(bill_row(), [line("deposit", "issued")]), ADMIN, BILL_ID)
    assert out["payout_gate"]["state"] == "blocked" and out["actions"]["pay"] is False
    assert out["actions"]["pay_blocker"] == "agency_deposit_unpaid"
    assert out["actions"]["early_payout_request"] is True and out["actions"]["early_payout_approve"] is False
    assert out["early_payout"] is None and out["bill_kind"] == "deposit" and out["schedule"] == []
    asked = bill_row(early_payout_requested_by="a-1", early_payout_reason="deal", early_payout_requested_at=None)
    conn = conn_for(asked, [line("deposit", "issued")]).on("FROM booking.staff_users WHERE cis_user_id = ANY", [
        {"cis_user_id": "a-1", "name": "Admin One"}
    ])  # fmt: skip
    out = await bills.detail(conn, ADMIN2, BILL_ID)
    assert out["early_payout"]["requested_by"] == {"id": "a-1", "name": "Admin One"}
    assert out["actions"]["early_payout_approve"] is True and out["actions"]["early_payout_request"] is False
    reader = await bills.detail(conn, MAKER, BILL_ID)
    assert reader["actions"]["early_payout_approve"] is False  # payout.write only
    open_ = await bills.detail(conn_for(bill_row(), [line("full", "paid")]), ADMIN, BILL_ID)
    assert open_["payout_gate"]["state"] == "open" and open_["actions"]["early_payout_request"] is False


# ── Early payout ─────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_ask_needs_a_reason_an_open_bill_and_a_held_payout() -> None:
    with pytest.raises(Invalid):
        await early_payout.request(conn_for(bill_row(), []), ADMIN, BILL_ID, "  ")
    with pytest.raises(Conflict) as err:
        await early_payout.request(conn_for(bill_row(status="paid"), []), ADMIN, BILL_ID, "deal")
    assert err.value.code == "supplier_bill_closed"
    with pytest.raises(Conflict) as err:
        await early_payout.request(conn_for(bill_row(), [line("deposit", "paid")]), ADMIN, BILL_ID, "deal")
    assert err.value.code == "payout_not_blocked"
    conn = conn_for(bill_row(), [])
    await early_payout.request(conn, ADMIN, BILL_ID, "season opening deal")
    assert conn.sql(UPDATE_BILL)[0][1:] == ("a-1", "season opening deal")
    assert audits(conn) == ["supplier_bill.early_payout_requested"] and conn.sql(NOTIFY)


@pytest.mark.asyncio
async def test_ask_again_is_the_same_answer_another_reason_conflicts() -> None:
    asked = bill_row(early_payout_requested_by="a-1", early_payout_reason="deal")
    conn = conn_for(asked, [])
    await early_payout.request(conn, ADMIN, BILL_ID, "deal")
    assert conn.sql(UPDATE_BILL) == []
    with pytest.raises(Conflict) as err:
        await early_payout.request(conn, ADMIN, BILL_ID, "another")
    assert err.value.code == "early_payout_exists"


@pytest.mark.asyncio
async def test_approve_is_another_admin_and_final() -> None:
    with pytest.raises(Conflict):
        await early_payout.approve(conn_for(bill_row(), []), ADMIN2, BILL_ID)
    asked = bill_row(early_payout_requested_by="a-1", early_payout_reason="deal")
    with pytest.raises(Forbidden) as err:
        await early_payout.approve(conn_for(asked, []), ADMIN, BILL_ID)
    assert err.value.code == "maker_checker"
    conn = conn_for(asked, [])
    await early_payout.approve(conn, ADMIN2, BILL_ID)
    assert conn.sql(UPDATE_BILL)[0][1:] == ("a-2", False)
    assert audits(conn) == ["supplier_bill.early_payout_approved"]
    done = conn_for({**asked, "early_payout_approved_by": "a-2"}, [])
    await early_payout.approve(done, ADMIN2, BILL_ID)  # the same answer again
    assert done.sql(UPDATE_BILL) == []


@pytest.mark.asyncio
async def test_withdraw_before_the_approval_only() -> None:
    asked = bill_row(early_payout_requested_by="a-1", early_payout_reason="deal")
    conn = conn_for(asked, [])
    await early_payout.withdraw(conn, ADMIN2, BILL_ID, "the agency paid after all")
    assert audits(conn) == ["supplier_bill.early_payout_withdrawn"] and len(conn.sql(UPDATE_BILL)) == 1
    nothing = conn_for(bill_row(), [])
    await early_payout.withdraw(nothing, ADMIN, BILL_ID, "x")
    assert nothing.sql(UPDATE_BILL) == []
    with pytest.raises(Conflict) as err:
        await early_payout.withdraw(conn_for({**asked, "early_payout_approved_by": "a-2"}, []), ADMIN, BILL_ID, "x")
    assert err.value.code == "early_payout_approved"


# ── The bill's kind and its contract due day ─────────────────────────────────


def bill_body(**over: Any) -> dict[str, Any]:
    return {
        "supplier_id": SUP_ID, "trip_case": None, "bill_number": "SJ-10", "currency": "USD",
        "amount": Decimal("300.00"), "issue_date": TODAY, "due_date": None, "notes": None,
        "lines": [{"supplier_booking_id": SB_ID, "amount": Decimal("300.00")}], "bill_kind": "deposit", **over,
    }  # fmt: skip


@pytest.mark.asyncio
async def test_a_new_bill_takes_its_kind_and_the_contracts_due_day(monkeypatch: pytest.MonkeyPatch) -> None:
    async def due(conn: Any, ids: list[str], kind: str, issue: Any) -> date:
        assert (ids, kind) == ([SB_ID], "deposit")
        return TODAY + timedelta(days=4)

    monkeypatch.setattr(bills.supplier_schedule, "contract_due", due)
    conn = (
        conn_for(bill_row(status="received"), [])
        .on("company_name FROM booking.suppliers WHERE id", {"id": SUP_ID, "company_name": "Saltmarsh Junks"})
        .on("INSERT INTO booking.supplier_bills", {"id": BILL_ID, "code": "BIL-001362"})
    )
    await bills.create(conn, MAKER, bill_body(), IDEM)
    [insert] = conn.sql("INSERT INTO booking.supplier_bills")
    assert insert[6] == TODAY + timedelta(days=4) and insert[-1] == "deposit"
    assert bills._body_for_hash(bill_body(bill_kind="full")) == bills._body_for_hash(
        {k: v for k, v in bill_body().items() if k != "bill_kind"}
    )  # an older body (no kind) keeps its hash


@pytest.mark.asyncio
async def test_changing_the_kind_is_a_fact_change() -> None:
    conn = conn_for(bill_row(status="received", bill_kind="full"), [])
    out = await bills.update(conn, MAKER, BILL_ID, {"bill_kind": "balance"})
    assert out["changed"] == ["bill_kind"]
    [upd] = [a for f, a in conn.calls if f.startswith("UPDATE booking.supplier_bills SET bill_kind")]
    assert upd[1:] == (MAKER.cis_user_id, "balance")


@pytest.mark.parametrize(
    ("approved", "changes", "hint"),
    [
        (None, {"bill_kind": "full"}, "withdraw the request first"),
        (None, {"amount": Decimal("900.00")}, "withdraw the request first"),
        ("a-2", {"currency": "EUR"}, "cancel the bill and enter a new one"),
        ("a-2", {"lines": [{"supplier_booking_id": SB_ID, "amount": Decimal("150.00")}]}, "cancel the bill"),
    ],
)
@pytest.mark.asyncio
async def test_an_early_payout_fixes_what_it_covers(approved: str | None, changes: dict[str, Any], hint: str) -> None:
    """Review S305: once an early payout is asked (or approved), the bill's kind, amount, currency and lines stay as
    the second admin approved them (409 early_payout_asked); the bk-086 triggers refuse the same."""
    asked = bill_row(status="received", bill_kind="deposit", early_payout_requested_by="a-1",
                     early_payout_reason="deal", early_payout_approved_by=approved)  # fmt: skip
    conn = conn_for(asked, []).on("it.amount::text AS amount, it.created_at", [
        {"supplier_booking_id": SB_ID, "amount": "300.00"}
    ])  # fmt: skip
    with pytest.raises(Conflict) as err:
        await bills.update(conn, MAKER, BILL_ID, changes)
    assert err.value.code == "early_payout_asked" and hint in err.value.message
    assert not [f for f, _ in conn.calls if f.startswith(("UPDATE booking.supplier_bills SET", "DELETE FROM"))]


@pytest.mark.asyncio
async def test_an_early_payout_leaves_the_other_fields_editable() -> None:
    asked = bill_row(status="received", early_payout_requested_by="a-1", early_payout_reason="deal")
    out = await bills.update(conn_for(asked, []), MAKER, BILL_ID, {"bill_number": "SJ-9b", "notes": "paid early"})
    assert out["changed"] == ["bill_number", "notes"]
    payout_gate.scope_fixed(bill_row(), ["amount"], True)  # no early payout: nothing is fixed


# ── Routes ───────────────────────────────────────────────────────────────────


def test_routes_for_the_schedule_and_the_early_payout(monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    from app.auth.staff import current_staff, get_pool
    from app.main import create_app
    from app.routers import supplier_bills as router
    from app.settings import Settings

    calls: list[tuple[str, Any]] = []

    def stub(module: Any, name: str) -> None:
        async def fn(*args: Any, **kwargs: Any) -> Any:
            calls.append((name, args[2:] or kwargs))
            return {"id": BILL_ID, "items": []}

        monkeypatch.setattr(module, name, fn)

    for name in ("request", "approve", "withdraw"):
        stub(early_payout, name)
    stub(router.supplier_schedule, "for_request")
    app = create_app(Settings(database_url=None, environment="test"))
    base = "/booking/supplier-bills"
    for staff, ok in ((ADMIN, True), (MAKER, False)):
        app.dependency_overrides[current_staff] = lambda staff=staff: staff
        app.dependency_overrides[get_pool] = lambda: ScriptedConn()
        c = TestClient(app)
        assert c.get(f"{base}/schedule", params={"supplier_id": SUP_ID, "bookings": f"{SB_ID},"}).status_code == 200
        assert calls[-1][1]["bookings"] == [SB_ID]
        assert c.get(f"{base}/schedule", params={"supplier_id": SUP_ID, "bookings": "SB-1"}).status_code == 422
        want = 200 if ok else 403
        assert c.post(f"{base}/{BILL_ID}/early-payout", json={"reason": "deal"}).status_code == want
        assert c.post(f"{base}/{BILL_ID}/early-payout/approve").status_code == want
        assert c.post(f"{base}/{BILL_ID}/early-payout/withdraw", json={"reason": "x"}).status_code == want
    app.dependency_overrides[current_staff] = lambda: ADMIN
    assert c.post(f"{base}/{BILL_ID}/early-payout", json={}).status_code == 422
    body = {"supplier_id": SUP_ID, "bill_number": "X", "currency": "USD", "amount": "1.00", "issue_date": "2027-01-01",
            "bill_kind": "advance"}  # fmt: skip
    assert c.post(base, json=body).status_code == 422
