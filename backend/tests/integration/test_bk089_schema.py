"""AA-1355 (bk-089) on a real PostgreSQL, as role ``booking`` where the app writes: registration and re-run no-op, a
contract file, and the two columns a final quote now carries (root ADR 0024 decisions 5, 7c and 12):

- ``hold_kept_until`` (the time the agency's hold at the final price runs until) and ``terms_basis`` (the values it
  was kept on) are written together at the INSERT, or neither (rows made before bk-089);
- the basis is a JSON object of bounded size; the table stays append-only for role ``booking``.

All names are invented."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio

from tests.integration.conftest import apply_migrations

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

MIGRATION = Path(__file__).resolve().parents[3] / "migrations" / "089_final_quote_hold_kept.sql"
TENANT = "e2000000-0000-4000-8000-000000001389"
CLIENT = "it1355bk089"
ERRORS = (asyncpg.CheckViolationError, asyncpg.InsufficientPrivilegeError)
BASIS = {
    "agency": {"value": 48, "source": "default", "ref": None},
    "dmc": {"value": 24, "source": "contract", "ref": "it-contract"},
    "hours": 24,
    "limited_by": "dmc",
}


async def _purge(admin: asyncpg.Connection) -> None:
    async with admin.transaction():
        await admin.execute("SET LOCAL ROLE bk_owner")
        partners = "(SELECT id FROM booking.b2b_partners WHERE m2m_client_id = $1)"
        await admin.execute(f"DELETE FROM booking.b2b_final_quotes WHERE partner_id IN {partners}", CLIENT)  # noqa: S608
        await admin.execute("DELETE FROM booking.b2b_holds WHERE m2m_client_id = $1", CLIENT)
        await admin.execute("DELETE FROM booking.b2b_quotes WHERE m2m_client_id = $1", CLIENT)
        await admin.execute("DELETE FROM booking.b2b_partners WHERE m2m_client_id = $1", CLIENT)


@pytest_asyncio.fixture
async def admin(migrated_admin_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    conn = await asyncpg.connect(migrated_admin_dsn)
    # Re-runs bk-083 (the final quote table) and then bk-089, the file under test.
    await apply_migrations(conn, only=[83, 89])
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


async def _setup(admin: asyncpg.Connection) -> dict[str, str]:
    partner = await admin.fetchval(
        "INSERT INTO booking.b2b_partners (tenant_id, agency_name, m2m_client_id) VALUES ($1::uuid, 'Agency 1389', $2)"
        " RETURNING id::text",
        TENANT,
        CLIENT,
    )
    quotes = []
    for digest in ("a", "b", "c", "d"):
        quotes.append(
            await admin.fetchval(
                "INSERT INTO booking.b2b_quotes (partner_id, m2m_client_id, proposal_ref, proposal_version, currency,"
                " fx_rate_per_usd, fx_buffer_pct, fx_as_of, fx_source, pricing_rule_valid_from, margin_applied,"
                " card_fee_pct, rounding, priced_on, total_b2b_price, price_hash, valid_until)"
                " VALUES ($1::uuid, $2, 'crm-line:it-1389', 1, 'USD', 1, 0, current_date, 'base', current_date, 0.2,"
                " 0, 'cent', current_date, 500, repeat($3, 64), now() + interval '7 days') RETURNING id::text",
                partner,
                CLIENT,
                digest,
            )
        )
    hold = await admin.fetchval(
        "INSERT INTO booking.b2b_holds (partner_id, m2m_client_id, quote_id, proposal_ref, proposal_version,"
        " idempotency_key, expires_at) VALUES ($1::uuid, $2, $3::uuid, 'crm-line:it-1389', 1, 'it-1389-hold',"
        " now() + interval '2 days') RETURNING id::text",
        partner,
        CLIENT,
        quotes[0],
    )
    return {"partner": partner, "hold": hold, "q": quotes}


async def _final(conn: asyncpg.Connection, env: dict[str, str], n: int, kept: str | None, basis: str | None) -> str:
    """One final quote row from quote ``n - 1`` to quote ``n``; ``kept`` is an SQL interval from now (or None)."""
    return await conn.fetchval(
        "INSERT INTO booking.b2b_final_quotes (hold_id, partner_id, provisional_quote_id, final_quote_id, currency,"
        " provisional_total, final_total, direction, status, stage, held_total, created_by, hold_kept_until,"
        " terms_basis)"
        " VALUES ($1::uuid, $2::uuid, $3::uuid, $4::uuid, 'USD', 500, 550, 'higher', 'applied', 'after_hold', 500,"
        " 'it-1389', now() + $5::text::interval, $6::jsonb) RETURNING id::text",
        env["hold"],
        env["partner"],
        env["q"][n - 1],
        env["q"][n],
        kept,
        basis,
    )


async def test_registered_once_and_rerun_is_a_no_op(admin: asyncpg.Connection) -> None:
    await admin.execute("SET ROLE bk_owner")
    try:
        await admin.execute(MIGRATION.read_text(encoding="utf-8"))
    finally:
        await admin.execute("RESET ROLE")
    assert await admin.fetchval("SELECT count(*) FROM shared.schema_versions WHERE version = 'bk-089'") == 1


async def test_contract_file_without_a_directive() -> None:
    text = MIGRATION.read_text(encoding="utf-8")
    assert text.startswith("-- Migration bk-089")
    assert "-- migrate:" not in text


async def test_hold_kept_and_basis_written_together(admin: asyncpg.Connection, app_conn: asyncpg.Connection) -> None:
    env = await _setup(admin)
    row = await _final(app_conn, env, 1, "48 hours", json.dumps(BASIS))
    stored = await admin.fetchrow(
        "SELECT hold_kept_until > now() + interval '47 hours' AS kept, terms_basis FROM booking.b2b_final_quotes"
        " WHERE id = $1::uuid",
        row,
    )
    assert stored["kept"] and json.loads(stored["terms_basis"]) == BASIS
    # A row without either (made before bk-089) still inserts.
    assert await _final(app_conn, env, 2, None, None)
    with pytest.raises(ERRORS):  # a time without its basis
        await _final(app_conn, env, 3, "24 hours", None)
    with pytest.raises(ERRORS):  # a basis without its time
        await _final(app_conn, env, 3, None, json.dumps(BASIS))
    with pytest.raises(ERRORS):  # the basis is an object
        await _final(app_conn, env, 3, "24 hours", json.dumps([1, 2]))
    with pytest.raises(ERRORS):  # bounded size
        await _final(app_conn, env, 3, "24 hours", json.dumps({"pad": "x" * 5000}))
    with pytest.raises(ERRORS):  # never long before the row was made
        await _final(app_conn, env, 3, "-1 day", json.dumps(BASIS))


async def test_still_append_only(admin: asyncpg.Connection, app_conn: asyncpg.Connection) -> None:
    env = await _setup(admin)
    row = await _final(app_conn, env, 1, "48 hours", json.dumps(BASIS))
    with pytest.raises(ERRORS):
        await app_conn.execute(
            "UPDATE booking.b2b_final_quotes SET hold_kept_until = now() + interval '96 hours' WHERE id = $1::uuid", row
        )
