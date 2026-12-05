"""Prove the supplier request cadence on Dev without waiting a day (AA-1383; D4a option C: reply within 24 h,
reminders at hour 12 and hour 20, then an overdue alert).

Runs inside the ``api`` container of ``aa-booking-dev-api`` (S3-mediated ECS exec: ``python3 /tmp/s.py``), as role
``booking`` through the container's ``DATABASE_URL``. Synthetic data only, fail closed:

- the agency must be an E2E tenant (``catalog.v_tenant_account_v1.is_synthetic``) and the supplier a synthetic one of
  the E2E pricing maker (name starting with the synthetic supply mark, created by that maker); otherwise it stops
  before writing anything;
- it writes three open supplier requests of that agency and supplier with a backdated ``sent_at`` (the cadence read
  from Pricing > Policy, never a literal): A just past the first reminder, B just past the second (first reminder
  already counted), C just past the due time (both reminders counted); proposal ref ``aa1383-cadence-proof``;
- the real worker's reminder run (``bk_supplier_request_tick``, queued by its scheduler within a minute) must then
  send reminder 1 for A (next = the second reminder time), reminder 2 for B (no next one: it would fall after the due
  time) and the overdue alert for C, nothing else;
- it prints one JSON report (``ok`` true / false, a check per expectation) and withdraws the three requests
  (``staff_withdrawn``; the rows stay, the app role cannot delete them). Reminder e-mails go to the Dev staff inbox.

  python3 supplier_request_cadence_proof.py [--partner-id UUID] [--supplier-id UUID] [--wait 240]
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import sys
from datetime import UTC, datetime, timedelta
from typing import Any

sys.path[:0] = ["/app", os.getcwd()]  # the container's app package (WORKDIR /app)

PROPOSAL_REF = "aa1383-cadence-proof"
ACTOR = "system:aa1383_cadence_proof"
SLACK = timedelta(minutes=2)  # technical-constant: how far past each step the requests are backdated

PARTNER_SQL = """
SELECT p.id::text AS id FROM booking.b2b_partners p
JOIN catalog.v_tenant_account_v1 t ON t.tenant_id = p.tenant_id
WHERE t.is_synthetic IS TRUE AND ($1::uuid IS NULL OR p.id = $1::uuid)
ORDER BY p.created_at LIMIT 1
"""
SUPPLIER_SQL = """
SELECT s.id::text AS id FROM booking.suppliers s
JOIN booking.staff_users su ON su.cis_user_id = s.created_by
WHERE lower(su.email) = $2 AND s.company_name LIKE $3 || '%' AND ($1::uuid IS NULL OR s.id = $1::uuid)
ORDER BY s.created_at LIMIT 1
"""
QUOTE_SQL = "SELECT id::text FROM booking.b2b_quotes WHERE partner_id = $1::uuid ORDER BY created_at DESC LIMIT 1"
INSERT_SQL = """
INSERT INTO booking.supplier_requests
    (partner_id, proposal_ref, supplier_id, fingerprint, first_quote_id, sent_at, due_at, answer_hours,
     next_reminder_at, created_by)
VALUES ($1::uuid, $2, $3::uuid, $4, $5::uuid, $6, $7, $8, $9, $10)
RETURNING id::text, code
"""
COUNTED_SQL = """
UPDATE booking.supplier_requests SET reminder_count = $2, last_reminded_at = $3, next_reminder_at = $4
WHERE id = $1::uuid
"""
READ_SQL = """
SELECT r.code, r.reminder_count, r.next_reminder_at, r.overdue_notified_at, r.sent_at,
       (SELECT array_agg(n.data ->> 'reminder_key' ORDER BY n.created_at) FROM booking.notifications n
         WHERE n.entity_id = r.id AND n.type IN ('supplier_request.reminder', 'supplier_request.overdue')) AS notes
FROM booking.supplier_requests r WHERE r.id = $1::uuid
"""
WITHDRAW_SQL = """
UPDATE booking.supplier_requests SET status = 'cancelled', cancelled_at = now(), cancelled_by = $2,
       cancel_reason = 'staff_withdrawn', next_reminder_at = NULL
