"""AA-1466 (bk-107) on a real PostgreSQL, as role ``booking`` where the app writes: registration and re-run no-op, a
contract file, and the operating DMC a quote line now keeps:

- ``operating_supplier_id`` is written at the INSERT on a trip_plan line, and may stay NULL (a line quoted before
  bk-107, a tour with no operating DMC);
- it names a real supplier (FK) and only a trip_plan line carries one (CHECK);
- quote lines stay append-only for role ``booking``.

All names are invented."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio

from tests.integration.conftest import apply_migrations

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

MIGRATION = Path(__file__).resolve().parents[3] / "migrations" / "107_quote_line_operating_dmc.sql"
TENANT = "e2000000-0000-4000-8000-000000001466"
CLIENT = "it1466bk107"
SUPPLIER_NAME = "Lantern Bay Tours 1466"
ERRORS = (asyncpg.CheckViolationError, asyncpg.ForeignKeyViolationError, asyncpg.InsufficientPrivilegeError)


async def _purge(admin: asyncpg.Connection) -> None:
    async with admin.transaction():
        await admin.execute("SET LOCAL ROLE bk_owner")
        quotes = "(SELECT id FROM booking.b2b_quotes WHERE m2m_client_id = $1)"
        await admin.execute(f"DELETE FROM booking.b2b_quote_lines WHERE quote_id IN {quotes}", CLIENT)  # noqa: S608
        await admin.execute("DELETE FROM booking.b2b_quotes WHERE m2m_client_id = $1", CLIENT)
        await admin.execute("DELETE FROM booking.b2b_partners WHERE m2m_client_id = $1", CLIENT)
        await admin.execute("DELETE FROM booking.suppliers WHERE company_name = $1", SUPPLIER_NAME)


@pytest_asyncio.fixture
async def admin(migrated_admin_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    conn = await asyncpg.connect(migrated_admin_dsn)
    await apply_migrations(conn, only=[107])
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
        "INSERT INTO booking.b2b_partners (tenant_id, agency_name, m2m_client_id) VALUES ($1::uuid, 'Agency 1466', $2)"
        " RETURNING id::text",
        TENANT,
        CLIENT,
    )
    quote = await admin.fetchval(
        "INSERT INTO booking.b2b_quotes (partner_id, m2m_client_id, proposal_ref, proposal_version, currency,"
        " fx_rate_per_usd, fx_buffer_pct, fx_as_of, fx_source, pricing_rule_valid_from, margin_applied,"
        " card_fee_pct, rounding, priced_on, total_b2b_price, price_hash, valid_until)"
        " VALUES ($1::uuid, $2, 'crm-line:it-1466', 1, 'USD', 1, 0, current_date, 'base', current_date, 0.2,"
        " 0, 'cent', current_date, 500, repeat('e', 64), now() + interval '7 days') RETURNING id::text",
        partner,
        CLIENT,
    )
    supplier = await admin.fetchval(
        "INSERT INTO booking.suppliers (company_name, categories, country_code) VALUES ($1, ARRAY['activity'], 'VN')"
        " RETURNING id::text",
        SUPPLIER_NAME,
    )
    return {"partner": partner, "quote": quote, "supplier": supplier}


async def _line(conn: asyncpg.Connection, env: dict[str, str], no: int, kind: str, supplier: str | None) -> None:
    await conn.execute(
        "INSERT INTO booking.b2b_quote_lines (quote_id, line_no, line_ref, component_id, component_kind, service_date,"
        " pax_adult, pax_child, pax_infant, rooms, unit, availability, b2b_price, net_cost_usd, supplier_rate_ids,"
        " agency_discount_pct, provisional, operating_supplier_id)"
        " VALUES ($1::uuid, $2, $3, $4, $5, current_date + 30, 2, 0, 0, '[]'::jsonb, 'per_line', 'on_request', 500,"
        " 400, '{}'::uuid[], 0, false, $6::uuid)",
        env["quote"],
        no,
        f"it-1466-{no}",
        f"tp:{'0' * 8}-0000-4000-8000-{no:012d}" if kind == "trip_plan" else f"sv:{'0' * 8}-0000-4000-8000-{no:012d}",
        kind,
        supplier,
    )


async def test_registered_once_and_rerun_is_a_no_op(admin: asyncpg.Connection) -> None:
    await admin.execute("SET ROLE bk_owner")
    try:
        await admin.execute(MIGRATION.read_text(encoding="utf-8"))
    finally:
        await admin.execute("RESET ROLE")
    assert await admin.fetchval("SELECT count(*) FROM shared.schema_versions WHERE version = 'bk-107'") == 1


async def test_contract_file_without_a_directive() -> None:
    text = MIGRATION.read_text(encoding="utf-8")
    assert text.startswith("-- Migration bk-107")
    assert "-- migrate:" not in text


async def test_tour_line_keeps_its_dmc(admin: asyncpg.Connection, app_conn: asyncpg.Connection) -> None:
    env = await _setup(admin)
    await _line(app_conn, env, 1, "trip_plan", env["supplier"])
    await _line(app_conn, env, 2, "trip_plan", None)  # no DMC, or quoted before bk-107
    rows = await admin.fetch(
        "SELECT line_no, operating_supplier_id::text AS dmc FROM booking.b2b_quote_lines WHERE quote_id = $1::uuid"
        " ORDER BY line_no",
        env["quote"],
    )
    assert [(r["line_no"], r["dmc"]) for r in rows] == [(1, env["supplier"]), (2, None)]


async def test_only_a_tour_line_and_a_real_supplier(admin: asyncpg.Connection, app_conn: asyncpg.Connection) -> None:
    env = await _setup(admin)
    with pytest.raises(ERRORS):  # a service line names no operating DMC
        await _line(app_conn, env, 1, "activity", env["supplier"])
    with pytest.raises(ERRORS):  # an unknown supplier
        await _line(app_conn, env, 1, "trip_plan", "00000000-0000-4000-8000-000000009999")


async def test_still_append_only(admin: asyncpg.Connection, app_conn: asyncpg.Connection) -> None:
    env = await _setup(admin)
    await _line(app_conn, env, 1, "trip_plan", env["supplier"])
    with pytest.raises(ERRORS):
        await app_conn.execute(
            "UPDATE booking.b2b_quote_lines SET operating_supplier_id = NULL WHERE quote_id = $1::uuid", env["quote"]
        )
