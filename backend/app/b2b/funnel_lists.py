"""AA-1394 — the lists behind the business owner's B2B funnel: agency quotes priced and holds placed in a period.

The business-owner Today (:mod:`app.owner_today.business`) counts quotes and holds of the month; until now those two
numbers had no list page. They open the B2B desk tabs "Quotes" and "Holds" (``GET /booking/b2b-desk/quotes`` and
``GET /booking/b2b-desk/holds``, ``b2b_desk.read``), and the tile counts with the list's own condition
(:func:`where`), so a number and the list total it opens never disagree.

- **Period** (``from`` / ``to``, inclusive days): ``created_at`` over whole UTC days, the day bounds of the trip case
  list's ``from`` / ``to`` filter (:func:`app.trip_cases.service.case_filter`), so the funnel's three numbers use one
  window. No period = every row.
- **Test agencies** (:mod:`app.b2b.desk_filters`): hidden unless ``include_test``, as on every desk list. The funnel
  counts every agency (the trip case list behind its "Booked" number has no agency filter), so its links switch test
  data on (``test=1``) and the totals agree.
- **Rows**: newest first; a quote with its agency, proposal and version, its total in the agency's currency, how long
  it stays valid and whether a hold was placed on it; a hold with its agency, proposal, state, expiry and the trip
  case it became (code), if any. No margin, FX buffer or card fee (commercial-confidential columns stay out).
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time
from typing import Any

import asyncpg

from app.b2b import desk_filters
from app.dates import end_bound

MAX_PAGE = 200  # technical-constant: one desk page, as the other desk lists (not a business limit)

QUOTES_FROM = "FROM booking.b2b_quotes x JOIN booking.b2b_partners p ON p.id = x.partner_id"
HOLDS_FROM = (
    "FROM booking.b2b_holds x JOIN booking.b2b_partners p ON p.id = x.partner_id"
    " LEFT JOIN booking.trip_cases tc ON tc.id = x.trip_case_id"
)

QUOTE_COLUMNS = """
x.id::text AS id, x.created_at, p.agency_name, x.proposal_ref, x.proposal_version, x.currency::text AS currency,
x.total_b2b_price, x.valid_until, x.partner_tier_code,
EXISTS (SELECT 1 FROM booking.b2b_holds h WHERE h.quote_id = x.id) AS held
"""
HOLD_COLUMNS = """
x.id::text AS id, x.created_at, p.agency_name, x.proposal_ref, x.proposal_version, x.status, x.expires_at,
x.confirmed_at, tc.code AS case_code
"""


def day_start(value: date) -> datetime:
    """Midnight UTC of ``value`` (the trip case list's day bound)."""
    return datetime.combine(value, time.min, tzinfo=UTC)


def period_args(start: date | None, end: date | None) -> list[Any]:
    """The two bounds of :func:`where`: the first instant of ``start`` and the first instant after ``end``."""
    bound = end_bound(end) if end else None  # AA-1477: 9999-12-31 = no upper bound (never a day after it)
    return [day_start(start) if start else None, day_start(bound) if bound else None]


async def where(conn: asyncpg.Connection, *, include_test: bool) -> str:
    """The condition of a quote or hold list over alias ``x`` (``$1`` / ``$2`` = :func:`period_args`)."""
    agency = await desk_filters.agency_filter(conn, "p", include_test)
    return (
        "($1::timestamptz IS NULL OR x.created_at >= $1::timestamptz)"
        " AND ($2::timestamptz IS NULL OR x.created_at < $2::timestamptz)"
        f" AND {agency}"
    )


async def _test_column(conn: asyncpg.Connection) -> str:
    if await desk_filters.liveness.view_ready(conn, desk_filters.ACCOUNT_VIEW):
        return f", NOT ({desk_filters.real_agency_sql('p')}) AS test_data"
    return ", false AS test_data"


def _item(row: Any) -> dict[str, Any]:
    """A row as JSON: the quote total as text (exact cents, never a float)."""
    out = dict(row)
    if out.get("total_b2b_price") is not None:
        out["total_b2b_price"] = str(out["total_b2b_price"])
    return out


async def count(
    conn: asyncpg.Connection, what: str, start: date | None, end: date | None, *, include_test: bool
) -> int:
    """How many quotes (``what="quotes"``) or holds the list shows for the period."""
    base = QUOTES_FROM if what == "quotes" else HOLDS_FROM
    cond = await where(conn, include_test=include_test)
    got = await conn.fetchval(f"SELECT count(*)::int {base} WHERE {cond}", *period_args(start, end))  # noqa: S608
    return int(got or 0)


async def page(
    conn: asyncpg.Connection,
    what: str,
    *,
    start: date | None = None,
    end: date | None = None,
    include_test: bool = False,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """One page of the quotes or holds of the period, newest first, with the list total."""
    base, columns = (QUOTES_FROM, QUOTE_COLUMNS) if what == "quotes" else (HOLDS_FROM, HOLD_COLUMNS)
    cond = await where(conn, include_test=include_test)
    args = period_args(start, end)
    total = await count(conn, what, start, end, include_test=include_test)
    rows = await conn.fetch(
        f"SELECT {columns}{await _test_column(conn)} {base} WHERE {cond}"  # noqa: S608 — constant fragments
        " ORDER BY x.created_at DESC, x.id DESC LIMIT $3 OFFSET $4",
        *args,
        limit,
        offset,
    )
    return {
        "from": start.isoformat() if start else None,
        "to": end.isoformat() if end else None,
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": [_item(r) for r in rows],
    }
