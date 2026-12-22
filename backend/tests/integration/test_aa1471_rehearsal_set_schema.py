"""The pilot rehearsal set (AA-1471) on a real PostgreSQL: the seeded empty ``booking.settings`` row ``rehearsal_set``,
its shape CHECK, the app's update grant (role ``booking`` may change this row, never its key and never another row), the
cap ``rehearsal_set_max`` in force and the re-run no-op. The running code reads neither until the code PR raises
readiness to this file."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

# Found by its slug, so a renumber at ship needs no change here.
MIGRATION = next((Path(__file__).resolve().parents[3] / "migrations").glob("*_rehearsal_set.sql"))
ROW = "SELECT value::text FROM booking.settings WHERE key = 'rehearsal_set'"
UPDATE = "UPDATE booking.settings SET value = $1::jsonb, updated_at = now() WHERE key = 'rehearsal_set'"
PLAN = "3d5b7f90-1a2c-4e6f-8b0d-2f4a6c8e0b1d"


@pytest_asyncio.fixture
async def admin(migrated_admin_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    conn = await asyncpg.connect(migrated_admin_dsn)
    try:
        yield conn
    finally:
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


async def test_the_set_is_seeded_empty_with_its_cap_and_a_rerun_changes_nothing(admin: asyncpg.Connection) -> None:
    cap = (
        "SELECT p.value::text FROM booking.pricing_policy p JOIN booking.pricing_policy_events a ON a.policy_id = p.id"
        " AND a.event = 'approved' WHERE p.param_key = 'rehearsal_set_max' AND p.version_no = 1"
    )
    assert json.loads(await admin.fetchval(ROW)) == {"plan_ids": []}
    assert await admin.fetchval(cap) == "50"
    await admin.execute("SET ROLE bk_owner")
    try:
        await admin.execute(MIGRATION.read_text(encoding="utf-8"))
    finally:
        await admin.execute("RESET ROLE")
    assert json.loads(await admin.fetchval(ROW)) == {"plan_ids": []}
    assert [r[0] for r in await admin.fetch(cap)] == ["50"]


async def test_the_app_changes_this_row_only(app_conn: asyncpg.Connection) -> None:
    await app_conn.execute(UPDATE, json.dumps({"plan_ids": [PLAN]}))
    assert json.loads(await app_conn.fetchval(ROW)) == {"plan_ids": [PLAN]}
    with pytest.raises(asyncpg.InsufficientPrivilegeError):
        await app_conn.execute(
            "UPDATE booking.settings SET value = value WHERE key NOT IN ('workqueue', 'role_tabs', 'rehearsal_set')"
        )


@pytest.mark.parametrize(
    "value",
    [
        [],
        {},
        {"plan_ids": None},
        {"plan_ids": PLAN},
        {"plan_ids": [1]},
        {"plan_ids": [PLAN.upper()]},
        {"plan_ids": ["x"]},
        {"plan_ids": [PLAN], "reason": "x"},
        {"plan_ids": [PLAN] * 101},
    ],
)
async def test_a_malformed_set_is_refused(app_conn: asyncpg.Connection, value: object) -> None:
    with pytest.raises(asyncpg.CheckViolationError):
        await app_conn.execute(UPDATE, json.dumps(value))


async def test_contract_file_without_a_directive() -> None:
    text = MIGRATION.read_text(encoding="utf-8")
    assert text.startswith("-- Migration bk-") and "-- migrate:" not in text
