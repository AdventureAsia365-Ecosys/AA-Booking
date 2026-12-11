"""The "Decided by rules" watch tile (bk-097, AA-1405) on a real PostgreSQL: registration and re-run no-op, the seed of
the pricing policy parameters ``rule_decisions_window_days`` (1 day) and ``cancellation_aa_loss_window_days`` (30 days,
the window of the AA-loss cancellation watch tile; each a version 1 made by the migration and approved by another
actor), the partial index of the audit marker, and the CHECK ``audit_logs_auto_rule_chk``: only the listed
rule decision (a system ``b2b_line.accepted`` by ``system:supplier_confirmation``) may carry ``after.auto_rule``; a
money, approval, staff or housekeeping row never can. The running code never writes the marker until the code PR."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from datetime import date
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

MIGRATION = Path(__file__).resolve().parents[3] / "migrations" / "097_rule_decisions_audit.sql"
SEEDED = (
    "SELECT p.param_key, p.version_no, p.value::text AS value, p.unit, p.effective_from, p.replaces_id,"
    " e.actor AS approved_by"
    " FROM booking.pricing_policy p"
    " JOIN booking.pricing_policy_events e ON e.policy_id = p.id AND e.event = 'approved'"
    " WHERE p.created_by = 'seed:bk-097' ORDER BY p.param_key"
)
INSERT = (
    "INSERT INTO booking.audit_logs (actor_type, actor_ref, action, entity_type, after)"
    " VALUES ($1, $2, $3, 'trip_case', $4::jsonb)"
)
RULE = "supplier_full_confirm"
ACTOR = "system:supplier_confirmation"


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
    assert await admin.fetchval("SELECT count(*) FROM shared.schema_versions WHERE version = 'bk-097'") == 1


async def test_contract_file_without_a_directive() -> None:
    text = MIGRATION.read_text(encoding="utf-8")
    assert text.startswith("-- Migration bk-097")
    assert "-- migrate:" not in text


async def test_the_parameter_is_seeded_and_approved_by_another_actor(admin: asyncpg.Connection) -> None:
    rows = await admin.fetch(SEEDED)
    got = {r["param_key"]: (json.loads(r["value"]), r["unit"], r["version_no"]) for r in rows}
    assert got == {"rule_decisions_window_days": (1, "days", 1), "cancellation_aa_loss_window_days": (30, "days", 1)}
    assert all(r["effective_from"] == date(2026, 1, 1) and r["replaces_id"] is None for r in rows)
    assert all(r["approved_by"] != "seed:bk-097" for r in rows)  # maker-checker: another actor approved


async def test_the_marker_index_is_partial(admin: asyncpg.Connection) -> None:
    definition = await admin.fetchval(
        "SELECT pg_get_indexdef(i.indexrelid) FROM pg_index i"
        " WHERE i.indexrelid = to_regclass('booking.audit_logs_auto_rule_idx')"
    )
    assert definition is not None
    assert "created_at DESC" in definition and "auto_rule" in definition and "IS NOT NULL" in definition


async def test_the_check_is_validated(admin: asyncpg.Connection) -> None:
    assert await admin.fetchval(
        "SELECT convalidated FROM pg_constraint"
        " WHERE conname = 'audit_logs_auto_rule_chk' AND conrelid = 'booking.audit_logs'::regclass"
    )


async def _insert(conn: asyncpg.Connection, actor_type: str, actor_ref: str | None, action: str, after: dict) -> None:
    async with conn.transaction():
        await conn.execute("SET LOCAL ROLE bk_owner")
        await conn.execute(INSERT, actor_type, actor_ref, action, json.dumps(after))
        raise _Rollback


class _Rollback(Exception):
    """Ends the test transaction without keeping the row."""


async def test_the_listed_rule_decision_may_carry_the_marker(admin: asyncpg.Connection) -> None:
    with pytest.raises(_Rollback):
        await _insert(admin, "system", ACTOR, "b2b_line.accepted", {"line_ref": "L1", "auto_rule": RULE})
    # rows without the marker are untouched by the CHECK
    with pytest.raises(_Rollback):
        await _insert(admin, "staff", "staff-a", "supplier_payout.recorded", {"amount": "10"})


@pytest.mark.parametrize(
    ("actor_type", "actor_ref", "action", "rule"),
    [
        ("staff", "staff-a", "supplier_payout.recorded", RULE),
        ("staff", "staff-a", "supplier_bank_account.approved", RULE),
        ("staff", "staff-a", "agency_payment.approved", RULE),
        ("staff", "staff-a", "price_version.approved", RULE),
        ("staff", "staff-a", "b2b_line.accepted", RULE),
        ("system", "system:bk_price_recompute", "b2b_line.accepted", RULE),
        ("system", "system:bk_tenant_pull", "tenant.pulled", RULE),
        ("system", ACTOR, "supplier_payout.recorded", RULE),
        ("system", ACTOR, "b2b_line.accepted", "another_rule"),
        ("system", None, "b2b_line.accepted", RULE),
    ],
)
async def test_no_other_row_can_carry_the_marker(
    admin: asyncpg.Connection, actor_type: str, actor_ref: str | None, action: str, rule: str
) -> None:
    with pytest.raises(asyncpg.CheckViolationError) as caught:
        await _insert(admin, actor_type, actor_ref, action, {"auto_rule": rule})
    assert caught.value.constraint_name == "audit_logs_auto_rule_chk"
