"""AA-1443 (go-live gate GL-28): erase one traveller (data subject) in Booking, by trip case and by customer.

Root runbooks: docs/ops/runbooks/customer-data-erase.md (this command) and docs/legal/dsar-erasure-runbook.md section 3
(the whole data-subject request). Same shape as the tenant erasure of AA-1093 (``app.b2b.tenant_erase``): a DRY RUN
first (rows per table and a plan hash, nothing changed), then an apply that recomputes the plan in its transaction and
writes nothing unless the hash is exactly the DRY RUN's, then a verification.

**The subject.** ``--trip-case`` (the ``bk_trip_cases`` ids of the runbook's section 2 lookup) and ``--inbox-event``
(the ``bk_inbox_events`` ids: the hand-off rows of the customer; Booking keeps no customer record since bk-045). The
cases also take every case whose ``inbox_event_id`` is one of those inbox events, and the inbox events also take the
``inbox_event_id`` of every case. An id Booking does not hold refuses the run (``unknown_subject``).

**Booking redacts, it never deletes** (the trip cases and their money rows are kept as history, DM-7.1):

- ``trip_cases``: ``notes`` and ``inquiry_snapshot`` -> NULL;
- ``trip_case_status_history``: the status notes -> NULL (bk-057 guard, subject path of bk-NEXT_bk);
- ``supplier_bookings``: ``notes`` / ``voucher_note`` -> NULL, a ``cancel_reason`` -> ``[redacted]`` (bk-026 CHECK);
- ``trip_case_checks``: emergency contact and note -> NULL (``cleared_at`` stamped), a custom check's ``title`` ->
  ``[redacted]``;
- ``inbox_events``: the payload rebuilt by the retention allowlist (``app.retention.redact``, the same rule as
  ``bk_retention_inbox_redact``), ``redacted_at`` set;
- ``notifications`` about any id of the subject's scope (``booking.subject_erase_scope``): ``title`` ->
  ``[redacted]``, ``message`` -> NULL, ``data`` -> its ``reminder_key`` only;
- ``audit_logs`` of the scope: ``before`` / ``after`` -> ``{"redacted": "subject_erased"}``, ``entity_label`` -> NULL,
  ``summary`` -> ``[redacted]``;
- ``retired_b2c_record`` (the bk-076 archive of the customer invoices of a b2c case) stays owner-only: role
  ``booking`` can neither read nor redact it. The plan lists it as action ``manual`` with the number of b2c cases of
  the subject; the reviewed bk_owner run-script of the root DSAR runbook (section 3 step 4) sets the personal keys of
  those cases' archived invoices, items and payments to ``[erased]`` (amounts, numbers, dates, ``retain_until`` stay).

**Kept** (action ``keep``, counted, never written): the trip case versions (locked once approved or sent, bk-005),
the agency holds of the cases, and the agency invoices **issued or paid** for those holds with their lines and bill-to
(accounting exception, DM-7.1: an invoice keeps its accounting fields; its personal free text belongs to the agency,
not to the traveller, and goes with a tenant erasure). Booking has no legal hold store (holds live in the CRM,
``crm.legal_hold``): the runbook checks there before the apply.

**Guards (fail closed).** An apply needs the deployment's erasure apply switch ``TENANT_ERASE_APPLY_ENABLED=true``
(the Terraform kill switch ``booking_tenant_erase_apply_enabled`` of the tenant erasure, default off; root thresholds
audit section 4 item 7; ``apply_disabled``), in every environment. Outside ``ENVIRONMENT=prod`` an apply touches only
cases of agencies CIS marks synthetic (D8 of the tenant erasure): a case of the pilot agency or of an agency the CIS
account view does not hold refuses (``pilot_refused``), a case of an agency not marked synthetic refuses
(``not_synthetic``), and so does a b2c case or a subject with no agency case at all (``not_synthetic``: Booking has no
synthetic marker for a b2c traveller). A DRY RUN and a verify still run. An apply needs the DRY RUN's plan
hash (``--expect-plan``) and the DRY RUN audit row that carries it (``dry_run_missing``); a recomputed plan with
another hash writes nothing (``plan_changed``); each statement must touch exactly its planned rows (else the
transaction rolls back). The two append-only tables take the redaction only while ``booking.subject_erase`` names
that DRY RUN audit row (bk-NEXT_bk), and only for rows of its scope.

**One audit row per run** in ``booking.audit_logs`` (actor ``system:bk_subject_erase``, entity type
``subject_erasure``, entity id = the run id): ``subject.erase_dry_run`` (the subject's ids, the plan hash, rows per
table), ``subject.erased``, ``subject.erase_verified`` or ``subject.erase_refused`` (the refusal code). Ids, codes,
counts and hashes only: never a name or a row value.

CLI, in the Booking API container (``DATABASE_URL`` = role ``booking``) through ECS Exec on ``aa-booking-dev-api``::

    python -m app.retention.subject_erase --trip-case <uuid> [--trip-case ...] [--inbox-event <uuid> ...]
    python -m app.retention.subject_erase ... --mode apply --expect-plan <plan_hash of the DRY RUN>
    python -m app.retention.subject_erase ... --mode verify

Output: one JSON object (the report: run id, status, plan hash, rows per table before and after). Exit 0 on ``ok``.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import logging
import os
import re
import sys
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import asyncpg

from app import audit
from app.b2b import tenant_erase
from app.catalog import liveness
from app.retention import redact, runner
from app.settings import TRUE_VALUES

log = logging.getLogger(__name__)

ACTOR = "system:bk_subject_erase"
ENTITY_TYPE = "subject_erasure"
CONTRACT = "booking.subject_erase.v1"
MODES = ("dry_run", "apply", "verify")
REQUIRED_KEY = "bk-NEXT_bk"
ERASE_SETTING = "booking.subject_erase"  # the bk-NEXT_bk guards open only while it names a DRY RUN audit row
MARKER_JSON = '\'{"redacted": "subject_erased"}\'::jsonb'
REDACTED = tenant_erase.REDACTED
APPLY_FLAG = "TENANT_ERASE_APPLY_ENABLED"  # the deployment's erasure apply switch (Terraform, default off)
HASH_RE = re.compile(r"^[0-9a-f]{64}$")

# Every statement reads the subject from one row: $1 = the trip case ids, $2 = the inbox event ids.
SUBJECT = "(SELECT $1::uuid[] AS cases, $2::uuid[] AS inbox) p"
SCOPE = "SELECT s.id FROM booking.subject_erase_scope(p.cases, p.inbox) AS s(id)"


@dataclass(frozen=True)
class Step:
    """One redaction: ``where`` selects the rows it changes (``p.cases`` / ``p.inbox``), ``version`` is their row
    version column (``None`` when the table has none), ``sets`` the redaction."""

    table: str
    where: str
    version: str | None
    sets: str

    @property
    def update(self) -> str:
        return f"UPDATE {self.table} SET {self.sets} FROM {SUBJECT} WHERE {self.where}"  # noqa: S608 — constant SQL


_AUDIT_LEFT = (
    f"(before IS NOT NULL AND before <> {MARKER_JSON}) OR (after IS NOT NULL AND after <> {MARKER_JSON})"
    f" OR entity_label IS NOT NULL OR (summary IS NOT NULL AND summary <> '{REDACTED}')"
)

STEPS: tuple[Step, ...] = (
    Step(
        "booking.trip_cases", "id = ANY (p.cases) AND (notes IS NOT NULL OR inquiry_snapshot IS NOT NULL)",
        "updated_at", "notes = NULL, inquiry_snapshot = NULL",
    ),
    Step("booking.trip_case_status_history", "trip_case_id = ANY (p.cases) AND note IS NOT NULL", None, "note = NULL"),
    Step(
        "booking.supplier_bookings",
        f"trip_case_id = ANY (p.cases) AND (notes IS NOT NULL OR voucher_note IS NOT NULL"
        f" OR cancel_reason <> '{REDACTED}')",
        "updated_at",
        f"notes = NULL, voucher_note = NULL, cancel_reason = CASE WHEN cancel_reason IS NULL THEN NULL"
        f" ELSE '{REDACTED}' END",
    ),
    Step(
        "booking.trip_case_checks",
        f"trip_case_id = ANY (p.cases) AND (note IS NOT NULL OR emergency_contact_name IS NOT NULL"
        f" OR emergency_contact_phone IS NOT NULL OR (code = 'custom' AND title <> '{REDACTED}'))",
        "updated_at",
        "emergency_contact_name = NULL, emergency_contact_phone = NULL, note = NULL,"
        " cleared_at = coalesce(cleared_at, now()),"
        f" title = CASE WHEN code = 'custom' THEN '{REDACTED}' ELSE title END",
    ),
    Step(
        "booking.notifications",
        f"entity_id IN ({SCOPE}) AND (title <> '{REDACTED}' OR message IS NOT NULL"
        " OR data - 'reminder_key' <> '{}'::jsonb)",
        None,
        f"title = '{REDACTED}', message = NULL, data = CASE WHEN data ? 'reminder_key'"
        " THEN jsonb_build_object('reminder_key', data->'reminder_key') ELSE '{}'::jsonb END",
    ),
    # Last: the audit rows of the scope (the statements above write no audit row of their own).
    Step(
        "booking.audit_logs", f"entity_id IN ({SCOPE}) AND ({_AUDIT_LEFT})", None,
        f"before = CASE WHEN before IS NULL THEN NULL ELSE {MARKER_JSON} END,"
        f" after = CASE WHEN after IS NULL THEN NULL ELSE {MARKER_JSON} END,"
        f" entity_label = NULL, summary = CASE WHEN summary IS NULL THEN NULL ELSE '{REDACTED}' END",
    ),
)  # fmt: skip

INBOX_TABLE = "booking.inbox_events"
INBOX_WHERE = "id = ANY (p.inbox) AND redacted_at IS NULL"
INBOX_ROWS_SQL = (
    f"SELECT e.id, e.status, e.payload::text AS payload, e.error FROM {INBOX_TABLE} e, {SUBJECT}"  # noqa: S608
    " WHERE e.id = ANY (p.inbox) AND e.redacted_at IS NULL ORDER BY e.id FOR UPDATE OF e"
)
RETIRED_TABLE = "booking.retired_b2c_record"  # owner-only: a manual step (bk_owner run-script), counted by b2c case

# Kept by rule (DM-7.1): counted as action keep (no digest), never written.
HOLDS = "SELECT h.id FROM booking.b2b_holds h WHERE h.trip_case_id = ANY (p.cases)"
INVOICE_OF_HOLDS = f"SELECT l.invoice_id FROM booking.agency_invoice_line l WHERE l.source_hold_id IN ({HOLDS})"  # noqa: S608
KEPT: tuple[tuple[str, str], ...] = (
    ("booking.trip_case_versions", "trip_case_id = ANY (p.cases)"),
    ("booking.b2b_holds", "trip_case_id = ANY (p.cases)"),
    (
        "booking.agency_invoice",
        f"status IN ('issued', 'paid') AND id IN ({INVOICE_OF_HOLDS})",
    ),
)

RESOLVE_SQL = """
WITH given AS (SELECT $1::uuid[] AS cases, $2::uuid[] AS inbox),
cases AS (
    SELECT c.id, c.inbox_event_id, c.party_tenant_id FROM booking.trip_cases c, given g
     WHERE c.id = ANY (g.cases) OR c.inbox_event_id = ANY (g.inbox)
)
SELECT (SELECT coalesce(array_agg(id ORDER BY id), '{}') FROM cases) AS cases,
       (SELECT coalesce(array_agg(DISTINCT x ORDER BY x), '{}') FROM (
            SELECT unnest(g.inbox) AS x FROM given g
            UNION SELECT inbox_event_id FROM cases WHERE inbox_event_id IS NOT NULL) i
         WHERE x IN (SELECT e.id FROM booking.inbox_events e)) AS inbox,
       (SELECT coalesce(array_agg(DISTINCT party_tenant_id), '{}') FROM cases
         WHERE party_tenant_id IS NOT NULL) AS tenants,
       (SELECT coalesce(array_agg(id ORDER BY id), '{}') FROM cases WHERE party_tenant_id IS NULL) AS b2c
