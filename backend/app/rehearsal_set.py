"""The pilot rehearsal set (AA-1471, root ADR 0006a A10e-13): the trip plans whose prices the Dev-only E2E pricing maker
may simulate.

One ``booking.settings`` row, key ``rehearsal_set`` (bk-106): ``{"plan_ids": [...]}``. An administrator writes it
(:func:`write`, capability ``staff.admin``, with a reason and one ``booking.audit_logs`` row); the maker's guard reads
it in its own statement (:data:`app.auth.e2e_staff_sql.IN_SET_EXPR`), so a change applies at once and a missing row is
an empty set. The most plans it may hold is Pricing > Policy ``rehearsal_set_max`` (seeded 50).

Being in the set does not lift the fence: a plan whose operating DMC, component or package is a real supplier's, or that
has a price version of anyone but the maker (in force or pending), stays refused; :func:`details` names what blocks each
plan (:data:`BLOCKERS`). Staff clear the block first (for example set the operating DMC to the synthetic one).

Plans are added on Dev only (:class:`NotHere` elsewhere); emptying the set always works. TEMPORARY: removed with the A10
family at go-live (AA-1054); emptied by ``backend/scripts/aa1471_remove_simulated_prices.py`` before the pilot data
date.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

import asyncpg

from app import audit
from app.auth.e2e_staff import dev_only_environment
from app.auth.e2e_staff_sql import CHOSEN_OK, COMPONENTS_OK, PACKAGES_OK, REHEARSAL_SET_KEY, VERSIONS_OK, literal
from app.errors import Forbidden, Invalid, Unavailable
from app.pricing import policy_values
from app.pricing.policy_params_price_versions import REHEARSAL_SET_MAX
from app.simulated import LABEL, PLAN_SIMULATED_EXPR

log = logging.getLogger(__name__)

KEY = REHEARSAL_SET_KEY
AUDIT_ACTION = "rehearsal_set.updated"
AUDIT_ENTITY = "rehearsal_set"
READ_SQL = "SELECT value, updated_at FROM booking.settings WHERE key = $1"
LOCK_SQL = "SELECT value FROM booking.settings WHERE key = $1 FOR UPDATE"
UPDATE_SQL = "UPDATE booking.settings SET value = $2::jsonb, updated_at = now() WHERE key = $1 RETURNING updated_at"
# What the maker's fence refuses on a plan of the set (the column that is false).
BLOCKERS = {
    "dmc_ok": "real_operating_dmc",
    "components_ok": "real_component",
    "packages_ok": "real_package",
    "versions_ok": "real_price_version",
}
PLANS_SQL = (
    "SELECT tp.id::text AS plan_id, tp.source_id, tp.sellable, "  # noqa: S608 — constant fragments
    + literal(CHOSEN_OK)
    + " AS dmc_ok, "
    + literal(COMPONENTS_OK)
    + " AS components_ok, "
    + literal(PACKAGES_OK)
    + " AS packages_ok, "
    + literal(VERSIONS_OK)
    + " AS versions_ok, "
    + PLAN_SIMULATED_EXPR
    + " AS simulated FROM booking.trip_plans tp WHERE tp.source_system = 'cis' AND tp.id = ANY($1::uuid[])"
    " ORDER BY tp.source_id"
)


def parse(raw: Any) -> list[str]:
    """The stored plan ids; anything but ``{"plan_ids": [text, ...]}`` is an empty set."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return []
    ids = raw.get("plan_ids") if isinstance(raw, dict) else None
    return [i for i in ids if isinstance(i, str)] if isinstance(ids, list) else []


async def _cap(conn: asyncpg.Connection) -> int:
    return (await policy_values.load(conn, datetime.now(UTC).date())).integer(REHEARSAL_SET_MAX)


def _item(row: Any) -> dict[str, Any]:
    return {
        "plan_id": row["plan_id"],
        "source_id": row["source_id"],
        "sellable": row["sellable"],
        "blocked_by": [reason for column, reason in BLOCKERS.items() if not row[column]],
        "simulated_label": LABEL if row["simulated"] else None,
    }


async def details(conn: asyncpg.Connection) -> dict[str, Any]:
    """The set with each plan's tour key, what still blocks the maker on it and whether it has a simulated price."""
    row = await conn.fetchrow(READ_SQL, KEY)
    ids = parse(row["value"]) if row is not None else []
    plans = await conn.fetch(PLANS_SQL, ids) if ids else []
    return {
        "items": [_item(p) for p in plans],
        "max_plans": await _cap(conn),
        "configured": row is not None,
        "updated_at": row["updated_at"] if row is not None else None,
    }


async def write(
    conn: asyncpg.Connection, *, actor_ref: str, plan_ids: Sequence[str], reason: str, actor_type: str = "staff"
) -> dict[str, Any]:
    """Replace the whole set, audited. Call inside a transaction."""
    wanted = sorted(set(plan_ids))
    before_raw = await conn.fetchval(LOCK_SQL, KEY)
    if before_raw is None:
        raise Unavailable("rehearsal_set_unavailable", "the rehearsal set is not set up yet")
    before = parse(before_raw)
    if wanted:
        if not dev_only_environment():
            raise Forbidden("rehearsal_set_dev_only", "trip plans are added to the rehearsal set on Dev only")
        cap = await _cap(conn)
        if len(wanted) > cap:
            raise Invalid("rehearsal_set_too_large", f"the rehearsal set holds at most {cap} trip plans")
        known = {r["plan_id"] for r in await conn.fetch(PLANS_SQL, wanted)}
        if unknown := [p for p in wanted if p not in known]:
            raise Invalid("unknown_trip_plan", f"not a trip plan: {', '.join(unknown[:5])}")
    added, removed = set(wanted) - set(before), set(before) - set(wanted)
    await conn.fetchval(UPDATE_SQL, KEY, json.dumps({"plan_ids": wanted}))
    await audit.record(
        conn,
        actor_type=actor_type,
        actor_ref=actor_ref,
        action=AUDIT_ACTION,
        entity_type=AUDIT_ENTITY,
        entity_id=None,
        before={"plan_ids": before},
        after={"plan_ids": wanted, "reason": reason},
        entity_label="Pilot rehearsal set",
        summary=f"{len(added)} added, {len(removed)} removed, {len(wanted)} in all",
    )
    log.info("rehearsal_set_updated plans=%d", len(wanted))
    return await details(conn)
