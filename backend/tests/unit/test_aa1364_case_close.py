"""AA-1364 (bk-108): the settlement and the blockers of a case close, without a database; the permission of the
close route (finance and admin only, approve class)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.auth import custom_roles
from app.auth.staff import PERMISSIONS, PREVIEW_PERMISSIONS
from app.ops import case_close

D = Decimal


def _bill(code: str, amount: str, *, status: str = "paid", currency: str = "EUR", rate: str | None = None) -> dict:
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
    }


def _line(number: str, amount: str, *, status: str = "paid", currency: str = "EUR", no: int = 1) -> dict:
    return {
        "invoice_id": f"inv-{number}",
        "number": number,
        "status": status,
        "currency": currency,
        "due_date": date(2026, 12, 5),
        "line_no": no,
        "line_role": "balance",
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
        (D("0.9"), None, "quote"),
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
        _line("AAT-2026-000011", "400"),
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
        "open_invoices": [],
        "fx_missing": [],
    }
    err = case_close._refusal(ev)
    assert err.status_code == 409 and err.code == "case_close_blocked"
    assert err.message == "This trip cannot be closed yet: 2 supplier bills are not paid yet (BIL-000010, BIL-000011)."
    assert err.body()["open_bills"] == ev["open_bills"]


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
