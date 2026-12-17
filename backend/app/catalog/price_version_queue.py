"""The checker's queue of price list versions (AA-1190): one WHERE for the pending list
(``GET /catalog/price-versions?status=pending[&approvable=me]``, :func:`app.catalog.price_versions.pending`), the My
work tile "Price versions to approve" (:func:`approval_queue`) and, AA-1394, the named versions of the business owner's
"Only you decide" band (:func:`approval_items`), so the tile, the band and the list are equal.

``$1`` = a maker whose versions are left out (``approvable=me``: the caller, unless the business owner may approve her
own work, AA-1158 Q5), NULL = every pending version.
"""

from __future__ import annotations

from typing import Any

import asyncpg

from app.auth import owner_reader
from app.auth.owner_reader import Reader

PENDING_WHERE = "v.status = 'pending' AND ($1::text IS NULL OR v.created_by IS DISTINCT FROM $1)"
APPROVAL_QUEUE_SQL = f"""
SELECT count(*)::int AS count, min(v.submitted_at) AS oldest_at FROM booking.price_list_versions v WHERE {PENDING_WHERE}
"""  # noqa: S608 — constants only
APPROVAL_ITEMS_SQL = f"""
SELECT v.id::text AS id, p.source_id, v.version_no, v.travel_from, v.travel_to, v.diff, v.submitted_at
  FROM booking.price_list_versions v JOIN booking.trip_plans p ON p.id = v.trip_plan_id
 WHERE {PENDING_WHERE} ORDER BY v.submitted_at, v.id LIMIT $2
"""  # noqa: S608 — constants only


async def not_by(conn: asyncpg.Connection, reader: Reader) -> str | None:
    """The maker left out of ``approvable=me``: the reader, unless they may approve their own work."""
    return None if await owner_reader.may_approve_own(conn, reader) else owner_reader.key(reader)


async def pending_rows(
    conn: asyncpg.Connection, reader: Reader, version_sql: str, *, approvable: bool = False
) -> list[asyncpg.Record]:
    """The pending list's rows (``version_sql`` = the list's SELECT ... FROM), oldest first."""
    maker = await not_by(conn, reader) if approvable else None
    return await conn.fetch(f"{version_sql} WHERE {PENDING_WHERE} ORDER BY v.submitted_at", maker)  # noqa: S608


async def approval_queue(conn: asyncpg.Connection, reader: Reader) -> dict[str, Any]:
    """How many pending versions the reader may approve and when the oldest was submitted."""
    row = await conn.fetchrow(APPROVAL_QUEUE_SQL, await not_by(conn, reader))
    return {"count": row["count"], "oldest_at": row["oldest_at"]}


async def approval_items(conn: asyncpg.Connection, reader: Reader, n: int) -> list[asyncpg.Record]:
    """The first ``n`` versions :func:`approval_queue` counts, oldest first, each with its frozen diff."""
    return await conn.fetch(APPROVAL_ITEMS_SQL, await not_by(conn, reader), n)
