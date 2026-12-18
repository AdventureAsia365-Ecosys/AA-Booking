"""AA-1432 on a real PostgreSQL, as role ``booking`` (the API login): the administrator's change of the staff admin tabs
per role is stored on the ``role_tabs`` settings row (bk-101) with one audit row in the same transaction, the next read
serves it, and ``tabs_for`` answers null for admin."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator

import asyncpg
import pytest
import pytest_asyncio

from app import role_tabs as rt

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

ACTOR = "cog:it-1432-admin"


@pytest_asyncio.fixture
async def pool(migrated_booking_dsn: str) -> AsyncIterator[asyncpg.Pool]:
    p = await asyncpg.create_pool(migrated_booking_dsn, min_size=1, max_size=2)
    rt.clear_cache()
    try:
        yield p
    finally:
        rt.clear_cache()
        await p.close()


@pytest_asyncio.fixture
async def admin(migrated_admin_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    conn = await asyncpg.connect(migrated_admin_dsn)
    before = await conn.fetchval("SELECT value::text FROM booking.settings WHERE key = 'role_tabs'")
    try:
        yield conn
    finally:
        await conn.execute("SET ROLE bk_owner")
        await conn.execute("UPDATE booking.settings SET value = $1::jsonb WHERE key = 'role_tabs'", before)
        await conn.execute("RESET ROLE")
        await conn.close()


async def test_the_seed_is_served_and_admin_is_never_narrowed(pool: asyncpg.Pool, admin: asyncpg.Connection) -> None:
    details = await rt.details(pool)
    assert details["configured"] is True
    assert details["roles"] == {k: list(v) for k, v in rt.SEED.items()}
    assert await rt.tabs_for(pool, "sales") == list(rt.SEED["sales"])
    assert await rt.tabs_for(pool, "admin") is None
    assert await rt.tabs_for(pool, "finance") is None


async def test_a_change_is_stored_audited_and_served(pool: asyncpg.Pool, admin: asyncpg.Connection) -> None:
    out = await rt.write(pool, actor_ref=ACTOR, change=rt.check({"sales": ["cases", "b2b-desk"]}))
    assert out["roles"]["sales"] == ["b2b-desk", "cases"]
    stored = json.loads(await admin.fetchval("SELECT value::text FROM booking.settings WHERE key = 'role_tabs'"))
    assert stored["sales"] == ["b2b-desk", "cases"] and stored["contracting"] == list(rt.SEED["contracting"])
    row = await admin.fetchrow(
        "SELECT action, entity_type, summary FROM booking.audit_logs WHERE actor_ref = $1"
        " ORDER BY created_at DESC LIMIT 1",
        ACTOR,
    )
    assert (row["action"], row["entity_type"]) == (rt.AUDIT_ACTION, rt.AUDIT_ENTITY)
    assert row["summary"].startswith("sales:") and "-agency-bookings" in row["summary"]
    assert await rt.tabs_for(pool, "sales") == ["b2b-desk", "cases"]
