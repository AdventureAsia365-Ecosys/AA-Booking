"""AA-1448 (bk-104) end to end on a real PostgreSQL (role ``booking``): a tour priced by its components (night 1 at
the DMC's hotel), AA assigning an independent hotel to that night, and AA choosing which hotels agencies see.

- The fit check refuses (422, the reason): a hotel at another destination, a hotel of another class, a night past
  the itinerary, and a night whose DMC price lists no hotel of its own (no separate hotel part to take out); a sales
  user cannot assign (403).
- A valid assignment changes nothing while the tour shows the DMC hotels (default): no option, the DMC hotel prices.
- "both": two opaque options, the DMC hotels first; the AA option prices night 1 with the AA hotel's room rate (the
  DMC hotel part taken out), the default still with the DMC hotel; no hotel or supplier identity on the agency API.
- An amendment of the AA option's quote keeps the AA hotel after AA unassigns the night (the line's own record).
- An agency override "dmc" hides the AA option from that agency only (its ref is 422 ``invalid``).
- "aa": the tariff rows carry the AA option, with no RRP (the matrix RRP is the DMC hotels').
- Every change is audited; the staff view flags a night that left the itinerary (AA-1455) and the trip plan sync
  drops it.

Reuses the bk-020 fixtures (a one-day tour: a DMC room and a transfer). All names and places are invented."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from decimal import Decimal
from typing import Any

import asyncpg
import httpx
import pytest
import pytest_asyncio

from app.b2b import booking_amend, hotel_choice, quotes
from app.catalog import liveness, trip_plan_sync
from tests.integration.test_bk020_b2b import (  # noqa: F401 — fixtures used by name
    ADMIN,
    CHECKER,
    DAY1,
    DAY1_DATE,
    MAKER,
    PUBLISH,
    SALES,
    SOURCE_ID,
    VALID_FROM,
    VALID_TO,
    _insert,
    _m2m,
    _ok,
    _staff,
    admin,
    client,
    plan,
)
from tests.staff_tokens import LocalCis, LocalM2M

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

Client = tuple[httpx.AsyncClient, LocalCis, LocalM2M, Any]
LAKE = "d1000000-0000-4000-8000-000000001448"  # the night's destination
HILLS = "d2000000-0000-4000-8000-000000001448"
OTHER_TENANT = "e2000000-0000-4000-8000-000000011448"
ROUTE_COLUMNS = "tour_id uuid, day_index integer, overnight_place text, overnight_destination_id uuid"


async def _hotel(conn: asyncpg.Connection, supplier: str, name: str, star: int, place: str) -> tuple[str, str]:
    hotel = await _insert(conn, "hotels", supplier_id=supplier, name=name, star_rating=star,
                          destination_id=uuid.UUID(place), created_by=MAKER)  # fmt: skip
    room = await _insert(conn, "hotel_room_types", hotel_id=hotel, name="Garden Twin", max_occupancy=2,
                         created_by=MAKER)  # fmt: skip
    return hotel, room


@pytest_asyncio.fixture
async def hotels(
    client: Client,  # noqa: F811
    admin: asyncpg.Connection,  # noqa: F811
    plan: dict[str, str],  # noqa: F811
) -> AsyncIterator[dict[str, Any]]:
    """A three-day tour (nights 1 and 2) whose night 1 sleeps at LAKE; the DMC hotel (4 stars, LAKE) prices night 1.
    Independent hotels of an invented hotel company: one that fits (4 stars, LAKE, 1,500,000 VND a night), one at
    HILLS and one of 3 stars. A second agency."""
    await admin.execute("UPDATE catalog.v_tour SET duration_days = 3 WHERE source_id = $1", SOURCE_ID)
    await admin.execute(  # night 2 needs no hotel (the can-operate check), so it has no DMC hotel part either
        "UPDATE booking.trip_plans SET no_hotel_nights = '{2}',"
        " no_hotel_nights_reason = 'Invented: night two is spent on a sleeper train' WHERE id = $1::uuid",
        plan["plan"],
    )
    dmc_hotel = await admin.fetchval(
        "SELECT hotel_id::text FROM booking.hotel_room_types WHERE id = $1::uuid", plan["room"]
    )
    await admin.execute(
        "UPDATE booking.hotels SET star_rating = 4, destination_id = $2::uuid WHERE id = $1::uuid", dmc_hotel, LAKE
    )
    company = await _insert(admin, "suppliers", company_name="Pearl Lake Stays", categories=["hotel"],
                            country_code="VN", created_by=MAKER)  # fmt: skip
    fits = await _hotel(admin, company, "Pearl Lake Inn", 4, LAKE)
    far = await _hotel(admin, company, "Misty Hills Lodge", 4, HILLS)
    lower = await _hotel(admin, company, "Lakeside Hostel", 3, LAKE)
    contract = await _insert(admin, "supplier_contracts", supplier_id=company, title="Contract 1448",
                             valid_from=VALID_FROM, valid_to=VALID_TO, currency="VND", created_by=MAKER)  # fmt: skip
    await _insert(admin, "supplier_rates", supplier_contract_id=contract, valid_from=VALID_FROM, valid_to=VALID_TO,
                  hotel_room_type_id=fits[1], unit="room_night", net_amount=1_500_000, currency="VND",
                  created_by=MAKER)  # fmt: skip
    await admin.execute(PUBLISH, contract, CHECKER)
    tour_id = await admin.fetchval("SELECT tour_id::text FROM catalog.v_tour WHERE source_id = $1", SOURCE_ID)
    await admin.execute("DROP TABLE IF EXISTS catalog.v_tour_day_route")
    await admin.execute(f"CREATE TABLE catalog.v_tour_day_route ({ROUTE_COLUMNS})")
    await admin.execute("GRANT SELECT ON catalog.v_tour_day_route TO booking")
    await admin.execute(
        "INSERT INTO catalog.v_tour_day_route VALUES ($1::uuid, 1, 'Pearl Lake', $2::uuid),"
        " ($1::uuid, 2, 'Pearl Lake', $2::uuid)",
        tour_id,
        LAKE,
    )
    liveness.reset_cache()
    other = await _insert(admin, "b2b_partners", tenant_id=OTHER_TENANT, agency_name="Agency 1448",
                          m2m_client_id="it1448otherclient")  # fmt: skip
    try:
        yield {**plan, "fits": fits, "far": far, "lower": lower, "other": other, "tour_id": tour_id}
    finally:
        await admin.execute("DROP TABLE IF EXISTS catalog.v_tour_day_route")
        liveness.reset_cache()
        async with admin.transaction():
            await admin.execute("SET LOCAL ROLE bk_owner")
            await admin.execute("DELETE FROM booking.partner_hotel_display")
            await admin.execute("DELETE FROM booking.trip_plan_hotel_assignments")
            for table in ("trip_plan_price_history", "trip_plan_prices"):  # the recompute's rows (step 5)
                await admin.execute(f"DELETE FROM booking.{table} WHERE trip_plan_id = $1::uuid", plan["plan"])  # noqa: S608
            await admin.execute(
                "DELETE FROM booking.audit_logs WHERE action LIKE 'partner_hotel_display.%'"
                " OR action LIKE 'trip_plan.hotel_%'"
            )


def _line(plan_id: str, ref: str | None) -> dict[str, Any]:
    line: dict[str, Any] = {"line_ref": "tour", "component_id": f"tp:{plan_id}", "service_date": DAY1,
                            "pax": {"adult": 2}}  # fmt: skip
    if ref is not None:
        line["price_option_ref"] = ref
    return line


async def _quote(c: httpx.AsyncClient, m2m: LocalM2M, ref: str, plan_id: str, option: str | None) -> httpx.Response:
    body = {"proposal_ref": ref, "proposal_version": 1, "currency": "USD", "lines": [_line(plan_id, option)]}
    return await c.post("/b2b/v1/quotes", json=body, headers=_m2m(m2m))


async def _room_night(c: httpx.AsyncClient, m2m: LocalM2M, conn: asyncpg.Connection, ref: str, plan_id: str,
                      option: str | None) -> tuple[str, Decimal, Decimal]:  # fmt: skip
    """(the room type of night 1, its net, the line's agency price) of a quote."""
    quote = await _ok(await _quote(c, m2m, ref, plan_id, option), 201)
    (line,) = quote["lines"]
    named = [k for k in line if k != "supplier_request" and ("hotel" in k or "supplier" in k or "dmc" in k)]
    assert not named, line  # never a hotel or supplier identity
    room = await conn.fetchrow(
        "SELECT hotel_room_type_id::text AS room, net_amount FROM booking.b2b_quote_line_parts"
        " WHERE quote_id = $1::uuid AND hotel_room_type_id IS NOT NULL",
        quote["quote_id"],
    )
    return room["room"], room["net_amount"], Decimal(line["b2b_price"]["amount"])


async def _options(c: httpx.AsyncClient, m2m: LocalM2M) -> list[dict[str, Any]] | None:
    page = await _ok(await c.get("/b2b/v1/products", headers=_m2m(m2m)))
    (item,) = [i for i in page["items"] if i["tour"]["source_id"] == SOURCE_ID]
    return item.get("price_options")


async def _amended_room(conn_admin: asyncpg.Connection, db: Any, hotels: dict[str, Any], ref: str,
                        expected: str) -> None:  # fmt: skip
    """Prices an amendment (party of three) of the quote ``ref`` (quoted once) the way app.b2b.booking_amend does, in a
    rolled-back transaction, and checks night 1's room type."""
    (quote_id,) = [r["id"] for r in await conn_admin.fetch(
        "SELECT id::text AS id FROM booking.b2b_quotes WHERE proposal_ref = $1", ref
    )]  # fmt: skip
    client_id = await conn_admin.fetchval(
        "SELECT m2m_client_id FROM booking.b2b_partners WHERE id = $1::uuid", hotels["partner"]
    )
    async with (await db.pool()).acquire() as conn:
        lines = await conn.fetch(booking_amend.QUOTE_LINES_SQL, quote_id)
        assert [list(r["aa_hotel_nights"]) for r in lines] == [[f"1:{expected}"]]
        wanted = booking_amend.plan(lines, old_start=DAY1_DATE, new_start=None, party=booking_amend.Party(3, 0, 0))
        tx = conn.transaction()
        await tx.start()
        try:
            stored = await quotes.quote_in(conn, partner_id=hotels["partner"], client_id=client_id,
                                           proposal_ref=f"{ref}-AM", proposal_version=1, currency="USD",
                                           lines=wanted.lines)  # fmt: skip
            room = await conn.fetchval(
                "SELECT hotel_room_type_id::text FROM booking.b2b_quote_line_parts"
                " WHERE quote_id = $1::uuid AND hotel_room_type_id IS NOT NULL ORDER BY part_no LIMIT 1",
                stored.quote_id,
            )
        finally:
            await tx.rollback()
    assert room == expected


def _refused(response: httpx.Response, error: str) -> None:
    assert response.status_code == 422, response.text
    body = response.json()
    assert body.get("error", body.get("detail")) == error, response.text  # the agency API: error; staff: detail


async def test_aa_assigns_an_independent_hotel_and_chooses_what_agencies_see(
    client: Client,  # noqa: F811
    admin: asyncpg.Connection,  # noqa: F811
    hotels: dict[str, Any],
) -> None:
    c, cis, m2m, db = client
    plan_id = hotels["plan"]
    staff = _staff(cis, ADMIN)
    night = f"/pricing/tour-hotels/{SOURCE_ID}/nights"
    body = {"hotel_id": hotels["fits"][0], "room_type_id": hotels["fits"][1], "note": "Invented: a lakeside room"}

    # 1. The fit check: another destination, another class, past the itinerary, no separate DMC hotel part.
    far = {"hotel_id": hotels["far"][0], "room_type_id": hotels["far"][1]}
    _refused(await c.put(f"{night}/1", json=far, headers=staff), "hotel_not_at_night_destination")
    lower = {"hotel_id": hotels["lower"][0], "room_type_id": hotels["lower"][1]}
    _refused(await c.put(f"{night}/1", json=lower, headers=staff), "hotel_class_mismatch")
    _refused(await c.put(f"{night}/3", json=body, headers=staff), "night_not_in_itinerary")
    _refused(await c.put(f"{night}/2", json=body, headers=staff), "hotel_part_not_separate")
    mixed = {"hotel_id": hotels["fits"][0], "room_type_id": hotels["far"][1]}
    _refused(await c.put(f"{night}/1", json=mixed, headers=staff), "inactive")
    assert (await c.put(f"{night}/1", json=body, headers=_staff(cis, SALES))).status_code == 403

    # 2. A valid assignment; the tour still shows the DMC hotels: no option, night 1 at the DMC hotel.
    view = await _ok(await c.put(f"{night}/1", json=body, headers=staff))
    (assigned,) = view["nights"]
    assert (assigned["night_no"], assigned["hotel_id"], assigned["prices"]) == (1, hotels["fits"][0], True)
    assert assigned["replaces"]["room_type_id"] == hotels["room"]
    assert not await _options(c, m2m)
    assert (await _room_night(c, m2m, admin, "AA1448-1", plan_id, None))[:2] == (hotels["room"], Decimal("1000000"))

    # 3. Both: the DMC hotels first (default), then the AA hotels; the AA option swaps night 1's hotel part.
    await _ok(await c.put(f"/pricing/tour-hotels/{SOURCE_ID}", json={"hotel_display": "both"}, headers=staff))
    dmc_ref = hotel_choice.option_ref(plan_id, hotel_choice.DMC_HOTELS)
    aa_ref = hotel_choice.option_ref(plan_id, hotel_choice.AA_HOTELS)
    assert await _options(c, m2m) == [{"price_option_ref": dmc_ref, "default": True},
                                      {"price_option_ref": aa_ref, "default": False}]  # fmt: skip
    dmc_room, dmc_net, dmc_price = await _room_night(c, m2m, admin, "AA1448-2", plan_id, None)
    aa_room, aa_net, aa_price = await _room_night(c, m2m, admin, "AA1448-3", plan_id, aa_ref)
    assert (dmc_room, dmc_net) == (hotels["room"], Decimal("1000000"))
    assert (aa_room, aa_net) == (hotels["fits"][1], Decimal("1500000"))
    assert aa_price > dmc_price  # the same margin rules on a dearer hotel night

    # 3b. AA takes the hotel off night 1 after the agency quoted the AA option: an amendment of that quote (a new
    # party) still prices night 1 at the AA hotel (the quote line's own record), never at the DMC hotel.
    await _ok(await c.delete(f"{night}/1", headers=staff))
    await _amended_room(admin, db, hotels, "AA1448-3", aa_room)
    await _ok(await c.put(f"{night}/1", json=body, headers=staff))

    # 4. This agency's override "dmc": the AA option is hidden from it (422 like an unknown ref); not from others.
    mine = {"partner_id": hotels["partner"], "source_id": SOURCE_ID, "hotel_display": "dmc"}
    saved = await _ok(await c.put("/pricing/partner-hotel-display", json=mine, headers=staff))
    assert not await _options(c, m2m)
    _refused(await _quote(c, m2m, "AA1448-4", plan_id, aa_ref), "invalid")
    listed = await _ok(await c.get("/pricing/partner-hotel-display", params={"partner_id": hotels["partner"]},
                                   headers=staff))  # fmt: skip
    assert [(i["source_id"], i["hotel_display"]) for i in listed["items"]] == [(SOURCE_ID, "dmc")]
    await _ok(await c.delete(f"/pricing/partner-hotel-display/{saved['id']}", headers=staff))

    # 5. AA hotels only: one option, the default; the tariff rows carry it and no RRP.
    await _ok(await c.put(f"/pricing/tour-hotels/{SOURCE_ID}", json={"hotel_display": "aa"}, headers=staff))
    assert await _options(c, m2m) == [{"price_option_ref": aa_ref, "default": True}]
    assert (await _room_night(c, m2m, admin, "AA1448-5", plan_id, None))[0] == hotels["fits"][1]
    await _ok(await c.post(f"/catalog/trip-plans/{SOURCE_ID}/prices/recompute", headers=_staff(cis, MAKER)))
    tariff = await _ok(await c.get("/b2b/v1/tariff", headers=_m2m(m2m)))
    rows = [i for i in tariff["items"] if i["tour"]["source_id"] == SOURCE_ID]
    assert rows and {i["price_option_ref"] for i in rows} == {aa_ref}
    assert all(i["rrp_per_person"] is None for i in rows)

    # 6. Audited before / after.
    actions = {r["action"] for r in await admin.fetch("SELECT action FROM booking.audit_logs")}
    assert {"trip_plan.hotel_assigned", "trip_plan.hotel_display_set", "partner_hotel_display.set",
            "partner_hotel_display.removed"} <= actions  # fmt: skip

    # 7. The itinerary shrinks to one day: the sync drops the night, audited; the tour prices with its DMC hotel.
    # AA-1455: before the sync runs, the staff view flags the night that left the itinerary (the Hotels panel).
    kept = await _ok(await c.get(f"/pricing/tour-hotels/{SOURCE_ID}", headers=staff))
    assert kept["itinerary_checked"] and [n["off_itinerary"] for n in kept["nights"]] == [None]
    await admin.execute("UPDATE catalog.v_tour SET duration_days = 1 WHERE source_id = $1", SOURCE_ID)
    flagged = await _ok(await c.get(f"/pricing/tour-hotels/{SOURCE_ID}", headers=staff))
    assert [n["off_itinerary"] for n in flagged["nights"]] == ["night_after_the_last_day"]
    out = await trip_plan_sync.run(await db.pool())
    assert out["hotels"] == {"checked": 1, "dropped": 1, "route": True} and out["outcome"] == "ok"
    assert await admin.fetchval("SELECT count(*) FROM booking.trip_plan_hotel_assignments") == 0
    dropped = await admin.fetchval(
        "SELECT after->>'reason' FROM booking.audit_logs WHERE action = 'trip_plan.hotel_assignment_dropped'"
    )
    assert dropped == "night_after_the_last_day"
    assert not await _options(c, m2m)


async def test_a_package_priced_tour_has_no_separate_hotel_part(
    client: Client,  # noqa: F811
    admin: asyncpg.Connection,  # noqa: F811
    hotels: dict[str, Any],
) -> None:
    """The DMC prices the tour as one package (no breakdown): the swap is refused with that reason."""
    c, cis, _, _ = client
    dmc = await admin.fetchval("SELECT supplier_id::text FROM booking.hotels WHERE id = $1::uuid", hotels["far"][0])
    package = await _insert(admin, "services", supplier_id=dmc, service_type="package", title="Pearl Lake package",
                            unit="person", source_system="cis", source_id=SOURCE_ID, created_by=MAKER)  # fmt: skip
    await admin.execute(
        "INSERT INTO booking.trip_plan_components (trip_plan_id, day_no, service_id) VALUES ($1::uuid, 1, $2::uuid)",
        hotels["plan"],
        package,
    )
    contract = await _insert(admin, "supplier_contracts", supplier_id=dmc, title="Package 1448",
                             valid_from=VALID_FROM, valid_to=VALID_TO, currency="VND", created_by=MAKER)  # fmt: skip
    await _insert(admin, "supplier_rates", supplier_contract_id=contract, valid_from=VALID_FROM, valid_to=VALID_TO,
                  service_id=package, unit="person", net_amount=3_000_000, currency="VND",
                  created_by=MAKER)  # fmt: skip
    await admin.execute(PUBLISH, contract, CHECKER)
    body = {"hotel_id": hotels["fits"][0], "room_type_id": hotels["fits"][1]}
    refused = await c.put(f"/pricing/tour-hotels/{SOURCE_ID}/nights/1", json=body, headers=_staff(cis, ADMIN))
    _refused(refused, "hotel_part_not_separate")
    view = await _ok(await c.get(f"/pricing/tour-hotels/{SOURCE_ID}", headers=_staff(cis, ADMIN)))
    assert (view["priced_by_package"], view["nights"]) == (True, [])
