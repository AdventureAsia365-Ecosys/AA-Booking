"""AA-1394 — agency prices waiting for the caller's approval (the "Only you decide" band, :mod:`.decide`).

Read with the staff lists' own functions (:func:`app.b2b.agency_pricing.list_tier_discounts`, ``list_rate_cards``,
:func:`app.b2b.assortment.list_rules`), so a row is listed here exactly when its Agency tiers / Commercial page shows it
as pending with an Approve button (``status == 'pending'`` and ``can_approve``: maker-checker, or the business owner's
own row while the partner-price self-approval switches are on). The change is in words: the tier's or the card's
discount in force today against the new one, or the assortment rule in force against the new one.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import asyncpg

from app.auth.owner_reader import Reader
from app.b2b import agency_pricing, assortment
from app.owner_today.rows import item

TIERS_PAGE = "/pricing/agency-tiers"


def _pct(value: Any) -> str | None:
    return None if value is None else f"{(Decimal(str(value)) * 100).normalize():f}%"


def _waiting(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [r for r in rows if r["status"] == "pending" and r["can_approve"]]


def _in_force(rows: list[dict[str, Any]], same: Any) -> dict[str, Any] | None:
    return next((r for r in rows if r["status"] == "in_force" and same(r)), None)


def _discount(row: dict[str, Any], rows: list[dict[str, Any]]) -> dict[str, Any]:
    now = _in_force(rows, lambda r: r["tier_code"] == row["tier_code"])
    return item(
        "tier_discount",
        row["id"],
        f"Tier {row['tier_label']}",
        TIERS_PAGE,
        detail=f"From {row['valid_from'].isoformat()}",
        change={"before": _pct(now["discount_pct"]) if now else None, "after": _pct(row["discount_pct"])},
        since=row["created_at"],
    )


def _card(row: dict[str, Any], rows: list[dict[str, Any]]) -> dict[str, Any]:
    now = _in_force(rows, lambda r: r["partner_id"] == row["partner_id"] and r["trip_plan_id"] == row["trip_plan_id"])
    after = "Ends the contract rate" if row["ends_contract_rate"] else _pct(row["discount_pct"])
    scope = f"tour {row['source_id']}" if row["source_id"] else "whole catalogue"
    return item(
        "rate_card",
        row["id"],
        row["agency_name"],
        TIERS_PAGE,
        detail=f"Rate card, {scope}, from {row['valid_from'].isoformat()}",
        change={"before": _pct(now["discount_pct"]) if now else None, "after": after},
        since=row["created_at"],
    )


def _rule_words(row: dict[str, Any]) -> str:
    return assortment.describe(row["scope"], row["effect"], row["country_code"], row["source_id"])


def _rule(row: dict[str, Any], rows: list[dict[str, Any]]) -> dict[str, Any]:
    def same(r: dict[str, Any]) -> bool:
        keys = ("partner_id", "scope", "country_code", "trip_plan_id")
        return all(r[k] == row[k] for k in keys)

    now = _in_force(rows, same)
    return item(
        "assortment",
        row["id"],
        row["agency_name"],
        f"{TIERS_PAGE}/commercial?partner={row['partner_id']}",
        detail="Tours offered",
        change={"before": _rule_words(now) if now else None, "after": _rule_words(row)},
        since=row["created_at"],
    )


async def pending(conn: asyncpg.Connection, staff: Reader, n: int) -> dict[str, Any]:
    """``{count, oldest_at, items}``: every price row the caller may approve now, the oldest first."""
    today = datetime.now(UTC).date()  # the agency pricing routes' own day (app.routers.agency_pricing._today)
    discounts = await agency_pricing.list_tier_discounts(conn, staff, today=today)
    cards = await agency_pricing.list_rate_cards(conn, staff, today=today)
    rules = await assortment.list_rules(conn, staff)
    waiting = [(r["created_at"], _discount(r, discounts)) for r in _waiting(discounts)]
    waiting += [(r["created_at"], _card(r, cards)) for r in _waiting(cards)]
    waiting += [(r["created_at"], _rule(r, rules)) for r in _waiting(rules)]
    waiting.sort(key=lambda x: x[0])
    return {
        "count": len(waiting),
        "oldest_at": waiting[0][0] if waiting else None,
        "items": [x for _, x in waiting[:n]],
    }
