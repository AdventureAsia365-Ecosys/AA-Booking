"""Hotels, room types, services and supplier rates for staff (bk-010, AA-823; ADR 0004a d1, UI spec §6.3).

Permissions: ``supply.read`` (admin, contracting, sales, finance) for every GET; ``supply.write`` (admin, contracting)
for every write. AA-1155 T4.1: activating a hotel or a service also needs ``supplier.activate`` (admin, contracting;
checked in ``app.supply.records.set_status`` before any read, 403 ``forbidden``). Facts only: there is no
customer-facing description field anywhere here (ADR 0004a d2, Q17). AA-835 S4: the detail GETs carry ``content``, the
customer content CIS published (read-only, ``app.supply.content``), and supplier photos are uploaded here (``…/media``,
``app.supply.media``) with a ``usage_rights`` flag CIS obeys. AA-1153 (bk-069, ``app.supply.hotel_master``): the
duplicate check (``GET /booking/hotels/duplicates``; a create or edit that may duplicate a hotel answers 409 with the
candidates), the DMCs that sell a hotel (``…/suppliers``), the facts confirmation, external codes and room type
aliases.
"""

from __future__ import annotations

from datetime import date, time
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

import asyncpg
from fastapi import APIRouter, Body, Depends, Path, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.auth.staff import Staff, get_pool, require
from app.suppliers import code_series
from app.suppliers import service as suppliers
from app.supply import hotel_master, media, rates, records
from app.supply.records import HOTEL, SERVICE

router = APIRouter(prefix="/booking", tags=["supply"])

HotelRef = Annotated[str, Path(min_length=1, max_length=64, description="Hotel UUID or code (HTL-000123)")]
ServiceRef = Annotated[str, Path(min_length=1, max_length=64, description="Service UUID or code (SVC-000123)")]
RecordId = Annotated[str, Path(min_length=1, max_length=64)]
Pool = Annotated[asyncpg.Pool, Depends(get_pool)]
MediaId = Annotated[str, Path(min_length=1, max_length=64, description="photo UUID")]
CanRead = Annotated[Staff, Depends(require("supply.read"))]
CanWrite = Annotated[Staff, Depends(require("supply.write"))]

Country = Annotated[str, Field(pattern=r"^\s*([A-Za-z]{2})?\s*$")]
ShortText = Annotated[str, Field(max_length=120)]
ServiceType = Literal["activity", "transfer", "guide", "entrance", "meal"]
ServiceUnit = Literal["person", "group", "vehicle", "day"]
Money = Annotated[Decimal, Field(ge=0, max_digits=16, decimal_places=2)]
Pax = Annotated[int, Field(ge=1, le=999)]
Age = Annotated[int, Field(ge=0, le=17)]


class Link(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str | None = Field(default=None, max_length=80)
    url: str = Field(max_length=500, pattern=r"^\s*https?://\S+\s*$")


class HotelFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, max_length=200)
    hotel_style: str | None = Field(default=None, max_length=60)
    star_rating: int | None = Field(default=None, ge=1, le=5)
    address: str | None = Field(default=None, max_length=500)
    destination_id: UUID | None = None
    country_code: Country | None = None
    latitude: Decimal | None = Field(default=None, ge=-90, le=90, max_digits=9, decimal_places=6)
    longitude: Decimal | None = Field(default=None, ge=-180, le=180, max_digits=9, decimal_places=6)
    check_in_time: time | None = None
    check_out_time: time | None = None
    amenities: list[ShortText] | None = Field(default=None, max_length=50)
    links: list[Link] | None = Field(default=None, max_length=10)
    internal_notes: str | None = Field(default=None, max_length=5000)
    # AA-1153 (bk-069): codes of this hotel elsewhere ({"<system>": "<code>"}) and, when the hotel looks like another
    # one at the same place, why it is a different hotel (audited).
    external_codes: dict[Annotated[str, Field(max_length=40)], Annotated[str, Field(max_length=64)]] | None = Field(
        default=None, max_length=20
    )
    not_duplicate_reason: str | None = Field(default=None, max_length=300)


class SupplierLinkIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    supplier_id: str = Field(min_length=1, max_length=64, description="supplier UUID or code (SUP-000123)")
    supplier_hotel_code: str | None = Field(default=None, max_length=64)
    is_preferred: bool = False


class SupplierLinkPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    supplier_hotel_code: str | None = Field(default=None, max_length=64)
    is_preferred: bool | None = None
    status: Literal["active", "inactive"] | None = None


class FactsConfirmationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: Literal["dmc_sheet", "hotel_website", "site_visit"]
    supplier_id: UUID | None = Field(default=None, description="the DMC whose sheet confirmed the facts (dmc_sheet)")
    confirmed_on: date | None = None


class AliasIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    alias: str = Field(min_length=1, max_length=120)
    supplier_id: UUID | None = Field(default=None, description="the DMC that uses this name; empty = any DMC")


class NewHotel(HotelFields):
    supplier_id: str = Field(min_length=1, max_length=64, description="supplier UUID or code (SUP-000123)")
    name: str = Field(min_length=1, max_length=200)


class ServiceFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    service_type: ServiceType | None = None
    title: str | None = Field(default=None, max_length=200)
    unit: ServiceUnit | None = None
    destination_id: UUID | None = None
    country_code: Country | None = None
    source_id: str | None = Field(default=None, max_length=120, description="optional CIS catalog reference")
    max_group_size: int | None = Field(default=None, ge=1, le=999)
    duration_minutes: int | None = Field(default=None, ge=1, le=43200)
    inclusions: list[ShortText] | None = Field(default=None, max_length=50)
    internal_notes: str | None = Field(default=None, max_length=5000)


class NewService(ServiceFields):
    supplier_id: str = Field(min_length=1, max_length=64, description="supplier UUID or code (SUP-000123)")
    service_type: ServiceType
    title: str = Field(min_length=1, max_length=200)


class StatusNote(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str | None = Field(default=None, max_length=500)


class RoomTypeFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, max_length=120)
    max_occupancy: int | None = Field(default=None, ge=1, le=20)
    bed_types: list[Annotated[str, Field(max_length=60)]] | None = Field(default=None, max_length=10)
    internal_notes: str | None = Field(default=None, max_length=2000)


class NewRoomType(RoomTypeFields):
    name: str = Field(min_length=1, max_length=120)


class RoomTypePatch(RoomTypeFields):
    status: Literal["active", "inactive"] | None = None


class RateFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    season: str | None = Field(default=None, max_length=80)
    valid_from: date | None = None
    valid_to: date | None = None
    meal_plan: Literal["RO", "BB", "HB", "FB", "AI"] | None = None
    pax_min: Pax | None = None
    pax_max: Pax | None = None
    net_amount: Money | None = None
    notes: str | None = Field(default=None, max_length=2000)
    # AA-1145 (bk-060, B4): who a per-person rate prices, and a child / infant rate's age band.
    pax_type: Literal["adult", "child", "infant", "single_supplement"] | None = None
    age_min: Age | None = None
    age_max: Age | None = None
    # B7: the two source numbers of a commissionable price; the net is derived from them (published x (1 - pct)).
    published_amount: Money | None = None
    commission_pct: Annotated[Decimal, Field(ge=0, lt=100, max_digits=5, decimal_places=2)] | None = None


class NewRate(RateFields):
    """A rate needs ``net_amount``, or ``published_amount`` + ``commission_pct`` (B7: the net is derived)."""

    hotel_room_type_id: UUID | None = None
    service_id: UUID | None = None

    @model_validator(mode="after")
    def _one_target(self) -> NewRate:
        if (self.hotel_room_type_id is None) == (self.service_id is None):
            raise ValueError("give exactly one of hotel_room_type_id or service_id")
        return self


class NewMedia(BaseModel):
    """A supplier photo, as base64 JSON (API Gateway passes no binary body; see ``app.supply.media``)."""

    model_config = ConfigDict(extra="forbid")

    content_type: Literal["image/jpeg", "image/png", "image/webp"]
    # No max_length here: app.supply.media.decode checks the length before decoding and answers ``image_too_large``,
    # which the staff UI explains (a model limit would answer the generic validation shape). The BFF caps the body.
    data_base64: str = Field(
        min_length=1,
        description=f"the image bytes, base64 (at most {media.MAX_BASE64_CHARS} characters: image_too_large)",
    )
    usage_rights: bool = Field(default=False, description="contracting confirmed AA may publish this photo")
    filename: str | None = Field(default=None, max_length=200, description="original file name (audit only)")


class MediaPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    usage_rights: bool | None = None
    status: Literal["removed"] | None = Field(default=None, description="removed is final")


def media_store(request: Request) -> media.MediaStore | None:
    return request.app.state.media_store


Store = Annotated[media.MediaStore | None, Depends(media_store)]


def _payload(body: BaseModel) -> dict[str, Any]:
    data = body.model_dump(exclude_unset=True)
    for key in ("destination_id", "hotel_room_type_id", "service_id"):
        if data.get(key) is not None:
            data[key] = str(data[key])
    return data


