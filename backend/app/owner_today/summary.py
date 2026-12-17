"""AA-1394 — ``GET /booking/today/owner``: the business-owner part of the Booking Today page.

``viewer`` (:mod:`.access`) is ``business_owner``, ``preview`` (the tech lead checking her page) or null. Null answers
only ``{contract, viewer: null, as_of}``: the page then draws the ordinary Today and nothing else is read. Otherwise:

- ``decide``: the "Only you decide" queues (:mod:`.decide`), each by capability;
- ``funnel``, ``sellable``, ``pilots``: the business parts (:mod:`.business`), each null without its capability.

Money this month is drawn by the page from ``GET /booking/finance/profit/cases`` (the Costs & profit page's own read,
with the costed-only flag) and is not repeated here. A preview reads
every part as the business owner would (:func:`.access.reader`). Read-only, no cache: loaded on open and on Refresh.
"""

from __future__ import annotations

from typing import Any

import asyncpg

from app import my_work_open_items as open_items
from app.auth.staff import Staff
from app.owner_today import access, business, decide

CONTRACT = "owner_today.v1"


async def summary(conn: asyncpg.Connection, staff: Staff, *, preview: bool = False) -> dict[str, Any]:
    at = await open_items.clock(conn)
    who, reader = await access.reader(conn, staff, preview=preview)
    out: dict[str, Any] = {"contract": CONTRACT, "viewer": who, "as_of": open_items.as_of(at)}
    if who is None:
        return out
    first, last = business.month_of(at.today)
    return {
        **out,
        "month": {"from": first.isoformat(), "to": last.isoformat()},
        "decide": await decide.band(conn, reader),
        "funnel": await business.funnel(conn, reader, at.today),
        "sellable": await business.sellable(conn, reader),
        "pilots": await business.pilots(conn, reader),
    }
