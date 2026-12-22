"""The pilot rehearsal set (AA-1471, booking.settings ``rehearsal_set``) as an integration test's fixture data."""

from __future__ import annotations

from collections.abc import Iterable

import asyncpg

SET_SQL = """
UPDATE booking.settings SET value = jsonb_build_object('plan_ids', (
    SELECT coalesce(jsonb_agg(id::text ORDER BY id), '[]'::jsonb) FROM booking.trip_plans
    WHERE source_system = 'cis' AND source_id = ANY($1::text[])))
WHERE key = 'rehearsal_set'
"""


async def put_in_set(conn: asyncpg.Connection, tour_keys: Iterable[str] = ()) -> None:
    """The set holds exactly the trip plans of these tour keys (none: empty)."""
    async with conn.transaction():
        await conn.execute("SET LOCAL ROLE bk_owner")
        await conn.execute(SET_SQL, list(tour_keys))
