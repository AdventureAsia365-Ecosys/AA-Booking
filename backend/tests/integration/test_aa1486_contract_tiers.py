"""AA-1486 item 3: publishing a supplier contract without cancellation tiers needs a stated reason, over HTTP on a real
PostgreSQL. Invented suppliers and contracts only."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import asyncpg
import httpx
import pytest
import pytest_asyncio

from app.db import Database
from app.main import create_app
from app.settings import Settings
from tests.integration.supply import purge_supply
from tests.staff_tokens import LocalCis

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

MAKER, CHECKER, SALES, CONTENT = "it-1486-maker", "it-1486-checker", "it-1486-sales", "it-1486-content"
PUBLISH = {"status": "published"}
REASON = "The supplier has not sent its cancellation terms yet"
LIST = "/contracts/without-cancellation-tiers"
Client = tuple[httpx.AsyncClient, LocalCis]


async def _clean(conn: asyncpg.Connection) -> None:
    await purge_supply(conn)  # terms of a published contract are fixed: the helper switches the guards off
    await conn.execute("DELETE FROM booking.supplier_contracts")
    await conn.execute("DELETE FROM booking.suppliers")
    await conn.execute("DELETE FROM booking.audit_logs WHERE entity_type IN ('supplier', 'supplier_contract')")


@pytest_asyncio.fixture
async def admin(migrated_admin_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    conn = await asyncpg.connect(migrated_admin_dsn)
    await _clean(conn)
    for staff_id, role in ((MAKER, "contracting"), (CHECKER, "admin"), (SALES, "sales"), (CONTENT, "content_creator")):
        await conn.execute(
            "INSERT INTO booking.staff_users (cis_user_id, role, active, name) VALUES ($1, $2, true, $1)"
            " ON CONFLICT (cis_user_id) DO UPDATE SET role = EXCLUDED.role, active = true",
            staff_id,
            role,
        )
    try:
        yield conn
    finally:
        await _clean(conn)
        await conn.close()


@pytest_asyncio.fixture
async def client(admin: asyncpg.Connection, migrated_booking_dsn: str) -> AsyncIterator[Client]:
    settings = Settings(database_url=migrated_booking_dsn, db_ssl="disable", environment="test", git_sha="ci")
    db, cis = Database(settings), LocalCis()
    app = create_app(settings, db, cis.verifier())
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://booking/booking") as c:
            yield c, cis
    finally:
        await db.close()


def _auth(cis: LocalCis, sub: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {cis.token(sub=sub, cis_role='reviewer')}"}


async def _ok(response: httpx.Response, status: int = 200) -> Any:
    assert response.status_code == status, response.text
    return response.json()


def _refused(response: httpx.Response, status: int, code: str) -> None:
    assert (response.status_code, response.json()["detail"]) == (status, code), response.text


async def _supplier(client: Client, name: str, category: str = "hotel") -> dict[str, Any]:
    c, cis = client
    body = {"company_name": name, "categories": [category]}
    sup = await _ok(await c.post("/suppliers", json=body, headers=_auth(cis, MAKER)), 201)
    return await _ok(await c.post(f"/suppliers/{sup['id']}/activate", headers=_auth(cis, CHECKER)))


async def _draft(client: Client, supplier_id: str, title: str, *, tiers: bool = False, start: int = -10) -> str:
    c, cis = client
    today = datetime.now(UTC).date()
    body = {"title": title, "valid_from": str(today + timedelta(days=start)),
            "valid_to": str(today + timedelta(days=start + 90)), "currency": "USD"}  # fmt: skip
    maker = _auth(cis, MAKER)
    k = (await _ok(await c.post(f"/suppliers/{supplier_id}/contracts", json=body, headers=maker), 201))["id"]
    terms = {"cancellation_tiers": [{"min_days": 30, "fee_pct": "10"}, {"min_days": 0, "fee_pct": "100"}]}
    if tiers:
        await _ok(await c.put(f"/contracts/{k}/terms", json=terms, headers=maker))
    return k


async def _published_audits(admin: asyncpg.Connection, contract_id: str) -> list[dict[str, Any]]:
    rows = await admin.fetch(
        "SELECT after::text AS after FROM booking.audit_logs"
        " WHERE action = 'supplier_contract.published' AND entity_id = $1::uuid",
        contract_id,
    )
    return [json.loads(r["after"]) for r in rows]


@pytest.mark.parametrize("category", ["hotel", "transport", "dmc"])
async def test_publish_without_tiers_needs_a_reason(client: Client, admin: asyncpg.Connection, category: str) -> None:
    c, cis = client
    checker = _auth(cis, CHECKER)
    sup = await _supplier(client, "Cedar Lagoon Partners", category)
    k = await _draft(client, sup["id"], "Open terms")
    for body in (PUBLISH, {**PUBLISH, "no_tiers_reason": "  \n "}, {**PUBLISH, "no_tiers_reason": None}):
        _refused(await c.patch(f"/contracts/{k}", json=body, headers=checker), 409, "cancellation_tiers_missing")
    assert (await _ok(await c.get(f"/contracts/{k}", headers=checker)))["status"] == "draft"
    assert await _published_audits(admin, k) == []

    done = await _ok(
        await c.patch(f"/contracts/{k}", json={**PUBLISH, "no_tiers_reason": f"  {REASON} "}, headers=checker)
    )
    assert done["status"] == "published" and done["published_by"] == CHECKER
    expected = [{"status": "published", "no_cancellation_tiers_reason": REASON}]
    assert await _published_audits(admin, k) == expected
    # A repeated publish stays a no-op, with or without a reason.
    for body in (PUBLISH, {**PUBLISH, "no_tiers_reason": "again"}):
        assert (await _ok(await c.patch(f"/contracts/{k}", json=body, headers=checker)))["changed"] == []
    assert await _published_audits(admin, k) == expected
    # Expiring asks nothing.
    assert (await _ok(await c.patch(f"/contracts/{k}", json={"status": "expired"}, headers=checker)))["phase"] == (
        "expired"
    )


async def test_with_tiers_no_reason_is_needed_or_kept(client: Client, admin: asyncpg.Connection) -> None:
    c, cis = client
    checker = _auth(cis, CHECKER)
    sup = await _supplier(client, "Juniper Bay Lodge")
    plain = await _draft(client, sup["id"], "With tiers", tiers=True)
    await _ok(await c.patch(f"/contracts/{plain}", json=PUBLISH, headers=checker))
    ignored = await _draft(client, sup["id"], "With tiers too", tiers=True)
    await _ok(await c.patch(f"/contracts/{ignored}", json={**PUBLISH, "no_tiers_reason": REASON}, headers=checker))
    for k in (plain, ignored):
        assert await _published_audits(admin, k) == [{"status": "published"}]
    # Terms without tiers (a deposit only) count as no tiers.
    deposit = await _draft(client, sup["id"], "Deposit only")
    terms = {"deposit_pct": "30", "deposit_due_days": 7}
    await _ok(await c.put(f"/contracts/{deposit}/terms", json=terms, headers=_auth(cis, MAKER)))
    _refused(await c.patch(f"/contracts/{deposit}", json=PUBLISH, headers=checker), 409, "cancellation_tiers_missing")
    items = (await _ok(await c.get(f"/suppliers/{sup['id']}/contracts", headers=_auth(cis, SALES))))["items"]
    assert {i["title"]: i["has_cancellation_tiers"] for i in items} == {
        "With tiers": True, "With tiers too": True, "Deposit only": False,
    }  # fmt: skip


async def test_the_other_answers_come_first_and_other_bodies_are_422(client: Client, admin: asyncpg.Connection) -> None:
    c, cis = client
    maker, checker = _auth(cis, MAKER), _auth(cis, CHECKER)
    sup = await _supplier(client, "Marble Ridge Trails", "activity")
    k = await _draft(client, sup["id"], "Order of checks")
    with_reason = {**PUBLISH, "no_tiers_reason": REASON}
    for body in (PUBLISH, with_reason):
        _refused(await c.patch(f"/contracts/{k}", json=body, headers=maker), 403, "forbidden")
    for body in ({"no_tiers_reason": REASON}, {"status": "expired", "no_tiers_reason": REASON},
                 {"title": "x", "no_tiers_reason": REASON}):  # fmt: skip
        _refused(await c.patch(f"/contracts/{k}", json=body, headers=checker), 422, "reason_without_publish")
    _refused(
        await c.patch(f"/contracts/{k}", json={**with_reason, "title": "x"}, headers=checker),
        422,
        "status_with_changes",
    )
    long = await c.patch(f"/contracts/{k}", json={**PUBLISH, "no_tiers_reason": "x" * 501}, headers=checker)
    assert long.status_code == 422
    # The checker who edits the draft becomes a maker: refused as before, reason or not.
    await _ok(await c.patch(f"/contracts/{k}", json={"notes": "checked"}, headers=checker))
    for body in (PUBLISH, with_reason):
        _refused(await c.patch(f"/contracts/{k}", json=body, headers=checker), 403, "maker_checker")
    assert await _published_audits(admin, k) == []


async def test_the_list_of_published_contracts_without_tiers(client: Client, admin: asyncpg.Connection) -> None:
    c, cis = client
    checker, sales = _auth(cis, CHECKER), _auth(cis, SALES)
    first = await _supplier(client, "Amber Coast Rides", "transport")
    second = await _supplier(client, "Willow Peak Hotel")
    assert (await _ok(await c.get(LIST, headers=sales))) == {"items": []}
    reason = {**PUBLISH, "no_tiers_reason": REASON}
    stated = await _draft(client, first["id"], "Stated reason")
    upcoming = await _draft(client, second["id"], "Upcoming", start=30)
    ended = await _draft(client, second["id"], "Ended", start=-200)
    expired = await _draft(client, second["id"], "Expired")
    for k in (stated, upcoming, ended, expired):
        await _ok(await c.patch(f"/contracts/{k}", json=reason, headers=checker))
    await _ok(await c.patch(f"/contracts/{expired}", json={"status": "expired"}, headers=checker))
    tiered = await _draft(client, second["id"], "Tiered", tiers=True)
    await _ok(await c.patch(f"/contracts/{tiered}", json=PUBLISH, headers=checker))
    await _draft(client, second["id"], "Still a draft")
    # One published before the rule: its audit row has no reason.
    await admin.execute(
        "UPDATE booking.audit_logs SET after = after - 'no_cancellation_tiers_reason' WHERE entity_id = $1::uuid"
        " AND action = 'supplier_contract.published'",
        upcoming,
    )
    items = (await _ok(await c.get(LIST, headers=sales)))["items"]
    assert [(i["id"], i["supplier_code"], i["supplier_name"], i["title"], i["reason"]) for i in items] == [
        (stated, first["code"], "Amber Coast Rides", "Stated reason", REASON),
        (upcoming, second["code"], "Willow Peak Hotel", "Upcoming", None),
    ]
    assert items[0]["valid_from"] < items[0]["valid_to"]
    for ref in (first["id"], first["code"]):
        only = (await _ok(await c.get(LIST, params={"supplier": ref}, headers=sales)))["items"]
        assert [i["id"] for i in only] == [stated]
    assert (await _ok(await c.get(LIST, params={"supplier": "SUP-999999"}, headers=sales)))["items"] == []
    assert (await c.get(LIST, headers=_auth(cis, CONTENT))).status_code == 403
    assert (await c.get(LIST)).status_code == 401
