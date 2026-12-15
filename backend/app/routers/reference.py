"""Read-only reference endpoints (settings rows, countries, currencies) and the admin audit log."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Annotated, Any

import asyncpg
from fastapi import APIRouter, Depends, Query

from app import audit, reference, rule_decisions
from app.agency_billing import currencies
from app.auth.staff import Staff, current_staff, get_pool, require
from app.b2b import quotes
from app.errors import Invalid
from app.ops import lifecycle
from app.pricing import engine
from app.suppliers import bank_accounts

router = APIRouter(prefix="/booking", tags=["reference"])

Pool = Annotated[asyncpg.Pool, Depends(get_pool)]
Me = Annotated[Staff, Depends(current_staff)]
CanReadAudit = Annotated[Staff, Depends(require("audit.read"))]


@router.get("/settings")
async def get_settings(_: Me, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return await reference.list_settings(conn)


@router.get("/countries")
async def list_countries(_: Me, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return {"items": await reference.list_countries(conn)}


def _usd_first(codes: frozenset[str]) -> list[str]:
    return sorted(codes, key=lambda c: (c != currencies.BASE, c))


@router.get("/currencies")
async def list_currencies(_: Me, pool: Pool) -> dict[str, Any]:
    """AA-1219: what the staff currency pickers may offer. ``enabled`` = the CIS Enabled currencies (AA-1191, USD
    first; USD only before CIS 498); ``selling`` = the pricing engine's selling currencies; ``quote`` = the B2B quote
    and tariff currencies. A picker offers ``enabled`` narrowed to its field's list (kit CurrencySelect), so the
    frontend keeps no currency list of its own."""
    async with pool.acquire() as conn:
        enabled = await currencies.enabled(conn)
    return {
        "enabled": list(enabled),
        "base": currencies.BASE,
        "selling": _usd_first(engine.SELLING_CURRENCIES),
        "quote": _usd_first(quotes.QUOTE_CURRENCIES),
    }


@router.get("/audit-logs")
async def list_audit_logs(
    staff: CanReadAudit,
    pool: Pool,
    actor: Annotated[str | None, Query(max_length=128, description="CIS user id")] = None,
    entity_type: Annotated[str | None, Query(max_length=60)] = None,
    entity_id: Annotated[uuid.UUID | None, Query()] = None,
    date_from: Annotated[date | None, Query(alias="from")] = None,
    date_to: Annotated[date | None, Query(alias="to", description="inclusive")] = None,
    q: Annotated[
        str | None, Query(max_length=200, description="text in the summary, action, record label or actor name")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    before: Annotated[str | None, Query(max_length=100, description="next_before of the previous page")] = None,
    owner_self_approved: Annotated[bool | None, Query(description="true: only business-owner self-approvals")] = None,
    auto_decided: Annotated[
        bool | None, Query(description="true: only the decisions a listed rule made on its own (Decided by rules)")
    ] = None,
    auto_rule: Annotated[str | None, Query(max_length=64, description="one rule's decisions (a listed rule)")] = None,
    action: Annotated[
        str | None, Query(max_length=80, description="one exact action, e.g. b2b_cancellation.contract_mismatch")
    ] = None,
    ops_days: Annotated[
        bool | None, Query(description="true: from / to are days of the ops time zone (ICT), as Today counts them")
    ] = None,
) -> dict[str, Any]:
    if auto_rule is not None and auto_rule not in rule_decisions.RULES:
        raise Invalid("unknown_rule", "auto_rule must be a listed rule")
    async with pool.acquire() as conn:
        out = await audit.list_logs(
            conn,
            actor=actor,
            entity_type=entity_type,
            entity_id=str(entity_id) if entity_id else None,
            date_from=date_from,
            date_to=date_to,
            q=q,
            before=before,
            limit=limit,
            owner_self_approved=owner_self_approved,
            # AA-1393: the supplier bank account rows only to who may list the bank accounts (as on the supplier page)
            hidden_families=bank_accounts.hidden_audit_families(staff),
            auto_decided=auto_decided,
            auto_rule=auto_rule,
            action=action,
            tz=await lifecycle.ops_timezone(conn) if ops_days else None,
        )
    if "by_rule" in out:
        out["by_rule"] = rule_decisions.by_rule_out(out["by_rule"])
    return out
