"""AA-1446 "Repeat for next year" of a tour price version (split out of :mod:`app.catalog.price_versions`: file size).

The business owner's pricing request of 18/12/2026: supplier prices repeat by month or season, so the next year's
version starts as a copy of this version's ranges moved on by the whole years it spans
(:func:`app.catalog.price_version_spans.next_year`),
a draft ready to edit that goes through the usual submit and approval of :mod:`app.catalog.price_versions`.
"""

from __future__ import annotations

from typing import Any

import asyncpg

from app.auth.staff import Staff
from app.catalog import price_version_spans
from app.catalog import price_versions as pv


async def repeat_next_year(conn: asyncpg.Connection, staff: Staff, version_id: str) -> dict[str, Any]:
    """AA-1446 "Repeat for next year": a new draft of the same tour whose travel dates and every hand range (month or
    season rows) are those of ``version_id`` moved on by the whole calendar years its window spans
    (:func:`app.catalog.price_version_spans.repeat_years`: one year for a version of up to a year, two for a two-year
    version), so the copy starts the day the source ends or later and never overlaps it; amounts as stored, ready to
    edit. It replaces ``version_id`` and goes through the usual submit and approval. Any version of the tour may be
    repeated (a published one most often); the new window must fit the longest version and every moved row the
    longest range in force (refused here, not only at submit)."""
    pv._can_write(staff)
    other = await pv._version(conn, version_id, lock=True)
    day = pv.today()
    years = price_version_spans.repeat_years(other["travel_from"], other["travel_to"])
    first = price_version_spans.add_years(other["travel_from"], years)
    end = price_version_spans.add_years(other["travel_to"], years)  # half-open
    hand = [pv.row_out(r) for r in await conn.fetch(pv.ROWS_SQL, other["id"]) if not r["computed"] or r["overridden"]]
    moved = price_version_spans.next_year(hand, years)
    await price_version_spans.check(conn, day, first, end - pv.ONE_DAY, moved)
    suffix = " (next year)" if years == 1 else f" (+{years} years)"
    label = (other["label"] or "Prices")[: pv.LABEL_MAX - len(suffix)] + suffix
    vid = await conn.fetchval(
        """
        INSERT INTO booking.price_list_versions (trip_plan_id, version_no, label, tariff_year, travel_from, travel_to,
            replaces_id, source, created_by)
        VALUES ($1::uuid, (SELECT coalesce(max(version_no), 0) + 1 FROM booking.price_list_versions
                           WHERE trip_plan_id = $1::uuid), $2, $3, $4, $5, $6::uuid, 'staff', $7)
        RETURNING id::text
        """,
        other["trip_plan_id"],
        label,
        int(other["tariff_year"]) + years,
        first,
        end,
        other["id"],
        staff.cis_user_id,
    )
    if moved:
        await pv._write_rows(conn, vid, other["trip_plan_id"], [pv._as_input(r) for r in moved], None, day)
    facts = {
        "from_version": other["id"],
        "years": years,
        "travel_from": first,
        "travel_to": end - pv.ONE_DAY,
        "rows": len(moved),
    }
    await pv._audit(conn, staff, "price_version.repeated", vid, other["source_id"], facts)
    return await pv.get_version(conn, staff, vid)
