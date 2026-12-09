"""The lists behind the business owner's B2B funnel on the B2B desk (AA-1394): ``/booking/b2b-desk/quotes|holds``.

- ``GET /quotes`` and ``GET /holds`` (``b2b_desk.read``; ``from`` / ``to`` days, inclusive; ``include_test``; paged):
  the agency quotes priced and the holds placed in a period, newest first, with the list total
  (:mod:`app.b2b.funnel_lists`). The Today funnel counts with the same condition, so a number equals the list it opens.
"""

from __future__ import annotations

from datetime import date
from typing import Annotated, Any, Literal

import asyncpg
from fastapi import APIRouter, Depends, Query

from app.auth.staff import Staff, get_pool, require
from app.b2b import funnel_lists
from app.errors import Invalid

router = APIRouter(prefix="/booking/b2b-desk", tags=["b2b"])

Pool = Annotated[asyncpg.Pool, Depends(get_pool)]
CanRead = Annotated[Staff, Depends(require("b2b_desk.read"))]
From = Annotated[date | None, Query(alias="from")]
To = Annotated[date | None, Query(alias="to")]
Limit = Annotated[int, Query(ge=1, le=funnel_lists.MAX_PAGE)]
Offset = Annotated[int, Query(ge=0)]


async def _page(
    what: Literal["quotes", "holds"],
    pool: asyncpg.Pool,
    start: date | None,
    end: date | None,
    include_test: bool,
    limit: int,
    offset: int,
) -> dict[str, Any]:
    if start and end and end < start:
        raise Invalid("invalid_period", "to is on or after from")
    async with pool.acquire() as conn:
        return await funnel_lists.page(
            conn, what, start=start, end=end, include_test=include_test, limit=limit, offset=offset
        )


@router.get("/quotes")
async def get_funnel_quotes(
    _: CanRead,
    pool: Pool,
    start: From = None,
    end: To = None,
    include_test: bool = False,
    limit: Limit = 50,
    offset: Offset = 0,
) -> dict[str, Any]:
    """AA-1394: the agency quotes priced in the period (``from`` / ``to`` days, inclusive), newest first."""
    return await _page("quotes", pool, start, end, include_test, limit, offset)


@router.get("/holds")
async def get_funnel_holds(
    _: CanRead,
    pool: Pool,
    start: From = None,
    end: To = None,
    include_test: bool = False,
    limit: Limit = 50,
    offset: Offset = 0,
) -> dict[str, Any]:
    """AA-1394: the holds agencies placed in the period (``from`` / ``to`` days, inclusive), newest first."""
    return await _page("holds", pool, start, end, include_test, limit, offset)
