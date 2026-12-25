"""The queue of trips waiting to close (AA-1364 scope item 2; Jira PR-33 step 10 of the B2B flow).

``GET /booking/trip-cases/close-queue`` lists the completed B2B trip cases that are not closed yet, one row each with
what keeps it from closing. The rule is :mod:`app.ops.case_close`'s own (:func:`case_close._evaluate`, the check the
close action runs), never a second copy: a row's ``reasons`` are exactly the codes a ``POST .../close`` would refuse
with right now, and its open supplier bills and agency invoices name their number.

- ``supplier_bills_open``: a supplier bill of the trip is not paid yet (``open_bills``: code, supplier, amount, due);
- ``supplier_not_billed``: a supplier booking AA owes money for has no supplier bill (``unbilled_bookings``: code,
  supplier, amount);
- ``agency_invoices_open``: an agency invoice that bills the trip is not paid yet (``open_invoices``: number);
- ``agency_not_invoiced`` / ``agency_not_fully_invoiced``: the agency is not invoiced for the (whole) booking;
- ``fx_missing`` / ``case_currency_missing``: the final margin cannot be worked out (no approved rate for a currency,
  or the trip has no currency), so it cannot be recorded;
- ``not_a_b2b_booking``: a B2B case with no confirmed agency booking (nothing to settle).

A row with no reason is ``ready``: closing it records the margin. ``reason`` filters the list (a code above, or
``ready``); ``counts`` gives every filter's size under ``q`` (part of the case code). Oldest end date first: the trip
that has waited longest comes first. No age threshold: every waiting trip is listed (paged).

Every candidate is evaluated on each call (the reasons are computed, not stored), so filtering and the counts see the
whole queue; this is a few reads per waiting trip. Reads need ``trip_case.approve_close`` (finance, admin), the
permission of the close itself: the rows show supplier bill amounts.
"""

from __future__ import annotations

from typing import Any

import asyncpg

from app.errors import Invalid
from app.ops import case_close
from app.ops.supplier_bills import jsonable
from app.ops.trip_checks import MAX_PAGE  # the page size cap of the staff boards (not a policy number)

REASONS = (
    "supplier_bills_open",
    "supplier_not_billed",
    "agency_invoices_open",
    "agency_not_invoiced",
    "agency_not_fully_invoiced",
    "fx_missing",
    "case_currency_missing",
    "not_a_b2b_booking",
)
FILTERS = ("ready", *REASONS)

# The waiting trips: completed, B2B, not closed. Same columns as the close's own case read (case_close.CASE_SQL).
WAITING = """tc.channel = 'b2b' AND tc.status = 'completed'
   AND NOT EXISTS (SELECT 1 FROM booking.trip_case_closures c WHERE c.trip_case_id = tc.id)
   AND ($1::text IS NULL OR tc.code ILIKE $1)"""
CANDIDATES_SQL = case_close.CASE_SQL.format(where=WAITING).rstrip() + "\n ORDER BY tc.end_date NULLS LAST, tc.code\n"

NAMES_SQL = """
SELECT tc.id::text AS id,
       (SELECT bp.agency_name FROM booking.b2b_partners bp
         WHERE bp.tenant_id = tc.party_tenant_id ORDER BY bp.created_at LIMIT 1) AS agency_name,
       (SELECT s.name FROM booking.staff_assignments a JOIN booking.staff_users s ON s.cis_user_id = a.staff_user_id
         WHERE a.trip_case_id = tc.id AND a.role = 'sales' AND a.unassigned_at IS NULL
         ORDER BY a.assigned_at DESC LIMIT 1) AS sales_name
  FROM booking.trip_cases tc
 WHERE tc.id = ANY($1::uuid[])
"""


def _like(q: str | None) -> str | None:
    text = (q or "").strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{text}%" if text else None


def row_out(case: Any, ev: dict[str, Any]) -> dict[str, Any]:
    """One queue row from the close's evaluation of a case: its reasons and the open bills and invoices by number."""
    ready = not ev["reasons"] and ev["settlement"] is not None
    return {
        "id": case["id"],
        "code": case["code"],
        "end_date": case["end_date"],
        "currency": (case["currency"] or "").strip() or None,
        "reasons": list(ev["reasons"]),
        "open_bills": ev["open_bills"],
        "unbilled_bookings": ev["unbilled_bookings"],
        "open_invoices": ev["open_invoices"],
        "fx_missing": ev["fx_missing"],
        "ready": ready,
    }


def matches(row: dict[str, Any], reason: str | None) -> bool:
    """Whether a queue row passes the ``reason`` filter (None: every row; ``ready``: nothing blocks it)."""
    if reason is None:
        return True
    if reason == "ready":
        return bool(row["ready"])
    return reason in row["reasons"]


def tally(rows: list[dict[str, Any]]) -> dict[str, int]:
    """The size of every filter: ``all``, ``ready`` and each reason (a row blocked twice counts under both)."""
    return {"all": len(rows), **{key: sum(matches(row, key) for row in rows) for key in FILTERS}}


async def queue(
    conn: asyncpg.Connection, *, reason: str | None = None, q: str | None = None, limit: int = 50, offset: int = 0
) -> dict[str, Any]:
    """``GET /booking/trip-cases/close-queue``: the completed B2B trips not closed yet, with what blocks each."""
    if reason is not None and reason not in FILTERS:
        raise Invalid("unknown_reason", f"reason must be one of {', '.join(FILTERS)}")
    if not 1 <= limit <= MAX_PAGE or offset < 0:
        raise Invalid("invalid_page", f"limit is 1..{MAX_PAGE} and offset >= 0")
    # The close's own check per waiting trip (lock=False: a read, no row is locked).
    rows = [
        row_out(case, await case_close._evaluate(conn, case)) for case in await conn.fetch(CANDIDATES_SQL, _like(q))
    ]
    picked = [row for row in rows if matches(row, reason)]
    page = picked[offset : offset + limit]
    if page:
        names = {r["id"]: r for r in await conn.fetch(NAMES_SQL, [row["id"] for row in page])}
        for row in page:
            found = names.get(row["id"])
            row["agency_name"] = found["agency_name"] if found else None
            row["sales_name"] = found["sales_name"] if found else None
    return jsonable({"items": page, "total": len(picked), "limit": limit, "offset": offset, "counts": tally(rows)})
