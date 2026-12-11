"""AA-1365 (bk-095) on a real PostgreSQL: registration and re-run no-op, the agency scope of a cancellation policy, and
the database rules of an amendment (all names invented):

- an agency's own policy names no trip plan; two agencies (and the default) may each have a policy dated the same day,
  one agency may not have two;
- ``booking.b2b_amendments`` starts waiting for its suppliers, is applied (with its final quote) or withdrawn once,
  keeps what it asked, holds one waiting amendment per booking, and the app role updates only the decision columns."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import date
from pathlib import Path
from typing import Any

import asyncpg
import pytest
import pytest_asyncio

from tests.integration import ops

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

MIGRATION = Path(__file__).resolve().parents[3] / "migrations" / "095_after_confirm_changes.sql"
CLIENT = "it1365schema"
TENANT_A = "e2000000-0000-4000-8000-000000013651"
TENANT_B = "e2000000-0000-4000-8000-000000013652"
TITLE = "it-1365 schema policy"
DAY = date(2031, 3, 1)
TIERS = '[{"min_days": 0, "fee_pct": 100}]'


async def _run_migration(conn: asyncpg.Connection) -> None:
    await conn.execute("SET ROLE bk_owner")
    try:
        await conn.execute(MIGRATION.read_text(encoding="utf-8"))
    finally:
        await conn.execute("RESET ROLE")


async def _purge(admin: asyncpg.Connection) -> None:
    async with admin.transaction():
        await admin.execute("SET LOCAL ROLE bk_owner")
        await admin.execute("DELETE FROM booking.b2b_amendments WHERE partner_id IN"
                            " (SELECT id FROM booking.b2b_partners WHERE m2m_client_id = $1)", CLIENT)  # fmt: skip
        await admin.execute("DELETE FROM booking.b2b_holds WHERE m2m_client_id = $1", CLIENT)
        await admin.execute("DELETE FROM booking.b2b_quotes WHERE m2m_client_id = $1", CLIENT)
        await admin.execute("DELETE FROM booking.b2b_partners WHERE m2m_client_id = $1", CLIENT)
        await admin.execute("DELETE FROM booking.cancellation_policies WHERE title = $1", TITLE)
    await ops.purge_ops(admin)


@pytest_asyncio.fixture
async def admin(migrated_admin_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    conn = await asyncpg.connect(migrated_admin_dsn)
    await _run_migration(conn)  # another module's replay of bk-021 brings its scope index back
    await _purge(conn)
    try:
        yield conn
    finally:
        await _purge(conn)
        await conn.close()


@pytest_asyncio.fixture
async def app_conn(admin: asyncpg.Connection, migrated_booking_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    conn = await asyncpg.connect(migrated_booking_dsn)
    try:
        yield conn
    finally:
        await conn.close()


async def _policy(conn: asyncpg.Connection, tenant: str | None, plan: str | None = None) -> str:
    return await conn.fetchval(
        "INSERT INTO booking.cancellation_policies (channel, trip_plan_id, party_tenant_id, valid_from, title, tiers)"
        " VALUES ('b2b', $1::uuid, $2::uuid, $3, $4, $5::jsonb) RETURNING id::text",
        plan,
        tenant,
        DAY,
        TITLE,
        TIERS,
    )


async def _booking(admin: asyncpg.Connection) -> dict[str, Any]:
    partner = await admin.fetchval(
        "INSERT INTO booking.b2b_partners (tenant_id, agency_name, m2m_client_id) VALUES ($1::uuid, 'Agency 1365', $2)"
        " RETURNING id::text",
        TENANT_A,
        CLIENT,
    )
    quotes = []
    for total in (900, 1000):
        quotes.append(
            await admin.fetchval(
                "INSERT INTO booking.b2b_quotes (partner_id, m2m_client_id, proposal_ref, proposal_version, currency,"
                " fx_rate_per_usd, fx_buffer_pct, fx_as_of, fx_source, pricing_rule_valid_from, margin_applied,"
                " card_fee_pct, rounding, priced_on, total_b2b_price, price_hash, valid_until)"
                " VALUES ($1::uuid, $2, 'P-1365', 1, 'USD', 1, 0, current_date, 'base', current_date, 0.2, 0, 'cent',"
                " current_date, $3, repeat('b', 64), now() + interval '7 days') RETURNING id::text",
                partner,
                CLIENT,
                total,
            )
        )
    case = await ops.b2b_case(admin, tag="1365s", start=DAY)
    hold = await admin.fetchval(
        "INSERT INTO booking.b2b_holds (partner_id, m2m_client_id, quote_id, proposal_ref, proposal_version,"
        " idempotency_key, status, expires_at) VALUES ($1::uuid, $2, $3::uuid, 'P-1365', 1, $4, 'active',"
        " now() + interval '1 day') RETURNING id::text",
        partner,
        CLIENT,
        quotes[0],
        f"it-1365-{uuid.uuid4().hex[:8]}",
    )
    await admin.execute(
        "UPDATE booking.b2b_holds SET status = 'confirmed', confirmed_at = now(), trip_case_id = $2::uuid"
        " WHERE id = $1::uuid",
        hold,
        case["id"],
    )
    return {"partner": partner, "old": quotes[0], "new": quotes[1], "case": case["id"], "hold": hold}


INSERT_AMENDMENT = """
INSERT INTO booking.b2b_amendments
    (hold_id, trip_case_id, partner_id, request_ref, reason_code, old_quote_id, amend_quote_id, old_start_date,
     new_start_date, old_adults, old_children, old_infants, new_adults, new_children, new_infants, currency, old_total,
     quoted_total, requested_by)
