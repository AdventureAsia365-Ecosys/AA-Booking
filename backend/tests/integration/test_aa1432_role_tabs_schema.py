"""Staff admin tabs per role (AA-1432) on a real PostgreSQL: the seeded ``booking.settings`` row ``role_tabs`` (the two
standard roles below admin, never admin), its shape CHECK, the re-run no-op and the app's update grant (role
``booking`` may change the ``workqueue`` and ``role_tabs`` rows only, never a key and never another row). The running
code does not read the row until the code PR raises readiness to this file."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

# Found by its slug, so a renumber at ship needs no change here.
MIGRATION = next((Path(__file__).resolve().parents[3] / "migrations").glob("*_role_tabs_settings.sql"))
# AA-1471: a later file replaces the settings_update_guard body, so it runs again after this one is replayed.
LATER_GUARDS = sorted(MIGRATION.parent.glob("*_rehearsal_set.sql"))
ROW = "SELECT value::text FROM booking.settings WHERE key = 'role_tabs'"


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


async def _update(conn: asyncpg.Connection, value: object) -> None:
    await conn.execute(
        "UPDATE booking.settings SET value = $1::jsonb, updated_at = now() WHERE key = 'role_tabs'", json.dumps(value)
    )


async def test_registered_once_and_rerun_is_a_no_op(admin: asyncpg.Connection) -> None:
    before = await admin.fetchval(ROW)
    version = MIGRATION.name.split("_", 1)[0]
    await admin.execute("SET ROLE bk_owner")
    try:
        for path in (MIGRATION, *LATER_GUARDS):
            await admin.execute(path.read_text(encoding="utf-8"))
    finally:
        await admin.execute("RESET ROLE")
    assert await admin.fetchval(ROW) == before
    assert await admin.fetchval("SELECT count(*) FROM shared.schema_versions WHERE version = $1", f"bk-{version}") == 1


async def test_contract_file_without_a_directive() -> None:
    text = MIGRATION.read_text(encoding="utf-8")
    assert text.startswith("-- Migration bk-")
    assert "-- migrate:" not in text


async def test_the_row_is_seeded_for_the_two_standard_roles_and_never_admin(admin: asyncpg.Connection) -> None:
    value = json.loads(await admin.fetchval(ROW))
    assert set(value) == {"sales", "contracting"}
    assert "b2b-desk" in value["sales"] and "billing" not in value["sales"]  # the B2B desk sees no supplier bills
    assert "suppliers" in value["contracting"] and "pricing/rules" in value["contracting"]


async def test_the_app_may_change_the_row(app_conn: asyncpg.Connection) -> None:
    tx = app_conn.transaction()
    await tx.start()
    try:
        await _update(app_conn, {"sales": ["b2b-desk"], "finance": []})
        assert json.loads(await app_conn.fetchval(ROW)) == {"sales": ["b2b-desk"], "finance": []}
    finally:
        await tx.rollback()


async def test_the_app_still_may_change_the_workqueue_row(app_conn: asyncpg.Connection) -> None:
    tx = app_conn.transaction()
    await tx.start()
    try:
        await app_conn.execute("UPDATE booking.settings SET updated_at = now() WHERE key = 'workqueue'")
    finally:
        await tx.rollback()


@pytest.mark.parametrize(
    "value",
    [
        [],
        {"admin": ["staff"]},
        {"custom_b2b_desk": ["b2b-desk"]},
        {"sales": "b2b-desk"},
        {"sales": [1]},
        {"sales": ["B2B desk"]},
        {"sales": ["/b2b-desk"]},
        {"sales": ["a/b/c"]},
    ],
)
async def test_a_malformed_row_is_refused(app_conn: asyncpg.Connection, value: object) -> None:
    tx = app_conn.transaction()
    await tx.start()
    try:
        with pytest.raises(asyncpg.CheckViolationError):
            await _update(app_conn, value)
    finally:
        await tx.rollback()


async def test_the_app_may_not_change_another_row_or_a_key(app_conn: asyncpg.Connection) -> None:
    other = await app_conn.fetchval(
        "SELECT key FROM booking.settings WHERE key NOT IN ('workqueue', 'role_tabs') ORDER BY key LIMIT 1"
    )
    statements = ["UPDATE booking.settings SET key = 'role_tabz' WHERE key = 'role_tabs'"]
    if other is not None:
        statements.append(f"UPDATE booking.settings SET updated_at = now() WHERE key = '{other}'")
    for sql in statements:
        tx = app_conn.transaction()
        await tx.start()
        try:
            with pytest.raises(asyncpg.InsufficientPrivilegeError):
                await app_conn.execute(sql)
        finally:
            await tx.rollback()
