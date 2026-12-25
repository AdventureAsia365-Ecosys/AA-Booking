"""AA-1364 (bk-108): the settlement and the blockers of a case close, without a database; the permission of the
close route (finance and admin only, approve class); a new supplier bill on a closed case is a staff-worded 409."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import asyncpg
import pytest

from app.auth import custom_roles
from app.auth.staff import PERMISSIONS, PREVIEW_PERMISSIONS
from app.errors import Conflict
from app.ops import case_close, closed_case
from tests.unit.fakes import ScriptedConn

D = Decimal


def _bill(
    code: str,
    amount: str,
    *,
    status: str = "paid",
    currency: str = "EUR",
    rate: str | None = None,
    on_case: str | None = None,
) -> dict:
    """A bill of the case (counted in full) or, with ``on_case``, a bill without a trip case whose lines on this case's
    bookings add up to ``on_case``."""
    return {
        "id": f"id-{code}",
        "code": code,
        "status": status,
        "currency": currency,
        "amount": D(amount),
        "due_date": date(2026, 12, 1),
        "fx_rate_per_usd": D(rate) if rate else None,
        "fx_as_of": date(2026, 11, 20) if rate else None,
        "supplier_name": "Lantern Bay Travel",
        "counted_by": "lines" if on_case is not None else "bill",
        "case_amount": D(on_case if on_case is not None else amount),
    }


def _line(
    number: str, amount: str, *, status: str = "paid", currency: str = "EUR", no: int = 1, role: str = "balance"
) -> dict:
    return {
        "invoice_id": f"inv-{number}",
        "number": number,
        "status": status,
        "currency": currency,
        "due_date": date(2026, 12, 5),
        "line_no": no,
        "line_role": role,
        "amount": D(amount),
    }


def test_margin_in_the_case_currency_without_conversion() -> None:
    s = case_close.settle(
        "EUR",
        None,
        [_bill("BIL-000001", "600.00"), _bill("BIL-000002", "150.50")],
        [_line("AAT-2026-000001", "300.00"), _line("AAT-2026-000002", "700.00", no=2)],
        D(0),
        {},
    )
    assert (s["received"], s["supplier_cost"], s["shared_cost"], s["margin"]) == (
        D("1000.00"),
        D("750.50"),
        D(0),
        D("249.50"),
    )
    assert s["margin_pct"] == D("24.95")
    assert s["fx_basis"]["rates_per_usd"] == {}
    assert [b["amount_in_case_currency"] for b in s["fx_basis"]["bills"]] == [D("600.00"), D("150.50")]


def test_a_bill_in_another_currency_uses_its_own_rate_and_the_case_rate() -> None:
    # 2,500,000 VND at 25,000 per USD = 100 USD; at the quote's 0.9 EUR per USD = 90.00 EUR.
    s = case_close.settle(
        "EUR",
        {"EUR": (D("0.9"), None, "quote")},
        [_bill("BIL-000003", "2500000", currency="VND", rate="25000")],
        [_line("AAT-2026-000003", "200.00")],
        D(0),
        {"VND": (D("26000"), date(2026, 12, 20), "fx_rates")},
    )
    assert s["supplier_cost"] == D("90.00") and s["margin"] == D("110.00")
    assert s["fx_basis"]["rates_per_usd"] == {"EUR": {"rate_per_usd": D("0.9"), "as_of": None, "source": "quote"}}
    assert s["fx_basis"]["bills"][0]["rate_per_usd"] == D("25000")


def test_a_bill_without_its_own_rate_takes_the_rate_in_force() -> None:
    s = case_close.settle(
        "USD",
        None,
        [_bill("BIL-000004", "2600000", currency="VND")],
        [_line("AAT-2026-000004", "150.00", currency="USD")],
        D("10.004"),
        {"VND": (D("26000"), date(2026, 12, 20), "fx_rates")},
    )
    assert s["supplier_cost"] == D("100.00") and s["shared_cost"] == D("10.00") and s["margin"] == D("40.00")
    assert s["fx_basis"]["rates_per_usd"]["VND"]["source"] == "fx_rates"


def test_a_currency_without_a_rate_refuses() -> None:
    with pytest.raises(case_close.FxMissing) as err:
        case_close.settle("EUR", None, [_bill("BIL-000005", "100", currency="THB")], [], D(0), {})
    assert err.value.currencies == {"THB", "EUR"}


def test_a_supplier_fee_is_never_absorbed_a_loss_is_stored_as_a_loss() -> None:
    s = case_close.settle(
        "EUR", None, [_bill("BIL-000006", "900.00"), _bill("BIL-000007", "250.00")], [_line("X", "1000")], D(0), {}
    )
    assert s["margin"] == D("-150.00") and s["margin_pct"] == D("-15.00")


def test_open_bills_and_invoices_are_listed_and_paid_ones_are_not() -> None:
    bills = [
        _bill("BIL-000010", "100", status="received"),
        _bill("BIL-000011", "200", status="approved"),
        _bill("BIL-000012", "300"),
    ]
    lines = [
        _line("AAT-2026-000010", "100", status="issued"),
        _line("AAT-2026-000010", "50", status="issued", no=2),
        _line("AAT-2026-000011", "400", role="full"),
    ]
    found = case_close.blockers(bills, lines)
    assert [b["code"] for b in found["open_bills"]] == ["BIL-000010", "BIL-000011"]
    assert [(i["number"], i["amount"]) for i in found["open_invoices"]] == [("AAT-2026-000010", D("150"))]
    assert found["not_invoiced"] == []
    assert case_close.blockers([], [])["not_invoiced"] == [{"reason": "agency_not_invoiced"}]


def test_the_refusal_names_the_open_bills_in_staff_words() -> None:
    ev = {
        "reasons": ["supplier_bills_open"],
        "open_bills": [{"code": "BIL-000010"}, {"code": "BIL-000011"}],
        "unbilled_bookings": [],
        "open_invoices": [],
        "fx_missing": [],
    }
    err = case_close._refusal(ev)
    assert err.status_code == 409 and err.code == "case_close_blocked"
    assert err.message == "This trip cannot be closed yet: 2 supplier bills are not paid yet (BIL-000010, BIL-000011)."
    assert err.body()["open_bills"] == ev["open_bills"]


def test_the_refusal_names_the_unbilled_supplier_bookings() -> None:
    booking = {"id": "sb-1", "code": "SB-000031", "status": "confirmed", "supplier_name": "Juniper Cove Tours",
               "amount": D("30.00"), "currency": "USD"}  # fmt: skip
    ev = {"reasons": ["supplier_not_billed"], "open_bills": [], "unbilled_bookings": [booking], "open_invoices": [],
          "fx_missing": []}  # fmt: skip
    err = case_close._refusal(ev)
    assert err.code == "case_close_blocked" and err.body()["reasons"] == ["supplier_not_billed"]
    assert err.message == (
        "This trip cannot be closed yet: 1 supplier booking has no supplier bill yet (SB-000031 Juniper Cove Tours)."
    )
    assert err.body()["unbilled_bookings"] == [{**booking, "amount": "30.00"}]


@pytest.mark.parametrize("role", ["admin", "finance"])
def test_finance_and_admin_close(role: str) -> None:
    assert role in PERMISSIONS[case_close.CLOSE_PERMISSION]
    assert role in PERMISSIONS[case_close.READ_PERMISSION]


@pytest.mark.parametrize("role", ["sales", "contracting", "content_creator"])
def test_other_roles_neither_close_nor_read_the_margin(role: str) -> None:
    assert role not in PERMISSIONS[case_close.CLOSE_PERMISSION]
    assert role not in PERMISSIONS[case_close.READ_PERMISSION]


def test_close_is_approve_class_and_never_in_preview() -> None:
    assert custom_roles.is_approve_class(case_close.CLOSE_PERMISSION)
    assert case_close.CLOSE_PERMISSION not in custom_roles.assignable()
    assert case_close.CLOSE_PERMISSION not in PREVIEW_PERMISSIONS


def test_a_bill_without_a_trip_case_counts_only_its_lines_on_the_case() -> None:
    """One DMC bill covers bookings of two cases: this case counts its own lines, at the bill's own rate."""
    s = case_close.settle(
        "EUR",
        {"EUR": (D("0.9"), None, "quote")},
        [_bill("BIL-000020", "500.00"), _bill("BIL-000021", "2000.00", currency="USD", rate="1", on_case="300.00")],
        [_line("AAT-2026-000020", "1200.00")],
        D(0),
        {},
    )
    assert s["supplier_cost"] == D("770.00")  # 500 + 300 USD at 0.9 EUR per USD
    shared = s["fx_basis"]["bills"][1]
    assert (shared["counted_by"], shared["bill_amount"], shared["amount"], shared["amount_in_case_currency"]) == (
        "lines",
        D("2000.00"),
        D("300.00"),
        D("270.00"),
    )
    assert s["fx_basis"]["bills"][0]["counted_by"] == "bill"


