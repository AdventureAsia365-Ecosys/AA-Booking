"""S307 (AA-1209, C4.3 W50 finding 7) on a real PostgreSQL: the agency tariff's matrix read
(``app.b2b.tariff.ROWS_SQL``) returns the same rows, in the same order, as the statement it replaced, which looked up
``catalog.v_tour`` and counted the plan's components for every b2b price row before DISTINCT ON and LIMIT.

Invented tours: a served one with two windows, three bands, one window priced in USD and EUR (the USD row is the one
listed) and an expired row; a sellable plan whose tour is not in the catalog (never listed, before the LIMIT too); a
plan that is not sellable. Compared for every source filter and for LIMITs that cut inside the rows."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import date, timedelta

import asyncpg
import pytest
import pytest_asyncio

from app.b2b import tariff

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

ON = date(2031, 3, 1)
MAKER = "it-s307-maker"

# The statement as it was before S307 (AA-Booking main at b56527c1).
OLD_ROWS_SQL = """
SELECT DISTINCT ON (p.source_id, pr.valid_from, pr.valid_to, pr.pax_min, pr.pax_max)
       p.id::text AS plan_id, p.source_id, t.title, t.country, t.duration_days,
       (SELECT count(*) FROM booking.trip_plan_components c WHERE c.trip_plan_id = p.id) AS components,
       pr.season, pr.peak, pr.valid_from, pr.valid_to, pr.pax_min, pr.pax_max,
       pr.rrp_amount, pr.currency::text AS rrp_currency, pr.computed, pr.overridden
FROM booking.trip_plans p
JOIN booking.trip_plan_prices pr ON pr.trip_plan_id = p.id AND pr.channel = 'b2b' AND pr.valid_to >= $1
JOIN LATERAL (SELECT t.title, t.country, t.duration_days FROM catalog.v_tour t
              WHERE t.source_system = p.source_system AND t.source_id = p.source_id LIMIT 1) t ON true
WHERE p.sellable AND p.source_system = 'cis' AND ($2::text IS NULL OR p.source_id = $2)
ORDER BY p.source_id, pr.valid_from, pr.valid_to, pr.pax_min, pr.pax_max, (pr.currency = 'USD') DESC, pr.currency
LIMIT $3
"""


@pytest_asyncio.fixture
async def conn(migrated_admin_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    """The admin login inside a transaction rolled back at the end (the rows never reach other tests)."""
    c = await asyncpg.connect(migrated_admin_dsn)
    tx = c.transaction()
    await tx.start()
    try:
        yield c
    finally:
        await tx.rollback()
        await c.close()


async def _plan(c: asyncpg.Connection, source_id: str, sellable: bool) -> str:
    return str(
        await c.fetchval(
            "INSERT INTO booking.trip_plans (source_system, source_id, sellable) VALUES ('cis', $1, $2) RETURNING id",
            source_id,
            sellable,
        )
    )


async def _price(c: asyncpg.Connection, plan: str, pos: int, start: date, days: int, band: tuple, cur: str) -> None:
    await c.execute(
        "INSERT INTO booking.trip_plan_prices (trip_plan_id, position, channel, season, peak, valid_from, valid_to,"
        " pax_min, pax_max, currency, amount, rrp_amount, created_by) VALUES"
        " ($1::uuid, $2, 'b2b', 'Green season', false, $3, $4, $5, $6, $7, 900, 1125, $8)",
        plan,
        pos,
        start,
        start + timedelta(days=days),
        band[0],
        band[1],
        cur,
        MAKER,
    )


async def test_the_tariff_rows_match_the_per_row_lookup(conn: asyncpg.Connection) -> None:
    tag = uuid.uuid4().hex[:6]
    served, other, unserved, hidden = (f"it-s307-{tag}-{k}" for k in ("a", "b", "x", "h"))
    await conn.execute(
        "INSERT INTO catalog.v_tour (source_id, title, country, duration_days) VALUES"
        " ($1, 'Invented river walk', 'Nepal', 3), ($2, 'Invented hill loop', 'Laos', 5),"
        " ($3, 'Invented hidden tour', 'Laos', 2)",
        served,
        other,
        hidden,
    )
    await conn.execute("SET LOCAL ROLE bk_owner")
    await conn.execute(
        "INSERT INTO booking.staff_users (cis_user_id, role, active, name) VALUES ($1, 'contracting', true, $1)"
        " ON CONFLICT (cis_user_id) DO NOTHING",
        MAKER,
    )
    plans = {k: await _plan(conn, k, k != hidden) for k in (served, other, unserved, hidden)}
    pos = 0
    for source in (served, other, unserved, hidden):
        windows = ((ON - timedelta(days=10), 40), (ON + timedelta(days=60), 90), (ON - timedelta(days=90), 30))
        for start, days in windows:
            for band in ((1, 1), (2, 3), (4, None)):
                for cur in ("EUR", "USD") if (source == served and days == 40) else ("USD",):
                    pos += 1
                    await _price(conn, plans[source], pos, start, days, band, cur)
    await conn.execute("RESET ROLE")

    for source_id in (None, served, other, unserved, hidden):
        for limit in (1, 2, 4, 5, 7, 3001):
            old = [dict(r) for r in await conn.fetch(OLD_ROWS_SQL, ON, source_id, limit)]
            new = [dict(r) for r in await conn.fetch(tariff.ROWS_SQL, ON, source_id, limit)]
            assert new == old, (source_id, limit)
    mine = [r for r in await conn.fetch(tariff.ROWS_SQL, ON, served, 100)]
    assert len(mine) == 6  # two windows in force x three bands; the expired window is gone
    assert {r["rrp_currency"] for r in mine} == {"USD"}  # the USD row of the window priced twice
    assert {r["title"] for r in mine} == {"Invented river walk"} and {r["components"] for r in mine} == {0}
    assert await conn.fetch(tariff.ROWS_SQL, ON, unserved, 100) == []  # not in the catalog
    assert await conn.fetch(tariff.ROWS_SQL, ON, hidden, 100) == []  # not sellable
