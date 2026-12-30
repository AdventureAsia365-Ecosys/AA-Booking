"""Supplier and supplier contract endpoints for staff (bk-008, AA-822; UI spec §6.3, module spec 08).

Permissions: ``supply.read`` (admin, contracting, sales, finance) for every GET; ``supply.write`` (admin, contracting)
for every write. AA-1150: activating a supplier also needs ``supplier.activate`` and publishing a contract
``contract.publish`` (admin, contracting; checked in ``app.suppliers.service``, 403 ``forbidden``). AA-1029: ``GET
/booking/rate-sheets/template`` and ``POST /booking/suppliers/{ref}/rate-sheets`` (the Excel import into a draft
contract, ``app/supply/rate_sheet.py``); AA-1379: ``GET /booking/suppliers/{ref}/package-grid`` (the DMC's package
grid, ``app/supply/package_grid_export.py``). Publishing a contract also needs a second person (maker-checker, ADR
0005 d8): 403 ``maker_checker``. AA-1187: ``GET /booking/supplier-packs/template`` and ``POST
/booking/supplier-packs`` (one workbook per supplier: the supplier pending, its hotels, room types, services, a draft
contract with its rates and terms; ``app/suppliers/pack_import.py``), Check (``dry_run``) then Import. AA-1430: the
real DMC list fields, ``POST /booking/suppliers/{ref}/hide`` / ``unhide`` (an old supplier leaves every picker, never
deleted; ``app/suppliers/hiding.py``), ``GET /booking/supplier-lists/template`` and ``POST /booking/supplier-lists``
(many suppliers in one sheet: a count-only run, then apply the same file; ``app/suppliers/list_import.py``). The
count-only run needs ``supply.read`` (pricing, sales and finance may count); apply needs ``supply.write`` (operations
and admin; 403 ``forbidden``). Every apply is one import batch: ``GET /booking/supplier-lists/batches`` lists them,
``POST /booking/supplier-lists/batches/{id}/undo`` reverts one (``app/suppliers/list_batches.py``). AA-1486: a
contract without cancellation tiers is published only with ``no_tiers_reason`` (409 ``cancellation_tiers_missing``);
``GET /booking/contracts/without-cancellation-tiers`` lists the published ones (``app/suppliers/contract_tiers.py``).
"""

from __future__ import annotations

import base64
import binascii
from datetime import date
from typing import Annotated, Any, Literal
from uuid import UUID

import asyncpg
from fastapi import APIRouter, Body, Depends, Path, Query, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.agency_billing import booking_terms
from app.auth.staff import Staff, get_pool, require
from app.errors import Invalid
from app.routers.trip_cases import Email
from app.suppliers import (
    code_series,
    contract_tiers,
    hiding,
    list_batches,
    list_import,
    list_sheet,
    pack_import,
    pack_template,
    service,
)
from app.supply import contract_terms, package_grid_export, rate_review, rate_sheet, rate_sheet_export, template_lists

router = APIRouter(prefix="/booking", tags=["suppliers"])

SupplierRef = Annotated[str, Path(min_length=1, max_length=64, description="Supplier UUID or code (SUP-000123)")]
ContractId = Annotated[str, Path(min_length=1, max_length=64, description="Contract UUID")]
Pool = Annotated[asyncpg.Pool, Depends(get_pool)]
CanRead = Annotated[Staff, Depends(require("supply.read"))]
CanWrite = Annotated[Staff, Depends(require("supply.write"))]

# AA-1148 (bk-073): dmc = a destination management company that runs whole programs for AA.
Category = Literal["hotel", "transport", "guide", "entrance", "activity", "meal", "dmc"]
Website = Annotated[str, Field(max_length=500, pattern=r"^\s*(https?://\S+)?\s*$")]
Country = Annotated[str, Field(pattern=r"^\s*([A-Za-z]{2})?\s*$")]
Currency = Annotated[str, Field(pattern=r"^[A-Za-z]{3}$")]


