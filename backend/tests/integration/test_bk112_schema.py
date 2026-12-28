"""bk-112 (AA-1475) on a real PostgreSQL: the retention settings and the retention path of the two append-only guards.

Synthetic rows only (invented names). The seed is version 1 of seven parameters (four windows, three dry-run switches
that are on); a re-run is a no-op. As role ``booking``: a trip case audit row and a status note are redacted only
inside a running retention job of the right kind, with its switch off, past the window in force, one row each side of
the cutoff; an open case, an unpaid bill or invoice, a money or approval row and any value but the marker are refused;
outside a run both tables stay append-only.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any

import asyncpg
import pytest
import pytest_asyncio

from tests.integration import ops
from tests.integration.test_bk084_schema import INVOICE_SQL, _hold

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

MIGRATION = Path(__file__).resolve().parents[3] / "migrations" / "112_retention_windows.sql"
SEED = {
    "retention_notification_read_days": 90,
    "retention_notification_unread_days": 180,
    "retention_case_text_days": 365,
    "retention_audit_redact_days": 730,
    "retention_notifications_dry_run": True,
    "retention_case_text_dry_run": True,
    "retention_audit_dry_run": True,
}
AUDIT_KIND, CASE_KIND = "bk_retention_audit_redact", "bk_retention_case_text"
SWITCH = {AUDIT_KIND: "retention_audit_dry_run", CASE_KIND: "retention_case_text_dry_run"}
ACTOR = "it-1475"
MAKER = "it-1475-maker"
DENIED = asyncpg.InsufficientPrivilegeError
AUDIT_REDACT = (
    """UPDATE booking.audit_logs SET before = '{"redacted": "retention"}'::jsonb, after = NULL, entity_label = NULL,"""
    " summary = '[redacted]' WHERE id = $1"
)
NOTE_CLEAR = "UPDATE booking.trip_case_status_history SET note = NULL WHERE trip_case_id = $1"


def days_ago(days: int, *, seconds: int = 0) -> datetime:
    """UTC midnight ``days`` days ago (the cutoff of a window of ``days``), moved by ``seconds``."""
    return datetime.combine(datetime.now(UTC).date() - timedelta(days=days), time.min, tzinfo=UTC) + timedelta(
        seconds=seconds
    )


@pytest_asyncio.fixture
async def admin(migrated_admin_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    conn = await asyncpg.connect(migrated_admin_dsn)
    try:
        yield conn
    finally:
        await conn.execute("RESET ROLE")
        await ops.purge_ops(conn)
        await conn.execute("SET ROLE bk_owner")
        await conn.execute("DELETE FROM booking.audit_logs WHERE actor_ref = $1", ACTOR)
        await conn.execute("DELETE FROM booking.job WHERE created_by = $1", ACTOR)
        rows = "SELECT id FROM booking.pricing_policy WHERE created_by = 'it-1475'"
        await conn.execute(f"DELETE FROM booking.pricing_policy_events WHERE policy_id IN ({rows})")
        await conn.execute("DELETE FROM booking.pricing_policy WHERE created_by = 'it-1475'")
        await conn.close()


@pytest_asyncio.fixture
async def app(migrated_booking_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    conn = await asyncpg.connect(migrated_booking_dsn)
    try:
        yield conn
    finally:
        await conn.close()


async def set_policy(admin: asyncpg.Connection, key: str, value: Any) -> None:
    """An approved version 2+ of ``key``, in force today."""
    await admin.execute("SET ROLE bk_owner")
    policy = await admin.fetchval(
        "INSERT INTO booking.pricing_policy (param_key, version_no, value, unit, effective_from, reason, created_by,"
        " replaces_id) SELECT param_key, version_no + 1, $2::jsonb, unit, DATE '2026-02-01', 'integration test value',"
        " 'it-1475', id FROM booking.pricing_policy WHERE param_key = $1 ORDER BY version_no DESC LIMIT 1"
        " RETURNING id",
        key,
        json.dumps(value),
    )
    await admin.execute(
        "INSERT INTO booking.pricing_policy_events (policy_id, maker, event, actor)"
        " VALUES ($1, 'it-1475', 'submitted', 'it-1475'), ($1, 'it-1475', 'approved', 'it-1475-checker')",
        policy,
    )
    await admin.execute("RESET ROLE")


async def running_job(admin: asyncpg.Connection, kind: str, status: str = "running") -> uuid.UUID:
    return await admin.fetchval(
        "INSERT INTO booking.job (kind, status, created_by, locked_by, locked_until) VALUES ($1, $2, $3,"
        " CASE WHEN $2 = 'running' THEN 'w1' END, CASE WHEN $2 = 'running' THEN now() + interval '5 minutes' END)"
        " RETURNING id",
        kind,
        status,
        ACTOR,
    )


async def audit_row(
    admin: asyncpg.Connection,
    at: datetime,
    *,
    action: str = "trip_case.updated",
    entity_type: str = "trip_case",
    after: dict[str, Any] | None = None,
) -> uuid.UUID:
    return await admin.fetchval(
        "INSERT INTO booking.audit_logs (actor_type, actor_ref, action, entity_type, entity_id, before, after,"
        " entity_label, summary, created_at) VALUES ('staff', $1, $2, $3, gen_random_uuid(), $4::jsonb, $4::jsonb,"
        " 'Wren Halloway', 'Wren Halloway asked for a quiet room', $5) RETURNING id",
        ACTOR,
        action,
        entity_type,
        json.dumps(after or {"notes": "Wren Halloway"}),
        at,
    )


async def old_case(admin: asyncpg.Connection, changed: datetime, *, status: str = "completed") -> dict[str, Any]:
    """A trip case with a status note whose trip end is long past and whose last change is ``changed``."""
    case = await admin.fetchrow(
        "INSERT INTO booking.trip_cases (channel, party_tenant_id, status, start_date, end_date, pax, currency,"
        " source_system, notes, created_at, updated_at) VALUES ('b2b', gen_random_uuid(), $1, DATE '2024-01-05',"
        " DATE '2024-01-09', 2, 'USD', 'crm', $2, $3, $3) RETURNING id, code",
        status,
        f"{ops.NOTE}-1475",
        changed,
    )
    await admin.execute(
        "INSERT INTO booking.trip_case_status_history (trip_case_id, from_status, to_status, note)"
        " VALUES ($1, 'on_trip', 'completed', 'Wren called')",
        case["id"],
    )
    return dict(case)


async def in_run(app: asyncpg.Connection, job: object, sql: str, *args: Any, **settings: str) -> int:
    """``sql`` inside an opened retention run, undone at once; the rows it changed."""
    tx = app.transaction()
    await tx.start()
    try:
        for name, value in {"booking.retention_redact": str(job), **settings}.items():
            await app.execute("SELECT set_config($1, $2, true)", name.replace("__", "."), value)
        return int((await app.execute(sql, *args)).split()[-1])
    finally:
        await tx.rollback()


async def test_the_seed_and_a_rerun(admin: asyncpg.Connection) -> None:
    text = MIGRATION.read_text(encoding="utf-8")
    assert not any(line.startswith("-- migrate:") for line in text.splitlines())
    await admin.execute("SET ROLE bk_owner")
    await admin.execute(text)
    await admin.execute("RESET ROLE")
    rows = await admin.fetch(
        "SELECT p.param_key, p.value::text AS value, p.version_no FROM booking.pricing_policy p"
        " JOIN booking.pricing_policy_events a ON a.policy_id = p.id AND a.event = 'approved'"
        " WHERE p.created_by = 'seed:bk-112'"
    )
    assert {r["param_key"]: json.loads(r["value"]) for r in rows} == SEED
    assert len(rows) == len(SEED) and {r["version_no"] for r in rows} == {1}
    assert await admin.fetchval("SELECT count(*) FROM shared.schema_versions WHERE version = 'bk-112'") == 1


async def test_audit_rows_are_redacted_only_past_the_window(admin: asyncpg.Connection, app: asyncpg.Connection) -> None:
    await set_policy(admin, SWITCH[AUDIT_KIND], False)
    job = await running_job(admin, AUDIT_KIND)
    past = await audit_row(admin, days_ago(730, seconds=-1))
    inside = await audit_row(admin, days_ago(730))
    assert await in_run(app, job, AUDIT_REDACT, past) == 1
    with pytest.raises(DENIED, match="inside its retention window"):
        await in_run(app, job, AUDIT_REDACT, inside)
    # A longer window in force keeps the row; the guard reads the setting, not a literal.
    await set_policy(admin, "retention_audit_redact_days", 900)
    with pytest.raises(DENIED, match="inside its retention window"):
        await in_run(app, job, AUDIT_REDACT, past)


@pytest.mark.parametrize(
    ("action", "entity_type", "after"),
    [
        ("b2b_cancellation.override_approved", "trip_case", None),
        ("trip_case.closed", "trip_case", None),
        ("trip_case.updated", "trip_case", {"owner_self_approved": True}),
        ("supplier_bill.approved", "supplier_bill", None),
        ("agency_payment.verified", "agency_payment", None),
    ],
)
async def test_money_and_approval_rows_keep_their_values(
    admin: asyncpg.Connection, app: asyncpg.Connection, action: str, entity_type: str, after: dict[str, Any] | None
) -> None:
    await set_policy(admin, SWITCH[AUDIT_KIND], False)
    job = await running_job(admin, AUDIT_KIND)
    row = await audit_row(admin, days_ago(2000), action=action, entity_type=entity_type, after=after)
    with pytest.raises(DENIED, match="not a trip case row the retention window covers"):
        await in_run(app, job, AUDIT_REDACT, row)


async def test_a_retention_run_writes_only_the_marker(admin: asyncpg.Connection, app: asyncpg.Connection) -> None:
    await set_policy(admin, SWITCH[AUDIT_KIND], False)
    job = await running_job(admin, AUDIT_KIND)
    row = await audit_row(admin, days_ago(800))
    for sets in ("before = '{\"notes\": \"other\"}'::jsonb", "summary = 'other'", "entity_label = 'other'"):
        with pytest.raises(asyncpg.CheckViolationError, match="only NULL or the redaction marker"):
            await in_run(app, job, f"UPDATE booking.audit_logs SET {sets} WHERE id = $1", row)  # noqa: S608


async def test_status_notes_are_cleared_only_on_a_settled_case_past_the_window(
    admin: asyncpg.Connection, app: asyncpg.Connection
) -> None:
    await set_policy(admin, SWITCH[CASE_KIND], False)
    job = await running_job(admin, CASE_KIND)
    past = await old_case(admin, days_ago(365, seconds=-1))
    never_sold = await old_case(admin, days_ago(400), status="proposal_sent")
    inside = await old_case(admin, days_ago(365))
    still_open = await old_case(admin, days_ago(400), status="confirmed")
    assert await in_run(app, job, NOTE_CLEAR, past["id"]) >= 1
    assert await in_run(app, job, NOTE_CLEAR, never_sold["id"]) >= 1
    with pytest.raises(DENIED, match="inside its retention window"):
        await in_run(app, job, NOTE_CLEAR, inside["id"])
    with pytest.raises(DENIED, match="open or has an unpaid"):
        await in_run(app, job, NOTE_CLEAR, still_open["id"])
    with pytest.raises(asyncpg.CheckViolationError, match="only clears the note"):
        await in_run(
            app, job, "UPDATE booking.trip_case_status_history SET note = 'x' WHERE trip_case_id = $1", past["id"]
        )


async def test_the_trip_end_counts_when_it_is_later(admin: asyncpg.Connection) -> None:
    case = await old_case(admin, days_ago(900))
    end = date.today() + timedelta(days=30)
    await admin.execute("UPDATE booking.trip_cases SET end_date = $2 WHERE id = $1", case["id"], end)
    last = await admin.fetchval("SELECT booking.retention_case_last_change($1)", case["id"])
    assert last == datetime.combine(end, time.min, tzinfo=UTC)


async def test_an_unpaid_bill_keeps_the_case_text(admin: asyncpg.Connection, app: asyncpg.Connection) -> None:
    await ops.staff(admin, (MAKER, "contracting"))
    await set_policy(admin, SWITCH[CASE_KIND], False)
    job = await running_job(admin, CASE_KIND)
    supplier = (await ops.supply(admin, "Lantern Bay"))["supplier"]
    by_case, by_line = await old_case(admin, days_ago(500)), await old_case(admin, days_ago(500))
    await ops.bill(admin, supplier, by=MAKER, case_id=str(by_case["id"]), number="LB-1475-1")
    booked = await ops.confirmed_booking(admin, {"id": str(by_line["id"])}, supplier, net="400.00")
    await ops.bill(admin, supplier, by=MAKER, number="LB-1475-2", lines=((booked, "400.00"),))
    for case in (by_case, by_line):
        assert await admin.fetchval("SELECT booking.retention_case_settled($1)", case["id"]) is False
        with pytest.raises(DENIED, match="open or has an unpaid"):
            await in_run(app, job, NOTE_CLEAR, case["id"])


async def test_no_opening_no_redaction(admin: asyncpg.Connection, app: asyncpg.Connection) -> None:
    row = await audit_row(admin, days_ago(800))
    case = await old_case(admin, days_ago(800))
    job, case_job = await running_job(admin, AUDIT_KIND), await running_job(admin, CASE_KIND)
    with pytest.raises(DENIED, match="append-only"):  # outside a run
        await app.execute(AUDIT_REDACT, row)
    with pytest.raises(DENIED, match="append-only"):
        await app.execute(NOTE_CLEAR, case["id"])
    with pytest.raises(DENIED, match="dry-run switch retention_audit_dry_run is on"):  # the seed
        await in_run(app, job, AUDIT_REDACT, row)
    with pytest.raises(DENIED, match="dry-run switch retention_case_text_dry_run is on"):
        await in_run(app, case_job, NOTE_CLEAR, case["id"])
    for switch in SWITCH.values():
        await set_policy(admin, switch, False)
    with pytest.raises(DENIED, match="append-only"):  # a run of the other kind
        await in_run(app, case_job, AUDIT_REDACT, row)
    with pytest.raises(DENIED, match="append-only"):
        await in_run(app, job, NOTE_CLEAR, case["id"])
    finished = await running_job(admin, AUDIT_KIND, "succeeded")
    other = await running_job(admin, "bk_retention_job")
    for name in (finished, other, uuid.UUID(int=1475)):
        with pytest.raises(DENIED, match="names no running retention job"):
            await in_run(app, name, AUDIT_REDACT, row)
    with pytest.raises(DENIED, match="must be the id"):
        await in_run(app, "yes", AUDIT_REDACT, row)
    for bound in ({"app__tenant_id": str(uuid.UUID(int=1475))}, {"app__agency_scope": "agency"}):
        with pytest.raises(DENIED, match="tenant or an agency bound"):
            await in_run(app, job, AUDIT_REDACT, row, **bound)


async def test_an_unpaid_agency_invoice_keeps_the_case_text(admin: asyncpg.Connection) -> None:
    """The invoice of the booking and an invoice with a line of the booking both count; a void one does not."""
    settled = "SELECT booking.retention_case_settled($1)"
    tx = admin.transaction()
    await tx.start()
    try:
        case = await old_case(admin, days_ago(500))
        tenant, hold = await _hold(admin)
        await admin.execute(
            "UPDATE booking.b2b_holds SET status = 'confirmed', confirmed_at = now(), trip_case_id = $2"
            " WHERE id = $1::uuid",
            hold,
            case["id"],
        )
        assert await admin.fetchval(settled, case["id"]) is True
        start = date(2027, 3, 1)
        end = date(2027, 3, 2)
        own = await admin.fetchval(INVOICE_SQL, tenant, "settlement", start, end, "it-1475-own", hold)
        assert await admin.fetchval(settled, case["id"]) is False
        await admin.execute("DELETE FROM booking.agency_invoice WHERE id = $1::uuid", own)
        assert await admin.fetchval(settled, case["id"]) is True
        monthly = await admin.fetchval(INVOICE_SQL, tenant, "settlement", start, end, "it-1475-month", None)
        await admin.execute(
            "INSERT INTO booking.agency_invoice_line (invoice_id, invoice_kind, line_no, line_role, source_hold_id,"
            " description, unit_price, amount, created_by)"
            " VALUES ($1::uuid, 'settlement', 1, 'deposit', $2::uuid, 'Deposit', 10, 10, 'it-1475')",
            monthly,
            hold,
        )
        assert await admin.fetchval(settled, case["id"]) is False
    finally:
        await tx.rollback()
