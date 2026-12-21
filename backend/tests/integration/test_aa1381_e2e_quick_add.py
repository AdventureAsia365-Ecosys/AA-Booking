"""AA-1381 (S307, root ADR 0006a A10e-9): the record check of the E2E pricing maker's one-tour package price and the
cleanup / approval reach of its Quick add DMC (:mod:`app.auth.e2e_staff`, :mod:`app.auth.e2e_staff_supply`) on real
PostgreSQL, as role ``booking``.

A DMC made through the real Quick add service by the E2E pricing maker (marked name, ``example.invalid`` e-mail) is
the maker's synthetic supply: its package price on a trip plan no real agency used, its deactivate (cleanup), its
activation (checker) and its open package draft's status change (checker) all pass the guard. The package price is
refused on a plan a real agency quoted, on an unknown plan, on a CIS SKU, on the same kind of DMC that another
person quick-added, and on a plan another supplier prices today (a real DMC's package component, or a non-package
component). The checker's publish of the maker's draft is refused when a tour its package rates relink is priced by a
real DMC (a link made after the save, or a package grid import); the cleanup's expire is not.
``catalog.v_tenant_account_v1`` (CIS 357 + 401) is stood in by a plain table. All names are invented.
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
from tests.integration.rehearsal import put_in_set
from tests.integration.supply import purge_supply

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
TOURS = {
    "unused": "11111111-1381-4000-8000-000000000001",
    "real_quote": "11111111-1381-4000-8000-000000000002",
    "real_dmc": "11111111-1381-4000-8000-000000000003",  # a real DMC's package is the tour's price source
    "activity": "11111111-1381-4000-8000-000000000004",  # a non-package component (an activity)
    "own": "11111111-1381-4000-8000-000000000005",  # the maker's synthetic DMC's package is linked already
}
ROUTE = e2e_staff.PACKAGE_PRICE[1]
STATUS = e2e_staff.CONTRACT_STATUS[1]
SERVICE_SQL = (
    "INSERT INTO booking.services (supplier_id, service_type, title, unit, source_system, source_id)"
    " VALUES ($1::uuid, $2, $3, 'person', $4, $5) RETURNING id::text"
)


async def _purge(conn: asyncpg.Connection) -> None:
    await purge_supply(conn)  # rates, plan components and services (this module's packages and activity)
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
    await put_in_set(conn)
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
    # A10e-13 (AA-1471): nothing prices this plan, so the maker reaches it only in the pilot rehearsal set.
    await put_in_set(conn, [TOURS["unused"]])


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


async def _service(admin: asyncpg.Connection, supplier: str, tour: str, kind: str = "package") -> str:
    async with admin.transaction():
        await admin.execute("SET LOCAL ROLE bk_owner")
        source = ("cis", tour) if kind == "package" else (None, None)
        return await admin.fetchval(SERVICE_SQL, supplier, kind, f"Invented {kind} {tour[-4:]}", *source)


async def _component(admin: asyncpg.Connection, tour: str, service: str) -> None:
    async with admin.transaction():
        await admin.execute("SET LOCAL ROLE bk_owner")
        await admin.execute(
            "INSERT INTO booking.trip_plan_components (trip_plan_id, day_no, service_id)"
            " SELECT id, 1, $2::uuid FROM booking.trip_plans WHERE source_system = 'cis' AND source_id = $1",
            tour,
            service,
        )


async def _rate(admin: asyncpg.Connection, contract: str, service: str) -> None:
    async with admin.transaction():
        await admin.execute("SET LOCAL ROLE bk_owner")
        await admin.execute(
            "INSERT INTO booking.supplier_rates (supplier_contract_id, service_id, valid_from, unit, net_amount,"
            " currency, created_by) VALUES ($1::uuid, $2::uuid, current_date, 'person', 100, 'USD', $3)",
            contract,
            service,
            MAKER_KEY,
        )


async def _priced_elsewhere(admin: asyncpg.Connection, booking: asyncpg.Connection) -> tuple[str, str]:
    """A real DMC (another person's Quick add) prices ``real_dmc``, an activity sits on ``activity`` and the maker's
    own synthetic DMC's package is linked to ``own``. Returns the maker's DMC id and its open draft contract id."""
    real = (await _quick_add(booking, OTHER_KEY, "Egret DMC"))["supplier"]["id"]
    mine = await _quick_add(booking, MAKER_KEY, "Heron DMC")
    mine_id = mine["supplier"]["id"]
    await _component(admin, TOURS["real_dmc"], await _service(admin, real, TOURS["real_dmc"]))
    await _component(admin, TOURS["activity"], await _service(admin, mine_id, TOURS["activity"], "activity"))
    await _component(admin, TOURS["own"], await _service(admin, mine_id, TOURS["own"]))
    return mine_id, mine["contract"]["id"]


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


async def test_a_plan_another_supplier_prices_is_refused(
    admin: asyncpg.Connection, booking: asyncpg.Connection
) -> None:
    # The publish would delete the real DMC's package component and reprice the tour from the synthetic DMC.
    supplier, _ = await _priced_elsewhere(admin, booking)
    assert await _price(booking, supplier, TOURS["unused"]) is True
    assert await _price(booking, supplier, TOURS["own"]) is True  # its own package again
    assert await _price(booking, supplier, TOURS["real_dmc"]) is False
    assert await _price(booking, supplier, TOURS["real_dmc"].upper()) is False
    assert await _price(booking, supplier, TOURS["activity"]) is False
    for spelling in ("{" + TOURS["unused"] + "}", TOURS["unused"].replace("-", ""), "urn:uuid:" + TOURS["unused"]):
        assert await _price(booking, supplier, spelling) is False, spelling


async def test_the_publish_checks_the_tours_its_package_rates_relink(
    admin: asyncpg.Connection, booking: asyncpg.Connection
) -> None:
    supplier, contract = await _priced_elsewhere(admin, booking)
    publish, expire = {"status": "published"}, {"status": "expired"}
    params = {"contract_id": contract}
    own = await admin.fetchval("SELECT id::text FROM booking.services WHERE source_id = $1", TOURS["own"])
    for service in (await _service(admin, supplier, TOURS["unused"]), own):
        await _rate(admin, contract, service)
    assert await e2e_staff.is_synthetic_record(booking, STATUS, params, publish) is True
    # A package rate on a tour a real DMC prices (a grid import, or a real link made after the save): no publish.
    await _rate(admin, contract, await _service(admin, supplier, TOURS["real_dmc"]))
    assert await e2e_staff.is_synthetic_record(booking, STATUS, params, publish) is False
    assert await e2e_staff.is_synthetic_record(booking, STATUS, params, expire) is True  # the cleanup still ends it


async def test_the_publish_refuses_a_tour_a_real_agency_used(
    admin: asyncpg.Connection, booking: asyncpg.Connection
) -> None:
    supplier, contract = await _priced_elsewhere(admin, booking)
    await _rate(admin, contract, await _service(admin, supplier, TOURS["real_quote"]))
    assert (
        await e2e_staff.is_synthetic_record(booking, STATUS, {"contract_id": contract}, {"status": "published"})
        is False
    )
