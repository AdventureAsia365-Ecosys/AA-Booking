"""Hide an old supplier, never delete it (AA-1430, bk-100; tech lead 17/12).

A hidden supplier leaves every picker (:data:`app.suppliers.list_fields.PICKABLE`, the supplier list unless asked
``hidden=include|only``) and keeps everything it already has: tours, trip plans, bookings, bills, audit rows. Its
status does not change (an active DMC may still serve the trips it holds). ``merged_into`` names the supplier of the new
list that replaces it (old name -> new), so a later pick follows the new one.

Rules: a reason is required; the replacement exists, is not the supplier itself and is not hidden; a supplier other
hidden suppliers point to is not hidden itself (409 ``supplier_is_merge_target``: no chains, re-point them first).
Hiding a hidden supplier again changes its reason or replacement. Unhiding clears the four columns. Each change is one
audit row (``supplier.hidden`` / ``supplier.unhidden``). Route right: ``supply.write``, like any supplier edit.
"""

from __future__ import annotations

from typing import Any

import asyncpg

from app import audit
from app.auth.staff import Staff
from app.errors import Conflict, Invalid
from app.suppliers import service

REASON_MAX = 300  # technical-constant: the bk-100 CHECK bound (suppliers_hidden_chk)


def _reason(value: str | None) -> str:
    text = " ".join((value or "").split())
    if not text:
        raise Invalid("hide_reason_required", "say why the supplier is hidden")
    if len(text) > REASON_MAX:
        raise Invalid("hide_reason_too_long", f"the reason is at most {REASON_MAX} characters")
    return text


async def _target(conn: asyncpg.Connection, current: dict[str, Any], ref: str | None) -> dict[str, Any] | None:
    if not ref:
        return None
    target = await service.resolve_supplier(conn, ref)
    if target["id"] == current["id"]:
        raise Invalid("merge_into_self", "a supplier is not replaced by itself")
    if target["hidden_at"] is not None:
        raise Conflict("merge_target_hidden", f"{target['code']} is hidden: pick a visible supplier")
    return target


async def hide(
    conn: asyncpg.Connection, staff: Staff, ref: str, *, reason: str | None, merged_into: str | None = None
) -> dict[str, Any]:
    """Hide ``ref`` (or change the reason / replacement of a hidden one); returns the supplier as stored."""
    note = _reason(reason)
    current = await service.resolve_supplier(conn, ref, lock=True)
    target = await _target(conn, current, merged_into)
    pointing = await conn.fetchval(
        "SELECT string_agg(code, ', ' ORDER BY code) FROM booking.suppliers WHERE merged_into = $1::uuid",
        current["id"],
    )
    if pointing:
        raise Conflict("supplier_is_merge_target", f"{pointing} point to {current['code']}: re-point them first")
    target_id = target["id"] if target else None
    if current["hidden_at"] is not None and (current["hidden_reason"], current["merged_into"]) == (note, target_id):
        return {**current, "changed": []}
    await conn.execute(
        "UPDATE booking.suppliers SET hidden_at = coalesce(hidden_at, now()), hidden_by = coalesce(hidden_by, $2),"
        " hidden_reason = $3, merged_into = $4::uuid, updated_by = $2 WHERE id = $1::uuid",
        current["id"],
        staff.cis_user_id,
        note,
        target_id,
    )
    replaced_by = f"{target['code']} {target['company_name']}" if target else None
    await audit.record(
        conn,
        actor_type="staff",
        actor_ref=staff.cis_user_id,
        action="supplier.hidden",
        entity_type="supplier",
        entity_id=current["id"],
        before={k: current[k] for k in ("hidden_at", "hidden_reason", "merged_into")},
        after={"hidden_reason": note, "merged_into": target_id, "merged_into_code": target and target["code"]},
        entity_label=f"{current['code']} {current['company_name']}",
        summary="Hidden" + (f", replaced by {replaced_by}" if replaced_by else "") + f": {note}",
    )
    return {**await service.resolve_supplier(conn, current["id"]), "changed": ["hidden"]}


async def unhide(conn: asyncpg.Connection, staff: Staff, ref: str) -> dict[str, Any]:
    """Bring a hidden supplier back into the pickers."""
    current = await service.resolve_supplier(conn, ref, lock=True)
    if current["hidden_at"] is None:
        return {**current, "changed": []}
    await conn.execute(
        "UPDATE booking.suppliers SET hidden_at = NULL, hidden_by = NULL, hidden_reason = NULL, merged_into = NULL,"
        " updated_by = $2 WHERE id = $1::uuid",
        current["id"],
        staff.cis_user_id,
    )
    await audit.record(
        conn,
        actor_type="staff",
        actor_ref=staff.cis_user_id,
        action="supplier.unhidden",
        entity_type="supplier",
        entity_id=current["id"],
        before={k: current[k] for k in ("hidden_at", "hidden_reason", "merged_into")},
        after={"hidden_at": None},
        entity_label=f"{current['code']} {current['company_name']}",
        summary="Shown again in the pickers",
    )
    return {**await service.resolve_supplier(conn, current["id"]), "changed": ["hidden"]}
