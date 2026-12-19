"""Staff endpoints for hotels like DMCs (AA-1448, bk-104): AA's independent hotels per tour night and which hotel
source agencies see (``app.catalog.tour_hotels``).

- ``GET /booking/pricing/tour-hotels/{source_id}``: the tour's choice, every AA hotel night (the DMC hotel it replaces,
  whether it prices today and why not) and the agency overrides for the tour;
- ``PUT /booking/pricing/tour-hotels/{source_id}``: the tour's ``hotel_display`` (``dmc`` | ``aa`` | ``both``);
- ``PUT`` / ``DELETE /booking/pricing/tour-hotels/{source_id}/nights/{night_no}``: assign (after the fit check, 422 with
  the reason) or remove the AA hotel of one night;
- ``GET /booking/pricing/partner-hotel-display?partner_id=``, ``PUT`` and ``DELETE …/{id}``: one agency's override
  (one tour or every tour).

Reads need ``pricing.read``, writes ``pricing.write``; every write is audited, no maker-checker.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from typing import Annotated, Any, Literal

import asyncpg
from fastapi import APIRouter, Depends, Path
from pydantic import BaseModel, ConfigDict, Field

from app.auth.staff import Staff, get_pool, require
from app.catalog import tour_hotels

router = APIRouter(prefix="/booking/pricing", tags=["pricing"])

CanPrice = Annotated[Staff, Depends(require("pricing.read"))]
CanWritePricing = Annotated[Staff, Depends(require("pricing.write"))]
Pool = Annotated[asyncpg.Pool, Depends(get_pool)]
SourceId = Annotated[str, Path(min_length=1, max_length=128)]
NightNo = Annotated[int, Path(ge=1, le=tour_hotels.NIGHT_MAX)]
Mode = Literal["dmc", "aa", "both"]
PARTNER_NOT_FOUND: dict[int | str, dict[str, Any]] = {
    404: {"description": "partner_not_found: no B2B partner with this id"}
}


def _today() -> date:
    return datetime.now(UTC).date()


class TourHotelDisplaySet(BaseModel):
    """AA-1448: one tour's choice of the hotels agencies see."""

    model_config = ConfigDict(extra="forbid")

    hotel_display: Mode


class NightHotelSet(BaseModel):
    """AA-1448: the independent hotel of one night and the room type that prices it."""

    model_config = ConfigDict(extra="forbid")

    hotel_id: uuid.UUID
    room_type_id: uuid.UUID
    note: str | None = Field(default=None, max_length=tour_hotels.NOTE_MAX)


class PartnerHotelSet(BaseModel):
    """AA-1448: one agency's override for one tour (``source_id``) or every tour (none)."""

    model_config = ConfigDict(extra="forbid")

    partner_id: uuid.UUID
    source_id: str | None = Field(default=None, min_length=1, max_length=128)
    hotel_display: Mode
    note: str | None = Field(default=None, max_length=tour_hotels.NOTE_MAX)


@router.get("/tour-hotels/{source_id}")
async def get_tour_hotels(source_id: SourceId, _: CanPrice, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return await tour_hotels.view(conn, source_id, _today())


@router.put("/tour-hotels/{source_id}")
async def set_tour_hotel_display(
    source_id: SourceId, body: TourHotelDisplaySet, staff: CanWritePricing, pool: Pool
) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        return await tour_hotels.set_display(conn, staff, source_id, body.hotel_display, _today())


@router.put("/tour-hotels/{source_id}/nights/{night_no}")
async def assign_night_hotel(
    source_id: SourceId, night_no: NightNo, body: NightHotelSet, staff: CanWritePricing, pool: Pool
) -> dict[str, Any]:
    """422 with the reason when the hotel does not fit the night (``app.catalog.tour_hotels`` module doc)."""
    data = {"hotel_id": str(body.hotel_id), "room_type_id": str(body.room_type_id), "note": body.note}
    async with pool.acquire() as conn, conn.transaction():
        return await tour_hotels.assign(conn, staff, source_id, night_no, data, _today())


@router.delete("/tour-hotels/{source_id}/nights/{night_no}")
async def unassign_night_hotel(
    source_id: SourceId, night_no: NightNo, staff: CanWritePricing, pool: Pool
) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        return await tour_hotels.unassign(conn, staff, source_id, night_no, _today())


@router.get("/partner-hotel-display", responses=PARTNER_NOT_FOUND)
async def list_partner_hotel_display(partner_id: uuid.UUID, _: CanPrice, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return {"items": await tour_hotels.list_overrides(conn, str(partner_id))}


@router.put("/partner-hotel-display")
async def set_partner_hotel_display(body: PartnerHotelSet, staff: CanWritePricing, pool: Pool) -> dict[str, Any]:
    data = body.model_dump()
    data["partner_id"] = str(body.partner_id)
    async with pool.acquire() as conn, conn.transaction():
        return await tour_hotels.set_override(conn, staff, data)


@router.delete("/partner-hotel-display/{override_id}")
async def remove_partner_hotel_display(override_id: uuid.UUID, staff: CanWritePricing, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        return await tour_hotels.remove_override(conn, staff, str(override_id))
