"""AA-1383 (bk-088) on a real PostgreSQL, as role ``booking`` where the app writes: registration and re-run no-op, a
contract file, and the three reasons a supplier request may now be cancelled for when its agency hold ends
(``hold_released``, ``hold_expired``, ``booking_cancelled``); bk-081's reasons still pass and an unknown one is refused.

All names are invented."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio

from tests.integration import ops

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

MIGRATION = Path(__file__).resolve().parents[3] / "migrations" / "088_supplier_request_hold_end.sql"
TENANT = "e2000000-0000-4000-8000-000000001388"
CLIENT = "it1383bk088"
REF = "crm-line:it-1383-088"
ERRORS = (asyncpg.CheckViolationError, asyncpg.InsufficientPrivilegeError)


async def _purge(admin: asyncpg.Connection) -> None:
    async with admin.transaction():
        await admin.execute("SET LOCAL ROLE bk_owner")
        partners = "(SELECT id FROM booking.b2b_partners WHERE m2m_client_id = $1)"
        await admin.execute(f"DELETE FROM booking.supplier_requests WHERE partner_id IN {partners}", CLIENT)  # noqa: S608
        await admin.execute("DELETE FROM booking.b2b_quotes WHERE m2m_client_id = $1", CLIENT)
        await admin.execute("DELETE FROM booking.b2b_partners WHERE m2m_client_id = $1", CLIENT)
    await ops.purge_ops(admin)


@pytest_asyncio.fixture
async def admin(migrated_admin_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    conn = await asyncpg.connect(migrated_admin_dsn)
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


async def _setup(admin: asyncpg.Connection) -> tuple[str, str, str]:
    sup = await ops.supply(admin, "Plover")
    partner = await admin.fetchval(
        "INSERT INTO booking.b2b_partners (tenant_id, agency_name, m2m_client_id) VALUES ($1::uuid, 'Agency 1388', $2)"
        " RETURNING id::text",
        TENANT,
        CLIENT,
    )
    quote = await admin.fetchval(
        "INSERT INTO booking.b2b_quotes (partner_id, m2m_client_id, proposal_ref, proposal_version, currency,"
        " fx_rate_per_usd, fx_buffer_pct, fx_as_of, fx_source, pricing_rule_valid_from, margin_applied, card_fee_pct,"
        " rounding, priced_on, total_b2b_price, price_hash, valid_until)"
        " VALUES ($1::uuid, $2, $3, 1, 'USD', 1, 0, current_date, 'base', current_date, 0.2, 0,"
        " 'cent', current_date, 900, repeat('a', 64), now() + interval '7 days') RETURNING id::text",
        partner,
        CLIENT,
        REF,
    )
    return sup["supplier"], partner, quote


async def _request(conn: asyncpg.Connection, supplier: str, partner: str, quote: str, fp: str) -> str:
    return await conn.fetchval(
        "INSERT INTO booking.supplier_requests (partner_id, proposal_ref, supplier_id, fingerprint, first_quote_id,"
        " due_at, answer_hours, next_reminder_at, created_by)"
        " VALUES ($1::uuid, $2, $3::uuid, repeat($4, 64), $5::uuid, now() + interval '24 hours', 24,"
        " now() + interval '12 hours', 'b2b:it') RETURNING id::text",
        partner,
        REF,
        supplier,
        fp,
        quote,
    )


async def _cancel(conn: asyncpg.Connection, request: str, reason: str) -> None:
    await conn.execute(
        "UPDATE booking.supplier_requests SET status = 'cancelled', cancelled_at = now(), cancelled_by = 'system:it',"
        " cancel_reason = $2, next_reminder_at = NULL WHERE id = $1::uuid",
        request,
        reason,
    )


async def test_registered_once_and_rerun_is_a_no_op(admin: asyncpg.Connection) -> None:
    await admin.execute("SET ROLE bk_owner")
    try:
        await admin.execute(MIGRATION.read_text(encoding="utf-8"))
    finally:
        await admin.execute("RESET ROLE")
    assert await admin.fetchval("SELECT count(*) FROM shared.schema_versions WHERE version = 'bk-088'") == 1


async def test_contract_file_without_a_directive() -> None:
    text = MIGRATION.read_text(encoding="utf-8")
    assert text.startswith("-- Migration bk-088")
    assert "-- migrate:" not in text


async def test_hold_end_reasons_allowed_unknown_refused(
    admin: asyncpg.Connection, app_conn: asyncpg.Connection
) -> None:
    supplier, partner, quote = await _setup(admin)
    reasons = ("hold_released", "hold_expired", "booking_cancelled", "superseded", "quote_expired", "staff_withdrawn")
    for n, reason in enumerate(reasons):
        request = await _request(app_conn, supplier, partner, quote, "abcdef"[n])
        await _cancel(app_conn, request, reason)
    rows = await admin.fetch(
        "SELECT cancel_reason FROM booking.supplier_requests r JOIN booking.b2b_partners p ON p.id = r.partner_id"
        " WHERE p.m2m_client_id = $1 AND r.status = 'cancelled' ORDER BY r.code",
        CLIENT,
    )
    assert [r["cancel_reason"] for r in rows] == list(reasons)
    other = await _request(app_conn, supplier, partner, quote, "0")
    with pytest.raises(ERRORS):  # still a closed list
        await _cancel(app_conn, other, "agency_lost")
    with pytest.raises(ERRORS):  # a cancelled request still names its reason
        await app_conn.execute(
            "UPDATE booking.supplier_requests SET status = 'cancelled', cancelled_at = now(), cancelled_by = 'x',"
            " next_reminder_at = NULL WHERE id = $1::uuid",
            other,
        )
