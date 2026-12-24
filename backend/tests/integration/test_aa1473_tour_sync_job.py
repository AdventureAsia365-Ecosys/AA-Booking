"""bk_tour_sync_check on PostgreSQL 15 with the RDS role shape (AA-1473), as role ``booking``.

Every shipped check file (the tour sync checks moved from the root ``tools/tour-sync`` and the soft-key orphan checks
generated from the contract register) runs in one READ ONLY transaction against the migrated schema and the catalog
stub, so a column or view name that does not exist fails here, not on Dev. The CIS views the base stub does not hold
(``v_tour_retired`` and ``v_tour_lifecycle_outbox`` CIS 274, ``v_tour_day_route``, ``v_tour_price_reference_v2``
CIS 403) are stood in by plain tables of the live columns, created around the test when missing and dropped after.
A trip plan whose key CIS never served is one orphan plan: reported (``INFO``), never a ``FAIL``. Invented keys only.
"""

from __future__ import annotations

from collections.abc import AsyncIterator

import asyncpg
import pytest
import pytest_asyncio

from app.ops import tour_sync

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

STAND_INS = {
    "catalog.v_tour_retired": (
        "source_system text, source_id text, tour_id uuid, state text, reason text, changed_at timestamp with time zone"
    ),
    "catalog.v_tour_lifecycle_outbox": (
        "event_id bigint, source_system text, source_id text, tour_id uuid, event text, reason text,"
        " replaced_by_tour_id uuid, occurred_at timestamp with time zone, idempotency_key text"
    ),
    # the live view's columns (root docs/architecture/db-schema-reference.md)
    "catalog.v_tour_day_route": (
        "source_system text, source_id text, tour_id uuid, built_from_tour_id uuid, is_stale boolean,"
        " day_index integer, title text, start_place text, end_place text, overnight_place text,"
        " overnight_destination_id uuid, places text[], extracted_by text, is_transit_day boolean"
    ),
    "catalog.v_tour_price_reference_v2": (
        "source_system text, source_id text, price_raw text, reference_amount numeric(12,2), reference_currency text,"
        " reference_basis text, reference_status text, reference_origin text, reference_reviewed_at timestamptz,"
        " reference_updated_at timestamptz"
    ),
}
ORPHAN_TOUR = "it1473-never-served"


@pytest_asyncio.fixture
async def admin(migrated_admin_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    conn = await asyncpg.connect(migrated_admin_dsn)
    made = []
    try:
        for name, columns in STAND_INS.items():
            if await conn.fetchval("SELECT to_regclass($1) IS NULL", name):
                await conn.execute(f"CREATE TABLE {name} ({columns}); GRANT SELECT ON {name} TO booking")
                made.append(name)
        yield conn
    finally:
        await conn.execute("DELETE FROM booking.trip_plans WHERE source_id = $1", ORPHAN_TOUR)
        for name in made:
            await conn.execute(f"DROP TABLE IF EXISTS {name}")
        await conn.close()


@pytest_asyncio.fixture
async def pool(migrated_booking_dsn: str) -> AsyncIterator[asyncpg.Pool]:
    p = await asyncpg.create_pool(migrated_booking_dsn, min_size=0, max_size=2)
    try:
        yield p
    finally:
        await p.close()


async def test_every_shipped_check_runs_as_booking_and_an_orphan_plan_is_reported(
    admin: asyncpg.Connection, pool: asyncpg.Pool
) -> None:
    before = await tour_sync.run(pool)
    ids = {c.id for c in tour_sync.load_all()}
    assert {c["id"] for c in before["checks"]} == ids and before["checked"] == len(ids)
    plans = {c["id"]: c for c in before["checks"]}["soft_key_trip_plans_tour"]
    assert plans["gate"] is False

    await admin.execute(
        "INSERT INTO booking.trip_plans (source_system, source_id, sellable) VALUES ('cis', $1, false)", ORPHAN_TOUR
    )
    after = await tour_sync.run(pool)
    orphan = {c["id"]: c for c in after["checks"]}["soft_key_trip_plans_tour"]
    assert orphan["count"] == plans["count"] + 1 and orphan["result"] == "INFO"
    # an orphan never makes the run FAIL; the gated checks decide alone
    gated_failed = sum(1 for c in after["checks"] if c["gate"] and c["count"])
    assert after["failed"] == gated_failed and (after["result"] == "FAIL") is bool(gated_failed)
