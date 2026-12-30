"""AA-1187 step 3, the tour pack of the price setup workbook, on PostgreSQL 15 with the RDS role shape, as role
``booking``, on the price chain fixture (invented supplier, hotel, tours and places only):

1. A broken copy is refused with every problem by sheet, row and column and writes nothing.
2. Check (dry run) previews the commercial columns, the board and the meeting per tour and writes nothing.
3. Import writes them through the single forms' services (age bands, no-hotel nights, supplier / channel / style,
   the components set, the departure's meeting) with their audit rows.
4. Round trip: the prefilled export carries every value back, and importing it again changes nothing.
5. A stale prefilled file: form edits made after the export are kept (not reverted, no agency told), an edited cell
   the form also changed is ``changed_since_export``, and a board change on a tour with an inactive item is a Check
   problem on the Room boards row (not an Import 422).
"""

from __future__ import annotations

import io
from datetime import time, timedelta

import asyncpg
import pytest
from openpyxl import load_workbook

from app.b2b import departure_ops, departures, plan_components
from app.catalog import price_import, price_workbench
from app.errors import Invalid
from app.suppliers import code_series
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


def _pack_file(supplier_code: str, hotel_code: str, start: object, series: str, **tour: object) -> bytes:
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
        series=series,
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
    series = await code_series.series(admin)

    # 1. A broken copy: every problem by sheet, row and column, nothing written.
    broken = _pack_file("SUP-999999", s["hotel_code"], start + timedelta(days=1), series, no_hotel_nights=[3])
    async with pool.acquire() as conn, conn.transaction():
        with pytest.raises(Invalid) as err:
            await price_import.import_workbook(conn, _staff(MAKER), broken, dry_run=True)
    assert {(e["sheet"], e["row"], e["column"], e["code"]) for e in err.value.extra["errors"]} == {
        ("Tours", 2, "Supplier code", "unknown_supplier"),
        ("Tours", 2, "No-hotel nights", "invalid_night"),  # a 3-day tour has nights 1 and 2
        ("Departure meeting", 2, "Start date", "unknown_departure"),
    }

    # 2. Check: the preview per tour, nothing written.
    good = _pack_file(supplier_code, s["hotel_code"], start, series)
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


def _with_cell(data: bytes, sheet: str, cell: str, value: object) -> bytes:
    wb = load_workbook(io.BytesIO(data))
    wb[sheet][cell] = value
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _errors(err: pytest.ExceptionInfo[Invalid]) -> set[tuple[object, ...]]:
    return {(e["sheet"], e["row"], e["column"], e["code"]) for e in err.value.extra["errors"]}


async def test_a_stale_prefilled_file_keeps_form_edits_and_finds_what_import_would_refuse(
    admin: asyncpg.Connection,  # noqa: F811
    pool: asyncpg.Pool,  # noqa: F811
    world: None,  # noqa: F811
) -> None:
    s = await _setup(admin, pool)
    start = TODAY + timedelta(days=45)
    async with pool.acquire() as conn, conn.transaction():
        await plan_components.replace_components(
            conn,
            _staff(MAKER),
            TOUR,
            [
                {"day_no": 1, "hotel_room_type_id": s["room"], "meal_plan": "BB"},
                {"day_no": 1, "service_id": s["lunch"]},
            ],
        )
        dep = await departures.create_departure(conn, _staff(MAKER), TOUR, {"start_date": start, "capacity": 10})
        await departure_ops.update_ops(
            conn, _staff(MAKER), dep["id"], {"meeting_point": POINT, "meeting_time": time(7, 45)}
        )
    await admin.execute("UPDATE booking.trip_plans SET trip_style = 'Small group' WHERE source_id = $1", TOUR)
    async with pool.acquire() as conn:
        items = [r for r in (await price_workbench.build(conn, on=TODAY))["items"] if r["tour_key"] == TOUR]
        old = await price_import.prefilled(conn, items, today=TODAY)

    # Edits on the forms after the export: the trip style and the departure's meeting.
    await admin.execute("UPDATE booking.trip_plans SET trip_style = 'Private' WHERE source_id = $1", TOUR)
    async with pool.acquire() as conn, conn.transaction():
        await departure_ops.update_ops(conn, _staff(MAKER), dep["id"], {"meeting_point": "Invented harbour gate"})
    plan_now = dict(await admin.fetchrow(PLAN_SQL, TOUR))
    counts = await _counts(admin)

    # 5a. The old file, sent back as exported: nothing changes, the newer values are named as kept.
    async with pool.acquire() as conn, conn.transaction():
        dry = await price_import.import_workbook(conn, _staff(MAKER), old, dry_run=True)
    (tour,) = dry["tours"]
    assert (tour["facts_changed"], tour["meetings_changed"], tour["meetings"]) == ([], 0, [])
    assert {"trip_style", "meeting_point"} <= set(tour["kept_since_export"])
    async with pool.acquire() as conn, conn.transaction():
        await price_import.import_workbook(conn, _staff(MAKER), old, dry_run=False)
    assert dict(await admin.fetchrow(PLAN_SQL, TOUR)) == plan_now  # trip style still Private
    assert tuple(await admin.fetchrow(MEETING_SQL, TOUR, start)) == ("Invented harbour gate", time(7, 45))
    assert (await _counts(admin))["departure.ops_updated"] == counts["departure.ops_updated"]  # nobody told

    # 5b. The maker edited the trip style cell that the form also changed: a problem on that cell.
    tours = load_workbook(io.BytesIO(old))["Tours"]
    style_col = [c.value for c in tours[1]].index("Trip style") + 1
    edited = _with_cell(old, "Tours", f"{tours.cell(1, style_col).column_letter}2", "Family")
    async with pool.acquire() as conn, conn.transaction():
        with pytest.raises(Invalid) as err:
            await price_import.import_workbook(conn, _staff(MAKER), edited, dry_run=True)
    assert _errors(err) == {("Tours", 2, "Trip style", "changed_since_export")}

    # 5c. The lunch service went inactive; a board change writes the whole set again: refused at Check, on the row.
    await admin.execute("UPDATE booking.services SET status = 'inactive' WHERE id = $1::uuid", s["lunch"])
    board = price_import.build_workbook()
    wb = load_workbook(io.BytesIO(board))
    wb["Room boards"].append([TOUR, 1, s["hotel_code"], "garden twin", "HB"])
    buf = io.BytesIO()
    wb.save(buf)
    async with pool.acquire() as conn, conn.transaction():
        with pytest.raises(Invalid) as err:
            await price_import.import_workbook(conn, _staff(MAKER), buf.getvalue(), dry_run=True)
    assert _errors(err) == {("Room boards", 2, "Tour key", "inactive_component")}
