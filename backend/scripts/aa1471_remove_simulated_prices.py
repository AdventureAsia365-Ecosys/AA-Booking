"""List, then remove, every simulated price of the pilot rehearsal and empty the rehearsal set (AA-1471).

Go-live checklist line before the pilot data date (root ADR 0006a A10e-13). A record is simulated when the Dev-only E2E
pricing maker made it (the rule of the label, :mod:`app.simulated`), whether or not its tour is still in the set.

DRY RUN (default) lists; ``--apply`` does, in one transaction:

- **deletes** the plan components and AA night hotels on the maker's synthetic supply, the agency overrides naming its
  synthetic DMC, and the rates of its draft contracts;
- **closes** what Booking never deletes (role ``booking`` has no DELETE there: price versions, contracts and services
  are history, and a rehearsal quote may point at a version): the maker's price versions are withdrawn, its suppliers'
  published contracts expired, their services set inactive;
- clears the synthetic operating DMC of a trip plan (the CIS suggestion is then pending again), **rebuilds the price
  matrix** of every plan it touched, so each simulated price row is deleted and a real version prices its dates again,
  and switches ``sellable`` off on a touched plan left without a price;
- empties the rehearsal set.

A plan, version, contract, service or price row of anyone else is never touched; the check at the end counts what is
left and rolls everything back unless it is zero. One audit row per plan and per
closed record (actor ``system``) names what was removed.

Run it in the api container (role ``booking``) through the S3-mediated ECS exec runbook:
``python aa1471_remove_simulated_prices.py [--apply]``. Prints ids, codes and counts only.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from typing import Any

sys.path[:0] = ["/app", os.getcwd()]  # the container's app package (WORKDIR /app)

from app import audit, rehearsal_set  # noqa: E402
from app.auth.e2e_staff_sql import MAKER, SUPPLIER_JOIN, literal  # noqa: E402
from app.catalog import cost_sheet, price_versions  # noqa: E402
from app.simulated import BY_MAKER, BY_PLAN_SQL  # noqa: E402

ACTOR = "script:aa1471"
REMOVED = "trip_plan.simulated_prices_removed"
CLOSED_ACTION = "simulated_price.closed"
REASON = "Simulated rehearsal price removed before the pilot data date"
_MINE = literal(MAKER.format(u="su", a="s"))
# The maker's synthetic suppliers.
_SUPPLIERS = "(SELECT s.id FROM booking.suppliers s" + SUPPLIER_JOIN + " WHERE " + _MINE + ")"  # noqa: S608 — constant fragments
# Room types whose hotel is a synthetic supplier's.
_ROOMS = (
    "(SELECT rt.id FROM booking.hotel_room_types rt JOIN booking.hotels h ON h.id = rt.hotel_id"  # noqa: S608 — constant fragments
    " WHERE h.supplier_id IN " + _SUPPLIERS + ")"
)
_SERVICES = "(SELECT sv.id FROM booking.services sv WHERE sv.supplier_id IN " + _SUPPLIERS + ")"  # noqa: S608 — constant fragments
# What the script removes: name -> (table and alias, condition, the plan column or None). The DRY RUN lists the same
# rows the apply changes.
TARGETS: dict[str, tuple[str, str, str | None]] = {
    "versions": (
        "booking.price_list_versions x",
        "x.status IN ('draft', 'pending', 'published', 'superseded') AND " + BY_MAKER.format(key="x.created_by"),
        "x.trip_plan_id",
    ),
    "price_rows": (
        "booking.trip_plan_prices x",
        "(x.version_id IN (SELECT v.id FROM booking.price_list_versions v WHERE "  # noqa: S608 — constant fragments
        + BY_MAKER.format(key="v.created_by")
        + ") OR (x.computed AND EXISTS (SELECT 1 FROM booking.trip_plan_components c WHERE c.trip_plan_id ="
        " x.trip_plan_id AND (c.hotel_room_type_id IN " + _ROOMS + " OR c.service_id IN " + _SERVICES + "))))",
        "x.trip_plan_id",
    ),
    "components": (
        "booking.trip_plan_components x",
        "(x.hotel_room_type_id IN " + _ROOMS + " OR x.service_id IN " + _SERVICES + ")",
        "x.trip_plan_id",
    ),
    "night_hotels": ("booking.trip_plan_hotel_assignments x", "x.room_type_id IN " + _ROOMS, "x.trip_plan_id"),
    "agency_overrides": ("booking.partner_dmc_display x", "x.supplier_id IN " + _SUPPLIERS, "x.trip_plan_id"),
    "operating_dmcs": ("booking.trip_plans x", "x.supplier_id IN " + _SUPPLIERS, "x.id"),
    "draft_rates": (
        "booking.supplier_rates x",
        "x.supplier_contract_id IN (SELECT k.id FROM booking.supplier_contracts k WHERE k.status = 'draft'"  # noqa: S608 — constant fragments
        " AND k.supplier_id IN " + _SUPPLIERS + ")",
        None,
    ),
    "contracts": (
        "booking.supplier_contracts x",
        "x.status = 'published' AND x.supplier_id IN " + _SUPPLIERS,
        None,
    ),
    "services": ("booking.services x", "x.status = 'active' AND x.supplier_id IN " + _SUPPLIERS, None),
}
# In order. Price rows go with the matrix rebuild; a superseded version is published for a moment (its only way out).
APPLY: tuple[tuple[str, str], ...] = (
    ("versions", "UPDATE {t} SET status = 'published', superseded_at = NULL WHERE x.status = 'superseded' AND {w}"),
    (
        "versions",
        "UPDATE {t} SET status = 'withdrawn', withdrawn_at = now(), withdraw_reason = '" + REASON + "',"  # noqa: S608 — constant fragments
        " withdrawn_by = CASE WHEN x.approved_at IS NULL THEN x.created_by ELSE '" + ACTOR + "' END,"
        " updated_at = now() WHERE {w}",
    ),
    ("price_rows", "DELETE FROM {t} WHERE {w}"),  # before the components: a computed row is known by them
    ("components", "DELETE FROM {t} WHERE {w}"),
    ("night_hotels", "DELETE FROM {t} WHERE {w}"),
    ("agency_overrides", "DELETE FROM {t} WHERE {w}"),
    ("operating_dmcs", "UPDATE {t} SET supplier_id = NULL WHERE {w}"),
    ("draft_rates", "DELETE FROM {t} WHERE {w}"),
    ("contracts", "UPDATE {t} SET status = 'expired', expired_by = x.created_by, expired_at = now() WHERE {w}"),
    ("services", "UPDATE {t} SET status = 'inactive' WHERE {w}"),
)
# Closed records get their own audit row (``expired_by`` must be a staff row, so it holds the maker, not the script).
CLOSED = {"versions": "price_list_version", "contracts": "supplier_contract", "services": "service"}
UNSELL_SQL = (
    "UPDATE booking.trip_plans tp SET sellable = false WHERE tp.id = ANY($1::uuid[]) AND tp.sellable"
    " AND NOT EXISTS (SELECT 1 FROM booking.trip_plan_prices p WHERE p.trip_plan_id = tp.id)"
    " RETURNING tp.id::text AS id"
)


async def found(conn: Any) -> dict[str, list[dict[str, Any]]]:
    """The simulated rows, by kind: each row's id and its trip plan (None: a supply record)."""
    out = {}
    for name, (table, where, plan) in TARGETS.items():
        rows = await conn.fetch(
            f"SELECT x.id::text AS id, {plan + '::text' if plan else 'NULL::text'} AS plan_id"  # noqa: S608 — constant fragments
            f" FROM {table} WHERE {where} ORDER BY 2, 1"
        )
        out[name] = [dict(r) for r in rows]
    return out


