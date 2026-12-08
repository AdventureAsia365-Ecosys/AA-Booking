"""``/booking/workqueue-settings`` — the switch and the limits of the cross-app open-item counts (AA-1389, root ADR 0025
6.7, threat T17; bk-093; :mod:`app.workqueue_settings`).

- ``GET``: the values in force, when they changed, the bounds. Capability ``workqueue.approve`` (admin only).
- ``PUT``: new values, one administrator action that applies at once in this task (another task within
  :data:`app.workqueue_settings.CACHE_S` seconds), with its ``booking.audit_logs`` row. Turning the edge off needs no
  second approver and no effective date; a non-admin (any other built-in role, a custom role, a preview, view-as or
  E2E session) gets 403 before anything is read. Out-of-range numbers are 422; the reader clamps anything stored.

Outside the staff workqueue class (``/booking/workqueue/v1``): this is an ordinary staff route on the staff verifier.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from app import workqueue_settings as ws
from app.auth.staff import Staff, get_pool, require

router = APIRouter(prefix="/booking/workqueue-settings", tags=["workqueue"])

CanChange = Annotated[Staff, Depends(require("workqueue.approve"))]


class WorkqueueSettingsIn(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    serve_enabled: bool
    serve_per_minute: int = Field(ge=ws.PERSON_BOUNDS[0], le=ws.PERSON_BOUNDS[1])
    serve_per_client_per_minute: int = Field(ge=ws.CLIENT_BOUNDS[0], le=ws.CLIENT_BOUNDS[1])


@router.get("", summary="Cross-app counts: the serve switch and limits in force (admin)")
async def get_workqueue_settings(request: Request, staff: CanChange) -> dict[str, Any]:
    pool = await get_pool(request)
    return await ws.details(pool)


@router.put("", summary="Cross-app counts: change the serve switch or limits (admin, audited, at once)")
async def put_workqueue_settings(request: Request, body: WorkqueueSettingsIn, staff: CanChange) -> dict[str, Any]:
    pool = await get_pool(request)
    values = ws.Values(
        serve_enabled=body.serve_enabled,
        serve_per_minute=body.serve_per_minute,
        serve_per_client_per_minute=body.serve_per_client_per_minute,
    )
    try:
        return await ws.write(pool, actor_ref=staff.cis_user_id, values=values)
    except ws.NotConfigured as exc:
        raise HTTPException(status_code=503, detail="workqueue_settings_unavailable") from exc
