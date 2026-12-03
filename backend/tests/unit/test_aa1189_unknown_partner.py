"""AA-1189 (S300 audit): every staff read of ONE agency answers 404 ``partner_not_found`` for an id that is no B2B
partner — the rate card and assortment lists filtered with ``?partner_id=`` (they used to answer an empty list, which
the Commercial panel showed as "No rule yet: the agency sees and sells every AA tour"), like the preview and the tariff
already did. Without ``partner_id`` the lists stay unfiltered and read no partner row.

Real SQL for the existence check is covered by tests/integration/test_aa1189_assortment_api.py."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.auth.staff import Staff, current_staff
from app.main import create_app
from app.settings import Settings
from tests.unit.fakes import ScriptedConn
from tests.unit.test_pricing_api import ScriptedDatabase

UNKNOWN = "7d9f8b00-0000-4000-8000-0000000d2f99"
KNOWN = "7d9f8b00-0000-4000-8000-0000000d2f01"
SALES = Staff("13", "sales@example.com", "Sales", "sales", True, "reviewer")
EXISTS = "SELECT 1 FROM booking.b2b_partners WHERE id"
CARDS = "FROM booking.partner_rate_cards p JOIN booking.b2b_partners"
RULES = "FROM booking.partner_assortment_rules p JOIN booking.b2b_partners"


def _client(conn: ScriptedConn) -> TestClient:
    app = create_app(Settings(database_url=None, environment="test"), ScriptedDatabase(conn))
    app.dependency_overrides[current_staff] = lambda: SALES
    return TestClient(app)


@pytest.mark.parametrize(
    ("path", "list_sql"),
    [
        (f"/booking/pricing/partner-rate-cards?partner_id={UNKNOWN}", CARDS),
        (f"/booking/pricing/partner-assortment?partner_id={UNKNOWN}", RULES),
        (f"/booking/pricing/partner-assortment/{UNKNOWN}/preview", "booking.partner_assortment_rules"),
        (f"/booking/pricing/partner-tariffs/{UNKNOWN}", "booking.trip_plan_prices"),
    ],
)
def test_a_read_of_an_unknown_agency_is_not_found(path: str, list_sql: str) -> None:
    conn = ScriptedConn()  # no partner row answers
    resp = _client(conn).get(path)
    assert resp.status_code == 404, resp.text
    assert resp.json()["detail"] == "partner_not_found"
    assert not conn.sql(list_sql)  # refused before any list read


@pytest.mark.parametrize(
    ("path", "list_sql"),
    [
        (f"/booking/pricing/partner-rate-cards?partner_id={KNOWN}", CARDS),
        (f"/booking/pricing/partner-assortment?partner_id={KNOWN}", RULES),
    ],
)
def test_a_known_agency_lists_its_rows(path: str, list_sql: str) -> None:
    conn = ScriptedConn().on(EXISTS, 1)
    resp = _client(conn).get(path)
    assert resp.status_code == 200, resp.text
    assert resp.json()["items"] == []
    assert conn.sql(EXISTS) == [(KNOWN,)]
    assert KNOWN in conn.sql(list_sql)[0]


@pytest.mark.parametrize("path", ["/booking/pricing/partner-rate-cards", "/booking/pricing/partner-assortment"])
def test_an_unfiltered_list_reads_no_partner_row(path: str) -> None:
    conn = ScriptedConn()
    assert _client(conn).get(path).status_code == 200
    assert not conn.sql(EXISTS)


def test_the_openapi_document_lists_the_404() -> None:
    app = create_app(Settings(database_url=None, environment="test"), ScriptedDatabase(ScriptedConn()))
    doc = app.openapi()["paths"]
    for path in (
        "/booking/pricing/partner-rate-cards",
        "/booking/pricing/partner-assortment",
        "/booking/pricing/partner-assortment/{partner_id}/preview",
        "/booking/pricing/partner-tariffs/{partner_id}",
    ):
        assert "404" in doc[path]["get"]["responses"], path