async def in_set(conn: Any) -> list[str]:
    return rehearsal_set.parse(await conn.fetchval(rehearsal_set.READ_SQL, rehearsal_set.KEY))


class Leftover(RuntimeError):
    """Something simulated is still there after the apply: rolled back."""


async def _apply(conn: Any, rows: dict[str, list[dict[str, Any]]], planned: list[str]) -> dict[str, Any]:
    done: dict[str, int] = {}
    for name, statement in APPLY:
        table, where, _ = TARGETS[name]
        ids = [r["id"] for r in rows[name]]
        status = await conn.execute(statement.format(t=table, w=f"x.id = ANY($1::uuid[]) AND {where}"), ids)
        done[name] = int(status.rsplit(" ", 1)[-1])
        if name != "versions" and done[name] != len(ids):
            raise Leftover(f"{name}: {len(ids)} listed, {done[name]} changed")
    plans = sorted({r["plan_id"] for listed in rows.values() for r in listed if r["plan_id"]})
    pricing = await cost_sheet.load_pricing(conn, cost_sheet.today()) if plans else None
    for plan in plans:
        moved = await price_versions.refresh_states(conn, plan)
        await cost_sheet.recompute_plan(conn, plan, pricing, actor_ref=ACTOR, extra={"states_moved": moved})
        counts = {name: sum(r["plan_id"] == plan for r in listed) for name, listed in rows.items()}
        await audit.record(conn, actor_type="system", actor_ref=ACTOR, action=REMOVED, entity_type="trip_plan",
                           entity_id=plan, after={k: n for k, n in counts.items() if n}, summary=REASON)  # fmt: skip
    for name, entity in CLOSED.items():
        for row in rows[name]:
            await audit.record(conn, actor_type="system", actor_ref=ACTOR, action=CLOSED_ACTION, entity_type=entity,
                               entity_id=row["id"], after={"trip_plan_id": row["plan_id"]}, summary=REASON)  # fmt: skip
    unsold = [r["id"] for r in await conn.fetch(UNSELL_SQL, plans)]
    if planned:
        await rehearsal_set.write(conn, actor_ref=ACTOR, plan_ids=[], reason=REASON, actor_type="system")
    left = {name: len(listed) for name, listed in (await found(conn)).items() if listed}
    labelled = len(await conn.fetch(BY_PLAN_SQL, plans))
    if left or labelled or await in_set(conn):
        raise Leftover(f"left after the apply: {left}, labelled plans {labelled}")
    return {"changed": done, "plans_rebuilt": len(plans), "sellable_switched_off": unsold}


