"""List the trip plans whose DMC breaks the SYNTHETIC fence and repoint the three known ones (AA-1469, one-off).

The AA-1438 suggestion confirm gave three SYNTHETIC rehearsal tours (priced only by the E2E pricing maker's synthetic
supply) a real DMC as ``trip_plans.supplier_id`` before the confirm had the fence (``app.catalog.tour_dmc_suggest``).
This script:

- **lists** (always, read only) every CIS trip plan whose supplier breaks the fence, in both directions:
  ``synthetic_plan_real_dmc`` (a SYNTHETIC plan with a supplier that is not the maker's synthetic one) and
  ``synthetic_dmc_real_plan`` (the maker's synthetic DMC on a plan that is not SYNTHETIC). The rules are the service's
  own (``PLAN_SYNTHETIC_EXPR``, ``SUPPLIER_SYNTHETIC_EXPR``, ``fence_reason``);
- with ``--apply`` (after a DRY RUN without it), repoints only the known plans (:data:`KNOWN_PLANS`, by tour key) that
  are still ``synthetic_plan_real_dmc`` to the synthetic DMC ``--to`` (default :data:`TARGET_CODE`, the maker's DMC
  whose package prices them). Fail closed: the target must be the maker's synthetic DMC, active or pending, not hidden,
  in the ``dmc`` category, or nothing is written. Each UPDATE requires the supplier to be unchanged since the read, and
  writes one ``trip_plan.synthetic_fence_repointed`` audit row (before / after); all in one transaction.

Runs inside the ``api`` container of ``aa-booking-dev-api`` (S3-mediated ECS exec: ``python3 /tmp/s.py``), as role
``booking`` through the container's ``DATABASE_URL``. Prints one JSON report.

  python3 aa1469_synthetic_supplier_fence.py            # DRY RUN: the mixed pairs and the planned repoints
  python3 aa1469_synthetic_supplier_fence.py --apply    # repoint, then list again
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

sys.path[:0] = ["/app", os.getcwd()]  # the container's app package (WORKDIR /app)

from app import audit  # noqa: E402
from app.auth.e2e_staff import E2E_PRICING_MAKER_EMAIL  # noqa: E402
from app.catalog import tour_dmc_suggest as sug  # noqa: E402

# The three SYNTHETIC tours found in S318 (tour keys = trip_plans.source_id).
KNOWN_PLANS = (
    "918f8083-c333-42de-8522-8f841cdb8143",
    "0d502d50-420e-4ddb-9899-9eb87d054d41",
    "1c732b6f-f196-4624-8702-97c785d97580",
)
TARGET_CODE = "TEST-000076"  # SUP-000076 until bk-115 renumbered the suppliers (AA-1489)
ACTOR = "system:aa1469_synthetic_fence"
REPOINTED = "trip_plan.synthetic_fence_repointed"

# $1 the tour keys (NULL = every CIS plan with a supplier), $2 the maker's address.
PAIRS_SQL = (
    "SELECT tp.id::text AS plan_id, tp.source_id, s.id::text AS supplier_id, s.code AS supplier_code,"  # noqa: S608 — constant fragments
    " " + sug.PLAN_SYNTHETIC_EXPR + " AS plan_synthetic, " + sug.SUPPLIER_SYNTHETIC_EXPR + " AS supplier_synthetic"
    " FROM booking.trip_plans tp JOIN booking.suppliers s ON s.id = tp.supplier_id"
    " LEFT JOIN booking.staff_users su ON su.cis_user_id = s.created_by"
    " WHERE tp.source_system = 'cis' AND ($1::text[] IS NULL OR tp.source_id = ANY($1::text[]))"
    " ORDER BY tp.source_id"
)
# $1 the target's code, $2 the maker's address.
TARGET_SQL = (
    "SELECT s.id::text AS id, s.code, s.status, s.hidden_at IS NOT NULL AS hidden, s.categories,"  # noqa: S608 — constant fragments
    " " + sug.SUPPLIER_SYNTHETIC_EXPR + " AS synthetic"
    " FROM booking.suppliers s LEFT JOIN booking.staff_users su ON su.cis_user_id = s.created_by WHERE s.code = $1"
)
# ``updated_by`` references a staff user, so a system repoint leaves it; the audit row names the script.
REPOINT_SQL = (
    "UPDATE booking.trip_plans SET supplier_id = $3::uuid WHERE id = $1::uuid AND supplier_id = $2::uuid RETURNING id"
)


def mixed(rows: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The rows whose supplier breaks the fence, each with its ``reason``. Pure."""
    out = []
    for r in rows:
        why = sug.fence_reason(r["plan_synthetic"] is True, r["supplier_synthetic"] is True)
        if why:
            out.append({"plan_id": r["plan_id"], "source_id": r["source_id"], "supplier_id": r["supplier_id"],
                        "supplier_code": r["supplier_code"], "reason": why})  # fmt: skip
    return out


