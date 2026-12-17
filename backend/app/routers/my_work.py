"""Staff My work band (AA-1159, ``app.my_work``).

- ``GET /my-work/summary``: one tile per work queue the caller's capabilities allow (count, oldest / earliest due, the
  target list's filter). Any staff role holding at least one tile capability; none is 403 ``forbidden``. Read-only, so a
  preview or E2E session reads it with its capped permissions. AA-1318: every tile carries the ``open_items.v1`` fields
  (band, severity, late, due_today, due_at, counts_toward_total); ``?items=N`` (0-5) adds the first named items.
  AA-1394: ``?preview=true`` from a holder of the platform owner marker answers the business owner's queues (the list
  under the band of ``/today?view=owner``); from anyone else it changes nothing.
- ``GET /my-work/price-setup`` (AA-1190): the price setup progress card, the trip plans per next step of the price
  workbench. ``price_version.write`` with ``pricing.read``; others 403 ``forbidden``. Loaded on its own, so the tiles
  never wait for the workbench build.
"""

from __future__ import annotations

from typing import Annotated, Any

import asyncpg
from fastapi import APIRouter, Depends, Query

from app import my_work
from app import my_work_open_items as open_items
from app.auth.staff import Staff, current_staff, get_pool
from app.owner_today import access

router = APIRouter(prefix="/booking", tags=["my-work"])

Pool = Annotated[asyncpg.Pool, Depends(get_pool)]
Caller = Annotated[Staff, Depends(current_staff)]


@router.get("/my-work/summary")
async def my_work_summary(
    staff: Caller,
    pool: Pool,
    items: Annotated[
        int, Query(ge=0, le=open_items.MAX_ITEMS, description="named items per queue (Today page; 0 = counts only)")
    ] = 0,
    preview: Annotated[
        bool, Query(description="the tech lead's preview of the business owner's Today: her queues instead of yours")
    ] = False,
) -> dict[str, Any]:
    my_work.require_any(staff)
    async with pool.acquire() as conn:
        if not preview:
            return await my_work.summary(conn, staff, items=items, reader=staff)
        # whose queues these are: the page shows none under the business owner's name when they are the caller's own
        who, reader = await access.reader(conn, staff, preview=True)
        return {**await my_work.summary(conn, staff, items=items, reader=reader), "viewer": who}


@router.get("/my-work/price-setup")
async def my_work_price_setup(staff: Caller, pool: Pool) -> dict[str, Any]:
    my_work.require_price_setup(staff)
    async with pool.acquire() as conn:
        return await my_work.price_setup(conn, staff)