async def run(conn: Any, *, apply: bool) -> dict[str, Any]:
    """The report. ``apply`` changes exactly the rows it lists, read in the same transaction."""
    async with conn.transaction():
        if apply:
            await conn.execute("SET LOCAL lock_timeout = '5s'")
            # The set first: no pricing write of the maker on a set tour passes its guard after this commit, and the
            # row lock orders this run after a set change in flight.
            await conn.fetchval(rehearsal_set.LOCK_SQL, rehearsal_set.KEY)
        rows, planned = await found(conn), await in_set(conn)
        report: dict[str, Any] = {
            "mode": "apply" if apply else "dry_run",
            "counts": {name: len(listed) for name, listed in rows.items()},
            "rehearsal_set": planned,
            "rows": rows,
        }
        if apply:
            report["result"] = await _apply(conn, rows, planned)
    report["ok"] = True
    return report


async def main(args: argparse.Namespace) -> int:
    import asyncpg  # noqa: PLC0415

    conn = await asyncpg.connect(os.environ["DATABASE_URL"], ssl="require")
    try:
        report = await run(conn, apply=args.apply)
    except Leftover as exc:
        report = {"ok": False, "mode": "apply", "rolled_back": str(exc)}
    finally:
        await conn.close()
    print(json.dumps(report, indent=2, default=str))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--apply", action="store_true", help="remove the listed rows (default: DRY RUN)")
    sys.exit(asyncio.run(main(parser.parse_args())))