"""
DRY_RUN_ROW_SQL = (
    "SELECT id FROM booking.audit_logs WHERE action = 'subject.erase_dry_run' AND actor_ref = $1"
    " AND entity_type = $2 AND after->>'plan_hash' = $3 ORDER BY created_at DESC LIMIT 1"
)


class Refused(RuntimeError):
    """A guard stopped the run (nothing written but the audit row)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Subject:
    cases: list[uuid.UUID]
    inbox: list[uuid.UUID]
    tenants: list[uuid.UUID]
    b2c: list[uuid.UUID] = field(default_factory=list)

    @property
    def args(self) -> tuple[list[uuid.UUID], list[uuid.UUID]]:
        return self.cases, self.inbox


def _version(column: str | None, alias: str = "") -> str:
    if not column:
        return "''"
    return f"""coalesce(to_char({alias}{column} AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"'), '')"""


def digest_sql(table: str, where: str, version: str | None) -> str:
    """Rows and digest: md5 of the sorted '<id>|<updated_at UTC ISO 8601 or empty>' lines (as the tenant erasure)."""
    head = "SELECT count(*)::int AS n, md5(coalesce(string_agg(line, E'\\n' ORDER BY line COLLATE \"C\"), ''))"
    inner = f"SELECT id::text || '|' || {_version(version)} AS line FROM {table}, {SUBJECT} WHERE {where}"  # noqa: S608
    return f"{head} AS digest FROM ({inner}) s"


