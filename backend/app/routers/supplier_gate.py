"""Holds waiting for their suppliers on the B2B desk (AA-1358): ``/booking/b2b-desk/supplier-gate``.

AA confirms an agency booking only once every supplier of it confirmed (Jira PR-33 step 3 to 4,
:mod:`app.b2b.confirm_gate`). Staff see which live holds wait and why (:mod:`app.b2b.gate_desk`):

- ``GET /supplier-gate?blocked=true|false`` (``b2b_desk.read``): live holds with a line that needs a supplier's yes,
  each line's basis (contract, supplier, departure, unaskable), state and the supplier requests behind it. Labels
  (S303 polish): each line's ``title`` (the CIS tour title, "hotel · room type" or the service title, as the trip
  case shows it), ``service_date``, ``nights`` (rooms, services) or ``days`` (a tour), and the hold's ``title`` (its
  first tour line's, else its first line's), ``start_date`` and ``end_date``. ``line_ref`` and ``proposal_ref`` stay
  the agency's own keys (a CRM id), for a secondary reference only.
  ``time_zone`` (AA-1355, S307 finding): the ops time zone (setting ``b2b_ops_timezone``) the desk shows the hold
  ends in, labelled, so every staff member reads the same clock.
- ``POST /supplier-gate/{hold_id}/ask`` (``b2b_desk.write``): ask the suppliers of a hold whose quote never asked.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Annotated, Any, Literal

import asyncpg
from fastapi import APIRouter, Depends, Path, Query
from pydantic import BaseModel, ConfigDict, Field

from app.auth.staff import Staff, get_pool, require
from app.b2b import gate_desk
from app.ops import lifecycle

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
    # AA-1355 (ADR 0024 decision 12): a new-net request's DMC price hold, counted from its answer (null otherwise).
    price_hold: Literal["held", "lapsed", "not_stated"] | None = None
    price_hold_until: datetime | None = None


class GateLine(Strict):
    line_ref: str
    title: str | None = Field(description="What the line is: the tour title, 'hotel · room type' or the service title")
    service_date: date | None
    nights: int | None = Field(description="Nights of a room or service line; null for a tour")
    days: int | None = Field(description="Days a tour line covers (the catalog duration); null for other lines")
    basis: Literal["contract", "supplier", "departure", "unaskable"]
    supplier_state: Literal["waiting", "confirmed", "price_changed", "declined", "not_requested"] | None
    due_at: datetime | None
    blocking: bool
    price_hold_lapsed: bool = Field(
        default=False, description="A DMC price hold for a new net lapsed: withdraw the request and ask it again"
    )
    requests: list[GateRequest]


class GateFinalQuote(Strict):
    """AA-1359: the hold's quote priced again from its suppliers' confirmed nets (staff only: both totals)."""

    status: Literal["applied"]
    direction: Literal["lower", "higher", "unchanged"]
    currency: str
    provisional_total: str
    final_total: str
    # AA-1355 (bk-089): the hold kept at this price, and which rule set it (agency, hold, dmc, departure).
    hold_kept_until: datetime | None = None
    hold_kept_by: Literal["agency", "hold", "dmc", "departure"] | None = None
    dmc_not_stated: int | None = Field(default=None, description="New-net requests whose DMC stated no price hold")


class GateHold(Strict):
    hold_id: str
    quote_id: str
    partner_id: str
    agency_name: str | None
    proposal_ref: str
    title: str | None = Field(description="The hold's first tour line title, else its first line title")
    start_date: date | None
    end_date: date | None = Field(description="The trip's last day (tour days, room nights)")
    expires_at: datetime
    placed_at: datetime | None = Field(default=None, description="When the agency placed the hold")
    ready: bool = Field(description="Every supplier said yes")
    lines: list[GateLine]
    final_quote: GateFinalQuote | None = None


class GateList(Strict):
    items: list[GateHold]
    # AA-1355 (S307 finding): the ops time zone the desk shows the hold ends in (setting b2b_ops_timezone).
    time_zone: str | None = None


@router.get("", response_model=GateList)
async def list_gate(
    _: CanRead,
    pool: Pool,
    blocked: bool = True,
    limit: Annotated[int, Query(ge=1, le=gate_desk.MAX_HOLDS)] = 50,
    include_test: bool = False,
) -> dict[str, Any]:
    async with pool.acquire() as conn:
        out = await gate_desk.list_holds(conn, blocked=blocked, limit=limit, include_test=include_test)
        return {**out, "time_zone": await lifecycle.ops_timezone(conn)}


@router.post("/{hold_id}/ask", response_model=GateHold)
async def ask_suppliers(hold_id: Annotated[uuid.UUID, Path()], staff: CanWrite, pool: Pool) -> dict[str, Any]:
    return await gate_desk.ask_for_hold(pool, staff, str(hold_id))
