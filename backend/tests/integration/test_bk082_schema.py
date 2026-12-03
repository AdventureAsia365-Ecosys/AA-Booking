"""AA-1360 (bk-082) on a real PostgreSQL: registration and re-run no-op; a package service (type package, one CIS tour,
per person, one per supplier and tour); the single supplement rate (per-person service rate, no age band); package
services stay out of the CIS supply feed (no outbox row, not in booking.v_supply_services) while other services and
hotels keep theirs.

All names are invented."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio

from tests.integration.supply import purge_supply

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

MIGRATION = Path(__file__).resolve().parents[3] / "migrations" / "082_package_rates.sql"
TOUR = "b1360000-0000-4000-8000-0000000000a1"
SUPPLIER_NAME = "Invented Heron DMC (bk-082)"
SERVICE_SQL = (
    "INSERT INTO booking.services (code, supplier_id, service_type, title, unit, source_system, source_id)"
    " VALUES ($1, $2::uuid, $3, $4, $5, $6, $7) RETURNING id::text"
)
RATE_SQL = (
    "INSERT INTO booking.supplier_rates (supplier_contract_id, service_id, valid_from, unit, net_amount, currency,"
    " created_by, pax_type, age_min, age_max) VALUES ($1::uuid, $2::uuid, DATE '2027-01-01', $3, $4, 'USD',"
    " 'it-bk082', $5, $6, $7) RETURNING id::text"
)


async def _purge(conn: asyncpg.Connection) -> None:
    await purge_supply(conn)
    async with conn.transaction():
        await conn.execute("SET LOCAL ROLE bk_owner")
        await conn.execute(
            "DELETE FROM booking.outbox WHERE stream = 'supply' AND entity_id IN"
            " (SELECT id FROM booking.services WHERE supplier_id IN"
            " (SELECT id FROM booking.suppliers WHERE company_name = $1))",
            SUPPLIER_NAME,
        )
        await conn.execute(
            "DELETE FROM booking.supplier_contracts WHERE supplier_id IN"
            " (SELECT id FROM booking.suppliers WHERE company_name = $1)",
            SUPPLIER_NAME,
        )
        await conn.execute("DELETE FROM booking.suppliers WHERE company_name = $1", SUPPLIER_NAME)


@pytest_asyncio.fixture
async def admin(migrated_admin_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    conn = await asyncpg.connect(migrated_admin_dsn)
    await _purge(conn)
    try:
        yield conn
    finally:
        await _purge(conn)
        await conn.close()


async def _supplier(conn: asyncpg.Connection) -> str:
    return str(
        await conn.fetchval(
            "INSERT INTO booking.suppliers (company_name, categories, country_code) VALUES ($1, ARRAY['activity'],"
            " 'VN') RETURNING id::text",
            SUPPLIER_NAME,
        )
    )


async def _contract(conn: asyncpg.Connection, supplier: str) -> str:
    await conn.execute(
        "INSERT INTO booking.staff_users (cis_user_id, role, active, name) VALUES ('it-bk082', 'admin', true,"
        " 'it-bk082') ON CONFLICT DO NOTHING"
    )
    return str(
        await conn.fetchval(
            "INSERT INTO booking.supplier_contracts (supplier_id, title, valid_from, currency, created_by)"
            " VALUES ($1::uuid, 'Package rates 2027', DATE '2027-01-01', 'USD', 'it-bk082') RETURNING id::text",
            supplier,
        )
    )


async def test_registered_once_and_rerun_is_a_no_op(admin: asyncpg.Connection) -> None:
    before = await admin.fetchval("SELECT count(*) FROM pg_catalog.pg_constraint")
    await admin.execute("SET ROLE bk_owner")
    try:
        await admin.execute(MIGRATION.read_text(encoding="utf-8"))
    finally:
        await admin.execute("RESET ROLE")
    assert await admin.fetchval("SELECT count(*) FROM pg_catalog.pg_constraint") == before
    assert await admin.fetchval("SELECT count(*) FROM shared.schema_versions WHERE version = 'bk-082'") == 1


async def test_package_service_shape(admin: asyncpg.Connection) -> None:
    supplier = await _supplier(admin)
    await admin.fetchval(SERVICE_SQL, "SVC-B83001", supplier, "package", "Package A", "person", "cis", TOUR)
    with pytest.raises(asyncpg.UniqueViolationError):  # one package per supplier and tour
        await admin.fetchval(SERVICE_SQL, "SVC-B83002", supplier, "package", "Package B", "person", "cis", TOUR)
    with pytest.raises(asyncpg.CheckViolationError):  # a package names its CIS tour
        await admin.fetchval(SERVICE_SQL, "SVC-B83003", supplier, "package", "Package C", "person", None, None)
    with pytest.raises(asyncpg.CheckViolationError):  # priced per person
        await admin.fetchval(
            SERVICE_SQL, "SVC-B83004", supplier, "package", "Package D", "group", "cis", TOUR.replace("a1", "a2")
        )
    with pytest.raises(asyncpg.CheckViolationError):  # still a closed list of types
        await admin.fetchval(SERVICE_SQL, "SVC-B83005", supplier, "cruise", "Cruise", "person", None, None)


async def test_single_supplement_rate(admin: asyncpg.Connection) -> None:
    supplier = await _supplier(admin)
    contract = await _contract(admin, supplier)
    package = await admin.fetchval(SERVICE_SQL, "SVC-B83011", supplier, "package", "Package", "person", "cis", TOUR)
    group = await admin.fetchval(SERVICE_SQL, "SVC-B83012", supplier, "transfer", "Van", "group", None, None)
    assert await admin.fetchval(RATE_SQL, contract, package, "person", 900, "adult", None, None)
    assert await admin.fetchval(RATE_SQL, contract, package, "person", 250, "single_supplement", None, None)
    assert await admin.fetchval(RATE_SQL, contract, package, "person", 600, "child", 2, 11)
    with pytest.raises(asyncpg.CheckViolationError):  # no age band on a single supplement
        await admin.fetchval(RATE_SQL, contract, package, "person", 250, "single_supplement", 2, 11)
    with pytest.raises(asyncpg.CheckViolationError):  # per person only
        await admin.fetchval(RATE_SQL, contract, group, "group", 50, "single_supplement", None, None)
    with pytest.raises(asyncpg.CheckViolationError):
        await admin.fetchval(RATE_SQL, contract, package, "person", 1, "senior", None, None)


async def test_package_services_stay_out_of_the_cis_feed(admin: asyncpg.Connection) -> None:
    supplier = await _supplier(admin)
    package = await admin.fetchval(SERVICE_SQL, "SVC-B83021", supplier, "package", "Package", "person", "cis", TOUR)
    meal = await admin.fetchval(SERVICE_SQL, "SVC-B83022", supplier, "meal", "Dinner", "person", None, None)
    await admin.execute("UPDATE booking.services SET title = title || ' (renamed)' WHERE id = ANY($1::uuid[])",
                        [package, meal])  # fmt: skip
    events = "SELECT count(*) FROM booking.outbox WHERE stream = 'supply' AND entity_id = $1::uuid"
    assert await admin.fetchval(events, package) == 0
    assert await admin.fetchval(events, meal) == 2  # insert + material change
    listed = "SELECT count(*) FROM booking.v_supply_services WHERE id = $1::uuid"
    assert await admin.fetchval(listed, package) == 0
    assert await admin.fetchval(listed, meal) == 1
    # A hotel still gets its outbox row (the trigger reads service_type only for a service row).
    hotel = await admin.fetchval(
        "INSERT INTO booking.hotels (supplier_id, name) VALUES ($1::uuid, 'Invented Heron Lodge') RETURNING id::text",
        supplier,
    )
    assert await admin.fetchval(events, hotel) == 1
