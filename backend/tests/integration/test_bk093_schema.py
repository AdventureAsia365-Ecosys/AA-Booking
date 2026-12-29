"""Cross-app counts switch (bk-093, AA-1389) on a real PostgreSQL: registration and re-run no-op, the seeded
``booking.settings`` row ``workqueue`` (on, 30 per person, 300 per peer client a minute), its shape CHECK, and the
app's one-row update grant (role ``booking`` may change that row's value only, never its key and never another row).
A later file (AA-1390) adds the relay keys to the row and replaces the CHECK; its own test covers them."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio

from tests.integration.conftest import LATER_093_KEYS, run_093_without_later_keys

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

MIGRATION = Path(__file__).resolve().parents[3] / "migrations" / "093_workqueue_settings.sql"
# Later files that replace the settings_update_guard body or the CHECK of this row: they run again after a replay.
LATER = [next(MIGRATION.parent.glob(f"*_{slug}.sql")) for slug in ("rehearsal_set", "workqueue_relay_settings")]
SEEDED = {"serve_enabled": True, "serve_per_minute": 30, "serve_per_client_per_minute": 300}
ROW = "SELECT value::text FROM booking.settings WHERE key = 'workqueue'"


@pytest_asyncio.fixture
async def admin(migrated_admin_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    conn = await asyncpg.connect(migrated_admin_dsn)
    try:
        yield conn
    finally:
        await conn.close()


@pytest_asyncio.fixture
async def app_conn(migrated_booking_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    conn = await asyncpg.connect(migrated_booking_dsn)  # role booking, as the API logs in
    try:
        yield conn
    finally:
        await conn.close()


async def _update(conn: asyncpg.Connection, value: dict) -> None:
    await conn.execute(
        "UPDATE booking.settings SET value = $1::jsonb, updated_at = now() WHERE key = 'workqueue'", json.dumps(value)
    )


async def test_registered_once_and_rerun_is_a_no_op(admin: asyncpg.Connection) -> None:
    before = await admin.fetchval(ROW)
    await admin.execute("SET ROLE bk_owner")
    try:
        await run_093_without_later_keys(admin, MIGRATION.read_text(encoding="utf-8"))
        for path in LATER:
            await admin.execute(path.read_text(encoding="utf-8"))
    finally:
        await admin.execute("RESET ROLE")
    assert await admin.fetchval(ROW) == before
    assert await admin.fetchval("SELECT count(*) FROM shared.schema_versions WHERE version = 'bk-093'") == 1


async def test_contract_file_without_a_directive() -> None:
    text = MIGRATION.read_text(encoding="utf-8")
    assert text.startswith("-- Migration bk-093")
    assert "-- migrate:" not in text


async def test_the_row_is_seeded_on(admin: asyncpg.Connection) -> None:
    value = json.loads(await admin.fetchval(ROW))
    assert {k: v for k, v in value.items() if k not in LATER_093_KEYS} == SEEDED


async def test_the_app_may_change_the_row_within_the_bounds(app_conn: asyncpg.Connection) -> None:
    before = await app_conn.fetchval(ROW)
    tx = app_conn.transaction()
    await tx.start()
    try:
        await _update(app_conn, {**SEEDED, "serve_enabled": False, "serve_per_minute": 120})
        assert json.loads(await app_conn.fetchval(ROW))["serve_enabled"] is False
    finally:
        await tx.rollback()
    assert await app_conn.fetchval(ROW) == before


@pytest.mark.parametrize(
    "value",
    [
        {**SEEDED, "serve_per_minute": 0},
        {**SEEDED, "serve_per_minute": 121},
        {**SEEDED, "serve_per_minute": 30.5},
        {**SEEDED, "serve_per_client_per_minute": 9},
        {**SEEDED, "serve_per_client_per_minute": 3001},
        {**SEEDED, "serve_enabled": "yes"},
        {**SEEDED, "extra": 1},
        {"serve_enabled": True, "serve_per_minute": 30},
    ],
    ids=["per-min-0", "per-min-121", "per-min-fraction", "client-9", "client-3001", "enabled-text", "extra", "missing"],
)
async def test_the_shape_check_refuses_a_bad_value(app_conn: asyncpg.Connection, value: dict) -> None:
    with pytest.raises(asyncpg.CheckViolationError):
        await _update(app_conn, value)


async def test_the_app_may_change_only_that_row_and_never_its_key(app_conn: asyncpg.Connection) -> None:
    other = await app_conn.fetchval("SELECT key FROM booking.settings WHERE key <> 'workqueue' ORDER BY key LIMIT 1")
    assert other is not None
    with pytest.raises(asyncpg.InsufficientPrivilegeError):
        await app_conn.execute("UPDATE booking.settings SET updated_at = now() WHERE key = $1", other)
    with pytest.raises(asyncpg.InsufficientPrivilegeError):
        await app_conn.execute("UPDATE booking.settings SET key = 'workqueue2' WHERE key = 'workqueue'")
    with pytest.raises(asyncpg.InsufficientPrivilegeError):
        await app_conn.execute("INSERT INTO booking.settings (key, value) VALUES ('workqueue3', '{}'::jsonb)")
