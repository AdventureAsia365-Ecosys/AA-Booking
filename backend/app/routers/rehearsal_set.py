"""``/booking/rehearsal-set`` — the pilot rehearsal set (AA-1471; :mod:`app.rehearsal_set`).

- ``GET``: the trip plans of the set, what still blocks the E2E pricing maker on each, and the cap in force.
- ``PUT``: replaces the whole set with a reason, audited, at once. 422 over the cap (``rehearsal_set_max``) or for an
  unknown plan; adding plans outside Dev is 403.

Both need ``staff.admin`` (admin only): the pricing maker and checker never choose the plans they may price.
"""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app import rehearsal_set
from app.auth.staff import Staff, get_pool, require

router = APIRouter(prefix="/booking/rehearsal-set", tags=["staff"])

Admin = Annotated[Staff, Depends(require("staff.admin"))]
# technical-constant: the shape bound of the stored row (bk-106 CHECK); the cap in force is rehearsal_set_max
STORED_MAX = 100


class RehearsalSetIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plan_ids: list[uuid.UUID] = Field(max_length=STORED_MAX)
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=10, max_length=300)]


@router.get("", summary="Pilot rehearsal set: the trip plans the E2E pricing maker may price (admin)")
async def get_rehearsal_set(request: Request, _: Admin) -> dict[str, Any]:
    pool = await get_pool(request)
    async with pool.acquire() as conn:
        return await rehearsal_set.details(conn)


@router.put("", summary="Pilot rehearsal set: replace the trip plans of the set (admin, audited, at once)")
async def put_rehearsal_set(request: Request, body: RehearsalSetIn, staff: Admin) -> dict[str, Any]:
    pool = await get_pool(request)
    async with pool.acquire() as conn, conn.transaction():
        return await rehearsal_set.write(
            conn, actor_ref=staff.cis_user_id, plan_ids=[str(p) for p in body.plan_ids], reason=body.reason
        )
