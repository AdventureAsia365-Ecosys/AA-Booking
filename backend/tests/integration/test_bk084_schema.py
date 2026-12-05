"""AA-1361 (bk-084) on a real PostgreSQL: registration and re-run no-op; ``agency_invoice.source_hold_id`` names a
settlement invoice's booking only; one live invoice per (agency, kind, period, currency) holds for the monthly invoices
only (two per-booking invoices of one agency on one day are fine); ``agency_invoice.terms_basis`` (decision D4c) is a
JSON object on per-booking invoices only, tagged ``conf:commercial``; ``agency_deposit_due_business_days`` has an
approved version 1 of 3.

All names are invented."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import date
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

MIGRATION = Path(__file__).resolve().parents[3] / "migrations" / "084_booking_agency_invoices.sql"
AGENCY = "it-bk084 Juniper Wharf"
CLIENT = "bk084client"
INVOICE_SQL = (
    "INSERT INTO booking.agency_invoice (party_tenant_id, invoice_kind, period_start, period_end, currency, source,"
    " created_by, idempotency_key, source_hold_id) VALUES ($1::uuid, $2, $3, $4, 'USD', 'job', 'it-bk084', $5,"
    " $6::uuid) RETURNING id::text"
)


async def _purge(conn: asyncpg.Connection) -> None:
    partners = "SELECT id FROM booking.b2b_partners WHERE agency_name = $1"
    tenants = "SELECT tenant_id FROM booking.b2b_partners WHERE agency_name = $1"
    async with conn.transaction():
        await conn.execute("SET LOCAL ROLE bk_owner")
        await conn.execute(f"DELETE FROM booking.agency_invoice WHERE party_tenant_id IN ({tenants})", AGENCY)  # noqa: S608
        await conn.execute(f"DELETE FROM booking.b2b_holds WHERE partner_id IN ({partners})", AGENCY)  # noqa: S608
        await conn.execute(f"DELETE FROM booking.b2b_quotes WHERE partner_id IN ({partners})", AGENCY)  # noqa: S608
        await conn.execute("DELETE FROM booking.b2b_partners WHERE agency_name = $1", AGENCY)


@pytest_asyncio.fixture
async def admin(migrated_admin_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    conn = await asyncpg.connect(migrated_admin_dsn)
    await _purge(conn)
    try:
        yield conn
    finally:
        await _purge(conn)
        await conn.close()


async def _hold(conn: asyncpg.Connection) -> tuple[str, str]:
    tid = str(uuid.uuid4())
    pid = await conn.fetchval(
        "INSERT INTO booking.b2b_partners (tenant_id, agency_name, status, billing_currency, m2m_client_id)"
        " VALUES ($1::uuid, $2, 'active', 'USD', $3) RETURNING id::text",
        tid,
        AGENCY,
        CLIENT,
    )
    quote = await conn.fetchval(
        "INSERT INTO booking.b2b_quotes (partner_id, m2m_client_id, proposal_ref, proposal_version, currency,"
        " fx_rate_per_usd, fx_buffer_pct, fx_as_of, fx_source, pricing_rule_valid_from, margin_applied, card_fee_pct,"
        " rounding, priced_on, total_b2b_price, price_hash, valid_until)"
        " VALUES ($1::uuid, $2, 'PR-84', 1, 'USD', 1, 0, DATE '2027-02-01', 'test', DATE '2027-02-01', 0.2, 0, 'none',"
        " DATE '2027-02-01', 1000, $3, now() + interval '2 days') RETURNING id::text",
        pid,
        CLIENT,
        "b" * 64,
    )
    hold = await conn.fetchval(
        "INSERT INTO booking.b2b_holds (partner_id, m2m_client_id, quote_id, proposal_ref, proposal_version,"
        " idempotency_key, status, expires_at) VALUES ($1::uuid, $2, $3::uuid, 'PR-84', 1, $4, 'active',"
        " now() + interval '1 day') RETURNING id::text",
        pid,
        CLIENT,
        quote,
        f"hold-bk084-{uuid.uuid4().hex[:8]}",
    )
    return tid, hold


async def test_registered_once_and_rerun_is_a_no_op(admin: asyncpg.Connection) -> None:
    before = await admin.fetchval("SELECT count(*) FROM pg_catalog.pg_constraint")
    await admin.execute("SET ROLE bk_owner")
    try:
        await admin.execute(MIGRATION.read_text(encoding="utf-8"))
    finally:
        await admin.execute("RESET ROLE")
    assert await admin.fetchval("SELECT count(*) FROM pg_catalog.pg_constraint") == before
    assert await admin.fetchval("SELECT count(*) FROM shared.schema_versions WHERE version = 'bk-084'") == 1
    assert await admin.fetchval("SELECT to_regclass('booking.agency_invoice_period_uq')") is None
    assert await admin.fetchval("SELECT to_regclass('booking.agency_invoice_month_uq')") is not None


async def test_the_deposit_due_days_are_seeded_and_approved(admin: asyncpg.Connection) -> None:
    row = await admin.fetchrow(
        "SELECT p.value::text AS value, p.unit FROM booking.pricing_policy p"
        " JOIN booking.pricing_policy_events a ON a.policy_id = p.id AND a.event = 'approved'"
        " WHERE p.param_key = 'agency_deposit_due_business_days' AND p.version_no = 1"
    )
    assert (row["value"], row["unit"]) == ("3", "business days")


async def test_per_booking_invoices_stand_apart_from_the_monthly_rule(admin: asyncpg.Connection) -> None:
    tid, hold = await _hold(admin)
    day, nxt = date(2027, 2, 1), date(2027, 2, 2)
    await admin.fetchval(INVOICE_SQL, tid, "settlement", day, nxt, f"booking:{hold}:deposit", hold)
    await admin.fetchval(INVOICE_SQL, tid, "settlement", day, nxt, f"booking:{hold}:balance", hold)
    await admin.fetchval(INVOICE_SQL, tid, "settlement", day, nxt, f"settlement:{tid}:2027-02-01:USD", None)
    with pytest.raises(asyncpg.UniqueViolationError):  # still one live monthly invoice per period
        await admin.fetchval(INVOICE_SQL, tid, "settlement", day, nxt, f"settlement:{tid}:again:USD", None)
    with pytest.raises(asyncpg.UniqueViolationError):  # the per-booking key is used once while live
        await admin.fetchval(INVOICE_SQL, tid, "settlement", day, nxt, f"booking:{hold}:deposit", hold)
    with pytest.raises(asyncpg.CheckViolationError):  # a software fee invoice never names a booking
        await admin.fetchval(INVOICE_SQL, tid, "saas", day, nxt, f"saas:{tid}:{hold}", hold)


async def test_terms_basis_is_a_per_booking_object_tagged_commercial(admin: asyncpg.Connection) -> None:
    """Decision D4c: the terms a per-booking invoice used (and who set them) sit on that invoice only."""
    tid, hold = await _hold(admin)
    day, nxt = date(2027, 2, 1), date(2027, 2, 2)
    sql = INVOICE_SQL.replace("source_hold_id)", "source_hold_id, terms_basis)").replace(
        "$6::uuid)", "$6::uuid, $7::jsonb)"
    )
    basis = '{"source": "aa_default", "label": "AA default"}'
    await admin.fetchval(sql, tid, "settlement", day, nxt, f"booking:{hold}:deposit", hold, basis)
    with pytest.raises(asyncpg.CheckViolationError):  # a monthly invoice has no booking terms
        await admin.fetchval(sql, tid, "settlement", day, nxt, f"settlement:{tid}:2027-02-01:USD", None, basis)
    with pytest.raises(asyncpg.CheckViolationError):  # an object, never a bare value
        await admin.fetchval(sql, tid, "settlement", day, nxt, f"booking:{hold}:balance", hold, '"AA default"')
    comment = await admin.fetchval("SELECT col_description('booking.agency_invoice'::regclass, attnum)"
                                   " FROM pg_attribute WHERE attrelid = 'booking.agency_invoice'::regclass"
                                   " AND attname = 'terms_basis'")  # fmt: skip
    assert comment.startswith("conf:commercial;")