WHERE id = ANY($1::uuid[]) AND status = 'open'
"""


def backdated(now: datetime, answer: int, first: int, second: int) -> dict[str, dict[str, Any]]:
    """The three requests: ``sent_at``, ``due_at``, the reminders already counted (with their times), the stored next
    reminder, and what the reminder run must leave (count, next, overdue)."""
    h = timedelta(hours=1)
    out: dict[str, dict[str, Any]] = {}
    for name, past, counted in (("A", first, 0), ("B", second, 1), ("C", answer, 2)):
        sent = now - past * h - SLACK
        out[name] = {
            "sent_at": sent,
            "due_at": sent + answer * h,
            "counted": counted,
            "last_reminded_at": [None, sent + first * h, sent + second * h][counted],
            "next_reminder_at": [sent + first * h, sent + second * h, None][counted],
        }
    out["A"]["expect"] = {"reminder_count": 1, "next_reminder_at": out["A"]["sent_at"] + second * h, "overdue": False}
    out["B"]["expect"] = {"reminder_count": 2, "next_reminder_at": None, "overdue": False}
    out["C"]["expect"] = {"reminder_count": 2, "next_reminder_at": None, "overdue": True}
    return out


async def _setup(conn: Any, args: argparse.Namespace, now: datetime) -> tuple[dict[str, Any], dict[str, Any]]:
    from app.auth.e2e_staff import E2E_PRICING_MAKER_EMAIL  # noqa: PLC0415 — the container's app package
    from app.auth.e2e_staff_bodies import SYNTHETIC_SUPPLY_MARK  # noqa: PLC0415
    from app.pricing import policy_params_supplier_requests as params  # noqa: PLC0415
    from app.pricing import policy_values  # noqa: PLC0415

    partner = await conn.fetchval(PARTNER_SQL, args.partner_id)
    supplier = await conn.fetchval(SUPPLIER_SQL, args.supplier_id, E2E_PRICING_MAKER_EMAIL, SYNTHETIC_SUPPLY_MARK)
    quote = await conn.fetchval(QUOTE_SQL, partner) if partner else None
    if not (partner and supplier and quote):
        stopped = "no synthetic agency with a quote, or no synthetic supplier of the E2E pricing maker"
        raise SystemExit(json.dumps({"ok": False, "stopped": stopped, "partner": partner, "supplier": supplier}))
    policy = await policy_values.require(conn, now.date(), params.ANSWER_HOURS, *params.CADENCE_KEYS)
    answer, first, second = (policy.integer(k) for k in (params.ANSWER_HOURS, params.FIRST_REMINDER_HOURS,
                                                         params.SECOND_REMINDER_HOURS))  # fmt: skip
    plan = backdated(now, answer, first, second)
    async with conn.transaction():
        for name, row in plan.items():
            digest = hashlib.sha256(f"{PROPOSAL_REF}:{name}:{now.isoformat()}".encode()).hexdigest()
            first_at = row["sent_at"] + timedelta(hours=first)
            made = await conn.fetchrow(
                INSERT_SQL, partner, PROPOSAL_REF, supplier, digest, quote, row["sent_at"], row["due_at"], answer,
                first_at, ACTOR,
            )  # fmt: skip
            row.update(id=made["id"], code=made["code"])
            if row["counted"]:
                await conn.execute(COUNTED_SQL, made["id"], row["counted"], row["last_reminded_at"],
                                   row["next_reminder_at"])  # fmt: skip
    return plan, {"answer": answer, "first": first, "second": second, "partner": partner, "supplier": supplier}


def _checks(plan: dict[str, Any], seen: dict[str, Any]) -> dict[str, bool]:
    out = {}
    for name, row in plan.items():
        got, want = seen[name], row["expect"]
        out[f"{name} reminder_count {want['reminder_count']}"] = got["reminder_count"] == want["reminder_count"]
        out[f"{name} next_reminder_at"] = got["next_reminder_at"] == want["next_reminder_at"]
        out[f"{name} overdue {want['overdue']}"] = (got["overdue_notified_at"] is not None) == want["overdue"]
    return out


async def main(args: argparse.Namespace) -> int:
    import asyncpg  # noqa: PLC0415

    conn = await asyncpg.connect(os.environ["DATABASE_URL"], ssl="require")
    try:
        now = datetime.now(UTC)
        plan, used = await _setup(conn, args, now)
        ids = [row["id"] for row in plan.values()]
        seen: dict[str, Any] = {}
        checks: dict[str, bool] = {}
        for _ in range(max(1, args.wait // 15)):
            await asyncio.sleep(15)
            seen = {name: dict(await conn.fetchrow(READ_SQL, row["id"])) for name, row in plan.items()}
            checks = _checks(plan, seen)
            if all(checks.values()):
                break
        await conn.execute(WITHDRAW_SQL, ids, ACTOR)
        report = {
            "ok": bool(checks) and all(checks.values()),
            "policy_hours": {k: used[k] for k in ("answer", "first", "second")},
            "checks": checks,
            "requests": {n: {"code": r["code"], "notes": seen.get(n, {}).get("notes")} for n, r in plan.items()},
            "withdrawn": True,
        }
        print(json.dumps(report, default=str, indent=1))
        return 0 if report["ok"] else 1
    finally:
        await conn.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--partner-id", default=None)
    parser.add_argument("--supplier-id", default=None)
    parser.add_argument("--wait", type=int, default=240, help="seconds to wait for the worker's reminder run")
    sys.exit(asyncio.run(main(parser.parse_args())))
