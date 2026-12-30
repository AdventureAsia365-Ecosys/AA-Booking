"""Staff endpoints for agency price tiers and contract rate cards (AA-1030, bk-043; root ADR 0019 b15).

``/booking/pricing/partner-tiers`` lists the tiers with the discount in force and the margin it leaves under the
``b2b`` rule; ``POST`` adds a tier, ``PATCH /{code}`` relabels or reorders one. ``/booking/pricing/partner-tier-
discounts`` and ``/booking/pricing/partner-rate-cards`` (GET list, POST new pending row, POST ``/{id}/approve``)
manage the dated discount rows with maker-checker, like the pricing rules (``app.routers.pricing``); a rate card with
``discount_pct: null`` is an end card (ends the contract rate of its scope, back to the tier).
``/booking/pricing/partner-terms`` lists every B2B partner with its tier and discount today; ``PATCH /{partner_id}``
moves a partner to another tier (audited). Reads need ``pricing.read``, writes ``pricing.write``, approvals
``pricing.approve`` (AA-1155 T4.1). Service: ``app.b2b.agency_pricing``.

AA-1030 G3: ``GET /booking/pricing/partner-tariffs/{partner_id}`` is one partner's tariff (its own price per tour,
season and pax band, priced by the quote engine, ``app.b2b.tariff``) as JSON, or as the CSV the agency downloads from
``GET /booking/b2b/v1/tariff`` (``?format=csv``); ``pricing.read``. The JSON also lists the matrix rows that cannot be
quoted (``unpriced``, with the reason) and the rate card behind each row.

AA-1189 D2 (bk-079): ``/booking/pricing/partner-assortment`` (GET list ``?partner_id=``, POST a new pending rule, POST
``/{id}/approve``) manages the per-agency assortment rules with the same maker-checker (``app.b2b.assortment``), and
``GET /booking/pricing/partner-assortment/{partner_id}/preview`` says what the agency sees under the rules in force
(offered N of M catalog tours, the tours left out and why): the "Commercial" panel of the agency in Booking admin.
AA-1447 (bk-103): ``GET`` / ``PUT /booking/pricing/tour-dmcs/{source_id}`` reads and sets one tour's choice of
which DMC prices agencies see (``one``: the chosen DMC, ``all``: every DMC with a ready package) and its chosen DMC;
``GET /booking/pricing/partner-dmc-display?partner_id=``, ``PUT`` and ``DELETE …/{id}`` manage one agency's override
(one tour or every tour). Audited, no maker-checker (``app.b2b.dmc_choice``).
AA-1438: ``GET /booking/pricing/tour-dmc-suggestions`` (``pricing.read``) lists every CIS trip plan with the operating
DMC suggested from the CIS tour-supplier link; ``POST …/confirm`` and ``POST …/undo`` (``pricing.write``) fill empty
suppliers with the suggestions (capped by a Pricing > Policy setting) and undo one confirm. Service:
``app.catalog.tour_dmc_suggest``.
The reads of one agency (the two lists with ``?partner_id=``, the preview, the tariff) answer 404 ``partner_not_found``
for an id that is no B2B partner (AA-1189, S300), never an empty list.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

import asyncpg
from fastapi import APIRouter, Depends, Path, Query, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.auth.staff import Staff, get_pool, require
from app.b2b import agency_pricing, assortment, dmc_choice, tariff
from app.b2b.errors import B2BError
from app.catalog import tour_dmc_suggest
from app.errors import Invalid, NotFound, Unavailable
from app.suppliers import code_series

router = APIRouter(prefix="/booking/pricing", tags=["pricing"])

CanPrice = Annotated[Staff, Depends(require("pricing.read"))]
CanWritePricing = Annotated[Staff, Depends(require("pricing.write"))]
CanApprovePricing = Annotated[Staff, Depends(require("pricing.approve"))]  # AA-1155 T4.1
Pool = Annotated[asyncpg.Pool, Depends(get_pool)]
# AA-1189 (S300): every read of one agency answers 404 ``partner_not_found`` for an id that is no B2B partner.
PARTNER_NOT_FOUND: dict[int | str, dict[str, Any]] = {
    404: {"description": "partner_not_found: no B2B partner with this id"}
}

TierCode = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{1,31}$")]
Discount = Annotated[Decimal, Field(ge=0, lt=Decimal("0.5"), max_digits=5, decimal_places=4, allow_inf_nan=False)]


def _today() -> date:
    return datetime.now(UTC).date()


class TierCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: TierCode
    label: str = Field(min_length=1, max_length=60)
    sort_order: int = Field(default=0, ge=0, le=999)


class TierPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str | None = Field(default=None, min_length=1, max_length=60)
    sort_order: int | None = Field(default=None, ge=0, le=999)


class TierDiscountCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tier_code: TierCode
    discount_pct: Discount
    valid_from: date
    note: str | None = Field(default=None, max_length=500)


class RateCardCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    partner_id: uuid.UUID
    source_id: str | None = Field(default=None, min_length=1, max_length=128)
    # Required; null = an end card (ends the contract rate of this scope from valid_from, back to the tier).
    discount_pct: Discount | None
    valid_from: date
    valid_to: date | None = None
    contract_ref: str | None = Field(default=None, max_length=120)
    note: str | None = Field(default=None, max_length=500)


class AssortmentRuleCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    partner_id: uuid.UUID
    scope: Literal["mode", "country", "trip_plan"]
    # mode: all | allow_list; country / trip_plan: allow | deny | inherit (inherit removes the rule of that scope)
    effect: Literal["all", "allow_list", "allow", "deny", "inherit"]
    country_code: str | None = Field(default=None, pattern=r"^[A-Za-z]{2}$")
    source_id: str | None = Field(default=None, min_length=1, max_length=128)
    note: str | None = Field(default=None, max_length=500)


class TourDmcSet(BaseModel):
    """AA-1447: one tour's choice; ``supplier_id`` makes that DMC's ready package the tour's chosen DMC."""

    model_config = ConfigDict(extra="forbid")

    dmc_display: Literal["one", "all"]
    supplier_id: uuid.UUID | None = None