def kept_sql(table: str, where: str) -> str:
    return f"SELECT count(*)::int FROM {table}, {SUBJECT} WHERE {where}"  # noqa: S608 — constant


def plan_hash(subject: Subject, tables: list[dict[str, Any]]) -> str:
    """sha256 hex of '<contract>|<sorted case ids>|<sorted inbox ids>' and the sorted table lines, by newlines."""
    head = f"{CONTRACT}|{','.join(sorted(map(str, subject.cases)))}|{','.join(sorted(map(str, subject.inbox)))}"
    lines = sorted(f"{t['table']}|{t['action']}|{t['rows']}|{t['digest'] or ''}" for t in tables)
    return hashlib.sha256("\n".join([head, *lines]).encode()).hexdigest()


async def resolve(conn: asyncpg.Connection, cases: Sequence[uuid.UUID], inbox: Sequence[uuid.UUID]) -> Subject:
    """The subject: the given ids plus the cases of the given inbox events and the inbox events of the cases."""
    if not cases and not inbox:
        raise Refused("unknown_subject", "give at least one --trip-case or --inbox-event")
    row = await conn.fetchrow(RESOLVE_SQL, list(cases), list(inbox))
    found_cases, found_inbox = set(row["cases"]), set(row["inbox"])
    if not set(cases) <= found_cases or not set(inbox) <= found_inbox:
        raise Refused("unknown_subject", "an id of the subject is not held by Booking")
    return Subject(list(row["cases"]), list(row["inbox"]), sorted(row["tenants"]), list(row["b2c"]))


