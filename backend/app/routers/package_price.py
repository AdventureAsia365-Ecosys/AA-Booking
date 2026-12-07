"""The one-tour DMC package price form and Quick add DMC (AA-1381; ``app/supply/package_price.py``,
``app/suppliers/quick_add.py``).

- ``GET /booking/suppliers/{ref}/package-price?tour_key=`` (``supply.read``): what the form needs for one tour of one
  DMC (group sizes in force, currencies, the DMC's open package draft, the tour's current values).
- ``POST /booking/suppliers/{ref}/package-price[?dry_run=true]`` (``supply.write``): the tour's package price into the
  DMC's open package draft (created when missing); 422 ``package_price_invalid`` with every problem and its form cell.
- ``GET /booking/suppliers/quick-add/options`` (``supply.read``): the currencies and payment bases Quick add offers.
- ``POST /booking/suppliers/quick-add`` (``supply.write``): a new DMC from five fields (pending activation) with its
  open package draft in the given currency and payment terms.

A second person activates a new DMC and publishes the draft (maker-checker unchanged; the publish switches the
packages on, AA-1380).
"""

from __future__ import annotations

from datetime import date
from typing import Annotated, Any

import asyncpg
from fastapi import APIRouter, Depends, Path, Query
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.auth.staff import Staff, get_pool, require
from app.routers.trip_cases import Email
from app.suppliers import quick_add as quick
from app.supply import package_price

router = APIRouter(prefix="/booking", tags=["suppliers"])

SupplierRef = Annotated[str, Path(min_length=1, max_length=64, description="Supplier UUID or code (SUP-000123)")]
Pool = Annotated[asyncpg.Pool, Depends(get_pool)]
CanRead = Annotated[Staff, Depends(require("supply.read"))]
CanWrite = Annotated[Staff, Depends(require("supply.write"))]
TourKey = Annotated[str, Field(min_length=1, max_length=120)]
# A typed cell: a number or its text; the grid reader checks it and names the cell (422 package_price_invalid).
Cell = Annotated[str | float | int | None, Field(default=None, union_mode="left_to_right")]
BAND_MAX = 999  # technical-constant: the bk-008 CHECK bound of a rate's pax band
BANDS_MAX = 20  # technical-constant: group-size columns of one form (the policy has 7 on Dev)


class BandNet(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pax_min: int = Field(ge=1, le=BAND_MAX)
    pax_max: int | None = Field(default=None, ge=1, le=BAND_MAX)
    net: Cell = None


class PackagePriceBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tour_key: TourKey
    currency: str | None = Field(default=None, pattern=r"^[A-Za-z]{3}$", description="a new draft's currency")
    valid_from: date | None = None
    valid_to: date | None = None
    nets: list[BandNet] = Field(default_factory=list, max_length=BANDS_MAX)
    single_supplement: Cell = None
    child_net: Cell = None
    child_age_min: Cell = None
    child_age_max: Cell = None
    notes: str | None = Field(default=None, max_length=2000)


class QuickTerms(BaseModel):
    model_config = ConfigDict(extra="forbid")

    basis: str = Field(pattern=r"^[a-z][a-z0-9_]{1,39}$")
    deposit_percent: float | None = Field(default=None, ge=1, le=100)
    due_days: int | None = Field(default=None, ge=0, le=365)


class QuickAddBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    company_name: str = Field(min_length=1, max_length=200)
    country_code: str = Field(pattern=r"^[A-Za-z]{2}$")
    contact_email: Email
    currency: str = Field(pattern=r"^[A-Za-z]{3}$")
    payment_terms: QuickTerms

    @model_validator(mode="after")
    def _upper(self) -> QuickAddBody:
        self.country_code, self.currency = self.country_code.upper(), self.currency.upper()
        return self


@router.get("/suppliers/{supplier_ref}/package-price")
async def get_package_price(
    supplier_ref: SupplierRef,
    _: CanRead,
    pool: Pool,
    tour_key: Annotated[str, Query(min_length=1, max_length=120, description="the tour key or its CIS SKU")],
) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return await package_price.form(conn, supplier_ref, tour_key)


@router.post("/suppliers/{supplier_ref}/package-price")
async def post_package_price(
    body: PackagePriceBody,
    supplier_ref: SupplierRef,
    staff: CanWrite,
    pool: Pool,
    dry_run: Annotated[bool, Query(description="check only; nothing is written")] = False,
) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        return await package_price.save(conn, staff, supplier_ref, body.model_dump(), dry_run=dry_run)


@router.get("/suppliers/quick-add/options")
async def get_quick_add_options(_: CanRead, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return await quick.options(conn)


@router.post("/suppliers/quick-add", status_code=201)
async def post_quick_add(body: QuickAddBody, staff: CanWrite, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        return await quick.quick_add(conn, staff, body.model_dump())
