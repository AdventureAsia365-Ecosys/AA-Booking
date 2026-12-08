"""The business-owner Today (AA-1394, root ADR 0025 decision 5 and Note S308; :mod:`app.owner_today`).

- ``GET /booking/today/owner``: any staff member may ask. The CIS ``is_business_owner`` marker (read server side,
  uncached, fail closed) decides whether anything but ``{contract, viewer: null, as_of}`` comes back;
  ``?preview=true`` lets the tech lead (the platform owner marker ``is_owner``) read the same page. Every part needs
  its own capability on top. Read-only, so a view-as or Preview session reads it too (both get ``viewer: null``).
"""

from __future__ import annotations

from typing import Annotated, Any

import asyncpg
from fastapi import APIRouter, Depends, Query

from app.auth.staff import Staff, current_staff, get_pool
from app.owner_today import summary

router = APIRouter(prefix="/booking", tags=["my-work"])

Pool = Annotated[asyncpg.Pool, Depends(get_pool)]
Caller = Annotated[Staff, Depends(current_staff)]


@router.get("/today/owner")
async def owner_today(
    staff: Caller,
    pool: Pool,
    preview: Annotated[bool, Query(description="the tech lead's preview of the business owner's Today")] = False,
) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return await summary.summary(conn, staff, preview=preview)