# The codes are data (booking.supplier_profile_option, GET /booking/supplier-profile-options): the shape here, the
# active codes in app.suppliers.profile_options.check_profile.
OptionCode = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{1,39}$")]


class SupplierRoleContact(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: OptionCode
    name: str | None = Field(default=None, max_length=200)
    email: str | None = Field(default=None, max_length=254)
    phone: str | None = Field(default=None, max_length=40)


class SupplierPaymentTerms(BaseModel):
    model_config = ConfigDict(extra="forbid")

    basis: OptionCode
    deposit_percent: float | None = Field(default=None, ge=1, le=100)
    due_days: int | None = Field(default=None, ge=0, le=365)
    method: OptionCode | None = None
    note: str | None = Field(default=None, max_length=300)


class SupplierFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    company_name: str | None = Field(default=None, max_length=200)
    categories: list[Category] | None = Field(default=None, max_length=7)
    website: Website | None = None
    internal_notes: str | None = Field(default=None, max_length=5000)
    contact_name: str | None = Field(default=None, max_length=200)
    contact_title: str | None = Field(default=None, max_length=120)
    contact_email: Email | None = None
    contact_phone: str | None = Field(default=None, max_length=40)
    address: str | None = Field(default=None, max_length=500)
    region: str | None = Field(default=None, max_length=120)
    postal_code: str | None = Field(default=None, max_length=20)
    destination_id: UUID | None = None
    country_code: Country | None = None
    # AA-1158 part 2 (bk-067): the supplier profile (app.suppliers.profile checks the rest).
    legal_entity: str | None = Field(default=None, max_length=300)
    tax_code: str | None = Field(default=None, max_length=64)
    role_contacts: list[SupplierRoleContact] | None = Field(default=None, max_length=12)
    payment_terms: SupplierPaymentTerms | None = None
    # AA-1430 (bk-100): the real DMC list fields (app.suppliers.list_fields checks the rest).
    countries_served: list[Country] | None = Field(default=None, max_length=60)
    lead_source: OptionCode | None = None
    lead_source_note: str | None = Field(default=None, max_length=200)
    contact_stage: OptionCode | None = None
    specialties: list[Annotated[str, Field(max_length=60)]] | None = Field(default=None, max_length=20)
    contact_channel2: str | None = Field(default=None, max_length=200)
    document_url: Website | None = None


class NewSupplier(SupplierFields):
    company_name: str = Field(min_length=1, max_length=200)
    categories: list[Category] = Field(min_length=1, max_length=7)


class HideBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=1, max_length=300)
    merged_into: str | None = Field(
        default=None, max_length=64, description="the supplier (UUID or code) that replaces this one"
    )


class StatusNote(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str | None = Field(default=None, max_length=500)


class ContractFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, max_length=200)
    reference: str | None = Field(default=None, max_length=120)
    valid_from: date | None = None
    valid_to: date | None = None
    currency: Currency | None = None
    payment_terms: str | None = Field(default=None, max_length=2000)
    cancellation_policy: str | None = Field(default=None, max_length=5000)
    notes: str | None = Field(default=None, max_length=5000)


class NewContract(ContractFields):
    title: str = Field(min_length=1, max_length=200)
    valid_from: date
    currency: Currency

    @model_validator(mode="after")
    def _validity(self) -> NewContract:
        if self.valid_to is not None and self.valid_to < self.valid_from:
            raise ValueError("valid_to must be on or after valid_from")
        return self


class ContractPatch(ContractFields):
    status: Literal["published", "expired"] | None = Field(
        default=None, description="publish a draft (second person) or expire a published contract; on its own"
    )
    # AA-1153: publishing a draft made by a rate-sheet import whose review has warnings needs this (409 otherwise).
    acknowledge_checks: bool | None = Field(default=None, description="the publisher saw the review warnings")
    # AA-1486: publishing a contract without cancellation tiers needs this (409 otherwise); 422 with any other change.
    no_tiers_reason: str | None = Field(
        default=None, max_length=500, description="with status published: why the contract has no cancellation tiers"
    )


