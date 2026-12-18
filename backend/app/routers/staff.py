"""Staff profile endpoints (AA-680, Booking side): who am I, preferences, the picker directory, detail and
admin activation / roles."""

from __future__ import annotations

from typing import Annotated, Any

import asyncpg
from fastapi import APIRouter, Depends, Path, Query
from pydantic import BaseModel, ConfigDict, Field

from app import role_tabs
from app.auth import admin, self_approval
from app.auth.staff import Staff, current_staff, get_pool, require

router = APIRouter(prefix="/booking", tags=["staff"])

Pool = Annotated[asyncpg.Pool, Depends(get_pool)]
Admin = Annotated[Staff, Depends(require("staff.admin"))]
Me = Annotated[Staff, Depends(current_staff)]
CanPick = Annotated[Staff, Depends(require("staff.directory"))]
StaffId = Annotated[str, Path(min_length=1, max_length=128)]


class StaffPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    active: bool | None = None
    role: str | None = Field(default=None, max_length=40)
    # AA-996: why a profile is deactivated (required then: 422 reason_required) or re-activated (optional); stored in
    # the audit row only, never on the profile.
    reason: str | None = Field(default=None, max_length=500)


class Preferences(BaseModel):
    model_config = ConfigDict(extra="forbid")

    notify: dict[str, bool] = Field(default_factory=dict, description="notification type -> on/off")


@router.get("/staff/me")
async def me(staff: Me, pool: Pool) -> dict[str, Any]:
    # preview_viewer (AA-911 D-1): this session came from the Preview-only client and is read-only.
    # role_label (AA-1155 T5): the custom role's label for a booking-custom holder (null for a built-in role, which the
    # staff admin names itself); the pages follow ``permissions``, never the role name (root spec R4.5).
    # view_as / read_only (AA-1157): the owner's read-only view as a lower role (role, label and permissions are then
    # the target's); read_only is true in a view and in a Preview session.
    # tabs (AA-1432): the staff admin tabs this role sees (Admin > Roles > Tabs per role), null = every tab its
    # capabilities open (admin, a role not in the matrix). In a view as a lower role it is the target role's list.
    return {
        **staff.public(),
        "permissions": staff.permissions,
        "preview_viewer": staff.preview,
        "role_label": staff.role_label,
        "view_as": staff.view_as.public() if staff.view_as is not None else None,
        "read_only": staff.preview or staff.view_as is not None,
        "tabs": await role_tabs.tabs_for(pool, staff.role),
    }


@router.get("/staff/me/self-approval")
async def my_self_approval(staff: Me, pool: Pool) -> dict[str, Any]:
    """AA-1158: whether the caller is the business owner and which self-approvals the policy switches allow now, so
    the pages show the self-approval paths. Display only: every write checks it again server-side
    (:mod:`app.auth.self_approval`). Kept off ``/staff/me`` so a sign-in never reads the CIS view."""
    async with pool.acquire() as conn:
        owner = await self_approval.is_business_owner(conn, staff)
        approve = owner and await self_approval.switch_on(conn, self_approval.APPROVE)
        payout = owner and await self_approval.switch_on(conn, self_approval.PAYOUT)
    return {"is_business_owner": owner, "approve": approve, "payout": payout}


@router.get("/staff/me/preferences")
async def get_preferences(staff: Me, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return await admin.get_preferences(conn, staff)


@router.put("/staff/me/preferences")
async def put_preferences(body: Preferences, staff: Me, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        return await admin.set_preferences(conn, staff, body.notify)


@router.get("/staff/directory")
async def staff_directory(
    _: CanPick,
    pool: Pool,
    role: Annotated[str | None, Query(max_length=40)] = None,
) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return {"items": await admin.directory(conn, role=role)}


@router.get("/staff")
async def list_staff(
    _: Admin,
    pool: Pool,
    active: Annotated[bool | None, Query()] = None,
) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return {"items": await admin.list_staff(conn, active=active)}


@router.get("/staff/{cis_user_id}")
async def get_staff(cis_user_id: StaffId, staff: Me, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return await admin.staff_detail(conn, staff, cis_user_id)


@router.patch("/staff/{cis_user_id}")
async def patch_staff(
    body: StaffPatch,
    cis_user_id: StaffId,
    staff: Admin,
    pool: Pool,
) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        return await admin.update_staff(
            conn, staff, cis_user_id, active=body.active, role=body.role, reason=body.reason
        )
