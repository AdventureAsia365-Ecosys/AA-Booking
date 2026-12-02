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