class DmcConfirmItem(BaseModel):
    """AA-1438: one suggestion to confirm: the plan's catalog key and the suggested DMC it confirms."""

    model_config = ConfigDict(extra="forbid")

    source_id: str = Field(min_length=1, max_length=128)
    supplier_id: uuid.UUID


class DmcConfirm(BaseModel):
    """AA-1438: explicit ``items`` or ``all_pending`` (every plan with a suggestion and no supplier), not both."""

    model_config = ConfigDict(extra="forbid")

    items: list[DmcConfirmItem] | None = Field(default=None, min_length=1)
    all_pending: bool = False

    @model_validator(mode="after")
    def _one_way(self) -> DmcConfirm:
        if (self.items is None) == (not self.all_pending):
            raise ValueError("send either items or all_pending: true")
        return self


class DmcUndo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    batch_id: uuid.UUID


class PartnerDmcSet(BaseModel):
    """AA-1447: one agency's override for one tour (``source_id``) or every tour (none)."""

    model_config = ConfigDict(extra="forbid")

    partner_id: uuid.UUID
    source_id: str | None = Field(default=None, min_length=1, max_length=128)
    dmc_display: Literal["one", "all"]
    supplier_id: uuid.UUID | None = None  # a one-tour row in mode one only: the DMC this agency is shown
    note: str | None = Field(default=None, max_length=dmc_choice.NOTE_MAX)


class PartnerTierPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tier_code: TierCode


# ── Tiers ────────────────────────────────────────────────────────────────────


