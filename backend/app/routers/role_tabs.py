"""``/booking/role-tabs`` — which staff admin tabs each standard role sees (AA-1432; :mod:`app.role_tabs`).

- ``GET``: the known tabs, the tabs of the two edited standard roles (B2B desk = ``sales``, Product & operations =
  ``contracting``), when they changed. Capability ``staff.admin`` (admin only).
- ``PUT``: the full tab list of one or both edited roles, one administrator action that applies at once in this task
  (another task within :data:`app.role_tabs.CACHE_S` seconds), with its ``booking.audit_logs`` row. A non-admin (any
  other built-in role, a custom role, a preview, view-as or E2E session) gets 403 before anything is read; an unknown
  role or tab is 422. Admin always sees every tab and is not edited.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from app import role_tabs as rt
from app.auth.staff import Staff, get_pool, require

router = APIRouter(prefix="/booking/role-tabs", tags=["staff"])

Admin = Annotated[Staff, Depends(require("staff.admin"))]


class RoleTabsIn(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    roles: dict[str, list[Annotated[str, Field(max_length=80)]]] = Field(min_length=1, max_length=len(rt.EDITED_ROLES))


@router.get("", summary="Tabs per role: the staff admin tabs each standard role sees (admin)")
async def get_role_tabs(request: Request, staff: Admin) -> dict[str, Any]:
    pool = await get_pool(request)
    return await rt.details(pool)


@router.put("", summary="Tabs per role: set the tabs of a standard role (admin, audited, at once)")
async def put_role_tabs(request: Request, body: RoleTabsIn, staff: Admin) -> dict[str, Any]:
    try:
        change = rt.check(body.roles)
    except rt.UnknownTab as exc:
        raise HTTPException(status_code=422, detail="unknown_role_or_tab") from exc
    pool = await get_pool(request)
    try:
        return await rt.write(pool, actor_ref=staff.cis_user_id, change=change)
    except rt.NotConfigured as exc:
        raise HTTPException(status_code=503, detail="role_tabs_unavailable") from exc