# ── Hotels ───────────────────────────────────────────────────────────────────


@router.get("/hotels")
async def list_hotels(
    _: CanRead,
    pool: Pool,
    store: Store,
    q: Annotated[str | None, Query(max_length=200, description="name, code, address or supplier")] = None,
    status: Annotated[str | None, Query(max_length=20)] = None,
    supplier: Annotated[str | None, Query(max_length=64, description="supplier UUID or code")] = None,
    country: Annotated[str | None, Query(min_length=2, max_length=2)] = None,
    destination_id: Annotated[str | None, Query(max_length=64)] = None,
    star_rating: Annotated[int | None, Query(ge=1, le=5)] = None,
    sort: Annotated[str | None, Query(max_length=30)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
    reconfirm: Annotated[
        Literal["due"] | None, Query(description="Hotels whose facts are due for a new confirmation")
    ] = None,
) -> dict[str, Any]:
    async with pool.acquire() as conn:
        days = await hotel_master.reconfirm_days(conn) if reconfirm == "due" else None
        page = await records.list_records(
            conn,
            HOTEL,
            reconfirm_days=days,
            q=q,
            status=status,
            supplier=supplier,
            country=country,
            destination_id=destination_id,
            star_rating=star_rating,
            sort=sort,
            limit=limit,
            offset=offset,
        )
        # The photo grid of the staff list (photo count + first supplier photo, presigned): one read for the page.
        await media.add_photo_summary(conn, store, HOTEL, page["items"])
        return page


@router.get("/hotels/duplicates")
async def hotel_duplicates(
    _: CanRead,
    pool: Pool,
    name: Annotated[str, Query(min_length=1, max_length=200)],
    destination_id: UUID | None = None,
    country_code: Annotated[str | None, Query(pattern=r"^[A-Za-z]{2}$")] = None,
    latitude: Annotated[Decimal | None, Query(ge=-90, le=90)] = None,
    longitude: Annotated[Decimal | None, Query(ge=-180, le=180)] = None,
    exclude: UUID | None = None,
) -> dict[str, Any]:
    """AA-1153: the hotels a new or edited hotel may duplicate (``verdict`` block or warn), for the form."""
    values = {
        "name": name,
        "destination_id": str(destination_id) if destination_id else None,
        "country_code": country_code.upper() if country_code else None,
        "latitude": latitude if longitude is not None else None,
        "longitude": longitude if latitude is not None else None,
    }
    async with pool.acquire() as conn:
        found = await hotel_master.candidates(conn, values, exclude_id=str(exclude) if exclude else None)
    return {"items": found}


@router.post("/hotels", status_code=201)
async def create_hotel(body: NewHotel, staff: CanWrite, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        return await records.create_record(conn, HOTEL, staff, _payload(body))


@router.get("/hotels/{hotel_ref}")
async def get_hotel(hotel_ref: HotelRef, _: CanRead, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return await records.get_record(conn, HOTEL, hotel_ref)


@router.patch("/hotels/{hotel_ref}")
async def patch_hotel(body: HotelFields, hotel_ref: HotelRef, staff: CanWrite, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        return await records.update_record(conn, HOTEL, staff, hotel_ref, _payload(body))


@router.post("/hotels/{hotel_ref}/deactivate")
async def deactivate_hotel(
    hotel_ref: HotelRef, staff: CanWrite, pool: Pool, body: Annotated[StatusNote | None, Body()] = None
) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        return await records.set_status(conn, HOTEL, staff, hotel_ref, "inactive", body.reason if body else None)


@router.post("/hotels/{hotel_ref}/activate")
async def activate_hotel(
    hotel_ref: HotelRef, staff: CanWrite, pool: Pool, body: Annotated[StatusNote | None, Body()] = None
) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        return await records.set_status(conn, HOTEL, staff, hotel_ref, "active", body.reason if body else None)


@router.post("/hotels/{hotel_ref}/suppliers", status_code=201)
async def link_supplier(body: SupplierLinkIn, hotel_ref: HotelRef, staff: CanWrite, pool: Pool) -> dict[str, Any]:
    """AA-1153 (T8): one more DMC sells this hotel (its own code for it, optionally the preferred DMC)."""
    async with pool.acquire() as conn, conn.transaction():
        return {"items": await hotel_master.add_link(conn, staff, hotel_ref, body.model_dump())}


@router.patch("/hotels/{hotel_ref}/suppliers/{supplier_id}")
async def patch_supplier_link(
    body: SupplierLinkPatch, hotel_ref: HotelRef, supplier_id: UUID, staff: CanWrite, pool: Pool
) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        changes = body.model_dump(exclude_unset=True)
        return {"items": await hotel_master.update_link(conn, staff, hotel_ref, str(supplier_id), changes)}


@router.post("/hotels/{hotel_ref}/facts-confirmation")
async def confirm_hotel_facts(
    body: FactsConfirmationIn, hotel_ref: HotelRef, staff: CanWrite, pool: Pool
) -> dict[str, Any]:
    """AA-1153 (T11): the facts were confirmed (today, or ``confirmed_on``) from a DMC sheet, the website or a visit."""
    async with pool.acquire() as conn, conn.transaction():
        await hotel_master.confirm_facts(conn, staff, hotel_ref, _payload(body))
        return await records.get_record(conn, HOTEL, hotel_ref)


@router.post("/room-types/{room_type_id}/aliases", status_code=201)
async def add_room_type_alias(body: AliasIn, room_type_id: RecordId, staff: CanWrite, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        supplier = str(body.supplier_id) if body.supplier_id else None
        return {"items": await hotel_master.add_alias(conn, staff, room_type_id, body.alias, supplier)}


@router.delete("/room-type-aliases/{alias_id}", status_code=204)
async def remove_room_type_alias(alias_id: UUID, staff: CanWrite, pool: Pool) -> Response:
    async with pool.acquire() as conn, conn.transaction():
        await hotel_master.remove_alias(conn, staff, str(alias_id))
    return Response(status_code=204)


@router.post("/hotels/{hotel_ref}/room-types", status_code=201)
async def create_room_type(body: NewRoomType, hotel_ref: HotelRef, staff: CanWrite, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        return await records.create_room_type(conn, staff, hotel_ref, _payload(body))


@router.patch("/room-types/{room_type_id}")
async def patch_room_type(body: RoomTypePatch, room_type_id: RecordId, staff: CanWrite, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        return await records.update_room_type(conn, staff, room_type_id, _payload(body))


@router.get("/hotels/{hotel_ref}/rates")
async def hotel_rates(hotel_ref: HotelRef, _: CanRead, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn:
        hotel = await records.resolve(conn, HOTEL, hotel_ref)
        return await rates.list_rates(conn, hotel_id=hotel["id"])


# ── Services ─────────────────────────────────────────────────────────────────


@router.get("/services")
async def list_services(
    _: CanRead,
    pool: Pool,
    q: Annotated[str | None, Query(max_length=200, description="title, code or supplier")] = None,
    status: Annotated[str | None, Query(max_length=20)] = None,
    type: Annotated[
        str | None, Query(max_length=20, description="activity | transfer | guide | entrance | meal")
    ] = None,  # noqa: A002
    supplier: Annotated[str | None, Query(max_length=64, description="supplier UUID or code")] = None,
    country: Annotated[str | None, Query(min_length=2, max_length=2)] = None,
    destination_id: Annotated[str | None, Query(max_length=64)] = None,
    sort: Annotated[str | None, Query(max_length=30)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return await records.list_records(
            conn,
            SERVICE,
            q=q,
            status=status,
            supplier=supplier,
            country=country,
            destination_id=destination_id,
            service_type=type,
            sort=sort,
            limit=limit,
            offset=offset,
        )


@router.post("/services", status_code=201)
async def create_service(body: NewService, staff: CanWrite, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        return await records.create_record(conn, SERVICE, staff, _payload(body))


@router.get("/services/{service_ref}")
async def get_service(service_ref: ServiceRef, _: CanRead, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return await records.get_record(conn, SERVICE, service_ref)


@router.patch("/services/{service_ref}")
async def patch_service(body: ServiceFields, service_ref: ServiceRef, staff: CanWrite, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        return await records.update_record(conn, SERVICE, staff, service_ref, _payload(body))


@router.post("/services/{service_ref}/deactivate")
async def deactivate_service(
    service_ref: ServiceRef, staff: CanWrite, pool: Pool, body: Annotated[StatusNote | None, Body()] = None
) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        return await records.set_status(conn, SERVICE, staff, service_ref, "inactive", body.reason if body else None)


@router.post("/services/{service_ref}/activate")
async def activate_service(
    service_ref: ServiceRef, staff: CanWrite, pool: Pool, body: Annotated[StatusNote | None, Body()] = None
) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        return await records.set_status(conn, SERVICE, staff, service_ref, "active", body.reason if body else None)


@router.get("/services/{service_ref}/rates")
async def service_rates(service_ref: ServiceRef, _: CanRead, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn:
        service = await records.resolve(conn, SERVICE, service_ref)
        return await rates.list_rates(conn, service_id=service["id"])


# ── Supplier photos (AA-835 S4, bk-023) ──────────────────────────────────────


@router.get("/hotels/{hotel_ref}/media")
async def hotel_media(
    hotel_ref: HotelRef,
    _: CanRead,
    pool: Pool,
    store: Store,
    include_removed: Annotated[bool, Query(description="also list removed photos (no URL)")] = False,
) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return await media.list_media(conn, store, HOTEL, hotel_ref, include_removed=include_removed)


@router.post("/hotels/{hotel_ref}/media", status_code=201)
async def upload_hotel_media(
    body: NewMedia, hotel_ref: HotelRef, staff: CanWrite, pool: Pool, store: Store
) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        return await media.upload_media(conn, store, HOTEL, staff, hotel_ref, **body.model_dump())


@router.get("/services/{service_ref}/media")
async def service_media(
    service_ref: ServiceRef,
    _: CanRead,
    pool: Pool,
    store: Store,
    include_removed: Annotated[bool, Query(description="also list removed photos (no URL)")] = False,
) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return await media.list_media(conn, store, SERVICE, service_ref, include_removed=include_removed)


@router.post("/services/{service_ref}/media", status_code=201)
async def upload_service_media(
    body: NewMedia, service_ref: ServiceRef, staff: CanWrite, pool: Pool, store: Store
) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        return await media.upload_media(conn, store, SERVICE, staff, service_ref, **body.model_dump())


@router.patch("/media/{media_id}")
async def patch_media(body: MediaPatch, media_id: MediaId, staff: CanWrite, pool: Pool, store: Store) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        return await media.update_media(conn, store, staff, media_id, body.model_dump(exclude_unset=True))


# ── Rates (under a supplier contract) ────────────────────────────────────────


@router.get("/contracts/{contract_id}/rates")
async def contract_rates(contract_id: RecordId, _: CanRead, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn:
        contract = await suppliers.get_contract(conn, contract_id)
        return await rates.list_rates(conn, contract_id=contract["id"])


@router.post("/contracts/{contract_id}/rates", status_code=201)
async def create_rate(body: NewRate, contract_id: RecordId, staff: CanWrite, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        return await rates.create_rate(conn, staff, contract_id, _payload(body))


@router.patch("/rates/{rate_id}")
async def patch_rate(body: RateFields, rate_id: RecordId, staff: CanWrite, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        return await rates.update_rate(conn, staff, rate_id, _payload(body))


@router.delete("/rates/{rate_id}", status_code=204)
async def delete_rate(rate_id: RecordId, staff: CanWrite, pool: Pool) -> Response:
    async with pool.acquire() as conn, conn.transaction():
        await rates.delete_rate(conn, staff, rate_id)
    return Response(status_code=204)


# ── Version item helpers ─────────────────────────────────────────────────────


@router.get("/supply/options")
async def supply_options(
    staff: CanRead,
    pool: Pool,
    q: Annotated[str | None, Query(max_length=200)] = None,
    kind: Annotated[str | None, Query(max_length=20, description="room_type | service")] = None,
    supplier_id: Annotated[str | None, Query(max_length=64, description="only this supplier's records")] = None,
    limit: Annotated[int, Query(ge=1, le=records.MAX_OPTIONS)] = 20,
) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return await records.search_options(
            conn, q=q, kind=kind, supplier_id=supplier_id, limit=limit, include_test=code_series.sees(staff)
        )


@router.get("/supply/rate-in-force")
async def rate_in_force(
    _: CanRead,
    pool: Pool,
    on: date,
    hotel_room_type_id: UUID | None = None,
    service_id: UUID | None = None,
    pax: Annotated[int | None, Query(ge=1, le=999)] = None,
    pax_type: Annotated[
        Literal["adult", "child", "infant", "single_supplement"], Query(description="bk-060: whose rate")
    ] = "adult",
) -> dict[str, Any]:
    """The rate a version item would take as its default net (``rate`` is null when none is in force)."""
    async with pool.acquire() as conn:
        rate = await rates.rate_in_force(
            conn,
            room_type_id=str(hotel_room_type_id) if hotel_room_type_id else None,
            service_id=str(service_id) if service_id else None,
            on=on,
            pax=pax,
            pax_type=pax_type,
        )
    return {"rate": rate}