def test_the_basis_says_how_many_departure_shares_are_billed() -> None:
    s = case_close.settle(
        "USD", None, [], [_line("X", "100", currency="USD")], D("10"), {}, {"billed": 1, "planned": 2}
    )
    assert s["shared_cost"] == D("10.00") and s["fx_basis"]["shared_cost_shares"] == {"billed": 1, "planned": 2}


@pytest.mark.parametrize(
    ("roles", "total", "full"),
    [
        (("full",), "1000", True),
        (("deposit", "balance"), "1000", True),
        (("deposit",), "1000", False),
        (("balance",), "1000", False),
        (("deposit",), "300", True),  # a reduced sale the deposit already covers: no balance is ever billed
        (("deposit",), None, False),
    ],
)
def test_the_agency_is_invoiced_for_the_whole_booking(roles: tuple[str, ...], total: str | None, full: bool) -> None:
    lines = [_line(f"AAT-{i}", "300", role=role, no=i) for i, role in enumerate(roles, 1)]
    assert case_close.fully_invoiced(lines, D(total) if total else None) is full


def test_a_paid_deposit_alone_blocks_with_its_own_reason_and_staff_words() -> None:
    found = case_close.blockers([], [_line("AAT-2026-000030", "300", role="deposit")], D("1000"))
    assert found["open_invoices"] == []
    assert found["not_invoiced"] == [{"reason": "agency_not_fully_invoiced", "billed": D("300"), "total": D("1000")}]
    ev = {
        "reasons": ["agency_not_fully_invoiced"],
        "open_bills": [],
        "unbilled_bookings": [],
        "open_invoices": [],
        "fx_missing": [],
    }
    assert case_close._refusal(ev).message == (
        "This trip cannot be closed yet: the agency has not been invoiced for the whole booking yet (the balance is not"
        " billed)."
    )


