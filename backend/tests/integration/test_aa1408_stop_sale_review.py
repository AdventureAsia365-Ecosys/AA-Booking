"""AA-1408 over HTTP on a real PostgreSQL, as role ``booking``: the stop-sale review shows only live dates.

- A pending stop-sale whose dates are over (``date_to`` before today in the ops time zone) is in neither
  ``review=waiting`` nor ``review=me`` nor the My work tile; one whose range includes today or later is.
- ``review=past`` lists the pending stop-sales whose dates are over; a pending end request waits whatever its dates.
- The My work "stop_sales_to_review" tile still equals the ``review=me`` list (AA-1159 parity).
- The controls hold: the maker still cannot approve (403 ``maker_checker``) and may still withdraw; a second person
  may still decide a past one; ending an approved stop-sale still takes another person than the one who asked; no
  ``system:*`` decider is written.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import date, timedelta
from typing import Any

import asyncpg
import httpx
import pytest
import pytest_asyncio

from app.db import Database
from app.main import create_app
from app.settings import Settings
from tests.integration import ops
from tests.staff_tokens import LocalCis

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

MAKER, CHECKER = "it-1408-maker", "it-1408-checker"
CIS_ROLE = {MAKER: "reviewer", CHECKER: "reviewer"}
SUPPLIER = "Wren"  # ops.supply names it "it-682 Wren"
Client = tuple[httpx.AsyncClient, LocalCis]


async def _purge(conn: asyncpg.Connection) -> None:
    """This module's contracts and stop-sales (stop-sales are never deleted by the app: guard off for the cleanup)."""
    async with conn.transaction():
        owner = await conn.fetchval("SELECT nspowner::regrole::text FROM pg_namespace WHERE nspname = 'booking'")
        if owner != await conn.fetchval("SELECT current_user"):
            await conn.execute(f'SET LOCAL ROLE "{owner}"')
        mine = (
            "SELECT k.id FROM booking.supplier_contracts k JOIN booking.suppliers s ON s.id = k.supplier_id"
            f" WHERE s.company_name = 'it-682 {SUPPLIER}'"
        )
        await conn.execute("ALTER TABLE booking.supply_restrictions DISABLE TRIGGER USER")
        await conn.execute(f"DELETE FROM booking.supply_restrictions WHERE supplier_contract_id IN ({mine})")  # noqa: S608
        await conn.execute("ALTER TABLE booking.supply_restrictions ENABLE TRIGGER USER")
        await conn.execute("DELETE FROM booking.audit_logs WHERE entity_type = 'supply_restriction'")
        await conn.execute(f"DELETE FROM booking.supplier_contracts WHERE id IN ({mine})")  # noqa: S608


