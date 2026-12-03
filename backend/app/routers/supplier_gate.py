"""Holds waiting for their suppliers on the B2B desk (AA-1358): ``/booking/b2b-desk/supplier-gate``.

AA confirms an agency booking only once every supplier of it confirmed (Jira PR-33 step 3 to 4,
:mod:`app.b2b.confirm_gate`). Staff see which live holds wait and why (:mod:`app.b2b.gate_desk`):

- ``GET /supplier-gate?blocked=true|false`` (``b2b_desk.read``): live holds with a line that needs a supplier's yes,
  each line's basis (contract, supplier, departure, unaskable), state and the supplier requests behind it.
- ``POST /supplier-gate/{hold_id}/ask`` (``b2b_desk.write``): ask the suppliers of a hold whose quote never asked.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

import asyncpg
from fastapi import APIRouter, Depends, Path, Query
from pydantic import BaseModel, ConfigDict

from app.auth.staff import Staff, get_pool, require
from app.b2b import gate_desk

router = APIRouter(prefix="/booking/b2b-desk/supplier-gate", tags=["b2b"])

Pool = Annotated[asyncpg.Pool, Depends(get_pool)]
CanRead = Annotated[Staff, Depends(require("b2b_desk.read"))]
CanWrite = Annotated[Staff, Depends(require("b2b_desk.write"))]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class GateRequest(Strict):
    code: str
    status: Literal["open", "confirmed", "confirmed_new_net", "declined", "cancelled"]
    due_at: datetime
    supplier_name: str


class GateLine(Strict):
    line_ref: str
    basis: Literal["contract", "supplier", "departure", "unaskable"]
    supplier_state: Literal["waiting", "confirmed", "price_changed", "declined", "not_requested"] | None
    due_at: datetime | None
    blocking: bool
    requests: list[GateRequest]


class GateHold(Strict):
    hold_id: str
    quote_id: str
    partner_id: str
    agency_name: str | None
    proposal_ref: str
    expires_at: datetime
    ready: bool
    lines: list[GateLine]


class GateList(Strict):
    items: list[GateHold]


@router.get("", response_model=GateList)
async def list_gate(
    _: CanRead,
    pool: Pool,
    blocked: bool = True,
    limit: Annotated[int, Query(ge=1, le=gate_desk.MAX_HOLDS)] = 50,
) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return await gate_desk.list_holds(conn, blocked=blocked, limit=limit)


@router.post("/{hold_id}/ask", response_model=GateHold)
async def ask_suppliers(hold_id: Annotated[uuid.UUID, Path()], staff: CanWrite, pool: Pool) -> dict[str, Any]:
    return await gate_desk.ask_for_hold(pool, staff, str(hold_id))
