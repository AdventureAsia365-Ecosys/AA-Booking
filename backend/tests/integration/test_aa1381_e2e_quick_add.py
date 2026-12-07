"""AA-1381 (S307, root ADR 0006a A10e-9): the record check of the E2E pricing maker's one-tour package price and the
cleanup / approval reach of its Quick add DMC (:mod:`app.auth.e2e_staff`, :mod:`app.auth.e2e_staff_supply`) on real
PostgreSQL, as role ``booking``.

A DMC made through the real Quick add service by the E2E pricing maker (marked name, ``example.invalid`` e-mail) is
the maker's synthetic supply: its package price on a trip plan no real agency used, its deactivate (cleanup), its
activation (checker) and its open package draft's status change (checker) all pass the guard. The package price is
refused on a plan a real agency quoted, on an unknown plan, on a CIS SKU, and on the same kind of DMC that another
person quick-added. ``catalog.v_tenant_account_v1`` (CIS 357 + 401) is stood in by a plain table. All names are
invented.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from typing import Any

import asyncpg
import pytest
import pytest_asyncio

from app.auth import e2e_staff
from app.auth.staff import Staff
from app.suppliers import quick_add
from tests.integration import ops

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

CIS_401_COLUMNS = (
    "tenant_id uuid, name text, account_status text, suspend_reason text, in_service boolean, kind text, "
    "is_pilot boolean, trade_book boolean, is_synthetic boolean"
)
DROP = "DROP TABLE IF EXISTS catalog.v_tenant_account_v1"
REAL = uuid.UUID("00000000-0000-4000-8000-0000000b1381")
MAKER_KEY, OTHER_KEY = "it-1381e-maker", "it-1381e-other"
TAG = "it-1381e"
CLIENT = "aa1381eclient"
TOURS = {"unused": "11111111-1381-4000-8000-000000000001", "real_quote": "11111111-1381-4000-8000-000000000002"}
ROUTE = e2e_staff.PACKAGE_PRICE[1]


async def _purge(conn: asyncpg.Connection) -> None:
    async with conn.transaction():
        await conn.execute("SET LOCAL ROLE bk_owner")
        suppliers = f"(SELECT id FROM booking.suppliers WHERE company_name LIKE '%{TAG} %')"  # noqa: S608
        contracts = f"(SELECT id FROM booking.supplier_contracts WHERE supplier_id IN {suppliers})"  # noqa: S608
        await conn.execute(f"DELETE FROM booking.supplier_contract_terms WHERE supplier_contract_id IN {contracts}")  # noqa: S608
        await conn.execute(f"DELETE FROM booking.supplier_contracts WHERE supplier_id IN {suppliers}")  # noqa: S608
        await conn.execute(f"DELETE FROM booking.suppliers WHERE company_name LIKE '%{TAG} %'")  # noqa: S608
        await conn.execute(
            "DELETE FROM booking.b2b_quote_lines WHERE quote_id IN"
            " (SELECT id FROM booking.b2b_quotes WHERE m2m_client_id = $1)",
            CLIENT,
        )
        await conn.execute("DELETE FROM booking.b2b_quotes WHERE m2m_client_id = $1", CLIENT)
        await conn.execute(f"DELETE FROM booking.b2b_partners WHERE agency_name LIKE '{TAG} %'")  # noqa: S608
        await conn.execute("DELETE FROM booking.trip_plans WHERE source_id = ANY($1::text[])", list(TOURS.values()))
        await conn.execute(
            "DELETE FROM booking.staff_users WHERE cis_user_id = ANY($1::text[])", [MAKER_KEY, OTHER_KEY]
        )
    await conn.execute(DROP)


async def _seed(conn: asyncpg.Connection) -> None:
    await conn.execute(DROP)
    await conn.execute(f"CREATE TABLE catalog.v_tenant_account_v1 ({CIS_401_COLUMNS})")
    await conn.execute("GRANT SELECT ON catalog.v_tenant_account_v1 TO booking")
    await conn.execute(
        "INSERT INTO catalog.v_tenant_account_v1 VALUES ($1, 'Larkspur Trails', 'active', NULL, true, 'agency',"
        " false, true, false)",
        REAL,
    )
    await ops.staff(conn, (MAKER_KEY, "contracting"), (OTHER_KEY, "contracting"))
    await conn.execute(
        "UPDATE booking.staff_users SET email = $2 WHERE cis_user_id = $1", MAKER_KEY, e2e_staff.E2E_PRICING_MAKER_EMAIL
    )
    await conn.execute(
        "UPDATE booking.staff_users SET email = 'tamsin@adventure.asia' WHERE cis_user_id = $1", OTHER_KEY
    )
    async with conn.transaction():
        await conn.execute("SET LOCAL ROLE bk_owner")
        partner = await conn.fetchval(
            "INSERT INTO booking.b2b_partners (tenant_id, agency_name, m2m_client_id) VALUES ($1, $2, $3) RETURNING id",
            REAL,
            f"{TAG} real",
            CLIENT,
        )
        plans = {}
        for name, key in TOURS.items():
            plans[name] = await conn.fetchval(
                "INSERT INTO booking.trip_plans (source_system, source_id, sellable) VALUES ('cis', $1, false)"
                " RETURNING id",
                key,
            )
        quote = await conn.fetchval(
            "INSERT INTO booking.b2b_quotes (partner_id, m2m_client_id, proposal_ref, proposal_version, currency,"
            " fx_rate_per_usd, fx_as_of, fx_source, pricing_rule_valid_from, margin_applied, card_fee_pct,"
            " rounding, priced_on, total_b2b_price, price_hash, valid_until)"
            " VALUES ($1, $2, $3, 1, 'USD', 1, current_date, 'base', current_date, 0.15, 0.03,"
            " 'line_ceil_0.01', current_date, 10, $4, now() + interval '1 day') RETURNING id",
            partner,
            CLIENT,
            TAG,
            "c" * 64,
        )
        await conn.execute(
            "INSERT INTO booking.b2b_quote_lines (quote_id, line_no, line_ref, component_id, component_kind,"
            " service_date, pax_adult, pax_child, pax_infant, rooms, unit, availability, b2b_price, net_cost_usd,"
            " supplier_rate_ids, agency_discount_pct) VALUES ($1, 1, 'L1', $2, 'trip_plan', current_date, 2, 0, 0,"
            " '[]', 'per_line', 'available', 100, 80, '{}', 0)",
            quote,
            f"tp:{plans['real_quote']}",
        )


@pytest_asyncio.fixture
async def admin(migrated_admin_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    conn = await asyncpg.connect(migrated_admin_dsn)
    await _purge(conn)
    try:
        await _seed(conn)
        yield conn
    finally:
        await _purge(conn)
        await conn.close()


@pytest_asyncio.fixture
async def booking(admin: asyncpg.Connection, migrated_booking_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    conn = await asyncpg.connect(migrated_booking_dsn)
    try:
        yield conn
    finally:
        await conn.close()


async def _quick_add(booking: asyncpg.Connection, staff_key: str, name: str) -> dict[str, Any]:
    staff = Staff(staff_key, None, staff_key, "contracting", True, "reviewer")
    body = {
        "company_name": f"SYNTHETIC {TAG} {name}",
        "country_code": "VN",
        "contact_email": "ops@example.invalid",
        "currency": "USD",
        "payment_terms": {"basis": "prepayment", "due_days": 20},
    }
    async with booking.transaction():
        return await quick_add.quick_add(booking, staff, body)


async def _price(booking: asyncpg.Connection, ref: str, tour: str) -> bool:
    return await e2e_staff.is_synthetic_record(booking, ROUTE, {"supplier_ref": ref}, {"tour_key": tour})


async def test_the_makers_quick_add_dmc_is_its_synthetic_supply(booking: asyncpg.Connection) -> None:
    out = await _quick_add(booking, MAKER_KEY, "Heron DMC")
    supplier, contract = out["supplier"], out["contract"]
    assert supplier["status"] == "pending"
    for ref in (supplier["id"], supplier["code"], supplier["code"].lower()):
        assert await _price(booking, ref, TOURS["unused"]) is True, ref
        assert await _price(booking, ref, TOURS["unused"].upper()) is True, ref
        assert await _price(booking, ref, TOURS["real_quote"]) is False, ref  # a real agency quoted it
        assert await _price(booking, ref, str(uuid.uuid4())) is False, ref  # no such plan
        assert await _price(booking, ref, "HAN-1D-0381") is False, ref  # a SKU: not resolved by the guard
    # The cleanup (maker) and the approvals (checker) reach it through the A10e-3 supplier rule.
    for write, params in (
        (e2e_staff.SUPPLIER_DEACTIVATE, {"supplier_ref": supplier["code"]}),
        (e2e_staff.SUPPLIER_ACTIVATE, {"supplier_ref": supplier["id"]}),
        (e2e_staff.CONTRACT_STATUS, {"contract_id": contract["id"]}),
    ):
        assert await e2e_staff.is_synthetic_record(booking, write[1], params) is True, write


async def test_another_persons_marked_quick_add_dmc_is_real(booking: asyncpg.Connection) -> None:
    out = await _quick_add(booking, OTHER_KEY, "Egret DMC")
    supplier, contract = out["supplier"], out["contract"]
    assert await _price(booking, supplier["id"], TOURS["unused"]) is False
    assert await _price(booking, supplier["code"], TOURS["unused"]) is False
    off, status = e2e_staff.SUPPLIER_DEACTIVATE[1], e2e_staff.CONTRACT_STATUS[1]
    assert await e2e_staff.is_synthetic_record(booking, off, {"supplier_ref": supplier["id"]}) is False
    assert await e2e_staff.is_synthetic_record(booking, status, {"contract_id": contract["id"]}) is False