@pytest_asyncio.fixture
async def admin(migrated_admin_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    conn = await asyncpg.connect(migrated_admin_dsn)
    await _purge(conn)
    await ops.purge_ops(conn)
    await ops.staff(conn, (MAKER, "contracting"), (CHECKER, "admin"))
    try:
        yield conn
    finally:
        await _purge(conn)
        await ops.purge_ops(conn)
        await conn.close()


@pytest_asyncio.fixture
async def client(admin: asyncpg.Connection, migrated_booking_dsn: str) -> AsyncIterator[Client]:
    settings = Settings(database_url=migrated_booking_dsn, db_ssl="disable", environment="test", git_sha="ci")
    db, cis = Database(settings), LocalCis()
    app = create_app(settings, db, cis.verifier())
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://booking/booking") as c:
            yield c, cis
    finally:
        await db.close()


def _as(cis: LocalCis, sub: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {cis.token(sub=sub, cis_role=CIS_ROLE[sub])}"}


async def _ok(response: httpx.Response) -> Any:
    assert response.status_code == 200, response.text
    return response.json()


async def _ids(c: httpx.AsyncClient, cis: LocalCis, who: str, review: str) -> tuple[set[str], int]:
    params = {"kind": "stop_sale", "review": review, "limit": 200}
    body = await _ok(await c.get("/supply/restrictions", params=params, headers=_as(cis, who)))
    mine = {r["id"] for r in body["items"] if r["supplier_name"] == f"it-682 {SUPPLIER}"}
    return mine, body["total"]


async def test_the_review_shows_only_live_dates_and_the_controls_hold(
    client: Client, admin: asyncpg.Connection
) -> None:
    c, cis = client
    sup = await ops.supply(admin, SUPPLIER)
    # The ops time zone is ahead of UTC: a few days of margin keep "past" and "live" true in any hour of the day.
    today = date.today()
    k = await admin.fetchval(
        "INSERT INTO booking.supplier_contracts (supplier_id, title, valid_from, valid_to, currency, status,"
        " created_by, published_by, published_at) VALUES ($1::uuid, 'Invented rolling rates', $2, $3, 'USD',"
        " 'published', $4, $5, now()) RETURNING id::text",
        sup["supplier"],
        today - timedelta(days=200),
        today + timedelta(days=200),
        MAKER,
        CHECKER,
    )

    async def stop(who: str, start: int, end: int) -> str:
        body = {
            "component_id": f"sv:{sup['service']}",
            "date_from": (today + timedelta(days=start)).isoformat(),
            "date_to": (today + timedelta(days=end)).isoformat(),
            "note": "Invented river closure",
        }
        r = await c.post(f"/contracts/{k}/stop-sales", json=body, headers=_as(cis, who))
        assert r.status_code == 201, r.text
        return r.json()["id"]

    past = await stop(MAKER, -30, -20)
    live = await stop(MAKER, -3, 3)  # its range includes today
    future = await stop(MAKER, 20, 22)
    ended_past = await stop(MAKER, -60, -50)
    await _ok(
        await c.post(f"/supply/stop-sales/{ended_past}/decision", json={"action": "approve"}, headers=_as(cis, CHECKER))
    )
    await _ok(
        await c.post(
            f"/supply/stop-sales/{ended_past}/end-request",
            json={"reason": "Invented reopening"},
            headers=_as(cis, MAKER),
        )
    )

    waiting, _ = await _ids(c, cis, CHECKER, "waiting")
    assert waiting == {live, future, ended_past}  # the end request waits whatever its dates
    mine, me_total = await _ids(c, cis, CHECKER, "me")
    assert mine == {live, future, ended_past}
    assert (await _ids(c, cis, MAKER, "me"))[0] == set()  # MAKER entered all and asked the end
    listed_past, _ = await _ids(c, cis, CHECKER, "past")
    assert listed_past == {past}

    # The My work tile equals the review=me list for the same person.
    tiles = {t["key"]: t for t in (await _ok(await c.get("/my-work/summary", headers=_as(cis, CHECKER))))["tiles"]}
    assert tiles["stop_sales_to_review"]["count"] == me_total

    # Controls: the maker never approves (a past one included); a second person still may decide a past one.
    r = await c.post(f"/supply/stop-sales/{past}/decision", json={"action": "approve"}, headers=_as(cis, MAKER))
    assert r.status_code == 403 and r.json()["detail"] == "forbidden", r.text  # AA-1451: contracting approves nothing
    decided = await _ok(
        await c.post(f"/supply/stop-sales/{past}/decision", json={"action": "approve"}, headers=_as(cis, CHECKER))
    )
    assert decided["status"] == "approved" and decided["decided_by"] == CHECKER
    # The maker may still withdraw a pending one.
    withdrawn = await _ok(
        await c.post(
            f"/supply/stop-sales/{future}/decision",
            json={"action": "withdraw", "reason": "Invented: entered twice"},
            headers=_as(cis, MAKER),
        )
    )
    assert withdrawn["status"] == "withdrawn"
    # Ending an approved stop-sale still needs another person than the one who asked.
    r = await c.post(f"/supply/stop-sales/{ended_past}/end", headers=_as(cis, MAKER))
    assert r.status_code == 403 and r.json()["detail"] == "forbidden", r.text  # AA-1451: contracting approves nothing
    await _ok(await c.post(f"/supply/stop-sales/{ended_past}/end", headers=_as(cis, CHECKER)))

    assert (await _ids(c, cis, CHECKER, "waiting"))[0] == {live}
    assert (await _ids(c, cis, CHECKER, "past"))[0] == set()
    system = await admin.fetchval(
        "SELECT count(*) FROM booking.supply_restrictions WHERE decided_by LIKE 'system:%' OR ended_by LIKE 'system:%'"
    )
    assert system == 0
