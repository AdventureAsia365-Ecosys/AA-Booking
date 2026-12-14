"""The DMC cancel requests of an agency cancellation (bk-098, AA-1416) on a real PostgreSQL: registration and re-run
no-op, the seed of the pricing policy parameter ``b2b_cancel_fee_rule`` (version 1 made by the migration and approved
by another actor), the grants of role ``booking`` (insert, read, update the DMC confirmation only, never delete) and
the CHECKs of ``booking.supplier_cancel_requests`` (one source, a fee with its currency, a confirmation with its fee,
who and when). The running code never reads the table or the parameter until the code PR."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from datetime import date
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

MIGRATION = Path(__file__).resolve().parents[3] / "migrations" / "098_supplier_cancel_requests.sql"
TABLE = "booking.supplier_cancel_requests"
SEEDED = (
    "SELECT p.param_key, p.version_no, p.value::text AS value, p.unit, p.effective_from, p.replaces_id,"
    " e.actor AS approved_by"
    " FROM booking.pricing_policy p"
    " JOIN booking.pricing_policy_events e ON e.policy_id = p.id AND e.event = 'approved'"
    " WHERE p.created_by = 'seed:bk-098' ORDER BY p.param_key"
)


@pytest_asyncio.fixture
async def admin(migrated_admin_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    conn = await asyncpg.connect(migrated_admin_dsn)
    try:
        yield conn
    finally:
        await conn.close()


async def test_registered_once_and_rerun_is_a_no_op(admin: asyncpg.Connection) -> None:
    before = [tuple(r) for r in await admin.fetch(SEEDED)]
    await admin.execute("SET ROLE bk_owner")
    try:
        await admin.execute(MIGRATION.read_text(encoding="utf-8"))
    finally:
        await admin.execute("RESET ROLE")
    assert [tuple(r) for r in await admin.fetch(SEEDED)] == before
    assert await admin.fetchval("SELECT count(*) FROM shared.schema_versions WHERE version = 'bk-098'") == 1


async def test_contract_file_without_a_directive() -> None:
    text = MIGRATION.read_text(encoding="utf-8")
    assert text.startswith("-- Migration bk-098")
    assert "-- migrate:" not in text


async def test_the_fee_rule_is_seeded_and_approved_by_another_actor(admin: asyncpg.Connection) -> None:
    [row] = await admin.fetch(SEEDED)
    assert (row["param_key"], json.loads(row["value"]), row["unit"], row["version_no"]) == (
        "b2b_cancel_fee_rule", "max_policy_or_supplier", None, 1)  # fmt: skip
    assert row["effective_from"] == date(2026, 1, 1) and row["replaces_id"] is None
    assert row["approved_by"] != "seed:bk-098"  # maker-checker: another actor approved


async def test_role_booking_updates_only_the_confirmation_and_never_deletes(admin: asyncpg.Connection) -> None:
    def can(column: str) -> str:
        return f"SELECT has_column_privilege('booking', '{TABLE}', '{column}', 'UPDATE')"

    for column in ("status", "dmc_fee", "dmc_fee_currency", "confirmed_at", "confirmed_by"):
        assert await admin.fetchval(can(column)), column
    for column in ("passed_on", "contract_fee", "fee_basis", "told_via", "cancellation_id", "supplier_id"):
        assert not await admin.fetchval(can(column)), column
    assert await admin.fetchval(f"SELECT has_table_privilege('booking', '{TABLE}', 'INSERT')")
    assert not await admin.fetchval(f"SELECT has_table_privilege('booking', '{TABLE}', 'DELETE')")


async def test_the_checks_are_in_place(admin: asyncpg.Connection) -> None:
    rows = await admin.fetch(
        "SELECT conname, pg_get_constraintdef(oid) AS def FROM pg_constraint"
        f" WHERE conrelid = '{TABLE}'::regclass AND contype = 'c' ORDER BY conname"
    )
    got = {r["conname"]: r["def"] for r in rows}
    assert set(got) == {
        "supplier_cancel_requests_basis_chk",
        "supplier_cancel_requests_fee_chk",
        "supplier_cancel_requests_ref_chk",
        "supplier_cancel_requests_source_chk",
        "supplier_cancel_requests_status_chk",
        "supplier_cancel_requests_told_chk",
    }
    assert "confirmed_at IS NOT NULL" in got["supplier_cancel_requests_status_chk"]
    assert "supplier_booking_id IS NOT NULL" in got["supplier_cancel_requests_source_chk"]


async def test_one_row_per_dmc_exposure_of_a_cancellation(admin: asyncpg.Connection) -> None:
    for name in ("supplier_cancel_requests_booking_uq", "supplier_cancel_requests_request_uq"):
        definition = await admin.fetchval(
            "SELECT pg_get_indexdef(i.indexrelid) FROM pg_index i WHERE i.indexrelid = to_regclass($1)",
            f"booking.{name}",
        )
        assert definition is not None and "UNIQUE" in definition and "cancellation_id" in definition, name


async def test_the_fee_columns_are_tagged_commercial(admin: asyncpg.Connection) -> None:
    for column in ("contract_fee", "passed_on", "dmc_fee"):
        comment = await admin.fetchval(
            "SELECT col_description('booking.supplier_cancel_requests'::regclass, attnum) FROM pg_attribute"
            " WHERE attrelid = 'booking.supplier_cancel_requests'::regclass AND attname = $1",
            column,
        )
        assert comment is not None and comment.startswith("conf:commercial;"), column
