"""Staff supplier bookings and operations documents (bk-026; AA-682 slice S1, ``app.ops``).

Read ``ops.read``, write ``ops.write`` (admin, sales, contracting); confirming or declining a booking of an on-request
B2B line also needs ``b2b_desk.write``. Staff tokens only (never M2M); preview and E2E sessions stay read-only by the
global rule in ``app.auth.staff``.

- ``GET /trip-cases/{ref}/supplier-bookings``: the case's bookings, supply state and the items still to book.
- ``POST /trip-cases/{ref}/supplier-bookings/generate``: one pending booking per approved supply item (idempotent).
- ``POST /trip-cases/{ref}/supplier-bookings``: add one by hand (extra item, or the replacement of a declined one;
  AA-1149: with ``quote_part_id``, a sold tour component).
- ``POST /trip-cases/{ref}/supplier-bookings/parts/{part_id}/waive``: AA-1149, a sold tour component that needs no
  booking (reason 20..500 characters).
- ``GET /supplier-bookings`` (``supplier_id``, ``status``, ``from``, ``to``, ``open_case``): the supplier Bookings tab,
  the ops queue; ``status=requested&open_case=true`` is the list the Today tile "Supplier answers pending" opens.
- ``GET /supplier-bookings/summary``: the dashboard tile "Supplier answers pending".
- ``GET|PATCH /supplier-bookings/{id}``; ``POST …/request | confirm | decline | cancel | rerequest``. AA-1365: a cancel
  without a fee records the supplier's fee from its contract's cancellation tiers (``pricing.read``;
  ``app.b2b.cancel_costs``); ``GET …/{id}/cancel-fee-estimate`` shows it first. AA-1426: after an agency's cancel the
  tier is the one of the agency's cancel day, and that computed fee is not the supplier's answer: the agency is billed
  only once staff record the fee the supplier confirmed.
- ``POST /ops-files`` (base64 JSON), ``GET /ops-files/{id}/download`` (presigned 300 s, audited),
  ``POST /ops-files/{id}/remove``.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

import asyncpg
from fastapi import APIRouter, Depends, Path, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from app import b2c
from app.auth.staff import Staff, get_pool, require
from app.b2b import cancel_costs, supplier_cancels
from app.errors import Forbidden, Invalid, NotFound
from app.ops import files as ops_files
from app.ops import pretravel
from app.ops import supplier_bookings as service

router = APIRouter(prefix="/booking", tags=["operations"])

Pool = Annotated[asyncpg.Pool, Depends(get_pool)]
CanRead = Annotated[Staff, Depends(require("ops.read"))]
CanWrite = Annotated[Staff, Depends(require("ops.write"))]
CaseRef = Annotated[str, Path(min_length=1, max_length=64, description="Trip case UUID or code (TC-000123)")]
BookingId = Annotated[UUID, Path(description="supplier booking UUID")]
FileId = Annotated[UUID, Path(description="operations file UUID")]
PartId = Annotated[UUID, Path(description="sold tour component (quote part) UUID")]
Money = Annotated[Decimal, Field(ge=0, max_digits=16, decimal_places=2)]
Currency = Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
Reason = Annotated[str, Field(min_length=1, max_length=500)]


def _store(request: Request) -> ops_files.OpsStore | None:
    return request.app.state.ops_store


Store = Annotated[ops_files.OpsStore | None, Depends(_store)]


class BookingFacts(BaseModel):
    model_config = ConfigDict(extra="forbid")

    supplier_id: UUID | None = None
    hotel_room_type_id: UUID | None = None
    service_id: UUID | None = None
    item_description: str | None = Field(default=None, max_length=500)
    service_date: date | None = None
    nights: int | None = Field(default=None, ge=0, le=60)
    pax: int | None = Field(default=None, ge=1, le=120)
    net_amount: Money | None = None
    net_currency: Currency | None = None
    notes: str | None = Field(default=None, max_length=2000)
    # AA-1075 (bk-12): what the agency voucher prints; never traveller names.
    service_time: time | None = None
    pickup_point: str | None = Field(default=None, max_length=200)
    dropoff_point: str | None = Field(default=None, max_length=200)
    voucher_note: str | None = Field(default=None, max_length=500)
    # AA-1153 (T11): the hotel's own confirmation number the DMC passes on (travellers check in with it).
    hotel_confirmation_ref: str | None = Field(default=None, max_length=100)


class NewBooking(BookingFacts):
    supplier_id: UUID
    version_item_id: UUID | None = None
    quote_part_id: UUID | None = None  # AA-1149: a sold tour component (never with version_item_id)


class WaiveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=20, max_length=500)


class ConfirmIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirmation_ref: str = Field(min_length=1, max_length=100)
    voucher_file_id: UUID | None = None
    hotel_confirmation_ref: str | None = Field(default=None, max_length=100)  # AA-1153 (T11), a room booking


class DeclineIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decline_code: Literal["sold_out", "supplier_unavailable", "minimum_not_met", "other"]


class ReasonIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: Reason


class CancelIn(ReasonIn):
    # AA-1075 (bk-14): the supplier's cancellation fee when it is already known (else recorded later).
    supplier_cancel_fee: Money | None = None
    supplier_cancel_fee_currency: Currency | None = None


class CancelFeeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    supplier_cancel_fee: Money | None
    supplier_cancel_fee_currency: Currency | None


class NewFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["payment_evidence", "supplier_voucher", "supplier_confirmation", "supplier_bill", "payout_evidence"]
    entity_type: Literal["payment", "supplier_booking", "supplier_bill", "supplier_payout"]
    entity_id: UUID
    file_name: str = Field(min_length=1, max_length=200)
    content_type: Literal["application/pdf", "image/jpeg", "image/png", "image/webp"]
    data_base64: str = Field(min_length=1, max_length=ops_files.MAX_BASE64_CHARS + 16)


def _ids(data: dict[str, Any]) -> dict[str, Any]:
    return {k: (str(v) if isinstance(v, UUID) else v) for k, v in data.items()}


@router.get("/trip-cases/{ref}/supplier-bookings")
async def case_bookings(ref: CaseRef, staff: CanRead, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return await service.list_for_case(conn, staff, ref)


@router.post("/trip-cases/{ref}/supplier-bookings/generate", responses=b2c.GONE_RESPONSE)
async def generate(ref: CaseRef, staff: CanWrite, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        await b2c.refuse_b2c_case_write(conn, ref)  # AA-1037: a b2c case is read-only
        return await service.generate(conn, staff, ref)


@router.post("/trip-cases/{ref}/supplier-bookings", status_code=201, responses=b2c.GONE_RESPONSE)
async def create(body: NewBooking, ref: CaseRef, staff: CanWrite, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        await b2c.refuse_b2c_case_write(conn, ref)  # AA-1037: a b2c case is read-only
        data = _ids(body.model_dump())
        if body.quote_part_id is not None:
            if body.version_item_id is not None:
                raise Invalid("one_source", "a booking books a version item or a tour component, not both")
            return await service.create_part(conn, staff, ref, data)
        # AA-1363: the itinerary item of a tour line with no components books the whole line (it makes it ready).
        if body.version_item_id is not None and (tour := await pretravel.create_for_tour_line(conn, staff, ref, data)):
            return tour
        return await service.create(conn, staff, ref, data)


@router.post("/trip-cases/{ref}/supplier-bookings/parts/{part_id}/waive", responses=b2c.GONE_RESPONSE)
async def waive_part(body: WaiveIn, ref: CaseRef, part_id: PartId, staff: CanWrite, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        await b2c.refuse_b2c_case_write(conn, ref)  # AA-1037: a b2c case is read-only
        return await service.waive_part(conn, staff, ref, str(part_id), body.reason)


@router.get("/supplier-bookings")
async def list_bookings(
    staff: CanRead,
    pool: Pool,
    supplier_id: Annotated[str | None, Query(max_length=64, description="supplier UUID or code")] = None,
    status: Annotated[
        Literal["pending", "requested", "confirmed", "declined", "cancelled", "live"] | None, Query()
    ] = None,
    start: Annotated[date | None, Query(alias="from")] = None,
    end: Annotated[date | None, Query(alias="to")] = None,
    open_case: Annotated[bool, Query(description="only bookings of open trip cases (the summary's rows)")] = False,
    limit: Annotated[int, Query(ge=1, le=service.MAX_PAGE)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return await service.list_bookings(
            conn,
            staff,
            supplier_id=supplier_id,
            status=status,
            start=start,
            end=end,
            open_case=open_case,
            limit=limit,
            offset=offset,
        )


@router.get("/supplier-bookings/summary")
async def bookings_summary(_: CanRead, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return await service.summary(conn)


@router.get("/supplier-bookings/{booking_id}")
async def get_booking(booking_id: BookingId, staff: CanRead, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return await service.get_booking(conn, staff, str(booking_id))


@router.patch("/supplier-bookings/{booking_id}", responses=b2c.GONE_RESPONSE)
async def patch_booking(body: BookingFacts, booking_id: BookingId, staff: CanWrite, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        await b2c.refuse_b2c_supplier_booking_write(conn, str(booking_id))  # AA-1037
        return await service.update(conn, staff, str(booking_id), _ids(body.model_dump(exclude_unset=True)))


@router.post("/supplier-bookings/{booking_id}/request", responses=b2c.GONE_RESPONSE)
async def request_booking(booking_id: BookingId, staff: CanWrite, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        await b2c.refuse_b2c_supplier_booking_write(conn, str(booking_id))  # AA-1037
        return await service.request(conn, staff, str(booking_id))


@router.post("/supplier-bookings/{booking_id}/confirm", responses=b2c.GONE_RESPONSE)
async def confirm_booking(body: ConfirmIn, booking_id: BookingId, staff: CanWrite, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        await b2c.refuse_b2c_supplier_booking_write(conn, str(booking_id))  # AA-1037
        return await service.confirm(
            conn,
            staff,
            str(booking_id),
            confirmation_ref=body.confirmation_ref,
            voucher_file_id=str(body.voucher_file_id) if body.voucher_file_id else None,
            hotel_confirmation_ref=body.hotel_confirmation_ref,
        )


@router.post("/supplier-bookings/{booking_id}/decline", responses=b2c.GONE_RESPONSE)
async def decline_booking(body: DeclineIn, booking_id: BookingId, staff: CanWrite, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        await b2c.refuse_b2c_supplier_booking_write(conn, str(booking_id))  # AA-1037
        return await service.decline(conn, staff, str(booking_id), decline_code=body.decline_code)


async def _tier_fee(conn: asyncpg.Connection, booking_id: str) -> cancel_costs.SupplierFee | None:
    """The contract-tier fee of the booking, on the agency's cancel day when the agency cancelled, else today."""
    day = await supplier_cancels.cancel_day(conn, booking_id) or datetime.now(UTC).date()
    return await cancel_costs.booking_fee(conn, booking_id, day)


