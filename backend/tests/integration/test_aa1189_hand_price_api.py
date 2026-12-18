"""AA-1189 D3 (S295 pricing decision D3, option A; contract booking.b2b.v1 1.9) end to end over HTTP on a real
PostgreSQL, as role ``booking``:

- a tour with only a hand price version (no component) shows that price to an agency: ``POST /quotes`` prices its
  line from the published b2b row (the agency's tier discount off), names ``price_version_id`` (stored on the line,
  covered by the hash) and ``provisional`` false; the window's first and last days quote, the day after is 409
  ``price_not_published`` naming the line; a band the version has no row for is refused the same way;
- ``GET /tariff`` lists the same row with its version id;
- a tour with components keeps its live price from the components (no version pinned), and its version's diff shows
  the margin against the component cost and flags a row under the b2b rule's floor.

Names and amounts are invented."""

from __future__ import annotations

from datetime import date
from decimal import Decimal as D
from typing import Any

import asyncpg
import httpx
import pytest
import pytest_asyncio

from app.b2b import reads
from tests.integration.conftest import make_sellable
from tests.integration.price_versions_helper import purge_price_versions
from tests.integration.test_bk019_b2b import (  # noqa: F401 — fixtures used by name
    ADMIN,
    CHECKER,
    MAKER,
    SOURCE_ID,
    _ok,
    _staff,
    admin,
    client,
    supply,
)
from tests.staff_tokens import CRM_CLIENT, LocalCis, LocalM2M

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

HAND_SOURCE = "e1000000-0000-4000-8000-000000001189"
TENANT = "e2000000-0000-4000-8000-000000001189"


async def _purge(conn: asyncpg.Connection) -> None:
    await conn.execute("DELETE FROM booking.b2b_quote_lines")
    await conn.execute("DELETE FROM booking.b2b_quotes")
    async with conn.transaction():
        await conn.execute("SET LOCAL ROLE bk_owner")
        plans = [
            r["id"]
            for r in await conn.fetch(
                "SELECT id FROM booking.trip_plans WHERE source_id = ANY($1::text[])", [HAND_SOURCE, SOURCE_ID]
            )
        ]
        for table in ("trip_plan_price_history", "trip_plan_prices"):
            await conn.execute(f"DELETE FROM booking.{table} WHERE trip_plan_id = ANY($1::uuid[])", plans)  # noqa: S608
        await purge_price_versions(conn, plans)
        await conn.execute("DELETE FROM booking.trip_plans WHERE source_id = $1", HAND_SOURCE)
    await conn.execute("DELETE FROM catalog.v_tour WHERE source_id = $1", HAND_SOURCE)


@pytest_asyncio.fixture
async def hand_clean(admin: asyncpg.Connection) -> Any:  # noqa: F811
    await _purge(admin)
    await admin.execute(
        "INSERT INTO catalog.v_tour (source_id, title, country, duration_days) VALUES ($1, 'Invented Delta 3D',"
        " 'Vietnam', 3)",
        HAND_SOURCE,
    )
    try:
        yield
    finally:
        await _purge(admin)


def _m2m(m2m: LocalM2M) -> dict[str, str]:
    return {"Authorization": f"Bearer {m2m.token()}", "X-AA-Tenant-Id": TENANT}


def _b2b_row(valid_from: str, valid_to: str, amount: str, pax_min: int, pax_max: int, **more: str) -> dict[str, Any]:
    return {"channel": "b2b", "valid_from": valid_from, "valid_to": valid_to, "pax_min": pax_min, "pax_max": pax_max,
            "currency": "USD", "amount": amount, **more}  # fmt: skip