async def plan(conn: asyncpg.Connection, subject: Subject) -> dict[str, Any]:
    """DRY RUN: one entry per (table, action) and the plan hash. Reads only."""
    tables: list[dict[str, Any]] = []
    for step in STEPS:
        row = await conn.fetchrow(digest_sql(step.table, step.where, step.version), *subject.args)
        tables.append({"table": step.table, "action": "redact", "rows": int(row["n"]), "digest": row["digest"]})
    row = await conn.fetchrow(digest_sql(INBOX_TABLE, INBOX_WHERE, None), *subject.args)
    tables.append({"table": INBOX_TABLE, "action": "redact", "rows": int(row["n"]), "digest": row["digest"]})
    if subject.b2c:
        tables.append({"table": RETIRED_TABLE, "action": "manual", "rows": len(subject.b2c), "digest": None})
    for table, where in KEPT:
        rows = await conn.fetchval(kept_sql(table, where), *subject.args)
        tables.append({"table": table, "action": "keep", "rows": int(rows or 0), "digest": None})
    return {
        "tables": tables,
        "rows": sum(t["rows"] for t in tables if t["action"] == "redact"),
        "plan_hash": plan_hash(subject, tables),
    }


def counts(tables: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The tables of a plan without their digests (what the audit row and the report show)."""
    return [{"table": t["table"], "action": t["action"], "rows": t["rows"]} for t in tables]


def apply_enabled(environ: Mapping[str, str]) -> bool:
    """The erasure apply switch of this deployment (same reading as ``app.settings``)."""
    return (environ.get(APPLY_FLAG) or "").strip().lower() in TRUE_VALUES


async def guard(conn: asyncpg.Connection, subject: Subject, mode: str, *, prod: bool, apply_enabled: bool) -> None:
    """An apply needs the deployment's switch; outside prod it touches only cases of agencies CIS marks synthetic."""
    if mode != "apply":
        return
    if not apply_enabled:
        raise Refused("apply_disabled", f"{APPLY_FLAG} is off on this deployment")
    if prod:
        return
    if subject.b2c or not subject.tenants:
        raise Refused("not_synthetic", "outside prod only cases of a synthetic agency are erased (no b2c marker)")
    for tenant_id in subject.tenants:
        account = None
        try:
            if await liveness.view_ready(conn, tenant_erase.ACCOUNT_VIEW):
                account = await conn.fetchrow(tenant_erase.ACCOUNT_SQL, tenant_id)
        except (asyncpg.PostgresError, OSError):
            account = None
        if account is None or account["is_pilot"]:
            raise Refused("pilot_refused", "a case of the pilot agency (or of an agency CIS does not hold)")
        if account["is_synthetic"] is not True:
            raise Refused("not_synthetic", "outside prod only cases of a synthetic agency are erased")


def _touched(status: str) -> int | None:
    match = re.fullmatch(r"UPDATE (\d+)", status or "")
    return int(match.group(1)) if match else None


async def _redact_inbox(conn: asyncpg.Connection, subject: Subject) -> int:
    ids, payloads, errors = [], [], []
    for r in await conn.fetch(INBOX_ROWS_SQL, *subject.args):
        payload, _paths = redact.redact_payload(json.loads(r["payload"]))
        ids.append(r["id"])
        payloads.append(json.dumps(payload))
        errors.append(redact.redact_error(r["status"], r["error"]))
    if not ids:
        return 0
    return int((await conn.execute(runner.REDACT_SQL, ids, payloads, errors)).split()[-1])


async def _record(conn: asyncpg.Connection, run_id: uuid.UUID, action: str, after: dict[str, Any],
                  summary: str) -> None:  # fmt: skip
    await audit.record(
        conn, actor_type="system", actor_ref=ACTOR, action=action, entity_type=ENTITY_TYPE,
        entity_id=str(run_id), after=after, summary=summary,
    )  # fmt: skip


def _ids(subject: Subject) -> dict[str, list[str]]:
    return {"trip_case_ids": [str(c) for c in subject.cases], "inbox_event_ids": [str(i) for i in subject.inbox]}


async def dry_run(conn: asyncpg.Connection, subject: Subject, run_id: uuid.UUID, *, prod: bool) -> dict[str, Any]:
    planned = await plan(conn, subject)
    after = {**_ids(subject), "mode": "dry_run", "plan_hash": planned["plan_hash"], "rows": planned["rows"],
             "tables": counts(planned["tables"])}  # fmt: skip
    await _record(conn, run_id, "subject.erase_dry_run", after, "Subject erasure DRY RUN: counts only, nothing changed")
    return {"run_id": str(run_id), "mode": "dry_run", "status": "ok", **_ids(subject),
            "plan_hash": planned["plan_hash"], "rows": planned["rows"],
            "tables": counts(planned["tables"])}  # fmt: skip


async def apply(conn: asyncpg.Connection, subject: Subject, run_id: uuid.UUID, expected: str) -> dict[str, Any]:
    """Recompute the plan under a lock, refuse another hash, redact exactly the planned rows, in one transaction."""
    if not HASH_RE.fullmatch(expected or ""):
        raise Refused("approval_missing", "--expect-plan must be the 64-hex plan_hash of the DRY RUN")
    async with conn.transaction():
        await conn.execute("SELECT pg_advisory_xact_lock(hashtext($1))", ACTOR)
        opening = await conn.fetchval(DRY_RUN_ROW_SQL, ACTOR, ENTITY_TYPE, expected)
        if opening is None:
            raise Refused("dry_run_missing", "no subject erasure DRY RUN audit row carries this plan hash")
        planned = await plan(conn, subject)
        if planned["plan_hash"] != expected:
            raise Refused("plan_changed", "the plan changed since the DRY RUN: run a new DRY RUN")
        await conn.execute("SELECT set_config($1, $2, true)", ERASE_SETTING, str(opening))
        by_table = {t["table"]: t["rows"] for t in planned["tables"]}
        for step in STEPS:
            touched = _touched(await conn.execute(step.update, *subject.args))
            if touched != by_table[step.table]:
                raise RuntimeError(f"{step.table}: touched {touched} rows, planned {by_table[step.table]}")
        touched = await _redact_inbox(conn, subject)
        if touched != by_table[INBOX_TABLE]:
            raise RuntimeError(f"{INBOX_TABLE}: touched {touched} rows, planned {by_table[INBOX_TABLE]}")
        left = await plan(conn, subject)
        after_rows = {t["table"]: t["rows"] for t in left["tables"]}
        tables = [{**t, "rows_after": after_rows[t["table"]]} for t in counts(planned["tables"])]
        if any(t["rows_after"] for t in tables if t["action"] == "redact"):
            raise RuntimeError("rows still hold a value after the redaction")
        await _record(
            conn, run_id, "subject.erased",
            {**_ids(subject), "mode": "apply", "plan_hash": expected, "dry_run_audit_id": str(opening),
             "rows": planned["rows"], "tables": tables},
            "Subject erased in Booking: free text and personal keys redacted; trip cases, versions, holds and issued "
            "invoices kept (accounting exception)",
        )  # fmt: skip
    log.info("bk_subject_erase_applied run=%s cases=%d rows=%d", run_id, len(subject.cases), planned["rows"])
    return {"run_id": str(run_id), "mode": "apply", "status": "ok", **_ids(subject), "plan_hash": expected,
            "dry_run_audit_id": str(opening), "rows": planned["rows"], "tables": tables}  # fmt: skip


async def verify(conn: asyncpg.Connection, subject: Subject, run_id: uuid.UUID) -> dict[str, Any]:
    planned = await plan(conn, subject)
    left = sum(t["rows"] for t in planned["tables"] if t["action"] == "redact")
    if left:
        raise Refused("census_not_zero", f"{left} rows of the subject still hold a value")
    after = {**_ids(subject), "mode": "verify", "rows_left": 0, "tables": counts(planned["tables"])}
    await _record(conn, run_id, "subject.erase_verified", after, "Subject erasure verified: no row left to redact")
    return {"run_id": str(run_id), "mode": "verify", "status": "ok", **_ids(subject), "rows_left": 0,
            "tables": counts(planned["tables"])}  # fmt: skip


async def run(conn: asyncpg.Connection, cases: Sequence[uuid.UUID], inbox: Sequence[uuid.UUID], mode: str, *,
              expected: str | None = None, prod: bool = False,
              apply_enabled: bool = False) -> dict[str, Any]:  # fmt: skip
    """One run: the report. A refusal writes one ``subject.erase_refused`` audit row and nothing else."""
    run_id = uuid.uuid4()
    subject = Subject(sorted(set(cases)), sorted(set(inbox)), [])
    try:
        subject = await resolve(conn, subject.cases, subject.inbox)
        await guard(conn, subject, mode, prod=prod, apply_enabled=apply_enabled)
        if mode == "dry_run":
            return await dry_run(conn, subject, run_id, prod=prod)
        if mode == "apply":
            return await apply(conn, subject, run_id, expected or "")
        return await verify(conn, subject, run_id)
    except Refused as refused:
        after = {**_ids(subject), "mode": mode, "error_code": refused.code}
        await _record(conn, run_id, "subject.erase_refused", after, f"Subject erasure refused: {refused.code}")
        return {"run_id": str(run_id), "mode": mode, "status": "refused", "error_code": refused.code,
                "message": str(refused), **_ids(subject)}  # fmt: skip


def parse_ids(values: Sequence[str] | None) -> list[uuid.UUID]:
    return [uuid.UUID(v) for v in values or []]


async def _main(cases: list[uuid.UUID], inbox: list[uuid.UUID], mode: str, expected: str | None) -> int:
    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        print(json.dumps({"error": "DATABASE_URL not set"}))
        return 2
    conn = await asyncpg.connect(
        dsn, ssl=os.environ.get("DB_SSL", "require"), timeout=10,
        server_settings={"application_name": "booking-subject-erase"},
    )  # fmt: skip
    try:
        if not await conn.fetchval(tenant_erase.KEY_SQL, REQUIRED_KEY):
            print(json.dumps({"error": f"{REQUIRED_KEY} is not applied"}))
            return 3
        report = await run(conn, cases, inbox, mode, expected=expected,
                           prod=tenant_erase.is_prod(os.environ.get("ENVIRONMENT")),
                           apply_enabled=apply_enabled(os.environ))  # fmt: skip
    finally:
        await conn.close()
    print(json.dumps(report, indent=1, default=str))
    return 0 if report.get("status") == "ok" else 3


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Erase one traveller in Booking: redact only (DRY RUN by default).")
    parser.add_argument("--trip-case", action="append", help="a trip case id of the subject (repeatable)")
    parser.add_argument("--inbox-event", action="append", help="an inbox event id of the customer (repeatable)")
    parser.add_argument("--mode", choices=MODES, default="dry_run", help="dry_run (default), apply or verify")
    parser.add_argument("--expect-plan", default=None, help="with --mode apply: the DRY RUN's plan_hash (required)")
    args = parser.parse_args(argv)
    try:
        cases, inbox = parse_ids(args.trip_case), parse_ids(args.inbox_event)
    except ValueError:
        print(json.dumps({"error": "--trip-case and --inbox-event take UUIDs"}))
        return 2
    if not cases and not inbox:
        print(json.dumps({"error": "give at least one --trip-case or --inbox-event"}))
        return 2
    if args.mode == "apply" and not args.expect_plan:
        print(json.dumps({"error": "--mode apply needs --expect-plan <plan_hash of the DRY RUN>"}))
        return 2
    return asyncio.run(_main(cases, inbox, args.mode, args.expect_plan))


if __name__ == "__main__":
    sys.exit(main())
