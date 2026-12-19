"""AA-1189 D2 (bk-079) over HTTP on a real PostgreSQL, as role ``booking``: the per-agency assortment.

The done-when of the slice: denying a country for a test agency removes its tours from the agency's catalog
(``GET /products``), its tariff (agency and staff) and its quotes (409 ``not_offered``), and the change needed a second
person (the maker's own approval is 403 ``own_row``; a pending rule changes nothing). Then: a tour rule beats the
country rule, ``inherit`` restores, the allow-list mode hides every tour not allowed, ``GET /assortment`` and the CIS
contract view (``booking.v_tenant_assortment_v1`` read as ``cis_app``) say the same, another agency is untouched, the
staff preview counts the offered tours, and every change is in the audit log.

The invented tour is test_bk019_b2b's "Hanoi 2D" (catalog country Vietnam), priced like test_aa1030_tariff."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import asyncpg
import httpx
import pytest
import pytest_asyncio

from tests.integration.conftest import make_sellable
from tests.integration.test_aa1030_tiers import TENANT_GOLD, TENANT_SILVER, _m2m, tiers_clean  # noqa: F401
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

RULES = "/pricing/partner-assortment"
VIEW = (
    "SELECT mode, scope, country_code, source_id, effect FROM booking.v_tenant_assortment_v1"
    " WHERE tenant_id = $1::uuid ORDER BY scope NULLS FIRST, country_code, source_id"
)


async def _purge(conn: asyncpg.Connection) -> None:
    await conn.execute("DELETE FROM booking.partner_price_approvals WHERE partner_assortment_rule_id IS NOT NULL")
    await conn.execute("DELETE FROM booking.partner_assortment_rules")
    await conn.execute("DELETE FROM booking.audit_logs WHERE entity_type = 'partner_assortment_rule'")


@pytest_asyncio.fixture
async def assortment_clean(admin: asyncpg.Connection) -> AsyncIterator[None]:  # noqa: F811
    await _purge(admin)
    try:
        yield
    finally:
        await _purge(admin)
        for table in ("trip_plan_price_history", "trip_plan_prices"):
            await admin.execute(
                f"DELETE FROM booking.{table} WHERE trip_plan_id IN"  # noqa: S608 — fixed table names
                " (SELECT id FROM booking.trip_plans WHERE source_id = $1)",
                SOURCE_ID,
            )


async def _rule(
    c: httpx.AsyncClient, cis: LocalCis, body: dict[str, Any], *, approve: bool = True, by: str = MAKER
) -> dict[str, Any]:
    made = await _ok(await c.post(RULES, json=body, headers=_staff(cis, by)), 201)
    assert made["status"] == "pending" and made["can_approve"] is False
    if not approve:
        return made
    return await _ok(await c.post(f"{RULES}/{made['id']}/approve", headers=_staff(cis, CHECKER)))


async def _quote(
    c: httpx.AsyncClient, m2m: LocalM2M, tenant: str, plan_id: str, item: dict[str, Any]
) -> httpx.Response:
    line = {
        "line_ref": "plan",
        "component_id": f"tp:{plan_id}",
        "service_date": item["priced_for_date"],
        "pax": {"adult": item["priced_for_pax"]},
    }
    request = {"proposal_ref": f"ASM-{tenant[-4:]}", "proposal_version": 1, "currency": "USD", "lines": [line]}
    return await c.post("/b2b/v1/quotes", json=request, headers=_m2m(m2m, tenant))


async def _keys(c: httpx.AsyncClient, m2m: LocalM2M, tenant: str) -> set[str]:
    page = await _ok(await c.get("/b2b/v1/products", headers=_m2m(m2m, tenant)))
    return {i["tour"]["source_id"] for i in page["items"] if not i["withdrawn"]}


async def _view(admin: asyncpg.Connection, tenant: str) -> list[tuple[Any, ...]]:  # noqa: F811
    async with admin.transaction():
        await admin.execute("SET LOCAL ROLE cis_app")
        return [tuple(r) for r in await admin.fetch(VIEW, tenant)]


async def test_denying_a_country_takes_its_tours_out_of_catalog_tariff_and_quotes(
    client: tuple[httpx.AsyncClient, LocalCis, LocalM2M],  # noqa: F811
    admin: asyncpg.Connection,  # noqa: F811
    supply: dict[str, str],  # noqa: F811
    tiers_clean: None,  # noqa: F811
    assortment_clean: None,
) -> None:
    c, cis, m2m = client
    boss, maker = _staff(cis, ADMIN), _staff(cis, MAKER)
    ids: dict[str, str] = {}
    for tenant, name in ((TENANT_SILVER, "Invented Egret Travel"), (TENANT_GOLD, "Invented Ibis Journeys")):
        body = {"tenant_id": tenant, "agency_name": name, "m2m_client_id": CRM_CLIENT}
        ids[tenant] = (await _ok(await c.post("/b2b-partners", json=body, headers=boss), 201))["id"]
    partner = ids[TENANT_SILVER]

    items = {
        "items": [{"day_no": 1, "hotel_room_type_id": supply["room"]}, {"day_no": 1, "service_id": supply["service"]}]
    }
    commercial = {"sellable": False, "price_hint": {"amount": "150.00", "currency": "USD", "basis": "per_person"}}
    await _ok(await c.put(f"/catalog/trip-plans/{SOURCE_ID}/commercial", json=commercial, headers=maker))
    plan_id = (await _ok(await c.put(f"/catalog/trip-plans/{SOURCE_ID}/components", json=items, headers=maker)))[
        "trip_plan_id"
    ]
    await make_sellable(admin, SOURCE_ID)
    await _ok(await c.post(f"/catalog/trip-plans/{SOURCE_ID}/prices/recompute", headers=maker))

    # Before: every tour (no rule), the tour is in the catalog, the tariff and quotable.
    assert await _ok(await c.get("/b2b/v1/assortment", headers=_m2m(m2m, TENANT_SILVER))) == {
        "mode": "all", "restricted": False, "countries": [], "tours": []
    }  # fmt: skip
    assert SOURCE_ID in await _keys(c, m2m, TENANT_SILVER)
    tariff = await _ok(await c.get("/b2b/v1/tariff", headers=_m2m(m2m, TENANT_SILVER)))
    assert {i["tour"]["source_id"] for i in tariff["items"]} == {SOURCE_ID}
    pair = tariff["items"][1]
    assert (await _quote(c, m2m, TENANT_SILVER, plan_id, pair)).status_code == 201
    all_tours = tariff["catalog_tours"]

    # Deny Vietnam: pending changes nothing; the maker cannot approve it; a second person does.
    deny = {"partner_id": partner, "scope": "country", "effect": "deny", "country_code": "vn", "note": "Invented"}
    # AA-1451: an admin enters this rule, so the own-entry check is still the one that refuses its maker.
    pending = await _rule(c, cis, deny, approve=False, by=ADMIN)
    assert pending["country_code"] == "VN"
    assert SOURCE_ID in await _keys(c, m2m, TENANT_SILVER)
    refused = await c.post(f"{RULES}/{pending['id']}/approve", headers=boss)
    assert refused.status_code == 403 and refused.json()["detail"] == "own_row"
    contracting = await c.post(f"{RULES}/{pending['id']}/approve", headers=maker)
    assert contracting.status_code == 403 and contracting.json()["detail"] == "forbidden"  # AA-1451: admin only
    approved = await _ok(await c.post(f"{RULES}/{pending['id']}/approve", headers=_staff(cis, CHECKER)))
    assert approved["status"] == "in_force" and approved["approved_by"]["id"] == CHECKER

    # After: out of the catalog, the agency tariff, the staff tariff, price parity, departures; quotes refused.
    assert SOURCE_ID not in await _keys(c, m2m, TENANT_SILVER)
    since = {"updated_since": "2000-01-01T00:00:00Z"}
    delta = await _ok(await c.get("/b2b/v1/products", params=since, headers=_m2m(m2m, TENANT_SILVER)))
    gone = [i for i in delta["items"] if i["tour"]["source_id"] == SOURCE_ID]
    assert gone and gone[0]["withdrawn"] is True and gone[0]["withdrawn_reason"] == "not_offered"
    tariff = await _ok(await c.get("/b2b/v1/tariff", headers=_m2m(m2m, TENANT_SILVER)))
    assert tariff["items"] == [] and tariff["catalog_tours"] < all_tours
    staff_tariff = await _ok(await c.get(f"/pricing/partner-tariffs/{partner}", headers=boss))
    assert staff_tariff["items"] == []
    parity = await c.get(
        "/b2b/v1/price-parity",
        params={"source_system": "cis", "source_id": SOURCE_ID, "currency": "USD"},
        headers=_m2m(m2m, TENANT_SILVER),
    )
    assert parity.status_code == 404
    res = await _quote(c, m2m, TENANT_SILVER, plan_id, pair)
    assert res.status_code == 409, res.text
    assert res.json()["error"] == "not_offered" and res.json()["reason"] == "country_denied"
    assert res.json()["tour"] == {"source_system": "cis", "source_id": SOURCE_ID}

    # Another agency is untouched.
    assert SOURCE_ID in await _keys(c, m2m, TENANT_GOLD)
    assert (await _quote(c, m2m, TENANT_GOLD, plan_id, pair)).status_code == 201

    # The agency's rules, the CIS contract view and the staff preview say the same.
    assert await _ok(await c.get("/b2b/v1/assortment", headers=_m2m(m2m, TENANT_SILVER))) == {
        "mode": "all", "restricted": True, "countries": [{"country_code": "VN", "effect": "deny"}], "tours": []
    }  # fmt: skip
    assert await _view(admin, TENANT_SILVER) == [("all", "country", "VN", None, "deny")]
    assert await _view(admin, TENANT_GOLD) == []
    preview = await _ok(await c.get(f"{RULES}/{partner}/preview", headers=boss))
    [left_out] = [h for h in preview["hidden"] if h["source_id"] == SOURCE_ID]
    assert (left_out["country_code"], left_out["reason"]) == ("VN", "country_denied")
    assert left_out["title"]  # S300: the catalog title, not only the key
    assert preview["offered_tours"] == preview["catalog_tours"] - len(preview["hidden"])

    # A tour rule beats the country rule; inherit takes it away again.
    allow_tour = {"partner_id": partner, "scope": "trip_plan", "effect": "allow", "source_id": SOURCE_ID}
    await _rule(c, cis, allow_tour)
    assert SOURCE_ID in await _keys(c, m2m, TENANT_SILVER)
    assert (await _quote(c, m2m, TENANT_SILVER, plan_id, pair)).status_code == 201
    await _rule(c, cis, {**allow_tour, "effect": "inherit"})
    assert SOURCE_ID not in await _keys(c, m2m, TENANT_SILVER)

    # An older pending rule of a scope a newer approved rule decided is refused (it would never be in force).
    stale = await _rule(c, cis, {**deny, "effect": "allow"}, approve=False)
    await _rule(c, cis, {**deny, "effect": "inherit"})  # restore: back to every tour
    res = await c.post(f"{RULES}/{stale['id']}/approve", headers=_staff(cis, CHECKER))
    assert res.status_code == 409 and res.json()["detail"] == "superseded"
    assert SOURCE_ID in await _keys(c, m2m, TENANT_SILVER)
    assert await _view(admin, TENANT_SILVER) == []

    # Allow-list mode: only allowed countries and tours.
    await _rule(c, cis, {"partner_id": partner, "scope": "mode", "effect": "allow_list"})
    assert SOURCE_ID not in await _keys(c, m2m, TENANT_SILVER)
    res = await _quote(c, m2m, TENANT_SILVER, plan_id, pair)
    assert res.status_code == 409 and res.json()["reason"] == "not_in_allow_list"
    assert await _view(admin, TENANT_SILVER) == [("allow_list", None, None, None, None)]
    await _rule(c, cis, {**deny, "effect": "allow"})
    assert SOURCE_ID in await _keys(c, m2m, TENANT_SILVER)
    tariff = await _ok(await c.get("/b2b/v1/tariff", headers=_m2m(m2m, TENANT_SILVER)))
    assert {i["tour"]["source_id"] for i in tariff["items"]} == {SOURCE_ID}

    # Every change is in the audit log, maker and checker named.
    actions = await admin.fetch(
        "SELECT action, actor_ref FROM booking.audit_logs WHERE entity_type = 'partner_assortment_rule'"
    )
    assert {(r["action"], r["actor_ref"]) for r in actions} >= {
        ("partner_assortment_rule.created", MAKER),
        ("partner_assortment_rule.approved", CHECKER),
    }
    rows = await _ok(await c.get(RULES, params={"partner_id": partner}, headers=boss))
    assert {r["status"] for r in rows["items"]} == {"in_force", "superseded", "pending"}


async def test_reads_of_an_unknown_agency_are_not_found(
    client: tuple[httpx.AsyncClient, LocalCis, LocalM2M],  # noqa: F811
) -> None:
    """S300 audit: the two lists filtered on an agency id that is no B2B partner answer 404 ``partner_not_found``
    (they answered an empty list, read by the Commercial panel as "every tour"), like the preview and the tariff."""
    c, cis, _ = client
    boss = _staff(cis, ADMIN)
    unknown = "7d9f8b00-0000-4000-8000-0000000d2f99"
    for path, params in (
        (RULES, {"partner_id": unknown}),
        ("/pricing/partner-rate-cards", {"partner_id": unknown}),
        (f"{RULES}/{unknown}/preview", {}),
        (f"/pricing/partner-tariffs/{unknown}", {}),
    ):
        res = await c.get(path, params=params, headers=boss)
        assert (res.status_code, res.json()["detail"]) == (404, "partner_not_found"), path
