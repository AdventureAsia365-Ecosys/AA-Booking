"""The operating DMC of each trip plan, suggested from the CIS tour-supplier link (AA-1438).

CIS knows the AA supplier of most live tours: ``catalog.v_tour_supplier_v1`` (CIS 557, contract
``catalog.tour_supplier.v1``, SELECT to role ``booking`` only; ``supplier_id`` is a ``booking.suppliers`` id, the
CIS picker reads ``booking.v_supply_suppliers``). Booking reads it (never writes CIS) and suggests
``trip_plans.supplier_id`` for every plan that has none; staff confirm the suggestions in bulk.

- **Feature-detected** (:func:`app.catalog.liveness.view_ready`): before CIS 557 is applied, or without the grant, the
  list answers ``view_ready: false`` with no suggestion and a confirm is 503 ``catalog_view_unavailable``.
- **Which DMC** (:func:`resolve`, pure): the linked supplier; an old DMC that is hidden and was merged into another
  (``merged_into``, AA-1430 bk-100) is replaced by its target, following the chain (reason ``merged_from_hidden``,
  else ``cis_link``). A supplier that is hidden (and not merged), not ``active`` or ``pending``, or not in the ``dmc``
  category is never suggested (``skip_reason`` says why). A ``pending`` DMC (waiting for activation) is suggested and
  can be confirmed (tech lead S317): the plan still cannot sell until the supplier is active (operability N3).
- **Confirm** (:func:`confirm`, ``pricing.write``): explicit items (each naming the suggestion it confirms) or every
  pending plan. It only fills an empty ``supplier_id`` (the UPDATE itself requires it NULL): a supplier staff set is
  never overwritten. At most ``tour_dmc_confirm_max`` plans per call (Pricing > Policy, bk-105); more explicit items
  are refused (422 ``too_many_items``), "every pending" stops there and says how many are left.
- **SYNTHETIC fence** (AA-1469, root ADR 0006a A10e-12): a confirm never gives a SYNTHETIC plan (priced, and only by
  the E2E pricing maker's synthetic supply: :data:`PLAN_FENCE_SQL`) a DMC that is not the maker's synthetic one, nor a
  plan that is not SYNTHETIC the maker's synthetic DMC (:data:`SUPPLIER_FENCE_SQL`). Such a plan is skipped with
  ``synthetic_plan_real_dmc`` / ``synthetic_dmc_real_plan`` (explicit items and "every pending" alike, before the
  cap), so a rehearsal tour never routes mail to a real supplier and a real tour never to a test one. The fragments
  are the A10e-12 tour rule's (:mod:`app.auth.e2e_staff_tours`, minus its chosen-DMC clause, which is what a confirm
  sets, and its agency clause, which is about bookings, not supply); they go with the A10 family at go-live (AA-1054).
- **Audit and undo**: one ``trip_plan.dmc_suggestion_confirmed`` row per plan (before / after, the reason, the CIS
  supplier and the confirm's ``batch_id``); :func:`undo` clears the plans of one batch whose supplier is still the
  confirmed one (``trip_plan.dmc_suggestion_undone``), so a bulk confirm is reversible from its audit rows.

Staff only (``pricing.read`` / ``pricing.write``): no agency route reads this, and the agency API never names a DMC
(root ADR 0024 d13, ``test_b2b_data_filter``).
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

import asyncpg

from app import audit
from app.auth.e2e_staff import E2E_PRICING_MAKER_EMAIL
from app.auth.e2e_staff_sql import COMPONENTS_OK, MAKER, PACKAGES_OK, PRICED, SUPPLIER_JOIN
from app.auth.staff import Staff
from app.b2b import sale_dmc
from app.catalog import cost_sheet, liveness
from app.errors import Invalid, Unavailable
from app.pricing import policy_params_price_versions as keys
from app.pricing import policy_values
from app.suppliers import code_series

VIEW = liveness.View("catalog", "v_tour_supplier_v1", ("source_system", "source_id", "supplier_id", "updated_at"))
CIS_LINK = "cis_link"
MERGED = "merged_from_hidden"
PENDING = "pending"  # no supplier yet, a suggestion exists
# Supplier statuses a suggestion may name: active, or pending activation (S317; selling still needs active, N3).
SUGGESTABLE_STATUSES = frozenset({"active", "pending"})
SET = "set"  # staff already set a supplier (never overwritten)
NONE = "none"  # no supplier and nothing to suggest (skip_reason says why)
STATES = (PENDING, SET, NONE)
CONFIRMED = "trip_plan.dmc_suggestion_confirmed"
# Skip reasons of the SYNTHETIC fence (AA-1469).
SYNTHETIC_PLAN_REAL_DMC = "synthetic_plan_real_dmc"
SYNTHETIC_DMC_REAL_PLAN = "synthetic_dmc_real_plan"
UNDONE = "trip_plan.dmc_suggestion_undone"

PLANS_SQL = f"""
SELECT p.id::text AS plan_id, p.source_id, p.supplier_id::text AS supplier_id,
       v.source_id IS NOT NULL AS in_catalog, v.supplier_id::text AS cis_supplier_id, v.updated_at AS linked_at,
       t.sku, t.title
