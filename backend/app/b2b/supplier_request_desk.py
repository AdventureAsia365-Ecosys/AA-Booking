"""The "Supplier requests" tab of the B2B desk: what each request asks, its counts, and bulk reminders (B2B desk UX,
phase 1; requests themselves: :mod:`app.b2b.supplier_requests`, AA-1357).

- **What is asked, on the row** (:func:`list_requests`): besides the request (code, supplier, agency, due time, state),
  each row carries a summary of its items as the newest quote asks them: the first item's description
  (``first_item``, e.g. the hotel and room or the tour title), how many more items there are, the first service date
  and the last night's checkout (``start_date`` / ``end_date``), the room nights (``nights``, hotel items only), the
  party size (``party_size``, the largest group of an item) and the supplier price as priced (``net_total`` and
  ``net_currency``, only when every item has a net in one currency). Staff read what is asked without opening it.
- **Test data hidden by default** (:mod:`app.b2b.desk_filters`): synthetic agencies and superseded requests are left
  out of the list and its counts unless ``include_test``; each row says ``test_data`` (synthetic agency).
- **Counts** (:func:`counts`): how many rows each state filter lists (open, overdue, answered, all), read with the
  list's own condition, so a tab badge and a tile always match the list below them.
- **Remind selected** (:func:`remind_many`): one call for several requests; each is checked again on the server and
  reminded through :func:`app.b2b.supplier_requests.remind_now` (open, under the reminder limit) in its own
  transaction, and the answer says per request ``reminded`` or ``skipped`` with the reason (``closed``,
  ``reminder_limit``, ``not_found``, ``unavailable``). One request failing never stops the others.
"""

from __future__ import annotations

from typing import Any

import asyncpg

from app import paging
from app.b2b import desk_filters
from app.b2b import supplier_requests as sr
from app.errors import Invalid, ServiceError

STATUS_WHERE = {
    "open": "r.status = 'open'",
    "overdue": "r.status = 'open' AND r.due_at <= now()",
    "answered": "r.status IN ('confirmed', 'confirmed_new_net', 'declined')",
    "all": "true",
}
BULK_MAX = 200  # technical-constant: one call reminds at most one list page (the list's default page)

# The newest quote's copy of each item (a requote copies them), summarised per request.
SUMMARY_JOIN = """
LEFT JOIN LATERAL (
    SELECT count(*)::int AS item_count,
           (array_agg(x.description ORDER BY x.service_date, x.item_no))[1] AS first_item,
           min(x.service_date) AS start_date,
           max(x.service_date + x.nights) FILTER (WHERE x.hotel_room_type_id IS NOT NULL) AS end_date,
           sum(x.nights) FILTER (WHERE x.hotel_room_type_id IS NOT NULL)::int AS nights,
           max(x.pax)::int AS party_size,
           CASE WHEN count(DISTINCT x.net_currency) = 1 AND count(x.net_amount) = count(*)
                THEN sum(x.net_amount) END AS net_total,
           CASE WHEN count(DISTINCT x.net_currency) = 1 THEN min(x.net_currency)::text END AS net_currency
    FROM (SELECT DISTINCT ON (i.item_no) i.item_no, i.description, i.service_date, i.nights, i.pax, i.net_amount,
                 i.net_currency, i.hotel_room_type_id
          FROM booking.supplier_request_items i JOIN booking.b2b_quotes q ON q.id = i.quote_id
          WHERE i.supplier_request_id = r.id
          ORDER BY i.item_no, q.created_at DESC) x
) a ON true
"""
SUMMARY_COLUMNS = (
    ", a.item_count, a.first_item, a.start_date, a.end_date, a.nights, a.party_size, a.net_total, a.net_currency"
)


async def _where(conn: asyncpg.Connection, status: str, include_test: bool) -> str:
    where = STATUS_WHERE.get(status)
    if where is None:
        raise Invalid("invalid_status", f"status is one of {', '.join(STATUS_WHERE)}")
    agency = await desk_filters.agency_filter(conn, "p", include_test)
    hidden = "true" if include_test else desk_filters.NOT_SUPERSEDED
    return f"({where}) AND {agency} AND {hidden}"


