"""AA-1443 (GL-28) on a real PostgreSQL, as role ``booking``: the subject erasure command and its migration.

Synthetic rows only (invented names): one b2c history case of the subject with its hand-off inbox row, a custom check,
a status note, a notification, an audit row and its archived invoice and payment (owner-only, left to the run-script);
one other case that must stay as it is. DRY RUN changes nothing and writes one audit row; the apply needs the
deployment's switch, a synthetic agency outside prod (a b2c case is applied here as in prod) and that DRY RUN's hash,
redacts exactly the planned rows and leaves the other case alone; a verification then finds nothing; a stale hash, an
unknown id, a real or unheld agency on Dev and an opening that names no DRY RUN are refused; the append-only guards
still refuse a subject row outside an opened subject erasure.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator
from typing import Any

import asyncpg
import pytest
import pytest_asyncio

from app.catalog import liveness
from app.retention import subject_erase

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

CASE, OTHER_CASE, INBOX, INVOICE, PAYMENT = (
    uuid.UUID("00000000-0000-4000-8000-000001443001"),
    uuid.UUID("00000000-0000-4000-8000-000001443002"),
    uuid.UUID("00000000-0000-4000-8000-000001443003"),
    uuid.UUID("00000000-0000-4000-8000-000001443004"),
    uuid.UUID("00000000-0000-4000-8000-000001443005"),
)
B2B_CASE = uuid.UUID("00000000-0000-4000-8000-000001443006")
# CIS 401's columns of catalog.v_tenant_account_v1, stood in by a plain table (as test_aa1383_supplier_requests does).
TENANT_ACCOUNT_COLUMNS = (
    "tenant_id uuid, name text, account_status text, suspend_reason text, in_service boolean, kind text, "
    "is_pilot boolean, trade_book boolean, is_synthetic boolean"
)
UNHELD_TENANT = uuid.UUID("00000000-0000-4000-8000-000001443099")
PAYLOAD = {
    "contract": "inquiry.submitted",
    "version": "1.0",
    "customer": {"customer_id": "it-1443-cust", "name": "Orla Pennyworth", "email": "orla@example.invalid"},
}


async def _owner(admin: asyncpg.Connection, *statements: tuple[str, tuple[Any, ...]]) -> None:
    async with admin.transaction():
        await admin.execute("SET LOCAL ROLE bk_owner")
        for sql, args in statements:
            await admin.execute(sql, *args)


@pytest_asyncio.fixture
async def admin(migrated_admin_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    conn = await asyncpg.connect(migrated_admin_dsn)
    try:
        yield conn
    finally:
        await conn.close()


@pytest_asyncio.fixture
async def app(migrated_booking_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    conn = await asyncpg.connect(migrated_booking_dsn)
    try:
        yield conn
    finally:
        await conn.close()


async def _cleanup(admin: asyncpg.Connection) -> None:
    cases = [CASE, OTHER_CASE, B2B_CASE]
    await _owner(
        admin,
        (
            "DELETE FROM booking.audit_logs WHERE entity_id = ANY($1::uuid[]) OR actor_ref = $2",
            (cases, subject_erase.ACTOR),
        ),
        ("DELETE FROM booking.notifications WHERE entity_id = ANY($1::uuid[])", (cases,)),
        ("DELETE FROM booking.supplier_bookings WHERE trip_case_id = ANY($1::uuid[])", (cases,)),
        ("DELETE FROM booking.trip_case_checks WHERE trip_case_id = ANY($1::uuid[])", (cases,)),
        ("DELETE FROM booking.trip_case_status_history WHERE trip_case_id = ANY($1::uuid[])", (cases,)),
        ("DELETE FROM booking.trip_cases WHERE id = ANY($1::uuid[])", (cases,)),
        ("DELETE FROM booking.inbox_events WHERE id = $1", (INBOX,)),
        ("DELETE FROM booking.retired_b2c_record WHERE source_id = ANY($1::uuid[])", ([INVOICE, PAYMENT],)),
        ("DELETE FROM booking.suppliers WHERE code = 'IT1443'", ()),
    )


@pytest_asyncio.fixture
async def world(admin: asyncpg.Connection) -> AsyncIterator[None]:
    await _cleanup(admin)
    await _owner(
        admin,
        (
            "INSERT INTO booking.inbox_events (id, source, contract, idempotency_key, payload, status)"
            " VALUES ($1, 'tripplanner', 'inquiry.submitted', 'it-1443-handoff', $2::jsonb, 'processed')",
            (INBOX, json.dumps(PAYLOAD)),
        ),
        (
            "INSERT INTO booking.trip_cases (id, code, channel, status, currency, source_system, inbox_event_id,"
            " notes, inquiry_snapshot, created_at) VALUES ($1, 'IT-1443-A', 'b2c', 'new_inquiry', 'USD', 'tripplanner',"
            " $2, 'Orla asked for a quiet room', '{\"name\": \"Orla Pennyworth\"}'::jsonb, TIMESTAMPTZ '2026-10-01')",
            (CASE, INBOX),
        ),
        (
            "INSERT INTO booking.trip_cases (id, code, channel, status, currency, source_system, notes, created_at)"
            " VALUES ($1, 'IT-1443-B', 'b2c', 'new_inquiry', 'USD', 'manual', 'Tamsin keeps her note',"
            " TIMESTAMPTZ '2026-10-02')",
            (OTHER_CASE,),
        ),
        (
            "INSERT INTO booking.trip_case_checks (trip_case_id, code, title, note) VALUES"
            " ($1, 'custom', 'Call Orla about the ferry', 'invented note'),"
            " ($2, 'custom', 'Call Tamsin', 'kept note')",
            (CASE, OTHER_CASE),
        ),
        (
            "INSERT INTO booking.trip_case_status_history (trip_case_id, from_status, to_status, note)"
            " VALUES ($1, 'new_inquiry', 'discovery', 'Orla called')",
            (CASE,),
        ),
        (
            "INSERT INTO booking.notifications (recipient_type, type, title, message, entity_type, entity_id, data)"
            " VALUES ('staff', 'it_1443', 'Orla Pennyworth sent a trip', 'from orla@example.invalid', 'trip_case', $1,"
            ' \'{"email": "orla@example.invalid", "reminder_key": "it-1443"}\'::jsonb)',
            (CASE,),
        ),
        (
            "INSERT INTO booking.audit_logs (actor_type, actor_ref, action, entity_type, entity_id, before, after,"
            " entity_label, summary) VALUES ('staff', 'it-1443', 'trip_case.updated', 'trip_case', $1,"
            " '{\"notes\": \"Orla\"}'::jsonb, '{\"notes\": \"Orla Pennyworth\"}'::jsonb, 'IT-1443-A', 'Orla note')",
            (CASE,),
        ),
        (
            "INSERT INTO booking.audit_logs (actor_type, actor_ref, action, entity_type, entity_id, after, summary)"
            " VALUES ('staff', 'it-1443', 'trip_case.updated', 'trip_case', $1, '{\"notes\": \"Tamsin\"}'::jsonb,"
            " 'Tamsin note')",
            (OTHER_CASE,),
        ),
        (
            "INSERT INTO booking.retired_b2c_record (source_table, source_id, record, last_write_at, retain_until,"
            " archived_at, archived_by) VALUES"
            " ('invoices', $1, $3::jsonb, TIMESTAMPTZ '2026-10-05', DATE '2036-12-31', now(), 'it-1443'),"
            " ('payments', $2, $4::jsonb, TIMESTAMPTZ '2026-10-06', DATE '2036-12-31', now(), 'it-1443')",
            (
                INVOICE,
                PAYMENT,
                json.dumps(
                    {
                        "id": str(INVOICE),
                        "trip_case_id": str(CASE),
                        "total_amount": 120,
                        "bill_to_name": "Orla P",
                        "bill_to_email": "orla@example.invalid",
                        "notes": None,
                    }
                ),  # fmt: skip
                json.dumps({"id": str(PAYMENT), "invoice_id": str(INVOICE), "amount": 120, "reference": "ORLA-1"}),
            ),
        ),
    )
    try:
        yield
    finally:
        await _cleanup(admin)


async def test_dry_run_apply_verify_redact_only_the_subject(
    app: asyncpg.Connection, admin: asyncpg.Connection, world: None
) -> None:
    dry = await subject_erase.run(app, [], [INBOX], "dry_run")  # by customer: the hand-off row finds the case
    assert dry["status"] == "ok", dry
    assert dry["trip_case_ids"] == [str(CASE)] and dry["inbox_event_ids"] == [str(INBOX)]
    rows = {t["table"]: t["rows"] for t in dry["tables"]}
    assert rows["booking.trip_cases"] == 1
    assert rows["booking.trip_case_status_history"] == 1
    assert rows["booking.inbox_events"] == 1
    assert rows["booking.notifications"] == 1
    assert rows["booking.audit_logs"] == 1
    retired = next(t for t in dry["tables"] if t["table"] == "booking.retired_b2c_record")
    assert retired == {"table": "booking.retired_b2c_record", "action": "manual", "rows": 1}  # one b2c case
    assert rows["booking.trip_case_checks"] >= 1
    assert await app.fetchval("SELECT notes FROM booking.trip_cases WHERE id = $1", CASE) is not None  # unchanged
    assert await app.fetchval(
        "SELECT count(*) FROM booking.audit_logs WHERE actor_ref = $1 AND action = 'subject.erase_dry_run'",
        subject_erase.ACTOR,
    ) == 1  # fmt: skip

    off = await subject_erase.run(app, [CASE], [INBOX], "apply", expected=dry["plan_hash"], prod=True)
    assert off["status"] == "refused" and off["error_code"] == "apply_disabled"  # the deployment's switch is off
    dev = await subject_erase.run(app, [CASE], [INBOX], "apply", expected=dry["plan_hash"], apply_enabled=True)
    assert dev["status"] == "refused" and dev["error_code"] == "not_synthetic"  # a b2c case: no synthetic marker
    assert await app.fetchval("SELECT notes FROM booking.trip_cases WHERE id = $1", CASE) is not None  # unchanged
    stale = await subject_erase.run(app, [CASE], [], "apply", expected="b" * 64, prod=True, apply_enabled=True)
    assert stale["status"] == "refused" and stale["error_code"] == "dry_run_missing"

    done = await subject_erase.run(app, [CASE], [INBOX], "apply", expected=dry["plan_hash"], prod=True,
                                   apply_enabled=True)  # fmt: skip
    assert done["status"] == "ok", done
    assert all(t["rows_after"] == 0 for t in done["tables"] if t["action"] == "redact")

    case = await app.fetchrow("SELECT notes, inquiry_snapshot FROM booking.trip_cases WHERE id = $1", CASE)
    assert case["notes"] is None and case["inquiry_snapshot"] is None
    assert await app.fetchval("SELECT note FROM booking.trip_case_status_history WHERE trip_case_id = $1", CASE) is None
    note = await app.fetchrow("SELECT title, message, data FROM booking.notifications WHERE entity_id = $1", CASE)
    assert note["title"] == "[redacted]" and note["message"] is None
    assert json.loads(note["data"]) == {"reminder_key": "it-1443"}
    audit_row = await app.fetchrow(
        "SELECT before, after, entity_label, summary FROM booking.audit_logs WHERE entity_id = $1", CASE
    )
    assert json.loads(audit_row["after"]) == {"redacted": "subject_erased"} and audit_row["summary"] == "[redacted]"
    inbox = await admin.fetchrow("SELECT payload, redacted_at FROM booking.inbox_events WHERE id = $1", INBOX)
    customer = json.loads(inbox["payload"])["customer"]
    assert inbox["redacted_at"] is not None and customer["name"] is None and customer["email"] is None
    assert customer["customer_id"] == "it-1443-cust"
    async with admin.transaction():
        await admin.execute("SET LOCAL ROLE bk_owner")
        invoice = json.loads(
            await admin.fetchval("SELECT record::text FROM booking.retired_b2c_record WHERE source_id = $1", INVOICE)
        )
        payment = json.loads(
            await admin.fetchval("SELECT record::text FROM booking.retired_b2c_record WHERE source_id = $1", PAYMENT)
        )
    # owner-only archive: left to the reviewed bk_owner run-script of the runbook (action manual)
    assert invoice["bill_to_name"] == "Orla P" and payment["reference"] == "ORLA-1"

    # the other case is untouched
    assert (
        await app.fetchval("SELECT notes FROM booking.trip_cases WHERE id = $1", OTHER_CASE) == "Tamsin keeps her note"
    )
    assert (
        await app.fetchval("SELECT note FROM booking.trip_case_checks WHERE trip_case_id = $1", OTHER_CASE)
        == "kept note"
    )
    assert (
        await app.fetchval("SELECT summary FROM booking.audit_logs WHERE entity_id = $1", OTHER_CASE) == "Tamsin note"
    )

    checked = await subject_erase.run(app, [CASE], [INBOX], "verify")
    assert checked["status"] == "ok" and checked["rows_left"] == 0
    again = await subject_erase.run(app, [CASE], [INBOX], "apply", expected=dry["plan_hash"], prod=True,
                                    apply_enabled=True)  # fmt: skip
    assert again["status"] == "refused" and again["error_code"] == "plan_changed"
    actions = [
        r["action"]
        for r in await app.fetch(
            "SELECT action FROM booking.audit_logs WHERE actor_ref = $1 ORDER BY created_at, action",
            subject_erase.ACTOR,
        )
    ]
    assert sorted(actions) == sorted(
        ["subject.erase_dry_run", "subject.erase_refused", "subject.erase_refused", "subject.erase_refused",
         "subject.erased", "subject.erase_verified", "subject.erase_refused"]
    )  # fmt: skip


async def test_refusals(app: asyncpg.Connection, admin: asyncpg.Connection, world: None) -> None:
    unknown = await subject_erase.run(app, [uuid.UUID(int=1443)], [], "dry_run")
    assert unknown["status"] == "refused" and unknown["error_code"] == "unknown_subject"
    # a b2b case of an agency CIS does not hold: never applied outside prod (a DRY RUN still shows the plan)
    await _owner(
        admin,
        (
            "INSERT INTO booking.trip_cases (id, channel, party_tenant_id, status, currency, source_system, notes)"
            " VALUES ($1, 'b2b', $2, 'new_inquiry', 'USD', 'crm', 'Ivo needs a cot')",
            (B2B_CASE, UNHELD_TENANT),
        ),
    )
    dry = await subject_erase.run(app, [B2B_CASE], [], "dry_run")
    assert dry["status"] == "ok"
    refused = await subject_erase.run(app, [B2B_CASE], [], "apply", expected=dry["plan_hash"], apply_enabled=True)
    assert refused["status"] == "refused" and refused["error_code"] == "pilot_refused"
    assert await app.fetchval("SELECT notes FROM booking.trip_cases WHERE id = $1", B2B_CASE) == "Ivo needs a cot"
    # an agency CIS holds but does not mark synthetic: never applied outside prod; once synthetic, applied
    await admin.execute("DROP TABLE IF EXISTS catalog.v_tenant_account_v1")
    await admin.execute(f"CREATE TABLE catalog.v_tenant_account_v1 ({TENANT_ACCOUNT_COLUMNS})")
    try:
        await admin.execute("GRANT SELECT ON catalog.v_tenant_account_v1 TO booking")
        await admin.execute(
            "INSERT INTO catalog.v_tenant_account_v1 (tenant_id, is_pilot, is_synthetic) VALUES ($1, false, false)",
            UNHELD_TENANT,
        )
        liveness.reset_cache()
        real = await subject_erase.run(app, [B2B_CASE], [], "apply", expected=dry["plan_hash"], apply_enabled=True)
        assert real["status"] == "refused" and real["error_code"] == "not_synthetic"
        assert await app.fetchval("SELECT notes FROM booking.trip_cases WHERE id = $1", B2B_CASE) == "Ivo needs a cot"
        await admin.execute("UPDATE catalog.v_tenant_account_v1 SET is_synthetic = true")
        done = await subject_erase.run(app, [B2B_CASE], [], "apply", expected=dry["plan_hash"], apply_enabled=True)
        assert done["status"] == "ok", done
        assert await app.fetchval("SELECT notes FROM booking.trip_cases WHERE id = $1", B2B_CASE) is None
    finally:
        await admin.execute("DROP TABLE IF EXISTS catalog.v_tenant_account_v1")
        liveness.reset_cache()


async def test_guards_need_an_opened_subject_erasure(app: asyncpg.Connection, world: None) -> None:
    redact_audit = (
        'UPDATE booking.audit_logs SET after = \'{"redacted": "subject_erased"}\'::jsonb WHERE entity_id = $1'
    )
    with pytest.raises(asyncpg.InsufficientPrivilegeError):  # no opening: append-only
        await app.execute(redact_audit, CASE)
    with pytest.raises(asyncpg.InsufficientPrivilegeError):  # an opening that names no DRY RUN audit row
        async with app.transaction():
            await app.execute("SELECT set_config('booking.subject_erase', $1, true)", str(uuid.UUID(int=7)))
            await app.execute(redact_audit, CASE)
    dry = await subject_erase.run(app, [CASE], [], "dry_run")
    opening = await app.fetchval(subject_erase.DRY_RUN_ROW_SQL, subject_erase.ACTOR, subject_erase.ENTITY_TYPE,
                                 dry["plan_hash"])  # fmt: skip
    with pytest.raises(asyncpg.InsufficientPrivilegeError):  # opened for CASE, row of OTHER_CASE
        async with app.transaction():
            await app.execute("SELECT set_config('booking.subject_erase', $1, true)", str(opening))
            await app.execute(redact_audit, OTHER_CASE)
    with pytest.raises(asyncpg.InsufficientPrivilegeError):  # role booking still cannot read the archive
        await app.fetch("SELECT 1 FROM booking.retired_b2c_record LIMIT 1")
