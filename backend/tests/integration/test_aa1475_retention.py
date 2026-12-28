"""AA-1475 on a real PostgreSQL, as role ``booking``: the retention kinds of notifications, trip case text and audit
values (bk-112), through the real Worker.

Synthetic rows only (invented names), back-dated by the admin connection. Each kind: a DRY RUN writes nothing, the
seeded dry-run switch keeps a live request dry, a live run takes exactly the rows past the cutoff (one row each side),
leaves the pilot's, and a scheduled run is live only after it, dry again after a window change and held on growth. A
live contract end reminder, an open case, an unpaid bill and money rows stay.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, time, timedelta
from typing import Any

import asyncpg
import httpx
import pytest
import pytest_asyncio

from app import pilot
from app.catalog import lifecycle, liveness
from app.db import Database
from app.jobs.queue import Job
from app.main import create_app
from app.retention import jobs
from app.retention.policy import AUDIT_KIND, CASE_TEXT_KIND, NOTIFICATIONS_KIND, SPECS
from app.settings import Settings
from tests.integration import ops
from tests.integration.test_aa986_tour_liveness import (  # noqa: F401 — fixture lifecycle_views
    SOURCE_ID,
    _event,
    lifecycle_views,
)
from tests.integration.test_bk012_retention import StubS3, result, run
from tests.staff_tokens import LocalCis

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

ACTOR, ADMIN_ID, MAKER = "it-1475", "it-1475-admin", "it-1475-maker"
PILOT = uuid.UUID("00000000-0000-4000-8000-0000014750a1")
NEW_KINDS = (NOTIFICATIONS_KIND, CASE_TEXT_KIND, AUDIT_KIND)


def days_ago(days: int, *, seconds: int = 0) -> datetime:
    """The cutoff of a window of ``days`` (UTC midnight), moved by ``seconds``."""
    midnight = datetime.combine(datetime.now(UTC).date() - timedelta(days=days), time.min, tzinfo=UTC)
    return midnight + timedelta(seconds=seconds)


async def _purge(conn: asyncpg.Connection) -> None:
    await ops.purge_ops(conn)
    mine = "SELECT id FROM booking.pricing_policy WHERE created_by = 'it-1475'"
    async with conn.transaction():
        await conn.execute("SET LOCAL ROLE bk_owner")
        await conn.execute("DELETE FROM booking.audit_logs WHERE actor_ref = $1 OR entity_type = 'retention'", ACTOR)
        await conn.execute("DELETE FROM booking.notifications WHERE type LIKE 'it_1475%'")
        await conn.execute("DELETE FROM booking.job WHERE kind = ANY($1::text[])", list(NEW_KINDS))
        await conn.execute(f"DELETE FROM booking.pricing_policy_events WHERE policy_id IN ({mine})")
        await conn.execute("DELETE FROM booking.pricing_policy WHERE created_by = 'it-1475'")


@pytest_asyncio.fixture
async def admin(migrated_admin_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    conn = await asyncpg.connect(migrated_admin_dsn)
    await _purge(conn)
    await conn.execute("DELETE FROM booking.notification_reads")
    await conn.execute("DELETE FROM booking.notifications")
    await ops.staff(conn, (ADMIN_ID, "admin"), (MAKER, "contracting"))
    await ops.no_pilot_view(conn)
    await conn.execute(
        "INSERT INTO catalog.v_tenant_account_v1 (tenant_id, name, account_status, in_service, kind, is_pilot,"
        " trade_book) VALUES ($1, 'Pilot Coast Travel', 'active', true, 'agency', true, true)",
        PILOT,
    )
    liveness.reset_cache()
    try:
        yield conn
    finally:
        await _purge(conn)
        await conn.execute(ops.TENANT_ACCOUNT_DROP)
        liveness.reset_cache()
        await conn.close()


@pytest_asyncio.fixture
async def pool(migrated_booking_dsn: str, admin: asyncpg.Connection) -> AsyncIterator[asyncpg.Pool]:
    p = await asyncpg.create_pool(migrated_booking_dsn, min_size=1, max_size=3)
    try:
        yield p
    finally:
        await p.close()


async def set_policy(admin: asyncpg.Connection, key: str, value: Any) -> None:
    """A later approved version of ``key``, in force today."""
    async with admin.transaction():
        await admin.execute("SET LOCAL ROLE bk_owner")
        policy = await admin.fetchval(
            "INSERT INTO booking.pricing_policy (param_key, version_no, value, unit, effective_from, reason,"
            " created_by, replaces_id) SELECT param_key, version_no + 1, $2::jsonb, unit, DATE '2026-02-01',"
            " 'integration test value', 'it-1475', id FROM booking.pricing_policy WHERE param_key = $1"
            " ORDER BY version_no DESC LIMIT 1 RETURNING id",
            key,
            json.dumps(value),
        )
        await admin.execute(
            "INSERT INTO booking.pricing_policy_events (policy_id, maker, event, actor)"
            " VALUES ($1, 'it-1475', 'submitted', 'it-1475'), ($1, 'it-1475', 'approved', 'it-1475-checker')",
            policy,
        )


async def switch_off(admin: asyncpg.Connection, kind: str) -> None:
    await set_policy(admin, SPECS[kind].dry_run_key, False)


async def notification(
    admin: asyncpg.Connection,
    created: datetime,
    *reads: datetime,
    entity: uuid.UUID | None = None,
    reminder: str | None = None,
) -> uuid.UUID:
    row = await admin.fetchval(
        "INSERT INTO booking.notifications (recipient_type, type, title, message, entity_type, entity_id, data,"
        " created_at) VALUES ('staff', 'it_1475_' || gen_random_uuid(), 'Wren Halloway sent a trip', 'invented',"
        " 'trip_case', $1, $2::jsonb, $3) RETURNING id",
        entity,
        json.dumps({"reminder_key": reminder} if reminder else {}),
        created,
    )
    for who, at in zip((ADMIN_ID, MAKER), reads, strict=False):
        await admin.execute("INSERT INTO booking.notification_reads VALUES ($1, $2, $3)", row, who, at)
    return row


async def old_case(
    admin: asyncpg.Connection, changed: datetime, *, status: str = "completed", tenant: uuid.UUID | None = None
) -> str:
    """A trip case with text everywhere, its trip end long past, last changed at ``changed``."""
    case = await admin.fetchval(
        "INSERT INTO booking.trip_cases (channel, party_tenant_id, status, start_date, end_date, pax, currency,"
        " source_system, notes, inquiry_snapshot, created_at, updated_at) VALUES ('b2b',"
        " coalesce($1, gen_random_uuid()), $2, DATE '2024-01-05', DATE '2024-01-09', 2, 'USD', 'crm', $3,"
        ' \'{"name": "Wren Halloway"}\'::jsonb, $4, $4) RETURNING id::text',
        tenant,
        status,
        f"{ops.NOTE}-1475",
        changed,
    )
    await admin.execute(
        "INSERT INTO booking.trip_case_status_history (trip_case_id, from_status, to_status, note)"
        " VALUES ($1::uuid, 'on_trip', 'completed', 'Wren called')",
        case,
    )
    return case


async def audit_row(
    admin: asyncpg.Connection, at: datetime, *, action: str = "trip_case.updated", entity: str | None = None
) -> uuid.UUID:
    return await admin.fetchval(
        "INSERT INTO booking.audit_logs (actor_type, actor_ref, action, entity_type, entity_id, before, after,"
        " entity_label, summary, created_at) VALUES ('staff', $1, $2, 'trip_case',"
        " coalesce($3::uuid, gen_random_uuid()), NULL, '{\"notes\": \"Wren Halloway\"}'::jsonb, 'Wren Halloway',"
        " 'Wren Halloway asked for a quiet room', $4) RETURNING id",
        ACTOR,
        action,
        entity,
        at,
    )


async def has_text(admin: asyncpg.Connection, case: str) -> bool:
    return await admin.fetchval(
        "SELECT c.notes IS NOT NULL OR c.inquiry_snapshot IS NOT NULL OR EXISTS (SELECT 1 FROM"
        " booking.trip_case_status_history h WHERE h.trip_case_id = c.id AND h.note IS NOT NULL)"
        " FROM booking.trip_cases c WHERE c.id = $1::uuid",
        case,
    )


async def live(pool: asyncpg.Pool, kind: str, max_rows: int = 100) -> dict[str, Any]:
    row = await run(pool, StubS3(), kind, trigger="manual", dry_run=False, max_rows=max_rows)
    assert row["status"] == "succeeded", row["error"]
    return result(row)


async def test_notifications_past_their_window_are_deleted(admin: asyncpg.Connection, pool: asyncpg.Pool) -> None:
    before, at_read, at_unread = days_ago(90, seconds=-1), days_ago(90), days_ago(180)
    today = datetime.now(UTC).date()
    gone = {
        await notification(admin, days_ago(100), before),
        await notification(admin, days_ago(180, seconds=-1)),
        await notification(admin, days_ago(400), before, reminder=f"expiring:{today - timedelta(days=1)}"),
    }
    kept = {
        await notification(admin, days_ago(400), at_read),
        await notification(admin, days_ago(400), before, at_read),  # one of the two read it later
        await notification(admin, at_unread),
        # The reminder of an end still to come: without its row it would be sent again.
        await notification(admin, days_ago(400), before, reminder=f"expiring:{today}"),
        await notification(admin, days_ago(400), reminder=f"ending:{today + timedelta(days=30)}:365"),
    }
    pilot_case = await old_case(admin, days_ago(500), tenant=PILOT)
    kept.add(await notification(admin, days_ago(400), entity=uuid.UUID(pilot_case)))

    dry = result(await run(pool, StubS3(), NOTIFICATIONS_KIND))
    assert dry["mode"] == "dry_run" and dry["dry_run_switch"] is True
    assert {p["part"]: p["candidates"] for p in dry["parts"]} == {"read": 2, "unread": 1}
    assert (await live(pool, NOTIFICATIONS_KIND))["mode"] == "dry_run"  # the seeded switch wins over the request
    ids = "SELECT id FROM booking.notifications WHERE type LIKE 'it_1475%'"
    assert {r["id"] for r in await admin.fetch(ids)} == gone | kept

    await switch_off(admin, NOTIFICATIONS_KIND)
    done = await live(pool, NOTIFICATIONS_KIND)
    assert done["mode"] == "live" and done["affected_total"] == 3 and done["pilot_tenants_skipped"] == 1
    assert {r["id"] for r in await admin.fetch(ids)} == kept
    assert await admin.fetchval("SELECT count(*) FROM booking.notification_reads") == 4


async def test_a_restored_tour_is_announced_after_its_withdrawal_notice_was_deleted(
    lifecycle_views: asyncpg.Connection,  # noqa: F811
    admin: asyncpg.Connection,
    pool: asyncpg.Pool,
) -> None:
    async def pull() -> dict[str, int]:
        return (await lifecycle.pull(pool, Job("it-1475", lifecycle.KIND, {}, 1, 5)))["applied"]

    await _event(admin, "tle:1475-0", "restored", "restore")
    assert await pull() == {"ignored": 1}  # nobody was told of a withdrawal
    case = await old_case(admin, days_ago(200), status="confirmed")
    await admin.execute(
        "UPDATE booking.trip_cases SET source_system = 'cis', source_id = $2 WHERE id = $1::uuid", case, SOURCE_ID
    )
    await _event(admin, "tle:1475-1", "retired", "source_deleted")
    assert await pull() == {"notified": 1}
    told = "SELECT count(*) FROM booking.notifications WHERE type = $1 AND entity_id = $2::uuid"
    assert await admin.fetchval(told, lifecycle.TYPE_RETIRED, case) == 1

    await admin.execute("UPDATE booking.notifications SET created_at = $1", days_ago(180, seconds=-1))
    await switch_off(admin, NOTIFICATIONS_KIND)
    assert (await live(pool, NOTIFICATIONS_KIND))["affected_total"] >= 1
    assert await admin.fetchval(told, lifecycle.TYPE_RETIRED, case) == 0

    await _event(admin, "tle:1475-2", "restored", "restore")
    assert await pull() == {"notified": 1}
    assert await admin.fetchval(told, lifecycle.TYPE_REINSTATED, case) == 1


async def test_case_text_of_settled_cases_is_redacted(admin: asyncpg.Connection, pool: asyncpg.Pool) -> None:
    supplier = (await ops.supply(admin, "Lantern Bay"))["supplier"]
    past, never_sold = (
        await old_case(admin, days_ago(365, seconds=-1)),
        await old_case(admin, days_ago(400), status="building"),
    )
    booked = await ops.confirmed_booking(admin, {"id": past}, supplier, net="80.00")
    kept = [
        await old_case(admin, days_ago(365)),
        await old_case(admin, days_ago(400), status="confirmed"),
        await old_case(admin, days_ago(400), tenant=PILOT),
    ]
    unpaid = await old_case(admin, days_ago(400))
    await ops.bill(admin, supplier, by=MAKER, case_id=unpaid, number="LB-1475-1")
    kept.append(unpaid)

    dry = result(await run(pool, StubS3(), CASE_TEXT_KIND))
    # The supplier booking of ``past`` was written just now: that is the case's last change.
    assert dry["mode"] == "dry_run" and dry["candidates_total"] == 1
    async with admin.transaction():
        await admin.execute("SET LOCAL ROLE bk_owner")
        await admin.execute("ALTER TABLE booking.supplier_bookings DISABLE TRIGGER supplier_bookings_set_updated_at")
        await admin.execute(
            "UPDATE booking.supplier_bookings SET notes = 'Wren is allergic to nuts', updated_at = $2"
            " WHERE id = $1::uuid",
            booked,
            days_ago(400),
        )
        await admin.execute("ALTER TABLE booking.supplier_bookings ENABLE TRIGGER supplier_bookings_set_updated_at")
    await switch_off(admin, CASE_TEXT_KIND)
    done = await live(pool, CASE_TEXT_KIND)
    assert done["mode"] == "live" and done["affected_total"] == 2
    assert done["parts"][0]["fields_redacted"]["supplier_bookings"] == 1
    assert [await has_text(admin, c) for c in (past, never_sold)] == [False, False]
    assert all([await has_text(admin, c) for c in kept])
    line = await admin.fetchrow("SELECT notes, net_amount FROM booking.supplier_bookings WHERE id = $1::uuid", booked)
    assert line["notes"] is None and str(line["net_amount"]) == "80.00"
    assert (await live(pool, CASE_TEXT_KIND))["affected_total"] == 0  # nothing left


async def test_audit_values_past_the_window_are_redacted(admin: asyncpg.Connection, pool: asyncpg.Pool) -> None:
    pilot_case = await old_case(admin, days_ago(500), tenant=PILOT)
    past = await audit_row(admin, days_ago(730, seconds=-1))
    kept = [
        await audit_row(admin, days_ago(730)),
        await audit_row(admin, days_ago(2000), action="trip_case.closed"),
        await audit_row(admin, days_ago(2000), action="b2b_cancellation.override_approved"),
        await audit_row(admin, days_ago(2000), entity=pilot_case),
    ]
    dry = result(await run(pool, StubS3(), AUDIT_KIND))
    assert dry["mode"] == "dry_run" and dry["candidates_total"] == 1
    await switch_off(admin, AUDIT_KIND)
    assert (await live(pool, AUDIT_KIND))["affected_total"] == 1
    read = (
        "SELECT before::text AS before, after::text AS after, entity_label, summary, action FROM booking.audit_logs"
        " WHERE id = $1"
    )
    row = await admin.fetchrow(read, past)
    assert row["before"] is None and json.loads(row["after"]) == {"redacted": "retention"}
    assert (row["entity_label"], row["summary"], row["action"]) == (None, "[redacted]", "trip_case.updated")
    for other in kept:
        assert json.loads((await admin.fetchrow(read, other))["after"]) == {"notes": "Wren Halloway"}
    assert (await live(pool, AUDIT_KIND))["affected_total"] == 0


async def test_scheduled_runs_follow_a_live_run_and_stop_on_a_window_change_growth_or_the_switch(
    admin: asyncpg.Connection, pool: asyncpg.Pool, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(jobs, "GROWTH_FLOOR_ROWS", 1)
    await switch_off(admin, NOTIFICATIONS_KIND)

    async def scheduled() -> dict[str, Any]:
        return result(await run(pool, StubS3(), NOTIFICATIONS_KIND, trigger="schedule"))

    await notification(admin, days_ago(200))
    assert (await scheduled())["mode"] == "dry_run"  # no approved live run yet
    assert (await live(pool, NOTIFICATIONS_KIND))["affected_total"] == 1
    await notification(admin, days_ago(200))
    assert (await scheduled())["mode"] == "live"
    for _ in range(3):
        await notification(admin, days_ago(200))
    held = await scheduled()
    assert held["mode"] == "held" and held["notified_admins"] >= 1 and held["affected_total"] == 0
    await set_policy(admin, "retention_notification_unread_days", 190)
    changed = await scheduled()
    assert changed["mode"] == "dry_run" and "windows changed" in changed["reason"]
    assert (await live(pool, NOTIFICATIONS_KIND))["affected_total"] == 3
    await set_policy(admin, "retention_notifications_dry_run", True)
    assert "retention_notifications_dry_run is on" in (await scheduled())["reason"]


@pytest.mark.parametrize("kind", NEW_KINDS)
async def test_an_unknown_pilot_writes_nothing(
    admin: asyncpg.Connection, pool: asyncpg.Pool, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    async def unknown(_: Any) -> None:
        return None

    await switch_off(admin, kind)
    monkeypatch.setattr(pilot, "pilot_tenants", unknown)
    done = await live(pool, kind)
    assert done["mode"] == "dry_run" and done["pilot_unknown"] is True


async def test_the_api_refuses_a_live_run_while_the_switch_is_on(
    admin: asyncpg.Connection, migrated_booking_dsn: str
) -> None:
    settings = Settings(database_url=migrated_booking_dsn, db_ssl="disable", environment="test", git_sha="ci")
    db, cis = Database(settings), LocalCis()
    app = create_app(settings, db, cis.verifier())
    headers = {"Authorization": f"Bearer {cis.token(sub=ADMIN_ID, cis_role='admin')}"}
    body = {"kind": AUDIT_KIND, "dry_run": False, "max_rows": 5}
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://booking", headers=headers) as client:
            refused = await client.post("/booking/retention/runs", json=body)
            assert refused.status_code == 409 and "retention_dry_run_on" in refused.text
            assert (await client.post("/booking/retention/runs", json={"kind": AUDIT_KIND})).status_code == 202
            status = (await client.get("/booking/retention")).json()
            await switch_off(admin, AUDIT_KIND)
            assert (await client.post("/booking/retention/runs", json=body)).status_code == 202
    finally:
        await db.close()
    kinds = {k["kind"]: k for k in status["kinds"]}
    for kind in NEW_KINDS:
        assert kinds[kind]["dry_run_switch"] == {"key": SPECS[kind].dry_run_key, "on": True}
        assert kinds[kind]["scheduled_mode"] == "dry_run" and kinds[kind]["override_allowed"] is False
    assert kinds["bk_retention_job"]["dry_run_switch"] is None