CLOSED = "FROM booking.trip_case_closures c JOIN booking.trip_cases tc"


@pytest.mark.asyncio
async def test_a_new_supplier_bill_on_a_closed_case_is_refused_in_staff_words() -> None:
    conn = ScriptedConn([(CLOSED, "TC-000777")])
    with pytest.raises(Conflict) as refused:
        await closed_case.refuse_bill(conn, "case-1", ["booking-1"])
    assert (refused.value.code, refused.value.message) == (
        "trip_case_closed",
        "Trip TC-000777 is closed and settled: a new supplier bill cannot be added to it.",
    )
    assert conn.sql(CLOSED) == [("case-1", ["booking-1"])]
    await closed_case.refuse_bill(ScriptedConn([(CLOSED, None)]), None, [])  # an open case: no refusal


@pytest.mark.parametrize(
    ("exc", "code"),
    [
        (asyncpg.CheckViolationError("trip case x: it is closed, a new supplier bill is refused"), "trip_case_closed"),
        (asyncpg.UniqueViolationError("duplicate"), "duplicate_bill_number"),
    ],
)
def test_the_bill_insert_refusal_maps_to_a_409(exc: asyncpg.PostgresError, code: str) -> None:
    assert closed_case.insert_conflict(exc, "Lantern Bay Travel", "LB-1").code == code