VALUES ($1::uuid, $2::uuid, $3::uuid, 'P-1365~amend-1', 'client_request', $4::uuid, $5::uuid, $6, $7, 2, 0, 0, $8, 0, 0,
        'USD', 900, 1000, 'it-1365-staff')
RETURNING id::text, code, status
"""


async def _amend(conn: asyncpg.Connection, b: dict[str, Any], *, new_start: date, adults: int = 2) -> Any:
    return await conn.fetchrow(
        INSERT_AMENDMENT, b["hold"], b["case"], b["partner"], b["old"], b["new"], DAY, new_start, adults
    )


async def test_registered_once_and_rerun_is_a_no_op(admin: asyncpg.Connection) -> None:
    await _run_migration(admin)
    assert await admin.fetchval("SELECT count(*) FROM shared.schema_versions WHERE version = 'bk-095'") == 1
    assert await admin.fetchval("SELECT to_regclass('booking.cancellation_policies_scope_uq')") is None


async def test_contract_file_without_a_directive() -> None:
    text = MIGRATION.read_text(encoding="utf-8")
    assert text.startswith("-- Migration bk-095")
    assert "-- migrate:" not in text


async def test_an_agency_policy_is_agency_wide_and_one_per_day(admin: asyncpg.Connection) -> None:
    async with admin.transaction():
        await admin.execute("SET LOCAL ROLE bk_owner")
        await _policy(admin, None)
        await _policy(admin, TENANT_A)
        await _policy(admin, TENANT_B)
        with pytest.raises(asyncpg.UniqueViolationError):
            async with admin.transaction():
                await _policy(admin, TENANT_A)
        plan = await admin.fetchval(
            "INSERT INTO booking.trip_plans (source_system, source_id, sellable) VALUES ('cis', $1, true)"
            " RETURNING id::text",
            "e1000000-0000-4000-8000-000000013650",
        )
        with pytest.raises(asyncpg.CheckViolationError):
            async with admin.transaction():
                await _policy(admin, TENANT_A, plan)
        await admin.execute("DELETE FROM booking.cancellation_policies WHERE title = $1", TITLE)
        await admin.execute("DELETE FROM booking.trip_plans WHERE id = $1::uuid", plan)


async def test_an_amendment_waits_then_is_decided_once(admin: asyncpg.Connection, app_conn: asyncpg.Connection) -> None:
    b = await _booking(admin)
    row = await _amend(app_conn, b, new_start=date(2031, 3, 8))
    assert row["status"] == "waiting_suppliers" and row["code"].startswith("AM-")
    with pytest.raises(asyncpg.UniqueViolationError):  # one waiting amendment per booking
        await _amend(app_conn, b, new_start=date(2031, 3, 9))
    with pytest.raises(asyncpg.CheckViolationError):  # applied needs its final quote
        await app_conn.execute(
            "UPDATE booking.b2b_amendments SET status = 'applied', decided_by = 'x', decided_at = now()"
            " WHERE id = $1::uuid",
            row["id"],
        )
    await app_conn.execute(
        "UPDATE booking.b2b_amendments SET status = 'applied', final_quote_id = amend_quote_id, final_total = 1000,"
        " decided_by = 'it-1365-staff', decided_at = now() WHERE id = $1::uuid",
        row["id"],
    )
    with pytest.raises(asyncpg.CheckViolationError):  # final
        await app_conn.execute(
            "UPDATE booking.b2b_amendments SET status = 'withdrawn', final_quote_id = NULL, final_total = NULL"
            " WHERE id = $1::uuid",
            row["id"],
        )
    second = await _amend(app_conn, b, new_start=date(2031, 3, 9))  # the first is decided: a new one may wait
    await app_conn.execute(
        "UPDATE booking.b2b_amendments SET status = 'withdrawn', decided_by = 'it-1365-staff', decided_at = now()"
        " WHERE id = $1::uuid",
        second["id"],
    )


async def test_what_an_amendment_asked_is_fixed_and_must_change_something(
    admin: asyncpg.Connection, app_conn: asyncpg.Connection
) -> None:
    b = await _booking(admin)
    with pytest.raises(asyncpg.CheckViolationError):  # same day, same party: nothing to amend
        await _amend(app_conn, b, new_start=DAY)
    row = await _amend(app_conn, b, new_start=DAY, adults=3)
    with pytest.raises(asyncpg.InsufficientPrivilegeError):  # the app role updates only the decision columns
        await app_conn.execute("UPDATE booking.b2b_amendments SET new_adults = 4 WHERE id = $1::uuid", row["id"])
    async with admin.transaction():
        await admin.execute("SET LOCAL ROLE bk_owner")
        with pytest.raises(asyncpg.CheckViolationError):  # the guard, whoever writes
            await admin.execute("UPDATE booking.b2b_amendments SET new_adults = 4 WHERE id = $1::uuid", row["id"])
