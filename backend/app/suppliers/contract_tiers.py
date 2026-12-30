"""Publishing a supplier contract without cancellation tiers (AA-1486 item 3).

A contract without cancellation tiers (``booking.supplier_contract_terms.cancellation_tiers``) gives no supplier fee
when a booking is cancelled (:mod:`app.b2b.cancel_costs` answers ``no_tiers``): staff then find the fee by hand. So a
draft without tiers is published only with a stated reason, for every supplier category.

- :func:`pop_reason`: ``no_tiers_reason`` goes with ``status=published`` only (422 with any other body).
- :func:`require_reason`: 409 ``cancellation_tiers_missing`` without tiers and without a reason; else what the
  publish audit row keeps (``after.no_cancellation_tiers_reason``, trimmed). With tiers a reason is ignored. The caller
  holds the contract's row lock, which every change of its terms takes too.
- :func:`published_without`: the published contracts not yet ended that have no tiers, with the reason when one was
  given (none for a contract published before the rule). Read only: no published contract is changed."""

from __future__ import annotations

from typing import Any

import asyncpg

from app.errors import Conflict, Invalid
from app.suppliers import code_series

REASON = "no_tiers_reason"
AUDIT_KEY = "no_cancellation_tiers_reason"

HAS_TIERS = """
SELECT EXISTS (SELECT 1 FROM booking.supplier_contract_terms t
               WHERE t.supplier_contract_id = $1::uuid AND t.cancellation_tiers IS NOT NULL) AS ok
"""


def pop_reason(changes: dict[str, Any], status: str | None) -> str | None:
    """Take the reason out of a PATCH body: trimmed, None when absent or blank."""
    if REASON not in changes:
        return None
    if status != "published":
        raise Invalid("reason_without_publish", f"{REASON} goes with status published only")
    return (changes.pop(REASON) or "").strip() or None


async def require_reason(conn: asyncpg.Connection, contract_id: str, reason: str | None) -> dict[str, str]:
    """What the publish audit row adds: the reason for a contract without tiers, nothing for one with tiers."""
    if await conn.fetchval(HAS_TIERS, contract_id):
        return {}
    if reason is None:
        raise Conflict(
            "cancellation_tiers_missing",
            "this contract has no cancellation tiers, so the supplier's cancellation fee cannot be worked out; add the"
            " tiers to the contract terms, or give a reason to publish without them",
        )
    return {AUDIT_KEY: reason}


async def published_without(
    conn: asyncpg.Connection, *, supplier: str | None = None, include_test: bool = False
) -> dict[str, Any]:
    """Published contracts not yet ended without cancellation tiers; ``supplier`` (UUID or code) narrows it to one.
    AA-1489: a test supplier's contracts only with ``include_test`` or when it is the one asked for."""
    from app.suppliers.service import LIVE_CONTRACT  # noqa: PLC0415 — circular: service calls this module

    rows = await conn.fetch(
        f"""
        SELECT k.id::text AS id, k.title, k.reference, k.valid_from, k.valid_to, k.published_at,
               s.id::text AS supplier_id, s.code AS supplier_code, s.company_name AS supplier_name,
               p.reason
        FROM booking.supplier_contracts k
        JOIN booking.suppliers s ON s.id = k.supplier_id
        LEFT JOIN booking.supplier_contract_terms t ON t.supplier_contract_id = k.id
        LEFT JOIN LATERAL (
            SELECT l.after ->> '{AUDIT_KEY}' AS reason FROM booking.audit_logs l
            WHERE l.entity_type = 'supplier_contract' AND l.entity_id = k.id
              AND l.action = 'supplier_contract.published'
            ORDER BY l.created_at DESC LIMIT 1
        ) p ON true
        WHERE {LIVE_CONTRACT} AND t.cancellation_tiers IS NULL
          AND ($1::text IS NULL OR s.id::text = $1::text OR s.code = $1::text)
          AND {code_series.unless("$2")}
        ORDER BY s.company_name, k.valid_from, k.id
        """,  # noqa: S608 — constants
        supplier,
        include_test or supplier is not None,
    )
    return {"items": [dict(r) for r in rows]}
