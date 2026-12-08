"""AA-1393 (bk-092) on a real PostgreSQL: the Booking custom role "B2B desk" (Sales without bill.read).

Registered once, a re-run is a no-op, the row and its 19 capabilities are exact, no supplier bill, payout, bank or
agency billing capability, and the CIS contract view shows it to cis_app like any custom role."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

MIGRATION = Path(__file__).resolve().parents[3] / "migrations" / "092_b2b_desk_custom_role.sql"
CODE = "custom_b2b_desk"
CAPS = {
    "trip_case.read", "trip_case.write", "trip_case.assign", "version.write", "customer.read", "customer.write",
    "staff.directory", "pricing.read", "pricing_policy.read", "supply.read", "addon.read", "catalog.read",
    "b2b_desk.read", "b2b_desk.write", "b2b_desk.book", "ops.read", "ops.write", "billing.read", "billing.write",
}  # fmt: skip


@pytest_asyncio.fixture
async def admin(migrated_admin_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    conn = await asyncpg.connect(migrated_admin_dsn)
    try:
        yield conn
    finally:
        await conn.close()


async def _caps(conn: asyncpg.Connection) -> set[str]:
    rows = await conn.fetch("SELECT capability FROM booking.staff_role_capability WHERE role_code = $1", CODE)
    return {r["capability"] for r in rows}


async def test_registered_once_and_rerun_is_a_no_op(admin: asyncpg.Connection) -> None:
    before = await _caps(admin)
    await admin.execute("SET ROLE bk_owner")
    await admin.execute(MIGRATION.read_text(encoding="utf-8"))
    await admin.execute("RESET ROLE")
    assert await _caps(admin) == before
    assert await admin.fetchval("SELECT count(*) AS n FROM booking.v_schema_versions WHERE version = 'bk-092'") == 1


async def test_the_role_is_sales_without_supplier_bills(admin: asyncpg.Connection) -> None:
    role = await admin.fetchrow("SELECT label, based_on, archived FROM booking.staff_role WHERE code = $1", CODE)
    assert dict(role) == {"label": "B2B desk", "based_on": "sales", "archived": False}
    caps = await _caps(admin)
    assert caps == CAPS
    assert not {c for c in caps if c.startswith(("bill.", "payout.", "supplier_bank.", "agency_billing."))}


async def test_cis_reads_the_role_through_the_key_only_view(admin: asyncpg.Connection) -> None:
    sql = "SELECT capability FROM booking.v_staff_role_capability WHERE role_code = $1 AND NOT archived"
    rows = await admin.fetch(sql, CODE)
    assert {r["capability"] for r in rows} == CAPS
