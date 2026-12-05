"""The B2B desk header: every tile and tab badge from the lists' own queries (B2B desk UX, phase 1).

``GET /booking/b2b-desk/summary`` used to count the on-request lines only, so the "Supplier requests" and "Waiting
for suppliers" tabs had no count and no tile told staff a supplier was late. Each number here is read with the same
condition (and the same test-data filter, :mod:`app.b2b.desk_filters`) as the list it stands for, so a tile, its tab
badge and the list's length always agree:

- ``on_request`` (open, overdue, due soon): :func:`app.b2b.desk.summary` (the On request tab, state open);
- ``supplier_requests`` (open, overdue, answered, all): :func:`app.b2b.supplier_request_desk.counts` (the Supplier
  requests tab, one count per state filter); the "Supplier overdue" tile is ``overdue``;
- ``supplier_gate.waiting``: :func:`app.b2b.gate_desk.waiting_count` (the Waiting for suppliers tab, default filter);
- ``agency_bookings.awaiting_approval``: :func:`app.b2b.desk_bookings.awaiting_count` (prices below the floor);
- ``open_incidents``, ``departures_at_risk``, ``due_soon_hours``: as before (departures are not agency rows).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

import asyncpg

from app.b2b import desk, desk_bookings, gate_desk
from app.b2b import supplier_request_desk as desk_requests


async def summary(
    conn: asyncpg.Connection, *, include_test: bool = False, now: datetime | None = None
) -> dict[str, Any]:
    """The desk header's numbers (see the module docstring)."""
    out = await desk.summary(conn, now=now, include_test=include_test)
    return {
        **out,
        "supplier_requests": await desk_requests.counts(conn, include_test=include_test),
        "supplier_gate": {"waiting": await gate_desk.waiting_count(conn, include_test=include_test)},
        "agency_bookings": {"awaiting_approval": await desk_bookings.awaiting_count(conn, include_test=include_test)},
        "include_test": include_test,
    }