def target_problem(target: Mapping[str, Any] | None) -> str | None:
    """Why the target may not receive the plans (None: it may). Pure."""
    if target is None:
        return "target_not_found"
    if target["synthetic"] is not True:
        return "target_not_synthetic"
    if target["hidden"]:
        return "target_hidden"
    if target["status"] not in sug.SUGGESTABLE_STATUSES:
        return "target_inactive"
    if "dmc" not in (target["categories"] or ()):
        return "target_not_dmc"
    return None


def planned(pairs: Sequence[Mapping[str, Any]], known: Sequence[str], target_id: str) -> list[dict[str, Any]]:
    """The repoints: the known plans that are still a SYNTHETIC plan with a real DMC. Pure."""
    keys = set(known)
    return [
        {
            "plan_id": p["plan_id"],
            "source_id": p["source_id"],
            "from": p["supplier_id"],
            "from_code": p["supplier_code"],
            "to": target_id,
        }  # fmt: skip
        for p in pairs
        if p["source_id"] in keys and p["reason"] == sug.SYNTHETIC_PLAN_REAL_DMC and p["supplier_id"] != target_id
    ]


async def pairs(conn: Any) -> list[dict[str, Any]]:
    return mixed(await conn.fetch(PAIRS_SQL, None, E2E_PRICING_MAKER_EMAIL))


async def run(conn: Any, *, apply: bool, target_code: str, known: Sequence[str] = KNOWN_PLANS) -> dict[str, Any]:
    before = await pairs(conn)
    target = await conn.fetchrow(TARGET_SQL, target_code, E2E_PRICING_MAKER_EMAIL)
    problem = target_problem(target)
    report: dict[str, Any] = {
        "mode": "apply" if apply else "dry_run",
        "target": target_code,
        "target_problem": problem,
        "mixed_before": len(before),
        "mixed_synthetic_plan_real_dmc": sum(p["reason"] == sug.SYNTHETIC_PLAN_REAL_DMC for p in before),
        "pairs": before,
        "planned": [],
        "repointed": 0,
        "skipped": [],
    }
    if problem or target is None:
        report["ok"] = False
        return report
    todo = planned(before, known, target["id"])
    report["planned"] = todo
    if not apply:
        report["ok"] = True
        return report
    async with conn.transaction():
        for p in todo:
            if await conn.fetchval(REPOINT_SQL, p["plan_id"], p["from"], p["to"]) is None:
                report["skipped"].append({"source_id": p["source_id"], "reason": "changed_since"})
                continue
            await audit.record(
                conn,
                actor_type="system",
                actor_ref=ACTOR,
                action=REPOINTED,
                entity_type="trip_plan",
                entity_id=p["plan_id"],
                before={"supplier_id": p["from"]},
                after={"source_id": p["source_id"], "supplier_id": p["to"], "reason": sug.SYNTHETIC_PLAN_REAL_DMC},
                entity_label=p["source_id"],
                summary=f"Operating DMC {p['from_code']} replaced by the synthetic {target_code} (SYNTHETIC fence)",
            )
            report["repointed"] += 1
    after = await pairs(conn)
    report["mixed_after"] = len(after)
    report["mixed_after_synthetic_plan_real_dmc"] = sum(p["reason"] == sug.SYNTHETIC_PLAN_REAL_DMC for p in after)
    report["ok"] = not report["skipped"]
    return report


async def main(args: argparse.Namespace) -> int:
    import asyncpg  # noqa: PLC0415

    conn = await asyncpg.connect(os.environ["DATABASE_URL"], ssl="require")
    try:
        report = await run(conn, apply=args.apply, target_code=args.to)
    finally:
        await conn.close()
    print(json.dumps(report, indent=2, default=str))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--apply", action="store_true", help="repoint the known plans (default: DRY RUN)")
    parser.add_argument("--to", default=TARGET_CODE, help="the maker's synthetic DMC code to repoint to")
    sys.exit(asyncio.run(main(parser.parse_args())))
