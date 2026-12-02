"""AA-1219 — the staff currency pickers' source: ``GET /booking/currencies`` serves the CIS enabled currencies (USD
only before CIS 498) and the engine's selling and B2B quote lists, USD first, to any signed-in staff; and a draft in a
currency that is not enabled is not issued (422 ``currency_not_enabled``)."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.agency_billing import invoices
from app.auth.staff import Staff, current_staff, get_pool
from app.b2b import quotes
from app.errors import Invalid
from app.main import create_app
from app.pricing import engine
from app.settings import Settings
from tests.unit.fakes import VIEW_READY_FRAGMENT, ScriptedConn
from tests.unit.test_aa1037_agency_billing import ENTITY, INV, ROW, TERMS, inv_row

CONTENT = Staff("u-9", None, "Writer", "content_creator", True, "content")


def _client(conn: ScriptedConn) -> TestClient:
    app = create_app(Settings(database_url=None, environment="test"))
    app.dependency_overrides[current_staff] = lambda: CONTENT
    app.dependency_overrides[get_pool] = lambda: conn
    return TestClient(app)


def test_currencies_before_cis_498_are_usd_only_with_the_engine_lists() -> None:
    conn = ScriptedConn()
    conn.on(VIEW_READY_FRAGMENT, False)
    body = _client(conn).get("/booking/currencies").json()
    assert body["enabled"] == ["USD"] and body["base"] == "USD"
    assert body["selling"][0] == "USD" and set(body["selling"]) == set(engine.SELLING_CURRENCIES)
    assert body["quote"][0] == "USD" and set(body["quote"]) == set(quotes.QUOTE_CURRENCIES)


def test_currencies_serve_the_cis_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.agency_billing import currencies

    async def enabled(_conn: Any) -> tuple[str, ...]:
        return ("USD", "VND")

    monkeypatch.setattr(currencies, "enabled", enabled)
    assert _client(ScriptedConn()).get("/booking/currencies").json()["enabled"] == ["USD", "VND"]


@pytest.mark.asyncio
async def test_a_draft_in_a_closed_currency_is_not_issued() -> None:
    conn = ScriptedConn([(ROW, inv_row(currency="VND"))])
    conn.on("SELECT EXISTS (SELECT 1 FROM booking.agency_invoice_line", True)
    conn.on("WHERE is_default AND active", ENTITY)
    conn.on("FROM booking.billing_terms", TERMS)
    conn.on("SELECT current_date", date(2026, 11, 5))
    conn.on(VIEW_READY_FRAGMENT, False)  # CIS view missing: USD only
    with pytest.raises(Invalid, match="VND is not an enabled currency"):
        await invoices.issue(conn, INV, "fin-1")


# ── Departure fees and price adjustments (review fix): billed to the agency / a selling amount ──────────────────────

USD_ONLY = ("USD",)


def _usd_only(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.agency_billing import currencies

    async def enabled(_conn: Any) -> tuple[str, ...]:
        return USD_ONLY

    monkeypatch.setattr(currencies, "enabled", enabled)


def _fee_conn() -> ScriptedConn:
    from tests.unit.test_aa1073_rest import DEP, TODAY

    conn = ScriptedConn()
    conn.on("FROM booking.departures WHERE id = $1::uuid", {"id": DEP, "start_date": TODAY})
    conn.on("SELECT agency_name FROM booking.b2b_partners", "Lanternfield Travel")
    return conn


@pytest.mark.asyncio
async def test_a_departure_fee_is_proposed_only_in_an_enabled_currency(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.b2b import departure_fees
    from tests.unit.test_aa1073_rest import DEP, PARTNER, SALES

    _usd_only(monkeypatch)
    data = {"partner_id": PARTNER, "reason": "min_shortfall", "seats": 2, "price_per_seat": "40", "currency": "vnd"}
    conn = _fee_conn()
    with pytest.raises(Invalid, match="VND is not an enabled currency") as err:
        await departure_fees.create(conn, SALES, DEP, data)  # type: ignore[arg-type]
    assert err.value.code == "currency_not_enabled"
    assert not conn.sql("INSERT INTO booking.departure_fees")


@pytest.mark.asyncio
async def test_a_fee_in_a_closed_currency_is_not_approved_but_can_be_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.b2b import departure_fees
    from tests.unit.test_aa1073_rest import ADMIN, FEE, _fee_row

    _usd_only(monkeypatch)
    closed = ScriptedConn().on("FROM booking.departure_fees f", _fee_row(currency="VND"))
    with pytest.raises(Invalid, match="VND is not an enabled currency"):
        await departure_fees.decide(closed, ADMIN, FEE, approve=True)  # type: ignore[arg-type]
    assert not closed.sql("UPDATE booking.departure_fees SET status")
    rejected = ScriptedConn().on("FROM booking.departure_fees f", _fee_row(currency="VND"))
    await departure_fees.decide(rejected, ADMIN, FEE, approve=False)  # type: ignore[arg-type]
    assert rejected.sql("UPDATE booking.departure_fees SET status")[0][1] == "rejected"


@pytest.mark.asyncio
async def test_a_price_adjustment_amount_is_only_in_an_enabled_currency(monkeypatch: pytest.MonkeyPatch) -> None:
    from decimal import Decimal

    from app.b2b import price_adjustments
    from tests.unit.test_aa1073_rest import CONTRACTING, DEP, TODAY

    _usd_only(monkeypatch)
    conn = ScriptedConn().on(
        "FROM booking.departures WHERE id = $1::uuid FOR UPDATE",
        {"id": DEP, "start_date": TODAY, "status": "scheduled"},
    )
    with pytest.raises(Invalid, match="EUR is not an enabled currency"):
        await price_adjustments.create(  # type: ignore[arg-type]
            conn, CONTRACTING, DEP, {"amount": Decimal("25"), "currency": "EUR", "reason": "Festival week"}
        )
    assert not conn.sql("INSERT INTO booking.departure_price_adjustments")
