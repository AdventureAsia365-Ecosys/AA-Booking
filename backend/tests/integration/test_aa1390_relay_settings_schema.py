"""The relay switch and limits (AA-1390) on a real PostgreSQL: the five optional ``relay_*`` keys of the
``booking.settings`` row ``workqueue``, its shape CHECK (the three-key value the running code saves still passes), a
stored value that survives the migration, the app's update grant and the re-run no-op. The running code ignores the
keys until the relay code PR."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

# Found by its slug, so a renumber at ship needs no change here.
MIGRATION = next((Path(__file__).resolve().parents[3] / "migrations").glob("*_workqueue_relay_settings.sql"))
VERSION = f"bk-{MIGRATION.name.split('_', 1)[0]}"
ROW = "SELECT value::text FROM booking.settings WHERE key = 'workqueue'"
UPDATE = "UPDATE booking.settings SET value = $1::jsonb, updated_at = now() WHERE key = 'workqueue'"
SERVE = {"serve_enabled": True, "serve_per_minute": 30, "serve_per_client_per_minute": 300}
RELAY = {
    "relay_enabled": True,
    "relay_fresh_s": 60,
    "relay_stale_max_s": 900,
    "relay_timeout_ms": 2000,
    "relay_max_parallel": 8,
}
SEEDED = {**SERVE, **RELAY}
BOUNDS = {
    "relay_fresh_s": (10, 300),
    "relay_stale_max_s": (0, 900),
    "relay_timeout_ms": (500, 3000),
    "relay_max_parallel": (1, 32),
}


async def _rerun(conn: asyncpg.Connection) -> None:
    await conn.execute("SET ROLE bk_owner")
    try:
        await conn.execute(MIGRATION.read_text(encoding="utf-8"))
    finally:
        await conn.execute("RESET ROLE")


@pytest_asyncio.fixture
async def admin(migrated_admin_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    """The owner side; the row is put back as seeded whatever the test did (the file commits, so no rollback)."""
    conn = await asyncpg.connect(migrated_admin_dsn)
    try:
        yield conn
    finally:
        await conn.execute(UPDATE, json.dumps(SEEDED))
        await conn.close()


@pytest_asyncio.fixture
async def app_conn(migrated_booking_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    """Role ``booking``, as the API logs in, in a transaction that is rolled back."""
    conn = await asyncpg.connect(migrated_booking_dsn)
    tx = conn.transaction()
    await tx.start()
    try:
        yield conn
    finally:
        await tx.rollback()
        await conn.close()


async def test_the_row_holds_the_relay_keys_and_a_rerun_changes_nothing(admin: asyncpg.Connection) -> None:
    whole = "SELECT value::text, description, updated_at FROM booking.settings WHERE key = 'workqueue'"
    before = await admin.fetchrow(whole)
    assert json.loads(before["value"]) == SEEDED
    assert "relay_max_parallel (1-32)" in before["description"]
    await _rerun(admin)
    assert await admin.fetchrow(whole) == before
    assert await admin.fetchval("SELECT count(*) FROM shared.schema_versions WHERE version = $1", VERSION) == 1


@pytest.mark.parametrize(
    "stored",
    [
        {"serve_enabled": False, "serve_per_minute": 45, "serve_per_client_per_minute": 1200},
        {**SERVE, "serve_per_minute": 45, "relay_enabled": False, "relay_fresh_s": 120},
    ],
    ids=["serve-only", "some-relay-keys"],
)
async def test_a_stored_value_survives_the_migration(admin: asyncpg.Connection, stored: dict) -> None:
    await admin.execute(UPDATE, json.dumps(stored))
    await _rerun(admin)
    assert json.loads(await admin.fetchval(ROW)) == {**SEEDED, **stored}


async def test_the_app_may_save_the_three_serve_keys_or_all_eight(app_conn: asyncpg.Connection) -> None:
    low = {k: lo for k, (lo, _) in BOUNDS.items()}
    high = {k: hi for k, (_, hi) in BOUNDS.items()}
    # the first value is what app/workqueue_settings.py write() stored before the relay code (an old task in a rollout)
    for value in (SERVE, SEEDED, {**SERVE, **low}, {**SEEDED, **high, "relay_enabled": False}):
        await app_conn.execute(UPDATE, json.dumps(value))
        assert json.loads(await app_conn.fetchval(ROW)) == value


@pytest.mark.parametrize(
    "value",
    [
        *({**SEEDED, key: lo - 1} for key, (lo, _) in BOUNDS.items()),
        *({**SEEDED, key: hi + 1} for key, (_, hi) in BOUNDS.items()),
        *({**SEEDED, key: lo + 0.5} for key, (lo, _) in BOUNDS.items()),
        *({**SEEDED, key: "60"} for key in BOUNDS),
        *({**SEEDED, key: None} for key in RELAY),
        {**SEEDED, "relay_enabled": "yes"},
        {**SEEDED, "relay_extra": 1},
        {**SEEDED, "serve_per_minute": 121},
        {**SEEDED, "serve_per_client_per_minute": 9},
        RELAY,
        {k: v for k, v in SEEDED.items() if k != "serve_enabled"},
        {k: v for k, v in SEEDED.items() if k != "serve_per_minute"},
        [],
    ],
)
async def test_a_malformed_value_is_refused(app_conn: asyncpg.Connection, value: object) -> None:
    with pytest.raises(asyncpg.CheckViolationError):
        await app_conn.execute(UPDATE, json.dumps(value))


async def test_the_app_changes_no_foreign_row(app_conn: asyncpg.Connection) -> None:
    with pytest.raises(asyncpg.InsufficientPrivilegeError):
        await app_conn.execute(
            "UPDATE booking.settings SET value = value WHERE key NOT IN ('workqueue', 'role_tabs', 'rehearsal_set')"
        )


async def test_contract_file_without_a_directive() -> None:
    text = MIGRATION.read_text(encoding="utf-8")
    assert text.startswith("-- Migration bk-") and "-- migrate:" not in text
