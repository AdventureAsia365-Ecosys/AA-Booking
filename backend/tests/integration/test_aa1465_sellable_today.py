"""AA-1465 on a real PostgreSQL, over HTTP, as role ``booking``: ``GET /booking/catalog/sellable-today`` agrees with
the quote. A tour with a published hand price version is counted once it is for sale (the quote is 201); its
operating DMC is not active, so it is not counted (the quote is 422); active again, it is counted. At every step the
total equals the price workbench's ``summary.sellable_today`` and the live tours equal the rows of ``catalog.v_tour``.

Names and amounts are invented."""

from __future__ import annotations

from typing import Any

import asyncpg
import httpx
import pytest

from tests.integration.conftest import make_sellable
from tests.integration.test_aa1189_hand_price_api import (  # noqa: F401 — fixtures used by name
    HAND_SOURCE,
    TENANT,
    _publish,
    _quote,
    hand_clean,
)
from tests.integration.test_aa1256_hand_price_tools import ROWS, _plan
from tests.integration.test_bk019_b2b import (  # noqa: F401 — fixtures used by name
    ADMIN,
    MAKER,
    _ok,
    _staff,
    admin,
    client,
)
from tests.staff_tokens import CRM_CLIENT, LocalCis, LocalM2M

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

URL = "/catalog/sellable-today"
SET_DMC = "UPDATE booking.trip_plans SET supplier_id = $2::uuid WHERE id = $1::uuid"


async def _report(c: httpx.AsyncClient, headers: dict[str, str], admin: asyncpg.Connection) -> tuple[Any, Any]:  # noqa: F811
    """The report and the tour's item, after the checks that hold in every state."""
    report = await _ok(await c.get(URL, headers=headers))
    assert report["degraded"] == []
    bench = await _ok(await c.get("/catalog/price-workbench", headers=headers))
    assert report["sellable_today"] == bench["summary"]["sellable_today"]
    live = await admin.fetchval("SELECT count(DISTINCT source_id) FROM catalog.v_tour WHERE source_system = 'cis'")
    assert report["live_tours"] == live == sum(x["live_tours"] for x in report["countries"])
    assert report["sellable_today"] == sum(x["sellable_today"] for x in report["countries"])
    [item] = [i for i in report["items"] if i["tour_key"] == HAND_SOURCE]
    return report, item


async def test_the_count_follows_the_quote_gate(
    client: tuple[httpx.AsyncClient, LocalCis, LocalM2M],  # noqa: F811
    admin: asyncpg.Connection,  # noqa: F811
    hand_clean: None,  # noqa: F811
) -> None:
    c, cis, m2m = client
    headers = _staff(cis, MAKER)
    partner = {"tenant_id": TENANT, "agency_name": "Invented Egret Travel", "m2m_client_id": CRM_CLIENT}
    await _ok(await c.post("/b2b-partners", json=partner, headers=_staff(cis, ADMIN)), 201)
    plan_id = await _plan(c, cis, admin)
    before, item = await _report(c, headers, admin)
    assert {"components", "price", "sell_switch"} <= set(item["missing"]) and item["operating_dmc"] is None

    await _publish(c, cis, HAND_SOURCE, ROWS)
    await make_sellable(admin, HAND_SOURCE)
    after, item = await _report(c, headers, admin)
    assert (item["missing"], item["sellable_today"], item["price_kind"]) == ([], True, "hand")
    assert after["sellable_today"] == before["sellable_today"] + 1
    line = {"line_ref": "tour", "component_id": f"tp:{plan_id}", "service_date": "2027-02-01", "pax": {"adult": 2}}
    await _ok(await _quote(c, m2m, [line]), 201)

    dmc = await admin.fetchrow(
        "INSERT INTO booking.suppliers (company_name, categories, country_code, status)"
        " VALUES ('Invented Ridge DMC', '{dmc}', 'VN', 'pending') RETURNING id::text, code, status"
    )
    try:
        await admin.execute(
            "UPDATE booking.trip_plans SET supplier_id = $2::uuid WHERE id = $1::uuid", plan_id, dmc["id"]
        )
        blocked, item = await _report(c, headers, admin)
        assert item["missing"] == ["operating_dmc"] and blocked["sellable_today"] == before["sellable_today"]
        assert item["operating_dmc"] == {"code": dmc["code"], "name": "Invented Ridge DMC", "status": dmc["status"]}
        assert (await _quote(c, m2m, [line])).status_code == 422
        only = await _ok(await c.get(URL, params={"missing": "operating_dmc"}, headers=headers))
        assert HAND_SOURCE in {i["tour_key"] for i in only["items"]}
        assert only["sellable_today"] == blocked["sellable_today"]
    finally:
        await admin.execute(SET_DMC, plan_id, None)
        await admin.execute("DELETE FROM booking.suppliers WHERE id = $1::uuid", dmc["id"])
    _, item = await _report(c, headers, admin)
    assert item["sellable_today"] is True


async def test_the_route_needs_a_staff_session_and_a_known_piece(
    client: tuple[httpx.AsyncClient, LocalCis, LocalM2M],  # noqa: F811
) -> None:
    c, cis, _ = client
    assert (await c.get(URL)).status_code == 401
    assert (await c.get(URL, params={"missing": "weather"}, headers=_staff(cis, MAKER))).status_code == 422
