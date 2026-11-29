"""AA-1187 step 3, the tour pack of the price setup workbook, on PostgreSQL 15 with the RDS role shape, as role
``booking``, on the price chain fixture (invented supplier, hotel, tours and places only):

1. A broken copy is refused with every problem by sheet, row and column and writes nothing.
2. Check (dry run) previews the commercial columns, the board and the meeting per tour and writes nothing.
3. Import writes them through the single forms' services (age bands, no-hotel nights, supplier / channel / style,
   the components set, the departure's meeting) with their audit rows.
4. Round trip: the prefilled export carries every value back, and importing it again changes nothing.
"""

from __future__ import annotations

import io
from datetime import time, timedelta

import asyncpg
import pytest
from openpyxl import load_workbook

from app.b2b import departures, plan_components
from app.catalog import price_import, price_workbench
from app.errors import Invalid
from tests.integration.test_aa1029_price_chain import (  # noqa: F401 — fixtures used by name
    MAKER,
    TODAY,
    TOUR,
    _staff,
    admin,
    pool,
)
from tests.integration.test_aa1091_price_workbench import _audits, _setup, world  # noqa: F401

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

REASON = "Night on the invented sleeper train between the two valleys"
POINT = "Invented Lantern Square, north gate"
PLAN_SQL = (
    "SELECT s.code AS supplier_code, p.default_channel, p.trip_style, p.child_age_max, p.infant_age_max,"
    " p.no_hotel_nights, p.no_hotel_nights_reason FROM booking.trip_plans p"
    " LEFT JOIN booking.suppliers s ON s.id = p.supplier_id WHERE p.source_id = $1"
)
BOARD_SQL = (
    "SELECT c.meal_plan FROM booking.trip_plan_components c JOIN booking.trip_plans p ON p.id = c.trip_plan_id"
    " WHERE p.source_id = $1 AND c.hotel_room_type_id IS NOT NULL"
)
MEETING_SQL = (
    "SELECT d.meeting_point, d.meeting_time FROM booking.departures d JOIN booking.trip_plans p"
    " ON p.id = d.trip_plan_id WHERE p.source_id = $1 AND d.start_date = $2"
)
AUDITS = (
    "trip_plan.updated",
    "trip_plan.age_bands_set",
    "trip_plan.no_hotel_nights_set",
    "trip_plan.components_replaced",
    "departure.ops_updated",
)


