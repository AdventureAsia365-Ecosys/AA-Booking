"""AA-1364 (S321): the case close converts each amount with the rate of its own currency.

The rate locked on the quote (``v_case_profit.fx_rate_per_usd``) is the rate of the quote's currency only. When the
trip case is in another currency, the case currency takes its own approved rate in force, and a case currency with no
rate is reported in ``fx_missing`` (the case cannot close) instead of borrowing the quote's rate. Synthetic data only.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from app.ops import case_close
from tests.unit.fakes import ScriptedConn
from tests.unit.test_aa1364_case_close import _bill, _line

D = Decimal
AS_OF = date(2026, 12, 20)
QUOTE_EUR = {"EUR": (D("0.9"), None, "quote")}


def test_same_currency_case_is_unchanged() -> None:
    # Case and quote in EUR: the quote's 0.9 EUR per USD converts the VND bill, exactly as before the fix.
    s = case_close.settle(
        "EUR",
        QUOTE_EUR,
        [_bill("BIL-000101", "2600000", currency="VND")],
        [_line("AAT-2026-000101", "200.00")],
        D("10.00"),
        {"VND": (D("26000"), AS_OF, "fx_rates"), "EUR": (D("0.95"), AS_OF, "fx_rates")},
    )
    # 2,600,000 VND / 26,000 = 100 USD -> 90.00 EUR; shared 10 USD -> 9.00 EUR.
    assert (s["received"], s["supplier_cost"], s["shared_cost"], s["margin"]) == (
        D("200.00"),
        D("90.00"),
        D("9.00"),
        D("101.00"),
    )
    assert s["fx_basis"]["rates_per_usd"] == {
        "VND": {"rate_per_usd": D("26000"), "as_of": AS_OF, "source": "fx_rates"},
        "EUR": {"rate_per_usd": D("0.9"), "as_of": None, "source": "quote"},
    }


def test_a_case_in_a_second_currency_uses_its_own_rate() -> None:
    # Quote in EUR (locked 0.9), case in GBP (in force 0.8). The agency paid 900 EUR = 1,000 USD = 800.00 GBP; the
    # supplier was paid 500 GBP. The quote's 0.9 is never taken as the GBP rate (that would give 900.00 GBP).
    s = case_close.settle(
        "GBP",
        QUOTE_EUR,
        [_bill("BIL-000102", "500.00", currency="GBP")],
        [_line("AAT-2026-000102", "900.00", currency="EUR", role="full")],
        D("25.00"),
        {"GBP": (D("0.8"), AS_OF, "fx_rates"), "EUR": (D("0.95"), AS_OF, "fx_rates")},
    )
    assert (s["received"], s["supplier_cost"], s["shared_cost"], s["margin"]) == (
        D("800.00"),
        D("500.00"),
        D("20.00"),
        D("280.00"),
    )
    assert s["fx_basis"]["rates_per_usd"] == {
        "EUR": {"rate_per_usd": D("0.9"), "as_of": None, "source": "quote"},
        "GBP": {"rate_per_usd": D("0.8"), "as_of": AS_OF, "source": "fx_rates"},
    }
    assert s["fx_basis"]["invoice_lines"][0]["amount_in_case_currency"] == D("800.00")


def test_a_case_currency_without_a_rate_is_reported_not_borrowed() -> None:
    with pytest.raises(case_close.FxMissing) as err:
        case_close.settle(
            "GBP",
            QUOTE_EUR,
            [_bill("BIL-000103", "500.00", currency="GBP")],
            [_line("AAT-2026-000103", "900.00", currency="EUR", role="full")],
            D(0),
            {},
        )
    assert err.value.currencies == {"GBP"}


def test_every_currency_without_a_rate_is_named() -> None:
    with pytest.raises(case_close.FxMissing) as err:
        case_close.settle(
            "GBP",
            QUOTE_EUR,
            [_bill("BIL-000104", "4000.00", currency="THB")],
            [_line("AAT-2026-000104", "900.00", currency="EUR", role="full")],
            D(0),
            {},
        )
    assert err.value.currencies == {"GBP", "THB"}


@pytest.mark.parametrize(
    ("profit", "expected"),
    [
        (None, {}),
        ({"currency": "USD", "fx_rate_per_usd": D(1)}, {}),
        ({"currency": "EUR", "fx_rate_per_usd": None}, {}),
        ({"currency": "EUR ", "fx_rate_per_usd": D("0.9")}, {"EUR": (D("0.9"), None, "quote")}),
    ],
)
def test_the_locked_rate_is_keyed_by_the_quote_currency(profit: dict | None, expected: dict) -> None:
    assert case_close._quote_rate(profit) == expected


def _case(currency: str) -> dict[str, Any]:
    return {
        "id": "case-1",
        "code": "TC-000901",
        "status": "completed",
        "channel": "b2b",
        "currency": currency,
        "end_date": date(2026, 12, 10),
        "hold_id": "hold-1",
        "billable_total": D("900.00"),
    }


def _conn(fx_rows: list[dict[str, Any]]) -> ScriptedConn:
    def fx(wanted: list[str], _on: date) -> list[dict[str, Any]]:
        return [r for r in fx_rows if r["currency"] in wanted]

    return ScriptedConn(
        [
            ("FROM booking.supplier_bills b", [_bill("BIL-000105", "500.00", currency="GBP")]),
            ("FROM booking.agency_invoice_line l", [_line("AAT-2026-000105", "900.00", currency="EUR", role="full")]),
            (
                "FROM booking.v_case_profit",
                {"currency": "EUR", "fx_rate_per_usd": D("0.9"), "shared_cost_usd": D(0)},
            ),
            ("FROM booking.v_departure_cost_share", {"billed": 0, "planned": 0}),
            ("FROM booking.fx_rates f", fx),
        ]
    )


def _fx(currency: str, rate: str) -> dict[str, Any]:
    return {"currency": currency, "rate_per_usd": D(rate), "buffer_pct": D(0), "as_of": AS_OF, "source": "manual"}


@pytest.mark.asyncio
async def test_evaluate_converts_a_second_currency_case_with_its_own_rate() -> None:
    ev = await case_close._evaluate(_conn([_fx("GBP", "0.8"), _fx("EUR", "0.95")]), _case("GBP"))
    assert ev["reasons"] == [] and ev["fx_missing"] == []
    s = ev["settlement"]
    assert (s["currency"], s["received"], s["margin"]) == ("GBP", D("800.00"), D("300.00"))
    assert s["fx_basis"]["rates_per_usd"]["EUR"]["source"] == "quote"
    assert s["fx_basis"]["rates_per_usd"]["GBP"]["source"] == "fx_rates"
    assert set(ev) == {"reasons", "open_bills", "open_invoices", "fx_missing", "settlement"}


@pytest.mark.asyncio
async def test_evaluate_blocks_a_second_currency_case_without_its_rate() -> None:
    ev = await case_close._evaluate(_conn([_fx("EUR", "0.95")]), _case("GBP"))
    assert ev["reasons"] == ["fx_missing"] and ev["fx_missing"] == ["GBP"] and ev["settlement"] is None