def _payload(body: BaseModel) -> dict[str, Any]:
    data = body.model_dump(exclude_unset=True)
    if data.get("destination_id") is not None:
        data["destination_id"] = str(data["destination_id"])
    return data


@router.get("/suppliers")
async def list_suppliers(
    staff: CanRead,
    pool: Pool,
    q: Annotated[str | None, Query(max_length=200, description="name, code, contact name or e-mail")] = None,
    status: Annotated[str | None, Query(max_length=20, description="pending | active | inactive")] = None,
    approvable: Annotated[
        Literal["me"] | None, Query(description="me: pending suppliers the caller may activate now")
    ] = None,
    bank: Annotated[
        Literal["pending"] | None,
        Query(description="pending (with approvable=me): suppliers whose bank account change the caller may approve"),
    ] = None,
    category: Annotated[str | None, Query(max_length=20)] = None,
    country: Annotated[str | None, Query(max_length=2, min_length=2)] = None,
    hidden: Annotated[
        Literal["exclude", "include", "only"] | None, Query(description="hidden old suppliers: exclude (default)")
    ] = None,
    serves: Annotated[
        str | None, Query(max_length=2, min_length=2, description="own or served country (ISO-2)")
    ] = None,
    sort: Annotated[
        str | None, Query(max_length=30, description="company_name | updated_at | created_at, -desc")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return await service.list_suppliers(
            conn,
            q=q,
            status=status,
            category=category,
            country=country,
            sort=sort,
            limit=limit,
            offset=offset,
            approvable_by=staff if approvable == "me" else None,
            approvable_bank=bank == "pending",
            hidden=hidden,
            serves=serves,
            include_test=code_series.sees(staff),
        )


@router.get("/suppliers/summary")
async def supplier_summary(staff: CanRead, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return await service.summary(conn, include_test=code_series.sees(staff))


@router.post("/suppliers", status_code=201)
async def create_supplier(body: NewSupplier, staff: CanWrite, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        created = await service.create_supplier(conn, staff, _payload(body))
        return await service.get_supplier(conn, created["id"], staff)


@router.get("/suppliers/{supplier_ref}")
async def get_supplier(supplier_ref: SupplierRef, staff: CanRead, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return await service.get_supplier(conn, supplier_ref, staff)


@router.patch("/suppliers/{supplier_ref}")
async def patch_supplier(
    body: SupplierFields, supplier_ref: SupplierRef, staff: CanWrite, pool: Pool
) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        return await service.update_supplier(conn, staff, supplier_ref, _payload(body))


@router.post("/suppliers/{supplier_ref}/deactivate")
async def deactivate_supplier(
    supplier_ref: SupplierRef, staff: CanWrite, pool: Pool, body: Annotated[StatusNote | None, Body()] = None
) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        return await service.set_status(conn, staff, supplier_ref, "inactive", body.reason if body else None)


@router.post("/suppliers/{supplier_ref}/activate")
async def activate_supplier(
    supplier_ref: SupplierRef, staff: CanWrite, pool: Pool, body: Annotated[StatusNote | None, Body()] = None
) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        return await service.set_status(conn, staff, supplier_ref, "active", body.reason if body else None)


@router.post("/suppliers/{supplier_ref}/hide")
async def hide_supplier(body: HideBody, supplier_ref: SupplierRef, staff: CanWrite, pool: Pool) -> dict[str, Any]:
    """AA-1430: take an old supplier out of every picker (its history stays), optionally mapped to its replacement."""
    async with pool.acquire() as conn, conn.transaction():
        return await hiding.hide(conn, staff, supplier_ref, reason=body.reason, merged_into=body.merged_into)


@router.post("/suppliers/{supplier_ref}/unhide")
async def unhide_supplier(supplier_ref: SupplierRef, staff: CanWrite, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        return await hiding.unhide(conn, staff, supplier_ref)


@router.get("/suppliers/{supplier_ref}/contracts")
async def list_contracts(supplier_ref: SupplierRef, staff: CanRead, pool: Pool) -> dict[str, Any]:
    """The supplier's contracts; each with its structured ``payment`` terms (bk-060) and
    ``has_cancellation_tiers`` (AA-1486: false = publishing needs a reason), plus ``aa_default_payment``:
    what an agency booking priced by a contract takes for each value it leaves empty (AA-1355, S307 finding)."""
    async with pool.acquire() as conn:
        out = await service.list_contracts(conn, supplier_ref, staff)
        terms = await contract_terms.terms_many(conn, [c["id"] for c in out["items"]])
        for item in out["items"]:
            full = terms[item["id"]].out()
            item["payment"] = {k: full[k] for k in contract_terms.PAYMENT_FIELDS}
            item["has_cancellation_tiers"] = full["cancellation_tiers"] is not None
        out["aa_default_payment"] = await booking_terms.aa_default(conn)
        return out


@router.post("/suppliers/{supplier_ref}/contracts", status_code=201)
async def create_contract(body: NewContract, supplier_ref: SupplierRef, staff: CanWrite, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        return await service.create_contract(conn, staff, supplier_ref, _payload(body))


# Before /contracts/{contract_id}, so the path is not read as a contract id.
@router.get("/contracts/without-cancellation-tiers")
async def contracts_without_tiers(
    staff: CanRead,
    pool: Pool,
    supplier: Annotated[
        str | None, Query(min_length=1, max_length=64, description="Only this supplier's contracts (UUID or code)")
    ] = None,
) -> dict[str, Any]:
    """AA-1486: the published contracts not yet ended that have no cancellation tiers, with the reason given at
    publish (null for one published before a reason was asked)."""
    async with pool.acquire() as conn:
        return await contract_tiers.published_without(conn, supplier=supplier, include_test=code_series.sees(staff))


@router.get("/contracts/{contract_id}")
async def get_contract(contract_id: ContractId, staff: CanRead, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn:
        contract = await service.get_contract(conn, contract_id)
        return {**contract, "actions": {"publish": await service.publication(conn, staff, contract)}}


@router.get("/contracts/{contract_id}/review")
async def contract_review(contract_id: ContractId, _: CanRead, pool: Pool) -> dict[str, Any]:
    """AA-1153 (T10): the business checks and the diff against the supplier's previous contract, live, with the
    contract's seasons, hotel child prices and the rate-sheet import it came from (what the publisher reviews)."""
    async with pool.acquire() as conn:
        return await rate_review.review(conn, contract_id)


@router.patch("/contracts/{contract_id}")
async def patch_contract(body: ContractPatch, contract_id: ContractId, staff: CanWrite, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        return await service.update_contract(conn, staff, contract_id, _payload(body))


# ── Rate-sheet Excel import (AA-1029, root ADR 0005 d7 / d8) ─────────────────

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
RATE_SHEET_B64_MAX = (rate_sheet.MAX_BYTES * 4) // 3 + 4


@router.get("/rate-sheets/template")
async def rate_sheet_template(_: CanRead, pool: Pool) -> Response:
    """The empty AA rate-sheet workbook (Read me, Contract sheet, one sheet per service type; AA-1382: dropdowns on
    the code columns from a Lists sheet)."""
    async with pool.acquire() as conn:
        currencies = await template_lists.supplier_currencies(conn)
    return Response(
        content=rate_sheet.template(currencies),
        media_type=XLSX,
        headers={"Content-Disposition": 'attachment; filename="aa-rate-sheet-template.xlsx"'},
    )


@router.get("/contracts/{contract_id}/rate-sheet")
async def contract_rate_sheet(contract_id: ContractId, _: CanRead, pool: Pool) -> Response:
    """The contract as a filled rate-sheet workbook (rates, seasons, hotel children, inventory terms): edit it and
    import it back as a new draft contract (DRY RUN first; a second person publishes it)."""
    async with pool.acquire() as conn:
        data, name = await rate_sheet_export.export(conn, contract_id)
    return Response(content=data, media_type=XLSX, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/suppliers/{supplier_ref}/package-grid")
async def package_grid(supplier_ref: SupplierRef, _: CanRead, pool: Pool) -> Response:
    """AA-1379: the DMC's package grid (one tour per row, prefilled with the DMC's tours, a net per group size, the
    single supplement and child net, a currency list). Filled, it is imported like any rate sheet (``POST
    /booking/suppliers/{ref}/rate-sheets``, DRY RUN first); importing it again replaces its draft."""
    async with pool.acquire() as conn:
        data, name = await package_grid_export.export(conn, supplier_ref)
    return Response(content=data, media_type=XLSX, headers={"Content-Disposition": f'attachment; filename="{name}"'})


class RateSheetUpload(BaseModel):
    """The filled template as base64 (the staff BFF forwards JSON bodies only, like supplier photos)."""

    model_config = ConfigDict(extra="forbid")

    data_base64: str = Field(min_length=4, max_length=RATE_SHEET_B64_MAX)
    filename: str | None = Field(default=None, max_length=200)


@router.post("/suppliers/{supplier_ref}/rate-sheets")
async def import_rate_sheet(
    body: RateSheetUpload,
    supplier_ref: SupplierRef,
    staff: CanWrite,
    pool: Pool,
    dry_run: Annotated[bool, Query(description="validate and preview only; nothing is written")] = False,
) -> dict[str, Any]:
    """Upload a filled template. Creates one DRAFT contract with its rates, or 422 ``rate_sheet_invalid`` with every
    problem by sheet, row and column; a second person publishes the draft."""
    data = decode_sheet(body.data_base64)
    async with pool.acquire() as conn, conn.transaction():
        return await rate_sheet.import_sheet(conn, staff, supplier_ref, data, dry_run=dry_run, filename=body.filename)


def decode_sheet(text: str) -> bytes:
    try:
        data = base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError):
        raise Invalid("rate_sheet_not_xlsx", "the upload is not valid base64") from None
    if len(data) > rate_sheet.MAX_BYTES:
        raise Invalid("rate_sheet_too_large", "a rate sheet is at most 2 MB")
    return data


# ── Supplier pack (AA-1187): one workbook per supplier, Check then Import ────


@router.get("/supplier-packs/template")
async def supplier_pack_template(_: CanRead, pool: Pool) -> Response:
    """The blank supplier pack (Read me, Supplier, Hotels & room types, Services, Rates, Terms, and the live codes on a
    Lists sheet); no example data."""
    async with pool.acquire() as conn:
        lists = await pack_import.lists(conn)
    return Response(
        content=pack_template.build_workbook(lists),
        media_type=XLSX,
        headers={"Content-Disposition": 'attachment; filename="aa-supplier-pack-template.xlsx"'},
    )


@router.post("/supplier-packs")
async def import_supplier_pack(
    body: RateSheetUpload,
    staff: CanWrite,
    pool: Pool,
    dry_run: Annotated[
        bool, Query(description="check only: every problem by sheet and row, nothing is written")
    ] = False,
) -> dict[str, Any]:
    """Upload a filled supplier pack. Creates (or, on a re-import, matches) the supplier pending activation, its hotels
    and room types, its services and a draft contract with its rates and terms, in one transaction; or 422
    ``supplier_pack_invalid`` with every problem. A second person activates the supplier and publishes the contract."""
    data = decode_sheet(body.data_base64)
    async with pool.acquire() as conn, conn.transaction():
        return await pack_import.import_pack(conn, staff, data, dry_run=dry_run, filename=body.filename)


# ── DMC list (AA-1430): many suppliers in one sheet, a count-only run, then apply ────


class SupplierListExpect(BaseModel):
    """What the confirmation dialog showed for one row (the bucket, the diff as field:kind, the ids to hide)."""

    model_config = ConfigDict(extra="forbid")

    bucket: Literal["new", "matched", "unchanged", "possible_duplicate", "conflicting", "invalid"]
    diff: list[Annotated[str, Field(max_length=60)]] = Field(default_factory=list, max_length=40)
    hides: list[Annotated[str, Field(max_length=64)]] = Field(default_factory=list, max_length=200)


class SupplierListDecision(BaseModel):
    """The person's answer for one row: ``match`` for a possible duplicate (``new`` or a candidate's supplier code),
    ``update`` for a matched supplier (``all``, the fields to write, or ``skip``)."""

    model_config = ConfigDict(extra="forbid")

    row: int = Field(ge=2, description="the sheet row (row 1 holds the headers)")
    match: str | None = Field(default=None, max_length=64, pattern=r"^(new|[A-Za-z0-9-]{1,64})$")
    update: (
        Literal["all", "skip"] | Annotated[list[Annotated[str, Field(max_length=40)]], Field(max_length=40)] | None
    ) = Field(
        default=None, description="all, skip or the diff fields to write; none = only fill empty fields and add items"
    )
    expect: SupplierListExpect | None = Field(
        default=None, description="what the confirmation showed for the row; apply refuses (409) when it changed"
    )


class SupplierListUpload(RateSheetUpload):
    filename: str | None = Field(default=None, max_length=200, pattern=r"^[^\x00-\x1f\x7f]*$")
    expected_sha256: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$", description="the sha256 the count-only run returned (apply only)"
    )
    decisions: list[SupplierListDecision] | None = Field(
        default=None, max_length=5000, description="per-row answers (possible duplicates, matched suppliers)"
    )


@router.get("/supplier-lists/template")
async def supplier_list_template(_: CanRead, pool: Pool) -> Response:
    """The blank DMC list: one header row, one EXAMPLE row, the hidden template version and supplier code series."""
    async with pool.acquire() as conn:
        series = await code_series.series(conn)
    return Response(
        content=list_sheet.template(series),
        media_type=XLSX,
        headers={"Content-Disposition": 'attachment; filename="aa-dmc-list-template.xlsx"'},
    )


@router.post("/supplier-lists")
async def import_supplier_list(
    body: SupplierListUpload,
    staff: CanRead,
    pool: Pool,
    dry_run: Annotated[
        bool, Query(description="count-only: new / matched / possible duplicate / conflicting rows, nothing is written")
    ] = True,
) -> dict[str, Any]:
    """Count-only by default (``supply.read``). Apply (``dry_run=false`` with the sha256 of the count-only run;
    ``supply.write``) creates the new suppliers pending activation, writes the chosen fields of the matched ones and
    hides the replaced old suppliers, in one transaction and one import batch."""
    data = decode_sheet(body.data_base64)
    decisions = [d.model_dump() for d in body.decisions or []]
    async with pool.acquire() as conn, conn.transaction():
        return await list_import.run(
            conn,
            staff,
            data,
            dry_run=dry_run,
            expected_sha256=body.expected_sha256,
            filename=body.filename,
            decisions=decisions,
        )


@router.get("/supplier-lists/batches")
async def supplier_list_batches(_: CanRead, pool: Pool) -> dict[str, Any]:
    """The latest DMC list imports, newest first (who, when, file, counts, undone)."""
    async with pool.acquire() as conn:
        return {"items": await list_batches.recent(conn)}


@router.post("/supplier-lists/batches/{batch_id}/undo")
async def undo_supplier_list_batch(
    batch_id: Annotated[UUID, Path(description="the import batch id")], staff: CanWrite, pool: Pool
) -> dict[str, Any]:
    """Revert one import: field changes back, hidden suppliers shown again, created suppliers hidden (never deleted);
    409 when a supplier changed after it or it was undone already."""
    async with pool.acquire() as conn, conn.transaction():
        return await list_batches.undo(conn, staff, str(batch_id))
