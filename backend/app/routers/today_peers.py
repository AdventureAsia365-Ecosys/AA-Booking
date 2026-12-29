"""``GET /booking/today/peers`` — what waits for the signed-in person in the other apps, for Booking Today (AA-1390,
root ADR 0025 decision 6.2; :mod:`app.workqueue_peers`).

Any signed-in staff member, no parameters: the owning app decides what this person may count, from the person's own
token. Always 200 with one entry per peer and its state; a peer that does not answer is a state, never an error of this
route and never a 0. ``Cache-Control: no-store``. Called by the staff admin's own proxy, never by another app.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response

from app import workqueue_settings
from app.auth.staff import Staff, current_staff, get_pool
from app.workqueue_peers import PeersOut

router = APIRouter(prefix="/booking/today", tags=["workqueue"])


@router.get("/peers", summary="Open-item counts of the signed-in person in the other apps (counts only)")
async def today_peers(
    request: Request, response: Response, staff: Annotated[Staff, Depends(current_staff)]
) -> PeersOut:
    response.headers["Cache-Control"] = "no-store"
    values = await workqueue_settings.read(await get_pool(request))
    # Set by current_staff from the token it verified; absent (nothing is sent) whenever that did not happen.
    session = getattr(request.state, "workforce", None)
    return await request.app.state.workqueue_relay.fetch_peers(session, staff, values)