@router.post("/supplier-bookings/{booking_id}/cancel", responses=b2c.GONE_RESPONSE)
async def cancel_booking(body: CancelIn, booking_id: BookingId, staff: CanWrite, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        await b2c.refuse_b2c_supplier_booking_write(conn, str(booking_id))  # AA-1037
        fee, currency, reason = body.supplier_cancel_fee, body.supplier_cancel_fee_currency, body.reason
        answered = fee is not None  # AA-1426: only a fee staff gave is the supplier's answer
        if fee is None and staff.can("pricing.read"):  # AA-1365: the contract's tiers, never typed by hand
            found = await _tier_fee(conn, str(booking_id))
            if found is not None and found.basis == cancel_costs.BASIS_TIERS:
                fee, currency = found.fee, found.exposure.currency
                reason = f"{reason.strip()} (supplier fee {found.fee_pct}% from the contract's cancellation tiers)"
        return await service.cancel(
            conn,
            staff,
            str(booking_id),
            reason=reason,
            supplier_cancel_fee=fee,
            supplier_cancel_fee_currency=currency,
            fee_confirmed=answered,
        )


@router.get("/supplier-bookings/{booking_id}/cancel-fee-estimate")
async def cancel_fee_estimate(booking_id: BookingId, staff: CanRead, pool: Pool) -> dict[str, Any]:
    """The supplier's fee if this booking were cancelled today (or on the day the agency cancelled, once it did), from
    its contract's tiers (``basis`` ``contract_tiers``; ``not_confirmed`` / ``no_net`` / ``no_tiers`` give no figure).
    Needs ``pricing.read`` (a net amount)."""
    if not staff.can("pricing.read"):
        raise Forbidden("forbidden", "the supplier's fee is a net amount: pricing.read")
    async with pool.acquire() as conn:
        found = await _tier_fee(conn, str(booking_id))
    if found is None:
        raise NotFound("supplier_booking_not_live", "no requested or confirmed supplier booking with this id")
    return cancel_costs.fee_out(found, None)


@router.post("/supplier-bookings/{booking_id}/cancel-fee", responses=b2c.GONE_RESPONSE)
async def record_cancel_fee(body: CancelFeeIn, booking_id: BookingId, staff: CanWrite, pool: Pool) -> dict[str, Any]:
    """AA-1075 (bk-14): the supplier's fee for a cancelled booking (null: it charges nothing). AA-1426: it is also the
    supplier's answer to an agency's cancel (null = 0), so the agency is billed or credited. ``pricing.read`` too."""
    async with pool.acquire() as conn, conn.transaction():
        await b2c.refuse_b2c_supplier_booking_write(conn, str(booking_id))  # AA-1037
        return await service.record_cancel_fee(
            conn, staff, str(booking_id), fee=body.supplier_cancel_fee, currency=body.supplier_cancel_fee_currency
        )


@router.post("/supplier-bookings/{booking_id}/rerequest", responses=b2c.GONE_RESPONSE)
async def rerequest_booking(body: ReasonIn, booking_id: BookingId, staff: CanWrite, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        await b2c.refuse_b2c_supplier_booking_write(conn, str(booking_id))  # AA-1037
        return await service.rerequest(conn, staff, str(booking_id), reason=body.reason)


# ── Operations documents ─────────────────────────────────────────────────────


@router.post("/ops-files", status_code=201, responses=b2c.GONE_RESPONSE)
async def upload_file(body: NewFile, staff: CanWrite, pool: Pool, store: Store) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        # AA-1037: payment evidence (B2C money) and the files of a b2c case's supplier bookings are frozen.
        await b2c.refuse_b2c_file_upload(conn, body.entity_type, str(body.entity_id))
        return await ops_files.upload(
            conn,
            store,
            staff,
            kind=body.kind,
            entity_type=body.entity_type,
            entity_id=str(body.entity_id),
            file_name=body.file_name,
            content_type=body.content_type,
            data_base64=body.data_base64,
        )


@router.get("/ops-files/{file_id}/download")
async def download_file(file_id: FileId, staff: CanRead, pool: Pool, store: Store) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        return await ops_files.download(conn, store, staff, str(file_id))


@router.post("/ops-files/{file_id}/remove", responses=b2c.GONE_RESPONSE)
async def remove_file(body: ReasonIn, file_id: FileId, staff: CanWrite, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        await b2c.refuse_b2c_file_remove(conn, str(file_id))  # AA-1037: B2C files are frozen
        return await ops_files.remove(conn, staff, str(file_id), body.reason)
