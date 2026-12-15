"""Staff B2B desk: changes after AA confirmed an agency booking (``/booking/b2b-desk``, beside ``b2b_desk.py``).

- ``POST /bookings/{ref}/amendments`` (``b2b_desk.book``, ``?dry_run``): new start date and/or party for a confirmed
  booking; prices it again and asks its suppliers (``app.b2b.booking_amend``). ``GET /bookings/{ref}/amendments``
  (``b2b_desk.read``): the booking's amendments, the waiting one with each line's supplier state.
- ``POST /bookings/{ref}/amendments/{code}/apply`` / ``…/withdraw`` (``b2b_desk.book``): every supplier said yes, the
  booking holds the new final quote and moves; or the amendment ends and the booking stays as it was.
- ``GET /supplier-requests/{ref}/alternatives`` (``b2b_desk.read``) and ``POST …/alternatives/offer``
  (``b2b_desk.write``): same-class alternatives after a supplier declined, and the text staff send the agency
  (``app.b2b.alternatives``). Nets only with ``pricing.read``.
- AA-1416: ``POST /bookings/{ref}/supplier-cancels/{id}/confirm`` (``b2b_desk.read`` route gate; the service needs
  ``ops.write`` and ``pricing.read``): a DMC confirmed the cancel of an agency-cancelled booking, with its fee
  (``app.b2b.supplier_cancels``); the cancellation read in ``b2b_desk.py`` lists the DMCs.
"""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Annotated, Any, Literal

import asyncpg
from fastapi import APIRouter, Depends, Path
from pydantic import BaseModel, ConfigDict, Field

from app.auth.staff import Staff, get_pool, require
from app.b2b import alternatives, amendments, booking_amend, supplier_cancels

router = APIRouter(prefix="/booking/b2b-desk", tags=["b2b"])

Pool = Annotated[asyncpg.Pool, Depends(get_pool)]
CanRead = Annotated[Staff, Depends(require("b2b_desk.read"))]
CanWrite = Annotated[Staff, Depends(require("b2b_desk.write"))]
CanBook = Annotated[Staff, Depends(require("b2b_desk.book"))]
BookingRef = Annotated[str, Path(min_length=1, max_length=64, description="trip case id or code")]
AmendmentCode = Annotated[str, Path(pattern=r"^AM-[0-9]{6,}$", max_length=24)]
RequestRef = Annotated[str, Path(min_length=1, max_length=64, description="supplier request id or code")]


class PartyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    adult: int = Field(ge=1, le=60)
    child: int = Field(default=0, ge=0, le=60)
    infant: int = Field(default=0, ge=0, le=20)


class AmendIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_date: date | None = None
    party: PartyIn | None = None
    reason_code: Literal["client_request", "agency_request", "other"]
    note: str | None = Field(default=None, max_length=booking_amend.NOTE_MAX)
    child_ages: list[Annotated[int, Field(ge=0, le=17)]] | None = Field(
        default=None,
        max_length=60,
        description="one age per child of the new party; needed when a hotel of the booking priced children by age",
    )


class OfferIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    component_ids: list[Annotated[str, Field(min_length=4, max_length=64)]] = Field(
        min_length=1, max_length=alternatives.MAX_OFFERED
    )


@router.post("/bookings/{ref}/amendments")
async def request_amendment(
    body: AmendIn, ref: BookingRef, staff: CanBook, pool: Pool, dry_run: bool = False
) -> dict[str, Any]:
    """Ask for new dates and/or a new party: the booking is priced again and its suppliers asked (``dry_run``: the
    price only, nothing kept, nobody asked)."""
    party = booking_amend.Party(body.party.adult, body.party.child, body.party.infant) if body.party else None
    return await booking_amend.request_amendment(
        pool,
        staff,
        ref,
        start_date=body.start_date,
        party=party,
        reason_code=body.reason_code,
        note=body.note,
        child_ages=tuple(body.child_ages) if body.child_ages else None,
        dry_run=dry_run,
    )


@router.get("/bookings/{ref}/amendments")
async def list_amendments(ref: BookingRef, staff: CanRead, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return await booking_amend.list_amendments(conn, staff, ref)


@router.post("/bookings/{ref}/amendments/{code}/apply")
async def apply_amendment(ref: BookingRef, code: AmendmentCode, staff: CanBook, pool: Pool) -> dict[str, Any]:
    """Every supplier of the amendment said yes: the booking holds its final quote and moves to the new dates."""
    return await booking_amend.apply_amendment(pool, staff, ref, code)


@router.post("/bookings/{ref}/amendments/{code}/withdraw")
async def withdraw_amendment(ref: BookingRef, code: AmendmentCode, staff: CanBook, pool: Pool) -> dict[str, Any]:
    return await booking_amend.withdraw_amendment(pool, staff, ref, code)


@router.get("/supplier-requests/{ref}/alternatives")
async def list_alternatives(ref: RequestRef, staff: CanRead, pool: Pool) -> dict[str, Any]:
    """Same-class alternatives of each item of a declined supplier request."""
    async with pool.acquire() as conn:
        return await alternatives.alternatives(conn, staff, ref)


@router.post("/supplier-requests/{ref}/alternatives/offer")
async def offer_alternatives(body: OfferIn, ref: RequestRef, staff: CanWrite, pool: Pool) -> dict[str, Any]:
    """Record the alternatives offered to the agency and answer the text to send it."""
    async with pool.acquire() as conn, conn.transaction():
        return await alternatives.offer(conn, staff, ref, body.component_ids)


class SupplierCancelConfirmIn(BaseModel):
    """AA-1416: the fee the DMC confirmed for the cancel (0 = none), in the currency it charges."""

    model_config = ConfigDict(extra="forbid")

    fee: Decimal = Field(ge=0, max_digits=16, decimal_places=2)
    currency: str = Field(pattern=r"^[A-Z]{3}$")


@router.post("/bookings/{ref}/supplier-cancels/{cancel_id}/confirm")
async def confirm_supplier_cancel(
    body: SupplierCancelConfirmIn, ref: BookingRef, cancel_id: uuid.UUID, staff: CanRead, pool: Pool
) -> dict[str, Any]:
    """Record a DMC's confirmation of an agency cancel with its fee (``ops.write`` and ``pricing.read``)."""
    async with pool.acquire() as conn, conn.transaction():
        booking = await amendments.staff_booking(conn, ref)
        return await supplier_cancels.confirm(
            conn, staff, case_id=booking["trip_case_id"], request_id=str(cancel_id), fee=body.fee,
            currency=body.currency,
        )  # fmt: skip
