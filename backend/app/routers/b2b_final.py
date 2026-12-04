"""``POST /booking/b2b/v1/holds/{hold_id}/final-quote/accept`` and ``/decline`` (AA-1359, contract 1.18, bk-083).

When AA's suppliers confirmed a held quote at a higher net, Booking's final quote waits for the agency
(:mod:`app.b2b.final_quote`): it accepts it with the final hash (the hold then holds the final quote) or declines it
(the hold is released at no charge). Scope ``hold``. Split out of :mod:`app.routers.b2b` (file size limit).
"""

from __future__ import annotations

from fastapi import APIRouter

from app.b2b import final_quote, holds
from app.b2b.errors import PREFIX
from app.routers.b2b import CanHold, Hold, HoldId, _caller
from app.routers.b2b_types import AcceptFinalRequest

router = APIRouter(prefix=PREFIX, tags=["b2b"])


@router.post("/holds/{hold_id}/final-quote/accept", response_model=Hold)
async def accept_final_quote(hold_id: HoldId, body: AcceptFinalRequest, ctx: CanHold) -> dict:
    """1.18 (AA-1359): the agency accepts AA's higher final price; the hold then books at it."""
    caller = _caller(ctx)
    accepted = await final_quote.accept(ctx.pool, caller, hold_id, price_hash=body.price_hash)
    return await holds.get_hold(ctx.pool, caller, accepted)


@router.post("/holds/{hold_id}/final-quote/decline", response_model=Hold)
async def decline_final_quote(hold_id: HoldId, ctx: CanHold) -> dict:
    """1.18 (AA-1359): the agency declines AA's higher final price; the hold is released at no charge."""
    caller = _caller(ctx)
    declined = await final_quote.decline(ctx.pool, caller, hold_id)
    return await holds.get_hold(ctx.pool, caller, declined)