def _pack_file(supplier_code: str, hotel_code: str, start: object, **tour: object) -> bytes:
    facts = {
        "supplier_code": supplier_code,
        "default_channel": "fixed_departure",
        "trip_style": "Small group",
        "child_age_max": 12,
        "infant_age_max": 2,
        "no_hotel_nights": [2],
        "no_hotel_reason": REASON,
    } | tour
    data = price_import.build_workbook(
        [{"tour_key": TOUR, **facts}],
        meetings=[{"source_id": TOUR, "start_date": start, "meeting_point": POINT, "meeting_time": time(7, 45)}],
    )
    # The Room boards sheet: set the board of night 1 without listing the tour on Components.
    wb = load_workbook(io.BytesIO(data))
    wb["Room boards"].append([TOUR, 1, hotel_code, "garden  twin", "Half board"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


async def _counts(admin: asyncpg.Connection) -> dict[str, int]:  # noqa: F811
    return {a: await _audits(admin, a) for a in AUDITS}


async def test_tour_pack_check_import_and_round_trip(
    admin: asyncpg.Connection,  # noqa: F811
    pool: asyncpg.Pool,  # noqa: F811
    world: None,  # noqa: F811
) -> None:
    s = await _setup(admin, pool)
    supplier_code = await admin.fetchval("SELECT code FROM booking.suppliers WHERE id = $1::uuid", s["supplier"])
    start = TODAY + timedelta(days=45)
    async with pool.acquire() as conn, conn.transaction():
        await plan_components.replace_components(
            conn, _staff(MAKER), TOUR, [{"day_no": 1, "hotel_room_type_id": s["room"], "meal_plan": "BB"}]
        )
        await departures.create_departure(conn, _staff(MAKER), TOUR, {"start_date": start, "capacity": 10})
    before_plan = dict(await admin.fetchrow(PLAN_SQL, TOUR))
    before = await _counts(admin)

    # 1. A broken copy: every problem by sheet, row and column, nothing written.
    broken = _pack_file("SUP-999999", s["hotel_code"], start + timedelta(days=1), no_hotel_nights=[3])
    async with pool.acquire() as conn, conn.transaction():
        with pytest.raises(Invalid) as err:
            await price_import.import_workbook(conn, _staff(MAKER), broken, dry_run=True)
    assert {(e["sheet"], e["row"], e["column"], e["code"]) for e in err.value.extra["errors"]} == {
        ("Tours", 2, "Supplier code", "unknown_supplier"),
        ("Tours", 2, "No-hotel nights", "invalid_night"),  # a 3-day tour has nights 1 and 2
        ("Departure meeting", 2, "Start date", "unknown_departure"),
    }

    # 2. Check: the preview per tour, nothing written.
    good = _pack_file(supplier_code, s["hotel_code"], start)
    async with pool.acquire() as conn, conn.transaction():
        dry = await price_import.import_workbook(conn, _staff(MAKER), good, dry_run=True)
    (tour,) = dry["tours"]
    assert set(tour["facts_changed"]) == {"default_channel", "trip_style", "age_bands", "no_hotel_nights"} | (
        set() if before_plan["supplier_code"] == supplier_code else {"supplier"}
    )
    assert (tour["boards_changed"], tour["meetings_changed"], tour["components_changed"]) == (1, 1, True)
    assert dry["totals"]["facts_changed"] == 1 and dry["totals"]["meetings_changed"] == 1
    assert dict(await admin.fetchrow(PLAN_SQL, TOUR)) == before_plan
    assert await admin.fetchval(BOARD_SQL, TOUR) == "BB"
    assert await _counts(admin) == before

    # 3. Import: written through the forms' services, audited.
    async with pool.acquire() as conn, conn.transaction():
        await price_import.import_workbook(conn, _staff(MAKER), good, dry_run=False)
    assert dict(await admin.fetchrow(PLAN_SQL, TOUR)) == {
        "supplier_code": supplier_code,
        "default_channel": "fixed_departure",
        "trip_style": "Small group",
        "child_age_max": 12,
        "infant_age_max": 2,
        "no_hotel_nights": [2],
        "no_hotel_nights_reason": REASON,
    }
    assert await admin.fetchval(BOARD_SQL, TOUR) == "HB"
    assert tuple(await admin.fetchrow(MEETING_SQL, TOUR, start)) == (POINT, time(7, 45))
    after = await _counts(admin)
    for action in ("trip_plan.age_bands_set", "trip_plan.no_hotel_nights_set", "departure.ops_updated"):
        assert after[action] == before[action] + 1, action
    assert after["trip_plan.updated"] >= before["trip_plan.updated"] + 1

    # 4. Round trip: the prefilled export carries the values; the same file again writes nothing.
    async with pool.acquire() as conn:
        items = [r for r in (await price_workbench.build(conn, on=TODAY))["items"] if r["tour_key"] == TOUR]
        data = await price_import.prefilled(conn, items, today=TODAY)
    sheets = price_import.parse(data)
    (row,) = sheets.tours
    assert (row["supplier_code"], row["default_channel"], row["trip_style"]) == (
        supplier_code,
        "fixed_departure",
        "Small group",
    )
    assert (row["child_age_max"], row["infant_age_max"], row["no_hotel_nights"]) == (12, 2, [2])
    assert [c["meal_plan"] for c in sheets.components if c.get("hotel_code")] == ["HB"]
    assert [(m["start_date"], m["meeting_point"], m["meeting_time"]) for m in sheets.meetings] == [
        (start, POINT, time(7, 45))
    ]
    async with pool.acquire() as conn, conn.transaction():
        again = await price_import.import_workbook(conn, _staff(MAKER), data, dry_run=False)
    totals = again["totals"]
    assert (totals["facts_changed"], totals["boards_changed"], totals["meetings_changed"]) == (0, 0, 0)
    assert totals["components_changed"] == 0
    assert await _counts(admin) == after
