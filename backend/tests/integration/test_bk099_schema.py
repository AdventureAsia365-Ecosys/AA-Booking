"""The adjustments of an agency's cancellation charge (bk-099, AA-1426) on a real PostgreSQL: registration and re-run
no-op, the seed of ``b2b_cancel_adjustment_waive_limit_usd`` (version 1 made by the migration and approved by another
actor), the append-only grants of role ``booking``, the CHECKs of ``booking.b2b_cancel_adjustments``, the fixed
``b2b_cancellations.fee_rule``, the settlement line link (one live line per adjustment, outside the one line per hold
and role index) and the profit view's columns. The running code reads and writes none of it until the code PR."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from datetime import date
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

MIGRATION = Path(__file__).resolve().parents[3] / "migrations" / "099_cancel_fee_adjustments.sql"
TABLE = "booking.b2b_cancel_adjustments"
SEEDED = (
    "SELECT p.param_key, p.version_no, p.value::text AS value, p.unit, p.effective_from, p.replaces_id,"
    " e.actor AS approved_by"
    " FROM booking.pricing_policy p"
    " JOIN booking.pricing_policy_events e ON e.policy_id = p.id AND e.event = 'approved'"
    " WHERE p.created_by = 'seed:bk-099' ORDER BY p.param_key"
)


@pytest_asyncio.fixture
async def admin(migrated_admin_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    conn = await asyncpg.connect(migrated_admin_dsn)
    try:
        yield conn
    finally:
        await conn.close()


async def _view_columns(admin: asyncpg.Connection) -> list[str]:
    rows = await admin.fetch(
        "SELECT attname FROM pg_attribute WHERE attrelid = 'booking.v_case_profit'::regclass AND attnum > 0"
        " ORDER BY attnum"
    )
    return [r["attname"] for r in rows]


async def test_registered_once_and_rerun_is_a_no_op(admin: asyncpg.Connection) -> None:
    before = [tuple(r) for r in await admin.fetch(SEEDED)]
    columns = await _view_columns(admin)
    await admin.execute("SET ROLE bk_owner")
    try:
        await admin.execute(MIGRATION.read_text(encoding="utf-8"))
    finally:
        await admin.execute("RESET ROLE")
    assert [tuple(r) for r in await admin.fetch(SEEDED)] == before
    assert await _view_columns(admin) == columns and columns[-1] == "margin"
    assert await admin.fetchval("SELECT count(*) FROM shared.schema_versions WHERE version = 'bk-099'") == 1


async def test_contract_file_without_a_directive() -> None:
    text = MIGRATION.read_text(encoding="utf-8")
    assert text.startswith("-- Migration bk-099")
    assert "-- migrate:" not in text


async def test_the_waive_limit_is_seeded_at_zero_and_approved_by_another_actor(admin: asyncpg.Connection) -> None:
    [row] = await admin.fetch(SEEDED)
    assert (row["param_key"], json.loads(row["value"]), row["unit"], row["version_no"]) == (
        "b2b_cancel_adjustment_waive_limit_usd", "0", "USD", 1)  # fmt: skip
    assert row["effective_from"] == date(2026, 1, 1) and row["replaces_id"] is None
    assert row["approved_by"] != "seed:bk-099"  # maker-checker: another actor approved


async def test_role_booking_only_reads_and_adds(admin: asyncpg.Connection) -> None:
    async def may(verb: str) -> bool:
        return await admin.fetchval("SELECT has_table_privilege('booking', $1, $2)", TABLE, verb)

    assert await may("SELECT") and await may("INSERT")
    assert not await may("UPDATE") and not await may("DELETE")
    assert not await admin.fetchval(
        "SELECT has_column_privilege('booking', 'booking.b2b_cancellations', 'fee_rule', 'UPDATE')"
    )


async def test_the_checks_are_in_place(admin: asyncpg.Connection) -> None:
    rows = await admin.fetch(
        "SELECT conname, pg_get_constraintdef(oid) AS def FROM pg_constraint"
        f" WHERE conrelid = '{TABLE}'::regclass AND contype = 'c' ORDER BY conname"
    )
    got = {r["conname"]: r["def"] for r in rows}
    assert set(got) == {
        "b2b_cancel_adjustments_created_by_chk",
        "b2b_cancel_adjustments_currency_chk",
        "b2b_cancel_adjustments_money_chk",
        "b2b_cancel_adjustments_reason_chk",
        "b2b_cancel_adjustments_rule_chk",
    }
    money = got["b2b_cancel_adjustments_money_chk"]
    assert "charged_before + amount" in money  # the agency is never credited below what it was charged
    assert "supplier_cancel_request_id IS NOT NULL" in got["b2b_cancel_adjustments_reason_chk"]


async def test_a_fee_rule_is_a_fixed_fact_of_the_cancellation(admin: asyncpg.Connection) -> None:
    guard = await admin.fetchval("SELECT pg_get_functiondef('booking.b2b_cancellations_guard()'::regprocedure)")
    assert "NEW.fee_rule" in guard and "OLD.fee_rule" in guard


async def test_an_adjustment_line_has_its_own_unique_index(admin: asyncpg.Connection) -> None:
    async def index(name: str) -> str:
        return await admin.fetchval("SELECT pg_get_indexdef(to_regclass($1))", f"booking.{name}")

    per_hold = await index("agency_invoice_line_hold_uq")
    per_adjustment = await index("agency_invoice_line_cancel_adjustment_uq")
    assert "UNIQUE" in per_hold and "source_cancel_adjustment_id IS NULL" in per_hold and "NOT voided" in per_hold
    assert "UNIQUE" in per_adjustment and "NOT voided" in per_adjustment
    check = await admin.fetchval(
        "SELECT pg_get_constraintdef(oid) FROM pg_constraint"
        " WHERE conname = 'agency_invoice_line_cancel_adjustment_chk'"
    )
    assert "cancellation_fee" in check


async def test_the_supplier_side_columns_are_tagged_commercial(admin: asyncpg.Connection) -> None:
    for column in ("supplier_total", "waived_amount", "not_billed_amount"):
        comment = await admin.fetchval(
            "SELECT col_description($1::regclass, attnum) FROM pg_attribute"
            " WHERE attrelid = $1::regclass AND attname = $2",
            TABLE,
            column,
        )
        assert comment is not None and comment.startswith("conf:commercial;"), column