@router.get("/partner-tiers")
async def list_partner_tiers(_: CanPrice, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return await agency_pricing.list_tiers(conn, today=_today())


@router.post("/partner-tiers", status_code=201)
async def create_partner_tier(body: TierCreate, staff: CanWritePricing, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        return await agency_pricing.create_tier(conn, staff, body.model_dump(), today=_today())


@router.patch("/partner-tiers/{code}")
async def update_partner_tier(
    code: Annotated[str, Path(pattern=r"^[a-z][a-z0-9_]{1,31}$")], body: TierPatch, staff: CanWritePricing, pool: Pool
) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        return await agency_pricing.update_tier(conn, staff, code, body.model_dump(exclude_unset=True), today=_today())


# ── Tier discounts ───────────────────────────────────────────────────────────


@router.get("/partner-tier-discounts")
async def list_tier_discounts(
    staff: CanPrice,
    pool: Pool,
    tier_code: Annotated[str | None, Query(pattern=r"^[a-z][a-z0-9_]{1,31}$")] = None,
    limit: Annotated[int, Query(ge=1, le=agency_pricing.MAX_ROWS)] = agency_pricing.MAX_ROWS,
) -> dict[str, Any]:
    today = _today()
    async with pool.acquire() as conn:
        items = await agency_pricing.list_tier_discounts(conn, staff, today=today, tier_code=tier_code, limit=limit)
    return {"items": items, "today": today}


@router.post("/partner-tier-discounts", status_code=201)
async def create_tier_discount(body: TierDiscountCreate, staff: CanWritePricing, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        return await agency_pricing.create_tier_discount(conn, staff, body.model_dump(), today=_today())


@router.post("/partner-tier-discounts/{row_id}/approve")
async def approve_tier_discount(row_id: uuid.UUID, staff: CanApprovePricing, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        return await agency_pricing.approve_tier_discount(conn, staff, str(row_id), today=_today())


# ── Contract rate cards ──────────────────────────────────────────────────────


@router.get("/partner-rate-cards", responses=PARTNER_NOT_FOUND)
async def list_rate_cards(
    staff: CanPrice,
    pool: Pool,
    partner_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=agency_pricing.MAX_ROWS)] = agency_pricing.MAX_ROWS,
) -> dict[str, Any]:
    today = _today()
    async with pool.acquire() as conn:
        items = await agency_pricing.list_rate_cards(
            conn, staff, today=today, partner_id=str(partner_id) if partner_id else None, limit=limit
        )
    return {"items": items, "today": today}


@router.post("/partner-rate-cards", status_code=201)
async def create_rate_card(body: RateCardCreate, staff: CanWritePricing, pool: Pool) -> dict[str, Any]:
    data = body.model_dump()
    data["partner_id"] = str(body.partner_id)
    async with pool.acquire() as conn, conn.transaction():
        return await agency_pricing.create_rate_card(conn, staff, data, today=_today())


@router.post("/partner-rate-cards/{row_id}/approve")
async def approve_rate_card(row_id: uuid.UUID, staff: CanApprovePricing, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        return await agency_pricing.approve_rate_card(conn, staff, str(row_id), today=_today())


# ── Assortment (AA-1189 D2) ──────────────────────────────────────────────────


@router.get("/partner-assortment", responses=PARTNER_NOT_FOUND)
async def list_assortment_rules(
    staff: CanPrice,
    pool: Pool,
    partner_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=assortment.MAX_ROWS)] = assortment.MAX_ROWS,
) -> dict[str, Any]:
    async with pool.acquire() as conn:
        items = await assortment.list_rules(
            conn, staff, partner_id=str(partner_id) if partner_id else None, limit=limit
        )
    return {"items": items}


@router.post("/partner-assortment", status_code=201)
async def create_assortment_rule(body: AssortmentRuleCreate, staff: CanWritePricing, pool: Pool) -> dict[str, Any]:
    data = body.model_dump()
    data["partner_id"] = str(body.partner_id)
    async with pool.acquire() as conn, conn.transaction():
        return await assortment.create_rule(conn, staff, data)


@router.post("/partner-assortment/{row_id}/approve")
async def approve_assortment_rule(row_id: uuid.UUID, staff: CanApprovePricing, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        return await assortment.approve_rule(conn, staff, str(row_id))


@router.get("/partner-assortment/{partner_id}/preview", responses=PARTNER_NOT_FOUND)
async def preview_assortment(partner_id: uuid.UUID, _: CanPrice, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return await assortment.preview(conn, str(partner_id))


# ── Several DMCs per tour (AA-1447) ──────────────────────────────────────────


@router.get("/tour-dmcs/{source_id}")
async def get_tour_dmcs(
    source_id: Annotated[str, Path(min_length=1, max_length=128)], _: CanPrice, pool: Pool
) -> dict[str, Any]:
    """One tour's DMCs (each with a ready package), its chosen DMC, its choice and the agency overrides for it."""
    async with pool.acquire() as conn:
        return await dmc_choice.tour_view(conn, source_id, _today())


@router.put("/tour-dmcs/{source_id}")
async def set_tour_dmcs(
    source_id: Annotated[str, Path(min_length=1, max_length=128)], body: TourDmcSet, staff: CanWritePricing, pool: Pool
) -> dict[str, Any]:
    data = {"dmc_display": body.dmc_display, "supplier_id": str(body.supplier_id) if body.supplier_id else None}
    async with pool.acquire() as conn, conn.transaction():
        return await dmc_choice.set_tour(conn, staff, source_id, data, _today())


# ── Suggested operating DMC from the CIS tour-supplier link (AA-1438) ────────


@router.get("/tour-dmc-suggestions")
async def list_tour_dmc_suggestions(
    staff: CanPrice,
    pool: Pool,
    state: Literal["pending", "set", "none"] | None = None,
    source_id: Annotated[str | None, Query(min_length=1, max_length=128)] = None,
) -> dict[str, Any]:
    """Every CIS trip plan (or one tour, ``source_id``: AA-1455): its supplier now, the suggested DMC and why
    (``cis_link``, ``merged_from_hidden``)."""
    async with pool.acquire() as conn:
        return await tour_dmc_suggest.suggestions(conn, state, source_id, include_test=code_series.sees(staff))


@router.post("/tour-dmc-suggestions/confirm")
async def confirm_tour_dmc_suggestions(body: DmcConfirm, staff: CanWritePricing, pool: Pool) -> dict[str, Any]:
    """Fill the empty supplier of the given plans (or of every pending one) with the suggestion; audited, capped by
    ``tour_dmc_confirm_max``; a supplier staff set is never overwritten."""
    wanted = [{"source_id": i.source_id, "supplier_id": str(i.supplier_id)} for i in body.items] if body.items else None
    async with pool.acquire() as conn, conn.transaction():
        return await tour_dmc_suggest.confirm(conn, staff, wanted, _today())


@router.post("/tour-dmc-suggestions/undo")
async def undo_tour_dmc_suggestions(body: DmcUndo, staff: CanWritePricing, pool: Pool) -> dict[str, Any]:
    """Clear the suppliers one confirm set (``batch_id``), where still unchanged; audited."""
    async with pool.acquire() as conn, conn.transaction():
        return await tour_dmc_suggest.undo(conn, staff, str(body.batch_id))


@router.get("/partner-dmc-display", responses=PARTNER_NOT_FOUND)
async def list_partner_dmc_display(partner_id: uuid.UUID, _: CanPrice, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return {"items": await dmc_choice.list_overrides(conn, str(partner_id))}


@router.put("/partner-dmc-display")
async def set_partner_dmc_display(body: PartnerDmcSet, staff: CanWritePricing, pool: Pool) -> dict[str, Any]:
    data = body.model_dump()
    data["partner_id"] = str(body.partner_id)
    data["supplier_id"] = str(body.supplier_id) if body.supplier_id else None
    async with pool.acquire() as conn, conn.transaction():
        return await dmc_choice.set_override(conn, staff, data)


@router.delete("/partner-dmc-display/{override_id}")
async def remove_partner_dmc_display(override_id: uuid.UUID, staff: CanWritePricing, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        return await dmc_choice.remove_override(conn, staff, str(override_id))


# ── Partners and their tier ──────────────────────────────────────────────────


@router.get("/partner-terms")
async def list_partner_terms(_: CanPrice, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return await agency_pricing.list_partner_terms(conn, today=_today())


@router.patch("/partner-terms/{partner_id}")
async def set_partner_tier(
    partner_id: uuid.UUID, body: PartnerTierPatch, staff: CanWritePricing, pool: Pool
) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        return await agency_pricing.set_partner_tier(conn, staff, str(partner_id), body.tier_code, today=_today())


# ── Agency tariff (AA-1030 G3) ───────────────────────────────────────────────

PARTNER_SQL = """
SELECT p.id::text AS id, p.agency_name, p.status, p.billing_currency::text AS billing_currency, p.tier_code,
       t.label AS tier_label
FROM booking.b2b_partners p JOIN booking.partner_tiers t ON t.code = p.tier_code
WHERE p.id = $1::uuid
"""


@router.get(
    "/partner-tariffs/{partner_id}",
    responses={200: {"content": {"application/json": {}, "text/csv": {}}}, **PARTNER_NOT_FOUND},
)
async def get_partner_tariff(
    partner_id: uuid.UUID,
    _: CanPrice,
    pool: Pool,
    currency: Annotated[str, Query(pattern=r"^[A-Z]{3}$")] = "USD",
    source_id: Annotated[str | None, Query(min_length=1, max_length=128)] = None,
    format: Annotated[Literal["json", "csv"], Query()] = "json",  # noqa: A002 — the query parameter's name
) -> Any:
    today = _today()
    async with pool.acquire() as conn:
        partner = await conn.fetchrow(PARTNER_SQL, str(partner_id))
        if partner is None:
            raise NotFound("partner_not_found", "no B2B partner with this id")
        try:
            body = await tariff.build(
                conn, partner_id=str(partner_id), currency=currency, on=today, source_id=source_id
            )
        except B2BError as exc:
            if exc.error == "invalid":
                raise Invalid("invalid_currency", exc.message) from None
            raise Unavailable("tariff_unavailable", exc.message) from None
    if format == "csv":
        name = tariff.filename(partner["agency_name"], currency, today)
        return Response(
            tariff.to_csv(body),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"},
        )
    return {
        **body,
        "partner": {
            k: partner[k] for k in ("id", "agency_name", "status", "billing_currency", "tier_code", "tier_label")
        },
    }
