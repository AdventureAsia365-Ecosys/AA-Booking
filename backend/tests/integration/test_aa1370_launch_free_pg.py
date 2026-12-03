"""AA-1370 (CIS 520, contract tenant.entitlements.v1 1.13) on a real PostgreSQL, as role ``booking``: launch pricing.

- the monthly software draft of a tenant CIS marks ``bill_free`` with ``bill_free_reason = 'launch'`` totals 0.00, its
  line keeps the Growth list price in the text ("launch, free (list 349.00 USD)"), and the run counts it
  (``free_tenants``, ``launch_free``); switching CIS back to charge (``bill_free`` false) makes the next run replace the
  zero line with the list price on the same draft;
- ``booking.v_tenant_billing_status`` (bk-042, read by the CIS billing tick) never reports a zero-total issued
  software invoice as overdue: an agency whose only overdue invoice totals 0.00 is ``ok`` (CIS never suspends it),
  while a real balance still warns.

``catalog.v_tenant_billing_v1`` is stood in by a table of its exact CIS 520 columns around each test. Names and places
are invented."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import timedelta
from decimal import Decimal

import asyncpg
import pytest
import pytest_asyncio

from app.agency_billing import cis as cis_view
from app.agency_billing import drafts
from app.catalog import liveness
from tests.integration import test_bk041_agency_billing_schema as bk041
from tests.integration.test_aa1037_agency_billing import COLUMNS_SQL, purge
from tests.integration.test_aa1116_saas_draft_pg import CIS_444_COLUMNS, CIS_498_COLUMNS, _invoices, _partner
from tests.integration.test_aa1116_saas_draft_pg import _subscription

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

# Copied verbatim from CIS tests/integration/test_aa1370_migration_520.py BILLING_COLUMNS (CIS 520, contract 1.13).
CIS_520_COLUMNS = CIS_444_COLUMNS + ", bill_free_reason text"


@pytest_asyncio.fixture
async def admin(migrated_admin_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    conn = await asyncpg.connect(migrated_admin_dsn)
    await purge(conn)
    await conn.execute(f"CREATE TABLE catalog.v_tenant_billing_v1 ({CIS_520_COLUMNS})")
    await conn.execute("GRANT SELECT ON catalog.v_tenant_billing_v1 TO booking")
    assert await conn.fetchval(COLUMNS_SQL, cis_view.REASON_VIEW.qualified) == CIS_520_COLUMNS
    missing = set(cis_view.REASON_VIEW.columns) - {c.split(" ", 1)[0] for c in CIS_520_COLUMNS.split(", ")}
    assert not missing, f"Booking selects {missing} that CIS 520 does not have"
    await conn.execute("DROP TABLE IF EXISTS catalog.v_billing_currencies_v1")
    await conn.execute(f"CREATE TABLE catalog.v_billing_currencies_v1 ({CIS_498_COLUMNS})")
    await conn.execute("GRANT SELECT ON catalog.v_billing_currencies_v1 TO booking")
    await conn.execute("INSERT INTO catalog.v_billing_currencies_v1 VALUES (ARRAY['USD'], 'USD')")
    liveness.reset_cache()
    try:
        yield conn
    finally:
        await purge(conn)
        await conn.execute("DROP TABLE IF EXISTS catalog.v_billing_currencies_v1")
        liveness.reset_cache()
        await conn.close()


@pytest_asyncio.fixture
async def pool(admin: asyncpg.Connection, migrated_booking_dsn: str) -> AsyncIterator[asyncpg.Pool]:
    p = await asyncpg.create_pool(migrated_booking_dsn, min_size=1, max_size=2)
    try:
        yield p
    finally:
        await p.close()


async def _total(admin: asyncpg.Connection, tid: str) -> Decimal:
    return await admin.fetchval("SELECT total FROM booking.agency_invoice WHERE party_tenant_id = $1::uuid"
                                " AND invoice_kind = 'saas' AND status = 'draft'", tid)  # fmt: skip


async def test_launch_free_draft_then_charge_restores_the_list(admin: asyncpg.Connection, pool: asyncpg.Pool) -> None:
    tid = await _partner(admin, "Heron Reach")
    await _subscription(admin, tid, "content", "content.growth", price_usd_monthly=Decimal("349.00"),
                        bill_free=True, bill_free_reason="launch", discount_pct=Decimal("30.00"),
                        discount_kind="founding")  # fmt: skip
    free = await drafts.run_saas(pool, period="2026-12", tenant_id=tid, actor="job:test")
    assert (free["invoices_created"], free["free_tenants"], free["launch_free"], free["pilot_free"],
            free["discounted"]) == (1, 1, 1, 0, 0)  # fmt: skip
    rows = await _invoices(admin, tid)
    assert [(r["line_role"], r["unit_price"], r["amount"]) for r in rows] == [
        ("subscription", Decimal("0.00"), Decimal("0.00"))]
    assert rows[0]["description"].endswith("Growth (Content), December 2026: launch, free (list 349.00 USD)")
    assert await _total(admin, tid) == Decimal("0.00")

    # CIS switched back to charge: the next run drafts the list price (and the founding discount) on the same draft
    await admin.execute("UPDATE catalog.v_tenant_billing_v1 SET bill_free = false, bill_free_reason = NULL"
                        " WHERE tenant_id = $1::uuid", tid)  # fmt: skip
    charged = await drafts.run_saas(pool, period="2026-12", tenant_id=tid, actor="job:test")
    assert (charged["drafts_updated"], charged["free_tenants"], charged["launch_free"]) == (1, 0, 0)
    assert [(r["line_role"], r["amount"]) for r in await _invoices(admin, tid)] == [
        ("subscription", Decimal("349.00")), ("adjustment", Decimal("-104.70"))]
    assert await _total(admin, tid) == Decimal("244.30")


@pytest_asyncio.fixture
async def conn(migrated_booking_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    c = await asyncpg.connect(migrated_booking_dsn)
    tx = c.transaction()
    await tx.start()
    try:
        yield c
    finally:
        await tx.rollback()
        await c.close()


async def test_a_zero_total_issued_period_is_never_overdue(conn: asyncpg.Connection) -> None:
    entity = await bk041._entity(conn)
    free, owing = await bk041._partner(conn), await bk041._partner(conn)
    zero = await bk041._draft(conn, free, total="0.00")
    await bk041._issue(conn, zero, entity, due=bk041.TODAY - timedelta(days=40), number="AAS-2026-000370")
    real = await bk041._draft(conn, owing, total="80.00")
    await bk041._issue(conn, real, entity, due=bk041.TODAY - timedelta(days=5), number="AAS-2026-000371")
    s = await bk041._status(conn, free)
    assert (s["status"], s["oldest_overdue_days"], s["overdue_invoices"]) == ("ok", 0, 0)
    assert (await bk041._status(conn, owing))["status"] == "warn"