async def _test_column(conn: asyncpg.Connection) -> str:
    """``test_data`` of a row: its agency is synthetic (false when the CIS view cannot be read)."""
    if await desk_filters.liveness.view_ready(conn, desk_filters.ACCOUNT_VIEW):
        return f", NOT ({desk_filters.real_agency_sql('p')}) AS test_data"
    return ", false AS test_data"


# The tab's search box (AA-1362, S306 rehearsal: one request among ~60 test rows was not on the first page): the
# request code, the agency's proposal ref, the supplier or the agency, anywhere in the text.
SEARCH_WHERE = (
    "($2::text IS NULL OR r.code ILIKE $2 OR r.proposal_ref ILIKE $2 OR s.company_name ILIKE $2"
    " OR p.agency_name ILIKE $2)"
)


async def list_requests(
    conn: asyncpg.Connection, *, status: str, limit: int, include_test: bool = False, q: str | None = None
) -> list[dict[str, Any]]:
    """The requests of the B2B desk tab, open ones first by due time, each with what it asks; ``q`` narrows them to
    a request code, proposal ref, supplier or agency (the counts of the state chips stay unfiltered)."""
    where = await _where(conn, status, include_test)
    test = await _test_column(conn)
    head = "\nFROM booking.supplier_requests r"
    sql = sr.FIND_SQL.replace(head, f"{SUMMARY_COLUMNS}{test}{head}")
    term = (q or "").strip()
    rows = await conn.fetch(
        f"{sql}{SUMMARY_JOIN} WHERE {where} AND {SEARCH_WHERE}"  # noqa: S608 — constant fragments
        " ORDER BY (r.status = 'open') DESC, r.due_at, r.code LIMIT $1",
        limit,
        paging.contains(term) if term else None,
    )
    return [dict(r) for r in rows]


async def counts(conn: asyncpg.Connection, *, include_test: bool = False) -> dict[str, int]:
    """How many requests each state filter lists (the list's own conditions)."""
    agency = await desk_filters.agency_filter(conn, "p", include_test)
    hidden = "true" if include_test else desk_filters.NOT_SUPERSEDED
    parts = ", ".join(f"count(*) FILTER (WHERE {w})::int AS {k}" for k, w in STATUS_WHERE.items())
    row = await conn.fetchrow(
        f"SELECT {parts} FROM booking.supplier_requests r LEFT JOIN booking.b2b_partners p ON p.id = r.partner_id"  # noqa: S608
        f" WHERE {agency} AND {hidden}"
    )
    return {k: int((row or {}).get(k) or 0) for k in STATUS_WHERE}


async def remind_many(pool: asyncpg.Pool, staff_ref: str, refs: list[str]) -> dict[str, Any]:
    """Remind each request now (each checked again by :func:`app.b2b.supplier_requests.remind_now`, one transaction
    each); returns per request ``reminded`` or ``skipped`` with the reason, and the totals."""
    unique = list(dict.fromkeys(r.strip() for r in refs if r and r.strip()))
    if not unique or len(unique) > BULK_MAX:
        raise Invalid("invalid_selection", f"select 1 to {BULK_MAX} requests")
    results: list[dict[str, Any]] = []
    for ref in unique:
        try:
            done = await sr.remind_now(pool, staff_ref, ref)
        except ServiceError as exc:
            results.append({"ref": ref, "code": None, "outcome": "skipped", "reason": _reason(exc.code),
                            "message": exc.message})  # fmt: skip
            continue
        results.append({"ref": ref, "code": done["code"], "outcome": "reminded", "reason": None, "message": None})
    reminded = sum(1 for r in results if r["outcome"] == "reminded")
    return {"reminded": reminded, "skipped": len(results) - reminded, "results": results}


def _reason(code: str) -> str:
    """The reason of a skipped reminder, from the single remind's error code."""
    return {
        "supplier_request_closed": "closed",
        "reminder_limit": "reminder_limit",
        "supplier_request_not_found": "not_found",
    }.get(code, "unavailable")