FROM booking.trip_plans p
LEFT JOIN {VIEW.qualified} v ON v.source_system = p.source_system AND v.source_id = p.source_id
LEFT JOIN catalog.v_tour t ON t.source_system = p.source_system AND t.source_id = p.source_id
WHERE p.source_system = 'cis' AND ($1::text[] IS NULL OR p.source_id = ANY($1::text[]))
ORDER BY p.source_id
"""  # noqa: S608 — a constant view name
# The linked suppliers and every supplier they were merged into (UNION ends a merge cycle).
SUPPLIERS_SQL = """
WITH RECURSIVE chain AS (
    SELECT s.id, s.code, s.company_name, s.status, s.hidden_at, s.merged_into, s.categories
    FROM booking.suppliers s WHERE s.id = ANY($1::uuid[])
    UNION
    SELECT n.id, n.code, n.company_name, n.status, n.hidden_at, n.merged_into, n.categories
    FROM booking.suppliers n JOIN chain c ON n.id = c.merged_into
)
SELECT id::text AS id, code, company_name, status, hidden_at IS NOT NULL AS hidden, merged_into::text AS merged_into,
       categories
FROM chain
"""
FILL_SQL = (
    "UPDATE booking.trip_plans SET supplier_id = $2::uuid, updated_by = $3"
    " WHERE id = $1::uuid AND supplier_id IS NULL RETURNING id"
)
BATCH_SQL = (
    "SELECT entity_id::text AS plan_id, after->>'supplier_id' AS supplier_id, after->>'source_id' AS source_id"
    " FROM booking.audit_logs WHERE action = $1 AND entity_type = 'trip_plan' AND after->>'batch_id' = $2"
    " ORDER BY after->>'source_id'"
)
CLEAR_SQL = (
    "UPDATE booking.trip_plans SET supplier_id = NULL, updated_by = $3"
    " WHERE id = $1::uuid AND supplier_id = $2::uuid RETURNING id"
)
# AA-1469: $1 the plan ids, $2 the E2E pricing maker's address. A plan is SYNTHETIC when it has a price source and
# every one is the maker's synthetic supply (the A10e-12 tour rule without its chosen-DMC and agency clauses).
PLAN_SYNTHETIC_EXPR = "(" + " AND ".join((PRICED, COMPONENTS_OK, PACKAGES_OK)) + ")"
PLAN_FENCE_SQL = (
    "SELECT tp.id::text AS plan_id, " + PLAN_SYNTHETIC_EXPR + " AS synthetic"  # noqa: S608 — constant fragments
    " FROM booking.trip_plans tp WHERE tp.id = ANY($1::uuid[])"
)
# $1 the supplier ids, $2 the maker's address: the maker created it and its name starts with the synthetic mark
# (A10e-3).
SUPPLIER_SYNTHETIC_EXPR = MAKER.format(u="su", a="s")
SUPPLIER_FENCE_SQL = (
    "SELECT s.id::text AS supplier_id, " + SUPPLIER_SYNTHETIC_EXPR + " AS synthetic"  # noqa: S608 — constant fragments
    " FROM booking.suppliers s" + SUPPLIER_JOIN + " WHERE s.id = ANY($1::uuid[])"
)


@dataclass(frozen=True)
class Supplier:
    id: str
    code: str
    name: str
    status: str
    hidden: bool
    merged_into: str | None
    categories: tuple[str, ...]

    def out(self) -> dict[str, Any]:
        return {"id": self.id, "code": self.code, "name": self.name}


@dataclass(frozen=True)
class Suggestion:
    supplier: Supplier | None
    reason: str | None  # CIS_LINK | MERGED when supplier is set
    skip_reason: str | None  # why nothing is suggested


def supplier_of(row: Mapping[str, Any]) -> Supplier:
    return Supplier(row["id"], row["code"], row["company_name"], row["status"], bool(row["hidden"]),
                    row["merged_into"], tuple(row["categories"] or ()))  # fmt: skip


def resolve(cis_supplier_id: str | None, suppliers: Mapping[str, Supplier], *, in_catalog: bool = True) -> Suggestion:
    """The DMC to suggest for a CIS link. Pure."""
    if not in_catalog:
        return Suggestion(None, None, "not_in_catalog")
    if cis_supplier_id is None:
        return Suggestion(None, None, "not_linked")
    found = suppliers.get(cis_supplier_id)
    if found is None:
        return Suggestion(None, None, "unknown_supplier")
    reason, seen = CIS_LINK, {found.id}
    while found.hidden and found.merged_into:
        target = suppliers.get(found.merged_into)
        if target is None or target.id in seen:
            return Suggestion(None, None, "supplier_hidden")
        seen.add(target.id)
        found, reason = target, MERGED
    if found.hidden:
        return Suggestion(None, None, "supplier_hidden")
    if found.status not in SUGGESTABLE_STATUSES:
        return Suggestion(None, None, "supplier_inactive")
    if "dmc" not in found.categories:
        return Suggestion(None, None, "not_dmc")
    return Suggestion(found, reason, None)


def item_of(row: Mapping[str, Any], suppliers: Mapping[str, Supplier], *, include_test: bool = False) -> dict[str, Any]:
    """One trip plan of the list: its supplier now, the suggestion and the state. Pure."""
    s = resolve(row["cis_supplier_id"], suppliers, in_catalog=bool(row["in_catalog"]))
    if s.supplier and not include_test and code_series.is_test(s.supplier.code):
        s = Suggestion(None, None, "test_supplier")  # AA-1489: offered to the E2E identities only
    current = row["supplier_id"]
    state = SET if current else (PENDING if s.supplier else NONE)
    return {
        "plan_id": row["plan_id"],
        "source_id": row["source_id"],
        "sku": row.get("sku"),
        "title": row.get("title"),
        "supplier_id": current,
        "suggested": s.supplier.out() if s.supplier else None,
        "reason": s.reason,
        "skip_reason": s.skip_reason,
        "cis_supplier_id": row["cis_supplier_id"],
        "linked_at": row.get("linked_at"),
        "state": state,
        "matches": bool(current and s.supplier and current == s.supplier.id),
    }


def totals(items: Iterable[Mapping[str, Any]]) -> dict[str, int]:
    out = {"plans": 0, **dict.fromkeys(STATES, 0)}
    for it in items:
        out["plans"] += 1
        out[it["state"]] += 1
    return out


async def _items(
    conn: asyncpg.Connection, source_ids: Sequence[str] | None, include_test: bool
) -> list[dict[str, Any]]:
    rows = [dict(r) for r in await conn.fetch(PLANS_SQL, list(source_ids) if source_ids is not None else None)]
    linked = sorted({r["cis_supplier_id"] for r in rows if r["cis_supplier_id"]})
    suppliers = {r["id"]: supplier_of(r) for r in await conn.fetch(SUPPLIERS_SQL, linked)} if linked else {}
    return [item_of(r, suppliers, include_test=include_test) for r in rows]


async def suggestions(
    conn: asyncpg.Connection, state: str | None = None, source_id: str | None = None, *, include_test: bool = False
) -> dict[str, Any]:
    """Every CIS trip plan with its suggestion (``state`` filters the items, never the totals). AA-1455: ``source_id``
    reads one tour only (the staff tour page's DMC panel); the totals are then that tour's."""
    if not await liveness.view_ready(conn, VIEW):
        return {"view_ready": False, "items": [], "totals": totals(())}
    items = await _items(conn, [source_id] if source_id is not None else None, include_test)
    return {
        "view_ready": True,
        "items": [it for it in items if state is None or it["state"] == state],
        "totals": totals(items),
    }


async def suggested_codes(
    conn: asyncpg.Connection, source_ids: Sequence[str], *, include_test: bool = False
) -> dict[str, str]:
    """The suggested DMC's code of each plan of ``source_ids`` that has no supplier (the price setup file prefill);
    empty while the CIS view cannot be read."""
    if not source_ids or not await liveness.view_ready(conn, VIEW):
        return {}
    items = await _items(conn, source_ids, include_test)
    return {it["source_id"]: it["suggested"]["code"] for it in items if it["state"] == PENDING}


async def confirm_cap(conn: asyncpg.Connection, on: date) -> int:
    return (await policy_values.require_staff(conn, on, keys.TOUR_DMC_CONFIRM_MAX)).integer(keys.TOUR_DMC_CONFIRM_MAX)


def fence_reason(plan_synthetic: bool, supplier_synthetic: bool) -> str | None:
    """Why a supplier may not become a plan's DMC under the SYNTHETIC fence (None: it may). Pure."""
    if plan_synthetic and not supplier_synthetic:
        return SYNTHETIC_PLAN_REAL_DMC
    if supplier_synthetic and not plan_synthetic:
        return SYNTHETIC_DMC_REAL_PLAN
    return None


async def fenced(conn: asyncpg.Connection, items: Sequence[Mapping[str, Any]]) -> dict[str, str]:
    """The fence reason of each pending item whose suggestion the fence refuses, by ``source_id`` (two queries)."""
    pending = [it for it in items if it["state"] == PENDING]
    if not pending:
        return {}
    plan_ids = sorted({it["plan_id"] for it in pending})
    supplier_ids = sorted({it["suggested"]["id"] for it in pending})
    plans = {
        r["plan_id"]: r["synthetic"] is True
        for r in await conn.fetch(PLAN_FENCE_SQL, plan_ids, E2E_PRICING_MAKER_EMAIL)
    }
    sups = {
        r["supplier_id"]: r["synthetic"] is True
        for r in await conn.fetch(SUPPLIER_FENCE_SQL, supplier_ids, E2E_PRICING_MAKER_EMAIL)
    }
    out: dict[str, str] = {}
    for it in pending:
        why = fence_reason(plans.get(it["plan_id"], False), sups.get(it["suggested"]["id"], False))
        if why:
            out[it["source_id"]] = why
    return out


def _pick(
    items: Sequence[Mapping[str, Any]],
    wanted: Sequence[Mapping[str, str]] | None,
    cap: int,
    fence: Mapping[str, str] | None = None,
) -> tuple[list[Mapping[str, Any]], list[dict[str, Any]], int]:
    """The plans to fill, the plans skipped (with why) and the pending plans left over. ``fence`` = the SYNTHETIC fence
    reason by ``source_id`` (:func:`fenced`): such a plan is skipped, "every pending" skips it before the cap. Pure."""
    fence = fence or {}
    if wanted is None:
        pending = [it for it in items if it["state"] == PENDING and it["source_id"] not in fence]
        skipped = [
            {"source_id": it["source_id"], "outcome": "skipped", "reason": fence[it["source_id"]]}
            for it in items
            if it["state"] == PENDING and it["source_id"] in fence
        ]
        return pending[:cap], skipped, max(len(pending) - cap, 0)
    by_source = {it["source_id"]: it for it in items}
    chosen: list[Mapping[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for w in wanted:
        it = by_source.get(w["source_id"])
        why = (
            "not_found" if it is None
            else "supplier_set" if it["state"] == SET
            else (it["skip_reason"] or "no_suggestion") if it["state"] == NONE
            else "suggestion_changed" if it["suggested"]["id"] != w["supplier_id"]
            else fence.get(w["source_id"])
        )  # fmt: skip
        if why:
            skipped.append({"source_id": w["source_id"], "outcome": "skipped", "reason": why})
        else:
            chosen.append(it)  # type: ignore[arg-type]
    return chosen, skipped, 0


async def confirm(
    conn: asyncpg.Connection, staff: Staff, wanted: Sequence[Mapping[str, str]] | None, on: date
) -> dict[str, Any]:
    """Fill ``supplier_id`` with the suggestion: ``wanted`` = explicit ``{source_id, supplier_id}`` items (each must
    still be the suggestion), ``None`` = every pending plan. Run in a transaction."""
    cap = await confirm_cap(conn, on)
    if wanted is not None:
        wanted = list({w["source_id"]: w for w in wanted}.values())
        if len(wanted) > cap:
            raise Invalid("too_many_items", f"confirm at most {cap} trip plans at once", max_items=cap)
    if not await liveness.view_ready(conn, VIEW):
        raise Unavailable("catalog_view_unavailable", "the CIS tour-supplier link cannot be read yet")
    keys_wanted = [w["source_id"] for w in wanted] if wanted is not None else None
    items = await _items(conn, keys_wanted, code_series.sees(staff))
    chosen, results, remaining = _pick(items, wanted, cap, await fenced(conn, items))
    batch = str(uuid.uuid4())
    confirmed = 0
    for it in chosen:
        sup = it["suggested"]
        if await conn.fetchval(FILL_SQL, it["plan_id"], sup["id"], staff.cis_user_id) is None:
            results.append({"source_id": it["source_id"], "outcome": "skipped", "reason": "supplier_set"})
            continue
        confirmed += 1
        await audit.record(
            conn,
            actor_type="staff",
            actor_ref=staff.cis_user_id,
            action=CONFIRMED,
            entity_type="trip_plan",
            entity_id=it["plan_id"],
            before={"supplier_id": None},
            after={
                "source_id": it["source_id"],
                "supplier_id": sup["id"],
                "reason": it["reason"],
                "cis_supplier_id": it["cis_supplier_id"],
                "batch_id": batch,
            },  # fmt: skip
            entity_label=it["sku"] or it["source_id"],
            summary=f"Operating DMC set to {sup['code']} from the CIS tour-supplier link"
            + (" (old DMC merged)" if it["reason"] == MERGED else ""),
        )
        results.append({"source_id": it["source_id"], "outcome": "confirmed", "supplier_id": sup["id"],
                        "reason": it["reason"]})  # fmt: skip
    return {"batch_id": batch if confirmed else None, "confirmed": confirmed, "remaining": remaining,
            "max_items": cap, "results": results}  # fmt: skip


async def undo(conn: asyncpg.Connection, staff: Staff, batch_id: str) -> dict[str, Any]:
    """Clear the supplier of every plan of one confirm whose supplier is still the confirmed one (a plan changed since
    keeps its supplier: ``changed_since``; AA-1466: a plan with a live agency sale keeps it: ``held_by_agency``). Run
    in a transaction."""
    rows = await conn.fetch(BATCH_SQL, CONFIRMED, batch_id)
    results: list[dict[str, Any]] = []
    undone = 0
    # AA-1466: a tour an agency holds or has booked keeps its DMC (its sale was quoted with it).
    held = {s["plan_id"] for s in await sale_dmc.live_sales(conn, [r["plan_id"] for r in rows], cost_sheet.today())}
    for r in rows:
        if r["plan_id"] in held:
            results.append({"source_id": r["source_id"], "outcome": "skipped", "reason": "held_by_agency"})
            continue
        if await conn.fetchval(CLEAR_SQL, r["plan_id"], r["supplier_id"], staff.cis_user_id) is None:
            results.append({"source_id": r["source_id"], "outcome": "skipped", "reason": "changed_since"})
            continue
        undone += 1
        await audit.record(
            conn,
            actor_type="staff",
            actor_ref=staff.cis_user_id,
            action=UNDONE,
            entity_type="trip_plan",
            entity_id=r["plan_id"],
            before={"supplier_id": r["supplier_id"]},
            after={"source_id": r["source_id"], "supplier_id": None, "batch_id": batch_id},
            entity_label=r["source_id"],
            summary="Suggested operating DMC undone",
        )
        results.append({"source_id": r["source_id"], "outcome": "undone"})
    return {"batch_id": batch_id, "found": len(rows), "undone": undone, "results": results}