async def _publish(c: httpx.AsyncClient, cis: LocalCis, source: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
    maker, checker = _staff(cis, MAKER), _staff(cis, CHECKER)
    window = {"travel_from": "2027-01-01", "travel_to": "2027-03-31"}
    url = f"/catalog/trip-plans/{source}/price-versions"
    draft = await _ok(await c.post(url, json={"copy_from": "none", **window}, headers=maker), 201)
    body = {"label": "Invented 2027 list", **window, "items": rows}
    await _ok(await c.put(f"/catalog/price-versions/{draft['id']}", json=body, headers=maker))
    sent = await _ok(
        await c.post(f"/catalog/price-versions/{draft['id']}/submit", json={"reason": "Owner list"}, headers=maker)
    )
    approve = {"diff_sha256": sent["diff_sha256"]}
    await _ok(await c.post(f"/catalog/price-versions/{draft['id']}/approve", json=approve, headers=checker))
    return sent


async def _quote(c: httpx.AsyncClient, m2m: LocalM2M, lines: list[dict[str, Any]]) -> httpx.Response:
    body = {"proposal_ref": "PRO-1189", "proposal_version": 1, "currency": "USD", "lines": lines}
    return await c.post("/b2b/v1/quotes", json=body, headers=_m2m(m2m))


async def test_a_hand_priced_tour_is_quoted_from_its_published_version(
    client: tuple[httpx.AsyncClient, LocalCis, LocalM2M],  # noqa: F811
    admin: asyncpg.Connection,  # noqa: F811
    hand_clean: None,
) -> None:
    c, cis, m2m = client
    boss, maker = _staff(cis, ADMIN), _staff(cis, MAKER)
    partner = {"tenant_id": TENANT, "agency_name": "Invented Egret Travel", "m2m_client_id": CRM_CLIENT}
    partner_id = (await _ok(await c.post("/b2b-partners", json=partner, headers=boss), 201))["id"]
    commercial = {"sellable": False, "price_hint": {"amount": "500.00", "currency": "USD", "basis": "per_person"}}
    await _ok(await c.put(f"/catalog/trip-plans/{HAND_SOURCE}/commercial", json=commercial, headers=maker))
    plan_id = await admin.fetchval("SELECT id::text FROM booking.trip_plans WHERE source_id = $1", HAND_SOURCE)
    line = {"line_ref": "tour", "component_id": f"tp:{plan_id}", "service_date": "2027-02-01", "pax": {"adult": 2}}

    rows = [
        _b2b_row("2027-01-01", "2027-03-31", "500.00", 2, 2),
        _b2b_row("2027-01-01", "2027-03-31", "450.00", 3, 4, single_supplement_amount="100.00"),
    ]
    await _publish(c, cis, HAND_SOURCE, rows)
    await make_sellable(admin, HAND_SOURCE)
    version_id = await admin.fetchval(
        "SELECT id::text FROM booking.price_list_versions WHERE trip_plan_id = $1::uuid AND status = 'published'",
        plan_id,
    )

    # S300 live proof: the products list offers the hand-priced plan whole (tp:), the component the quote names.
    page = await _ok(await c.get("/b2b/v1/products", headers=_m2m(m2m)))
    [product] = [i for i in page["items"] if i["tour"]["source_id"] == HAND_SOURCE]
    assert [x["component_id"] for x in product["components"]] == [f"tp:{plan_id}"]
    assert product["awaiting_prices"] is False

    # AA-1446 (contract 1.23): after the version's last day the tour stays listed, waiting for new prices, and a
    # delta sync sees it from the day after the last price (updated_at).
    with pytest.MonkeyPatch.context() as later:
        later.setattr(reads, "today", lambda: date(2027, 4, 2))
        since = "2027-03-31T12:00:00Z"
        ended = await _ok(await c.get("/b2b/v1/products", params={"updated_since": since}, headers=_m2m(m2m)))
    [waiting] = [i for i in ended["items"] if i["tour"]["source_id"] == HAND_SOURCE]
    assert waiting["awaiting_prices"] is True and [x["component_id"] for x in waiting["components"]] == [
        f"tp:{plan_id}"
    ]
    assert waiting["updated_at"].startswith("2027-04-01T00:00:00")

    quote = await _ok(await _quote(c, m2m, [line]), 201)
    [priced] = quote["lines"]
    assert priced["b2b_price"] == {"amount": "1000.00", "currency": "USD"}
    assert (priced["price_version_id"], priced["provisional"]) == (version_id, False)
    assert priced["availability"] == "on_request"  # no departure: AA confirms the date
    stored = await admin.fetchrow(
        "SELECT price_version_id::text AS v, provisional, net_cost_usd, supplier_rate_ids"
        " FROM booking.b2b_quote_lines WHERE quote_id = $1::uuid",
        quote["quote_id"],
    )
    assert (stored["v"], stored["provisional"], stored["net_cost_usd"], stored["supplier_rate_ids"]) == (
        version_id, False, D("0"), []
    )  # fmt: skip
    again = await _ok(await _quote(c, m2m, [line]), 201)
    assert again["price_hash"] == quote["price_hash"]

    # Window edges: the first and last days quote; the day after has no published price.
    odd = {**line, "pax": {"adult": 3}}  # 3 x 450 + one single room 100
    edges = [{**line, "line_ref": "first", "service_date": "2027-01-01"},
             {**odd, "line_ref": "last", "service_date": "2027-03-31"}]  # fmt: skip
    priced_edges = await _ok(await _quote(c, m2m, edges), 201)
    assert [p["b2b_price"]["amount"] for p in priced_edges["lines"]] == ["1000.00", "1450.00"]
    late = await _quote(c, m2m, [*edges, {**line, "line_ref": "late", "service_date": "2027-04-01"}])
    assert late.status_code == 409, late.text
    assert late.json()["error"] == "price_not_published" and late.json()["line_refs"] == ["late"]
    group = await _quote(c, m2m, [{**line, "pax": {"adult": 6}}])  # no row for 6 travellers
    assert group.status_code == 409 and group.json()["line_refs"] == ["tour"]

    # The agency's tier discount applies to the hand price; the tariff shows the same row.
    await _ok(await c.patch(f"/pricing/partner-terms/{partner_id}", json={"tier_code": "gold"}, headers=boss))
    gold = await _ok(await _quote(c, m2m, [line]), 201)
    assert gold["lines"][0]["b2b_price"]["amount"] == "940.00"  # 6 % off
    tariff = await _ok(await c.get(f"/b2b/v1/tariff?source_id={HAND_SOURCE}", headers=_m2m(m2m)))
    two = next(i for i in tariff["items"] if i["pax_min"] == 2)
    assert two["price"]["amount"] == "940.00" and two["price_version_id"] == version_id
    assert two["provisional"] is False

    # Marked not for sale: the same 422 as a plan priced from its components, and out of the tariff.
    await make_sellable(admin, HAND_SOURCE, False)
    unsellable = await _quote(c, m2m, [line])
    assert unsellable.status_code == 422, unsellable.text
    assert unsellable.json() == {"error": "invalid", "message": "line tour: unknown or unsellable trip plan"}
    hidden = await _ok(await c.get(f"/b2b/v1/tariff?source_id={HAND_SOURCE}", headers=_m2m(m2m)))
    assert hidden["items"] == []


async def test_a_tour_with_components_keeps_its_live_price_and_shows_the_margin(
    client: tuple[httpx.AsyncClient, LocalCis, LocalM2M],  # noqa: F811
    admin: asyncpg.Connection,  # noqa: F811
    supply: dict[str, str],  # noqa: F811
    hand_clean: None,
) -> None:
    c, cis, m2m = client
    boss, maker = _staff(cis, ADMIN), _staff(cis, MAKER)
    partner = {"tenant_id": TENANT, "agency_name": "Invented Egret Travel", "m2m_client_id": CRM_CLIENT}
    await _ok(await c.post("/b2b-partners", json=partner, headers=boss), 201)
    commercial = {"sellable": False, "price_hint": {"amount": "150.00", "currency": "USD", "basis": "per_person"}}
    await _ok(await c.put(f"/catalog/trip-plans/{SOURCE_ID}/commercial", json=commercial, headers=maker))
    items = {
        "items": [{"day_no": 1, "hotel_room_type_id": supply["room"]}, {"day_no": 1, "service_id": supply["service"]}]
    }
    plan_id = (await _ok(await c.put(f"/catalog/trip-plans/{SOURCE_ID}/components", json=items, headers=maker)))[
        "trip_plan_id"
    ]
    # Components cost 30 USD per person for 2 (test_bk019_b2b numbers): 33 USD leaves 6.09 %, under the 10 % floor.
    rows = [_b2b_row("2027-01-01", "2027-03-31", "33.00", 2, 2), _b2b_row("2027-01-01", "2027-03-31", "60.00", 1, 1)]
    sent = await _publish(c, cis, SOURCE_ID, rows)
    assert sent["diff"]["component_basis"] is True
    by_band = {r["pax_min"]: r for r in sent["diff"]["rows"]}
    assert by_band[2]["below_floor"] is True and D(by_band[2]["component_margin"]) == D("0.0609")
    # One traveller alone in the double room: 50 USD a person, so 60 USD leaves 13.67 % (above the 10 % floor).
    assert by_band[1]["below_floor"] is False and D(by_band[1]["component_margin"]) == D("0.1367")
    await make_sellable(admin, SOURCE_ID)
    line = {"line_ref": "plan", "component_id": f"tp:{plan_id}", "service_date": "2027-03-01", "pax": {"adult": 2}}
    quote = await _ok(await _quote(c, m2m, [line]), 201)
    assert quote["lines"][0]["b2b_price"]["amount"] == "73.18"  # live from the components, as before
    assert quote["lines"][0]["price_version_id"] is None and quote["lines"][0]["provisional"] is False
    await make_sellable(admin, SOURCE_ID, False)  # the refusal a hand-priced plan not for sale gets too
    refused = await _quote(c, m2m, [line])
    assert refused.status_code == 422
    assert refused.json() == {"error": "invalid", "message": "line plan: unknown or unsellable trip plan"}
