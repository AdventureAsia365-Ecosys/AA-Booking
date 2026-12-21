"""AA-1457 (S318, root ADR 0006a A10e-12): the record checks of the E2E pricing maker's tour DMC / hotel choices and
agency overrides (:mod:`app.auth.e2e_staff_tours`) on real PostgreSQL, as role ``booking``.

A SYNTHETIC tour is priced only by the maker's marked synthetic supply (its DMC's package, or room types of its
synthetic hotel all of whose DMCs are synthetic), no real agency has used it and its chosen DMC is none or synthetic.
Refused: a tour nothing prices, a tour a real DMC's package or a hotel also linked to a real DMC prices (even next to a
synthetic package), a tour a real agency quoted, a tour whose chosen DMC is real, a key in another spelling, an unknown
key. The overrides also need a synthetic agency; a DMC choice a synthetic DMC; a night hotel a synthetic hotel with its
own room type. ``catalog.v_tenant_account_v1`` (CIS 357 + 401) is stood in by a plain table. All names are invented.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from typing import Any

import asyncpg
import pytest
import pytest_asyncio

from app.auth import e2e_staff
from tests.integration.supply import purge_supply

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

CIS_401_COLUMNS = (
    "tenant_id uuid, name text, account_status text, suspend_reason text, in_service boolean, kind text, "
    "is_pilot boolean, trade_book boolean, is_synthetic boolean"
)
DROP = "DROP TABLE IF EXISTS catalog.v_tenant_account_v1"
SYNTHETIC = uuid.UUID("00000000-0000-4000-8000-0000000a1457")
REAL = uuid.UUID("00000000-0000-4000-8000-0000000b1457")
MAKER_KEY, OTHER_KEY = "it-1457-maker", "it-1457-other"
TAG = "it-1457"
CLIENT = "aa1457client"
TOURS = {
    "own_package": "22222222-1457-4000-8000-000000000001",  # the maker's synthetic DMC's package
    "own_rooms": "22222222-1457-4000-8000-000000000002",  # a room type of the maker's synthetic hotel
    "own_chosen": "22222222-1457-4000-8000-000000000003",  # own package, the synthetic DMC chosen
    "unpriced": "22222222-1457-4000-8000-000000000004",
    "real_package": "22222222-1457-4000-8000-000000000005",
    "mixed_hotel": "22222222-1457-4000-8000-000000000006",  # a hotel also linked to a real DMC
    "both_packages": "22222222-1457-4000-8000-000000000007",  # own package next to a real DMC's package
    "real_quote": "22222222-1457-4000-8000-000000000008",  # own package, a real agency quoted it
    "real_chosen": "22222222-1457-4000-8000-000000000009",  # own package, a real DMC chosen
}
SERVICE_SQL = (
    "INSERT INTO booking.services (supplier_id, service_type, title, unit, source_system, source_id)"
    " VALUES ($1::uuid, 'package', $2, 'person', 'cis', $3) RETURNING id::text"
)
DMCS, HOTELS, NIGHT = e2e_staff.TOUR_DMCS[1], e2e_staff.TOUR_HOTELS[1], e2e_staff.TOUR_NIGHT_HOTEL[1]
PARTNER_DMC, PARTNER_HOTEL = e2e_staff.PARTNER_DMC_DISPLAY[1], e2e_staff.PARTNER_HOTEL_DISPLAY[1]


async def _purge(conn: asyncpg.Connection) -> None:
    await purge_supply(conn)  # rates, plan components, room types, hotels, services
    async with conn.transaction():
        await conn.execute("SET LOCAL ROLE bk_owner")
        ours = f"(SELECT id FROM booking.suppliers WHERE company_name LIKE '%{TAG} %')"  # noqa: S608
        await conn.execute(f"DELETE FROM booking.hotel_supplier_links WHERE supplier_id IN {ours}")  # noqa: S608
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


async def _hotel(conn: asyncpg.Connection, supplier: str, name: str) -> dict[str, str]:
    hotel = await conn.fetchval(
        "INSERT INTO booking.hotels (supplier_id, name) VALUES ($1::uuid, $2) RETURNING id::text", supplier, name
    )
    room = await conn.fetchval(
        "INSERT INTO booking.hotel_room_types (hotel_id, name) VALUES ($1::uuid, 'Double') RETURNING id::text", hotel
    )
    return {"hotel": hotel, "room": room}


async def _quote(conn: asyncpg.Connection, partner: str, plan: Any) -> None:
    quote = await conn.fetchval(
        "INSERT INTO booking.b2b_quotes (partner_id, m2m_client_id, proposal_ref, proposal_version, currency,"
        " fx_rate_per_usd, fx_as_of, fx_source, pricing_rule_valid_from, margin_applied, card_fee_pct,"
        " rounding, priced_on, total_b2b_price, price_hash, valid_until)"
        " VALUES ($1::uuid, $2, $3, 1, 'USD', 1, current_date, 'base', current_date, 0.15, 0.03,"
        " 'line_ceil_0.01', current_date, 10, $4, now() + interval '1 day') RETURNING id",
        partner,
        CLIENT,
        TAG,
        "d" * 64,
    )
    await conn.execute(
        "INSERT INTO booking.b2b_quote_lines (quote_id, line_no, line_ref, component_id, component_kind,"
        " service_date, pax_adult, pax_child, pax_infant, rooms, unit, availability, b2b_price, net_cost_usd,"
        " supplier_rate_ids, agency_discount_pct) VALUES ($1, 1, 'L1', $2, 'trip_plan', current_date, 2, 0, 0,"
        " '[]', 'per_line', 'available', 100, 80, '{}', 0)",
        quote,
        f"tp:{plan}",
    )


async def _seed(conn: asyncpg.Connection) -> dict[str, Any]:
    await conn.execute(DROP)
    await conn.execute(f"CREATE TABLE catalog.v_tenant_account_v1 ({CIS_401_COLUMNS})")
    await conn.execute("GRANT SELECT ON catalog.v_tenant_account_v1 TO booking")
    for tid, synthetic in ((SYNTHETIC, True), (REAL, False)):
        await conn.execute(
            "INSERT INTO catalog.v_tenant_account_v1 VALUES ($1, 'Quillmoor Journeys', 'active', NULL, true,"
            " 'agency', false, true, $2)",
            tid,
            synthetic,
        )
    out: dict[str, Any] = {}
    async with conn.transaction():
        await conn.execute("SET LOCAL ROLE bk_owner")
        for key, email in ((MAKER_KEY, e2e_staff.E2E_PRICING_MAKER_EMAIL), (OTHER_KEY, "ines@adventure.asia")):
            await conn.execute(
                "INSERT INTO booking.staff_users (cis_user_id, role, active, name, email)"
                " VALUES ($1, 'contracting', true, $1, $2)",
                key,
                email,
            )
        for case, name, creator in (
            ("dmc", f"SYNTHETIC {TAG} Kestrel DMC", MAKER_KEY),
            ("real_dmc", f"{TAG} Bramble DMC", OTHER_KEY),
        ):
            out[case] = await conn.fetchval(
                "INSERT INTO booking.suppliers (company_name, categories, country_code, created_by, updated_by)"
                " VALUES ($1, ARRAY['dmc', 'hotel'], 'VN', $2, $2) RETURNING id::text",
                name,
                creator,
            )
        out["lodge"] = await _hotel(conn, out["dmc"], "SYNTHETIC Kestrel lodge")
        out["mixed"] = await _hotel(conn, out["dmc"], "SYNTHETIC Kestrel annex")
        await conn.execute(
            "INSERT INTO booking.hotel_supplier_links (hotel_id, supplier_id, status, created_by)"
            " VALUES ($1::uuid, $2::uuid, 'inactive', $3)",
            out["mixed"]["hotel"],
            out["real_dmc"],
            MAKER_KEY,
        )
        out["real_hotel"] = await _hotel(conn, out["real_dmc"], "Saltmarsh Inn")
        for label, tid in (("synthetic", SYNTHETIC), ("real", REAL)):
            out[f"partner_{label}"] = await conn.fetchval(
                "INSERT INTO booking.b2b_partners (tenant_id, agency_name, status, billing_currency, m2m_client_id)"
                " VALUES ($1, $2, 'active', 'USD', $3) RETURNING id::text",
                tid,
                f"{TAG} {label}",
                CLIENT,
            )
        plans = {}
        for name, key in TOURS.items():
            plans[name] = await conn.fetchval(
                "INSERT INTO booking.trip_plans (source_system, source_id, sellable) VALUES ('cis', $1, false)"
                " RETURNING id",
                key,
            )
        for name in ("own_package", "own_chosen", "both_packages", "real_quote", "real_chosen"):
            await conn.fetchval(SERVICE_SQL, out["dmc"], f"Invented package {name}", TOURS[name].upper())
        for name in ("real_package", "both_packages"):
            await conn.fetchval(SERVICE_SQL, out["real_dmc"], f"Invented package {name}", TOURS[name])
        for name, hotel in (("own_rooms", "lodge"), ("mixed_hotel", "mixed")):
            await conn.execute(
                "INSERT INTO booking.trip_plan_components (trip_plan_id, day_no, hotel_room_type_id)"
                " VALUES ($1, 1, $2::uuid)",
                plans[name],
                out[hotel]["room"],
            )
        for name, dmc in (("own_chosen", "dmc"), ("real_chosen", "real_dmc")):
            await conn.execute(
                "UPDATE booking.trip_plans SET supplier_id = $2::uuid WHERE id = $1", plans[name], out[dmc]
            )
        await _quote(conn, out["partner_real"], plans["real_quote"])
    return out


@pytest_asyncio.fixture
async def seeded(migrated_admin_dsn: str, migrated_booking_dsn: str) -> AsyncIterator[tuple[Any, dict[str, Any]]]:
    admin = await asyncpg.connect(migrated_admin_dsn)
    await _purge(admin)
    try:
        out = await _seed(admin)
        booking = await asyncpg.connect(migrated_booking_dsn)
        try:
            yield booking, out
        finally:
            await booking.close()
    finally:
        await _purge(admin)
        await admin.close()


async def _check(booking: asyncpg.Connection, route: str, params: dict[str, Any], body: Any) -> bool:
    return await e2e_staff.is_synthetic_record(booking, route, params, body)


async def test_only_a_tour_priced_by_the_makers_synthetic_supply_is_synthetic(seeded: Any) -> None:
    booking, _ = seeded
    expected = {
        "own_package": True,
        "own_rooms": True,
        "own_chosen": True,
        "unpriced": False,
        "real_package": False,
        "mixed_hotel": False,
        "both_packages": False,
        "real_quote": False,
        "real_chosen": False,
    }
    for name, ok in expected.items():
        tour = TOURS[name]
        assert await _check(booking, HOTELS, {"source_id": tour}, {"hotel_display": "aa"}) is ok, name
        assert await _check(booking, DMCS, {"source_id": tour}, {"dmc_display": "all"}) is ok, name
    for spelling in (TOURS["own_package"].replace("-", ""), str(uuid.uuid4()), "HAN-1D-1457"):
        assert await _check(booking, HOTELS, {"source_id": spelling}, {"hotel_display": "aa"}) is False, spelling


async def test_a_dmc_choice_needs_the_makers_synthetic_dmc(seeded: Any) -> None:
    booking, out = seeded
    params = {"source_id": TOURS["own_package"]}
    assert await _check(booking, DMCS, params, {"dmc_display": "one", "supplier_id": out["dmc"]}) is True
    assert await _check(booking, DMCS, params, {"dmc_display": "one", "supplier_id": out["real_dmc"]}) is False
    assert await _check(booking, DMCS, params, {"dmc_display": "one", "supplier_id": "not-a-uuid"}) is False


async def test_a_night_hotel_needs_a_synthetic_hotel_and_its_own_room_type(seeded: Any) -> None:
    booking, out = seeded
    params = {"source_id": TOURS["own_rooms"], "night_no": "1"}
    lodge, mixed, real = out["lodge"], out["mixed"], out["real_hotel"]
    assert await _check(booking, NIGHT, params, {"hotel_id": lodge["hotel"], "room_type_id": lodge["room"]}) is True
    for hotel, room in (
        (mixed["hotel"], mixed["room"]),  # also linked to a real DMC
        (real["hotel"], real["room"]),
        (lodge["hotel"], mixed["room"]),  # another hotel's room type
    ):
        assert await _check(booking, NIGHT, params, {"hotel_id": hotel, "room_type_id": room}) is False
    off = {"source_id": TOURS["mixed_hotel"], "night_no": "1"}
    assert await _check(booking, NIGHT, off, {"hotel_id": lodge["hotel"], "room_type_id": lodge["room"]}) is False


async def test_an_override_needs_a_synthetic_agency_and_a_synthetic_tour(seeded: Any) -> None:
    booking, out = seeded
    tour, real_tour = TOURS["own_package"], TOURS["real_package"]
    ok_hotel = {"partner_id": out["partner_synthetic"], "source_id": tour, "hotel_display": "both"}
    assert await _check(booking, PARTNER_HOTEL, {}, ok_hotel) is True
    assert await _check(booking, PARTNER_HOTEL, {}, {**ok_hotel, "partner_id": out["partner_real"]}) is False
    assert await _check(booking, PARTNER_HOTEL, {}, {**ok_hotel, "source_id": real_tour}) is False
    assert await _check(booking, PARTNER_HOTEL, {}, {**ok_hotel, "partner_id": str(uuid.uuid4())}) is False
    ok_dmc = {
        "partner_id": out["partner_synthetic"],
        "source_id": tour,
        "dmc_display": "one",
        "supplier_id": out["dmc"],
    }
    assert await _check(booking, PARTNER_DMC, {}, ok_dmc) is True
    assert await _check(booking, PARTNER_DMC, {}, {**ok_dmc, "supplier_id": out["real_dmc"]}) is False
    assert await _check(booking, PARTNER_DMC, {}, {**ok_dmc, "partner_id": out["partner_real"]}) is False
