"""AA-1187 step 3, the tour pack of the price setup workbook, without a database: the new cells (nights, time, free
text), the Tours pack columns and the Room boards / Departure meeting sheets read by name, the checks without a
database, the template round trip (export -> re-read gives the same values), the matching with a scripted connection
(what changes, what is refused and why) and the writes. Invented tours, hotels, codes and places only."""

from __future__ import annotations

import dataclasses
import io
from datetime import date, datetime, time, timedelta
from decimal import Decimal as D
from typing import Any

import asyncpg
import pytest
from openpyxl import Workbook, load_workbook

from app.auth.staff import Staff
from app.b2b import departure_ops
from app.catalog import age_bands, sell_exceptions, trip_plan_prices
from app.catalog import price_import as pi
from app.catalog import price_import_cells as cells
from app.catalog import price_import_pack as pack
from app.errors import Forbidden, Invalid, NotFound
from tests.unit.fakes import ScriptedConn

TODAY = date(2027, 3, 1)
KEY = "aa118700-0000-4000-8000-000000000001"
OTHER = "aa118700-0000-4000-8000-000000000002"
STAFF = Staff("it-1187", None, "it-1187", "contracting", True, "reviewer")
NO_OPS = dataclasses.replace(STAFF, custom_permissions=frozenset({"trip_plan.write", "pricing.read"}))
REASON = "Night on the invented sleeper train between the two valleys"
POINT = "Invented Lantern Square, north gate"


def _book(sheets: dict[str, list[list[Any]]]) -> bytes:
    wb = Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        for row in rows:
            ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _codes(sheets: pi.Sheets) -> set[tuple[str, int | None, str | None, str]]:
    return {(p.sheet, p.row, p.column, p.code) for p in sheets.problems}


# ── Cells ────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("raw", "nights"),
    [
        (None, None),
        ("", None),
        ("3; 4", [3, 4]),
        ("4,3 4", [3, 4]),
        ("none", []),
        ("-", []),
        (2, [2]),
        (D("5"), [5]),
    ],
)
def test_nights_reads_a_list_or_none(raw: Any, nights: list[int] | None) -> None:
    assert cells._nights(raw) == nights


@pytest.mark.parametrize("raw", ["three", "3;x", ";", 3.4, True])
def test_nights_refuses_what_is_not_a_night_list(raw: Any) -> None:
    with pytest.raises(ValueError):
        cells._nights(raw)


@pytest.mark.parametrize(
    ("raw", "value"),
    [
        (None, None),
        ("", None),
        (time(8, 30, 15), time(8, 30)),
        (datetime(2027, 1, 1, 7, 5, 9), time(7, 5)),
        ("08:30", time(8, 30)),
        ("8.30", time(8, 30)),
        ("19h45", time(19, 45)),
        ("06:15:00", time(6, 15)),
        (0.5, time(12, 0)),
    ],
)
def test_time_reads_a_time_of_day(raw: Any, value: time | None) -> None:
    assert cells._time(raw) == value


@pytest.mark.parametrize("raw", ["25:00", "morning", 1.5])
def test_time_refuses_what_is_not_a_time(raw: Any) -> None:
    with pytest.raises(ValueError):
        cells._time(raw)


def test_free_text_cleans_and_refuses_a_formula() -> None:
    assert cells._free_text("  Invented​  hall\x07 ") == "Invented hall"
    assert cells._free_text("   ") is None and cells._free_text(None) is None
    assert cells._free_text(12) == "12"
    with pytest.raises(ValueError):
        cells._free_text("=HYPERLINK(1)")


# ── Parser and checks without a database ─────────────────────────────────────


def test_parse_reads_the_pack_columns_and_sheets() -> None:
    data = _book(
        {
            "Tours": [
                ["Tour key", "Supplier code", "Default channel", "Trip style", "Child age max", "Infant age max"]
                + ["No-hotel nights", "No-hotel reason"],
                [KEY, "sup-000101", "B2B", " Small  group ", 11, 1, "3; 4", REASON],
                ["EXAMPLE " + OTHER, "SUP-000999", "b2b", "", 9, 2, "", ""],  # an example row is skipped
                [OTHER, "", "", "", "", "", "none", ""],
            ],
            "room boards": [
                ["Tour key", "Day", "Hotel code", "Room type", "Meal plan"],
                [KEY, 2, "htl-000201", "Garden Twin", "Half board"],
            ],
            "Departure Meeting": [
                ["Tour key", "Start date", "Meeting point", "Meeting time"],
                [KEY, date(2027, 5, 1), POINT, "07:45"],
            ],
        }
    )
    sheets = pi.parse(data)
    assert sheets.problems == [] and sheets.ignored_sheets == []
    one, two = sheets.tours
    assert (one["supplier_code"], one["default_channel"], one["trip_style"]) == ("SUP-000101", "b2b", "Small group")
    assert (one["child_age_max"], one["infant_age_max"], one["no_hotel_nights"]) == (11, 1, [3, 4])
    assert one["no_hotel_reason"] == REASON
    assert two["no_hotel_nights"] == [] and two["supplier_code"] is None
    assert sheets.room_boards[0] | {} == {
        "_row": 2,
        "tour_key": KEY,
        "day_no": 2,
        "hotel_code": "HTL-000201",
        "room_type": "Garden Twin",
        "meal_plan": "HB",
    }
    assert (sheets.meetings[0]["meeting_point"], sheets.meetings[0]["meeting_time"]) == (POINT, time(7, 45))
    assert sheets.keys() == [KEY, OTHER]


def test_parse_reports_pack_cell_problems_by_sheet_row_and_column() -> None:
    data = _book(
        {
            "Tours": [["Tour key", "Child age max", "Infant age max", "No-hotel nights"], [KEY, 30, 9, "two"]],
            "Room boards": [["Tour key", "Day", "Hotel code", "Room type", "Meal plan"], [KEY, 2, "HTL-1", "", "XX"]],
            "Departure meeting": [["Tour key", "Start date", "Meeting time"], [KEY, "2027-05-01", "noon"]],
        }
    )
    assert _codes(pi.parse(data)) == {
        ("Tours", 2, "Child age max", "invalid_value"),
        ("Tours", 2, "Infant age max", "invalid_value"),
        ("Tours", 2, "No-hotel nights", "invalid_value"),
        ("Room boards", 2, "Room type", "required"),
        ("Room boards", 2, "Meal plan", "invalid_value"),
        ("Departure meeting", 2, "Meeting time", "invalid_value"),
    }


def test_a_pack_sheet_without_its_key_columns_is_a_missing_column() -> None:
    data = _book({"Tours": [["Tour key"], [KEY]], "Room boards": [["Tour key", "Day"], [KEY, 1]]})
    assert ("Room boards", 1, "Hotel code, Room type, Meal plan", "missing_column") in _codes(pi.parse(data))


def test_a_file_with_only_boards_is_not_empty() -> None:
    data = _book(
        {"Room boards": [["Tour key", "Day", "Hotel code", "Room type", "Meal plan"], [KEY, 1, "H", "R", "BB"]]}
    )
    sheets = pi.parse(data)
    assert not any(p.code == "no_rows" for p in sheets.problems)


def test_check_shapes_of_the_pack() -> None:
    board = {"tour_key": KEY, "day_no": 2, "hotel_code": "HTL-1", "room_type": "Garden Twin", "meal_plan": "HB"}
    sheets = pi.Sheets(
        tours=[
            {"_row": 2, "tour_key": KEY, "default_channel": "retail", "trip_style": "x" * (pack.TRIP_STYLE_MAX + 1)},
            {"_row": 3, "tour_key": OTHER, "default_channel": "fixed_departure", "trip_style": "Private"},
        ],
        components=[
            {"_row": 2, "tour_key": KEY, "day_no": 2, "hotel_code": "HTL-1", "room_type": "garden  twin"}
            | {"service_code": None, "meal_plan": "FB"},
        ],
        room_boards=[{"_row": 2, **board}, {"_row": 3, **board, "meal_plan": "FB"}],
        meetings=[
            {"_row": 2, "tour_key": KEY, "start_date": TODAY, "meeting_point": "p" * (departure_ops.MAX_POINT + 1)},
            {"_row": 3, "tour_key": KEY, "start_date": TODAY},
        ],
    )
    pi.check_shapes(sheets, TODAY)
    assert _codes(sheets) == {
        ("Tours", 2, "Default channel", "invalid_value"),
        ("Tours", 2, "Trip style", "invalid_value"),
        ("Room boards", 2, "Meal plan", "conflicting_meal_plan"),  # Components says FB for the same night
        ("Room boards", 3, "Day", "duplicate_component"),
        ("Departure meeting", 2, "Meeting point", "invalid_meeting_point"),
        ("Departure meeting", 3, "Start date", "duplicate_departure"),
    }


# ── Template round trip ──────────────────────────────────────────────────────


def _facts(**over: Any) -> dict[str, Any]:
    return {
        "supplier_code": "SUP-000101",
        "default_channel": "b2b",
        "trip_style": "Small group",
        "child_age_max": 11,
        "infant_age_max": 1,
        "no_hotel_nights": [3, 4],
        "no_hotel_reason": REASON,
    } | over


def test_template_round_trip_keeps_the_pack_values() -> None:
    start = TODAY + timedelta(days=30)
    data = pi.build_workbook(
        [{"tour_key": KEY, "title": "Invented Ridge Trek", "country": "VN", "sellable": False, **_facts()}],
        [],
        [],
        [],
        meetings=[{"source_id": KEY, "start_date": start, "meeting_point": POINT, "meeting_time": time(7, 45)}],
    )
    wb = load_workbook(io.BytesIO(data))
    assert wb.sheetnames == [
        "Read me",
        "Tours",
        "Components",
        "Prices",
        "Departures",
        "Room boards",
        "Departure meeting",
    ]
    assert wb["Departure meeting"]["D2"].number_format == "hh:mm"
    sheets = pi.parse(data)
    assert sheets.problems == []
    (tour,) = sheets.tours
    assert {k: tour[k] for k in pack.TOUR_FIELDS} == _facts()
    assert sheets.room_boards == []  # the Components sheet already carries each board
    (meeting,) = sheets.meetings
    assert (meeting["start_date"], meeting["meeting_point"], meeting["meeting_time"]) == (start, POINT, time(7, 45))


def test_tour_cells_leave_the_reason_out_without_nights() -> None:
    assert pack.tour_cells(_facts(no_hotel_nights=[], no_hotel_reason="[redacted]"))[-2:] == [None, None]
    assert pack.tour_cells({})[:3] == [None, None, None]


def test_the_blank_template_has_the_pack_columns_and_readme() -> None:
    wb = load_workbook(io.BytesIO(pi.template()))
    assert [c.value for c in wb["Tours"][1]] == list(pi.COLUMNS["Tours"])
    assert [c.value for c in wb["Room boards"][1]] == list(pack.COLUMNS["Room boards"])
    readme = " ".join(str(r[0].value) for r in wb["Read me"].iter_rows())
    assert "No-hotel nights" in readme and "Departure meeting" in readme


# ── Matching ─────────────────────────────────────────────────────────────────


def _plan(key: str = KEY, plan_id: str = "p-1", **over: Any) -> pi.Plan:
    plan = pi.Plan(plan_id, key, False, duration_days=5)
    for name, value in over.items():
        setattr(plan, name, value)
    return plan


def _now(**over: Any) -> dict[str, Any]:
    return {
        "id": "p-1",
        "supplier_id": "s-1",
        "supplier_code": "SUP-000101",
        "default_channel": "b2b",
        "trip_style": "Small  group",
        "child_age_max": 11,
        "infant_age_max": 1,
        "no_hotel_nights": [3],
        "sellable": False,
    } | over


SUPPLIERS = [
    {"code": "SUP-000101", "id": "s-1", "status": "active"},
    {"code": "SUP-000102", "id": "s-2", "status": "active"},
    {"code": "SUP-000103", "id": "s-3", "status": "inactive"},
]


def _conn(now: dict[str, Any] | None = None) -> ScriptedConn:
    conn = ScriptedConn()
    conn.on("LEFT JOIN booking.suppliers s ON s.id = p.supplier_id WHERE p.id = ANY", [now or _now()])
    conn.on("FROM booking.suppliers WHERE upper(code)", SUPPLIERS)
    return conn


class Problems:
    def __init__(self) -> None:
        self.seen: list[tuple[str, int | None, str | None, str]] = []

    def __call__(self, sheet: str, row: Any, column: str | None, code: str, message: str) -> None:
        self.seen.append((sheet, row.get("_row"), column, code))


@pytest.mark.asyncio
async def test_match_tours_keeps_only_what_differs() -> None:
    sheets = pi.Sheets(
        tours=[{"_row": 2, "tour_key": KEY, **_facts(trip_style="Small group", no_hotel_nights=[3])}],
    )
    plans = {KEY: _plan()}
    report = Problems()
    await pack.match(_conn(), sheets, plans, STAFF, report)  # type: ignore[arg-type]
    assert report.seen == []
    assert plans[KEY].pack is not None and plans[KEY].pack.changed() == []  # the unchanged file is a no-op
    assert pack.preview(plans[KEY]) == {
        "facts_changed": [],
        "facts": {},
        "boards_changed": 0,
        "meetings_changed": 0,
        "meetings": [],
        "kept_since_export": [],
    }


@pytest.mark.asyncio
async def test_match_tours_finds_each_change() -> None:
    sheets = pi.Sheets(
        tours=[
            {"_row": 2, "tour_key": KEY}
            | {"supplier_code": "SUP-000102", "default_channel": "fixed_departure", "trip_style": "Private"}
            | {"child_age_max": None, "infant_age_max": 3, "no_hotel_nights": [2, 3], "no_hotel_reason": REASON}
        ],
    )
    plans = {KEY: _plan()}
    report = Problems()
    await pack.match(_conn(), sheets, plans, STAFF, report)  # type: ignore[arg-type]
    facts = plans[KEY].pack
    assert report.seen == [] and facts is not None
    assert facts.commercial == {"supplier_id": "s-2", "default_channel": "fixed_departure", "trip_style": "Private"}
    assert facts.ages == (11, 3)  # the child age the plan has, merged with the file's infant age
    assert facts.nights == ([2, 3], REASON)
    assert facts.changed() == ["supplier", "default_channel", "trip_style", "age_bands", "no_hotel_nights"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("row", "problem"),
    [
        ({"supplier_code": "SUP-000404"}, ("Tours", 2, "Supplier code", "unknown_supplier")),
        ({"supplier_code": "SUP-000103"}, ("Tours", 2, "Supplier code", "supplier_inactive")),
        ({"child_age_max": 3, "infant_age_max": 3}, ("Tours", 2, "Infant age max", "invalid_age_bands")),
        ({"child_age_max": 2}, ("Tours", 2, "Infant age max", "invalid_age_bands")),  # merged: infant 1 < 2 is fine
        ({"no_hotel_nights": [5], "no_hotel_reason": REASON}, ("Tours", 2, "No-hotel nights", "invalid_night")),
        ({"no_hotel_nights": [2]}, ("Tours", 2, "No-hotel reason", "required")),
        ({"no_hotel_nights": [2], "no_hotel_reason": "too short"}, ("Tours", 2, "No-hotel reason", "invalid_value")),
    ],
)
async def test_match_tours_refuses(row: dict[str, Any], problem: tuple[Any, ...]) -> None:
    sheets = pi.Sheets(tours=[{"_row": 2, "tour_key": KEY, **row}])
    report = Problems()
    now = _now(infant_age_max=2) if row == {"child_age_max": 2} else _now()
    await pack.match(_conn(now), sheets, {KEY: _plan()}, STAFF, report)  # type: ignore[arg-type]
    assert report.seen == [problem]


@pytest.mark.asyncio
async def test_an_unchanged_inactive_supplier_is_no_problem() -> None:
    sheets = pi.Sheets(tours=[{"_row": 2, "tour_key": KEY, "supplier_code": "SUP-000103"}])
    report = Problems()
    plans = {KEY: _plan()}
    await pack.match(_conn(_now(supplier_id="s-3")), sheets, plans, STAFF, report)  # type: ignore[arg-type]
    assert report.seen == [] and plans[KEY].pack.commercial == {}  # type: ignore[union-attr]


@pytest.mark.asyncio
async def test_match_runs_no_query_for_empty_pack_columns() -> None:
    sheets = pi.Sheets(tours=[{"_row": 2, "tour_key": KEY, "sellable": True}])
    conn = ScriptedConn()
    await pack.match(conn, sheets, {KEY: _plan()}, STAFF, Problems())  # type: ignore[arg-type]
    assert conn.calls == []


def _rooms(conn: ScriptedConn) -> ScriptedConn:
    return conn.on(
        "FROM booking.hotel_room_types t JOIN booking.hotels h",
        [
            {
                "hotel_code": "HTL-1",
                "room_type": "garden twin",
                "id": "rt-1",
                "status": "active",
                "hotel_status": "active",
            }
        ],
    )


def _board(row: int, day: int, meal_plan: str, room: str = "Garden Twin", key: str = KEY) -> dict[str, Any]:
    return {
        "_row": row,
        "tour_key": key,
        "day_no": day,
        "hotel_code": "HTL-1",
        "room_type": room,
        "meal_plan": meal_plan,
    }


@pytest.mark.asyncio
async def test_room_boards_change_the_board_of_a_night_the_tour_has() -> None:
    now = [
        {"plan_id": "p-1", "day_no": 1, "hotel_room_type_id": "rt-1", "service_id": None, "meal_plan": "BB"},
        {"plan_id": "p-1", "day_no": 2, "hotel_room_type_id": "rt-1", "service_id": None, "meal_plan": "HB"},
        {"plan_id": "p-1", "day_no": 2, "hotel_room_type_id": None, "service_id": "sv-1", "meal_plan": None},
    ]
    plan = _plan(components_now=now)
    sheets = pi.Sheets(
        room_boards=[_board(2, 1, "FB"), _board(3, 2, "HB"), _board(4, 3, "BB"), _board(5, 1, "AI", key="gone")]
    )
    report = Problems()
    await pack.match(_rooms(ScriptedConn()), sheets, {KEY: plan}, STAFF, report)  # type: ignore[arg-type]
    assert report.seen == [
        ("Room boards", 4, "Room type", "unknown_component"),  # no hotel night on day 3
        ("Room boards", 5, "Tour key", "unknown_tour"),
    ]
    assert plan.pack is not None and plan.pack.boards == 1  # day 2 already HB
    assert plan.components == [
        {"day_no": 1, "hotel_room_type_id": "rt-1", "service_id": None, "meal_plan": "FB"},
        {"day_no": 2, "hotel_room_type_id": "rt-1", "service_id": None, "meal_plan": "HB"},
        {"day_no": 2, "hotel_room_type_id": None, "service_id": "sv-1", "meal_plan": None},
    ]
    assert now[0]["meal_plan"] == "BB"  # the plan's set today is never edited in place


@pytest.mark.asyncio
async def test_room_boards_apply_to_the_components_of_the_same_file() -> None:
    new = [{"day_no": 4, "hotel_room_type_id": "rt-1", "service_id": None, "meal_plan": None}]
    plan = _plan(components=new)
    sheets = pi.Sheets(room_boards=[_board(2, 4, "HB"), _board(3, 4, "BB", room="Unknown Suite")])
    report = Problems()
    await pack.match(_rooms(ScriptedConn()), sheets, {KEY: plan}, STAFF, report)  # type: ignore[arg-type]
    assert report.seen == [("Room boards", 3, "Room type", "unknown_component")]
    assert plan.components == [{"day_no": 4, "hotel_room_type_id": "rt-1", "service_id": None, "meal_plan": "HB"}]


@pytest.mark.asyncio
async def test_a_board_row_on_an_inactive_room_type_is_a_problem() -> None:
    conn = ScriptedConn().on(
        "FROM booking.hotel_room_types t JOIN booking.hotels h",
        [
            {
                "hotel_code": "HTL-1",
                "room_type": "garden twin",
                "id": "rt-1",
                "status": "active",
                "hotel_status": "closed",
            }
        ],
    )
    now = [{"plan_id": "p-1", "day_no": 1, "hotel_room_type_id": "rt-1", "service_id": None, "meal_plan": "BB"}]
    plan = _plan(components_now=now)
    report = Problems()
    await pack.match(conn, pi.Sheets(room_boards=[_board(2, 1, "HB")]), {KEY: plan}, STAFF, report)  # type: ignore[arg-type]
    assert report.seen == [("Room boards", 2, "Room type", "inactive_item")]
    assert plan.components is None


@pytest.mark.asyncio
async def test_a_board_change_on_a_tour_with_an_inactive_item_is_found_at_check() -> None:
    """The board writes the tour's whole set again, and the write refuses an inactive service: Check says so on the
    Room boards row instead of Import failing with a 422 that names no row."""
    now = [
        {"plan_id": "p-1", "day_no": 1, "hotel_room_type_id": "rt-1", "service_id": None, "meal_plan": "BB"},
        {"plan_id": "p-1", "day_no": 1, "hotel_room_type_id": None, "service_id": "sv-9", "meal_plan": None},
    ]
    conn = _rooms(ScriptedConn()).on(
        "FROM booking.hotel_room_types rt JOIN booking.hotels ho",
        [{"id": "sv-9", "label": "service SVC-OLD-BOAT"}],
    )
    plan = _plan(components_now=now)
    report = Problems()
    sheets = pi.Sheets(room_boards=[_board(2, 1, "HB"), _board(3, 1, "HB")])
    await pack.match(conn, sheets, {KEY: plan}, STAFF, report)  # type: ignore[arg-type]
    assert report.seen == [("Room boards", 2, "Tour key", "inactive_component")]  # once per tour, on its first row
    (rooms, services) = conn.sql("FROM booking.hotel_room_types rt JOIN booking.hotels ho")[0]
    assert (rooms, services) == (["rt-1"], ["sv-9"])


@pytest.mark.asyncio
async def test_no_inactive_check_without_a_board_change_or_for_a_set_the_file_lists() -> None:
    now = [{"plan_id": "p-1", "day_no": 1, "hotel_room_type_id": "rt-1", "service_id": None, "meal_plan": "HB"}]
    conn = _rooms(ScriptedConn())
    await pack.match(
        conn, pi.Sheets(room_boards=[_board(2, 1, "HB")]), {KEY: _plan(components_now=now)}, STAFF, Problems()
    )  # type: ignore[arg-type]
    listed = _plan(components=[{"day_no": 1, "hotel_room_type_id": "rt-1", "service_id": None, "meal_plan": None}])
    await pack.match(conn, pi.Sheets(room_boards=[_board(2, 1, "FB")]), {KEY: listed}, STAFF, Problems())  # type: ignore[arg-type]
    assert conn.sql("JOIN booking.hotels ho") == []  # the Components path already refused inactive items
    assert listed.pack is not None and listed.pack.boards == 1


def _deps(conn: ScriptedConn, rows: list[dict[str, Any]]) -> ScriptedConn:
    return conn.on("SELECT id::text AS id, trip_plan_id::text AS plan_id, start_date, status, meeting_point", rows)


START = TODAY + timedelta(days=40)


def _dep(**over: Any) -> dict[str, Any]:
    return {
        "id": "d-1",
        "plan_id": "p-1",
        "start_date": START,
        "status": "scheduled",
        "meeting_point": "Invented  Lantern Square, north gate",
        "meeting_time": time(7, 45),
    } | over


def _meet(row: int, start: date = START, **over: Any) -> dict[str, Any]:
    return {"_row": row, "tour_key": KEY, "start_date": start, "meeting_point": None, "meeting_time": None} | over


@pytest.mark.asyncio
async def test_meetings_change_only_what_differs() -> None:
    plan = _plan(new_departures=[{"start_date": START + timedelta(days=7)}])
    sheets = pi.Sheets(
        meetings=[
            _meet(2, meeting_point=POINT, meeting_time=time(7, 45)),  # the same (spaces aside): no change
            _meet(3, START + timedelta(days=7), meeting_point="Invented pier"),  # a new departure of the file
            _meet(4, START + timedelta(days=1), meeting_time=time(8, 0)),
        ]
    )
    report = Problems()
    await pack.match(_deps(ScriptedConn(), [_dep()]), sheets, {KEY: plan}, STAFF, report)  # type: ignore[arg-type]
    assert report.seen == [("Departure meeting", 4, "Start date", "unknown_departure")]
    assert plan.pack is not None
    assert plan.pack.meetings == [
        {
            "departure_id": None,
            "start_date": START + timedelta(days=7),
            "changes": {"meeting_point": "Invented pier"},
            "before": None,
        }
    ]


@pytest.mark.asyncio
async def test_a_meeting_change_needs_ops_write_but_an_unchanged_row_does_not() -> None:
    conn = _deps(ScriptedConn(), [_dep()])
    same = pi.Sheets(meetings=[_meet(2, meeting_point=POINT)])
    report = Problems()
    await pack.match(conn, same, {KEY: _plan()}, NO_OPS, report)  # type: ignore[arg-type]
    assert report.seen == []
    changed = pi.Sheets(meetings=[_meet(2, meeting_time=time(9, 0))])
    await pack.match(conn, changed, {KEY: _plan()}, NO_OPS, report)  # type: ignore[arg-type]
    assert report.seen == [("Departure meeting", 2, None, "forbidden")]


@pytest.mark.asyncio
async def test_a_cancelled_departure_gets_no_meeting() -> None:
    sheets = pi.Sheets(meetings=[_meet(2, meeting_time=time(9, 0)), _meet(3, START, meeting_point=None)])
    report = Problems()
    conn = _deps(ScriptedConn(), [_dep(status="cancelled")])
    await pack.match(conn, sheets, {KEY: _plan()}, STAFF, report)  # type: ignore[arg-type]
    assert report.seen == [("Departure meeting", 2, "Start date", "departure_cancelled")]


@pytest.mark.asyncio
async def test_a_meeting_of_an_unknown_tour() -> None:
    sheets = pi.Sheets(meetings=[{**_meet(2), "tour_key": "gone"}])
    report = Problems()
    await pack.match(_deps(ScriptedConn(), []), sheets, {KEY: _plan()}, STAFF, report)  # type: ignore[arg-type]
    assert report.seen == [("Departure meeting", 2, "Tour key", "unknown_tour")]


# ── Stale prefilled file (export base) ─────────────────────────────────────────


def _base_tour(**over: Any) -> dict[str, Any]:
    """The export base row of a file exported when the plan had ``_now()``'s values."""
    return (
        {"sheet": "Tours", "tour_key": KEY, "start_date": None, "meeting_point": None, "meeting_time": None}
        | {
            "supplier_code": "SUP-000101",
            "default_channel": "b2b",
            "trip_style": "Small group",
            "child_age_max": 11,
            "infant_age_max": 1,
            "no_hotel_nights": [3],
            "no_hotel_reason": None,
        }
        | over
    )


@pytest.mark.asyncio
async def test_a_stale_file_never_reverts_a_form_edit_made_after_the_export() -> None:
    """Exported with trip style "Small group" and infant age 1; then the form set "Private" and infant age 2. The
    old file sent back (cells as exported) keeps the form's values instead of reverting them."""
    sheets = pi.Sheets(
        tours=[{"_row": 2, "tour_key": KEY, **_facts(trip_style="Small group", no_hotel_nights=[3])}],
        base=[_base_tour()],
    )
    plans = {KEY: _plan()}
    report = Problems()
    now = _now(trip_style="Private", infant_age_max=2)
    await pack.match(_conn(now), sheets, plans, STAFF, report)  # type: ignore[arg-type]
    assert report.seen == []
    out = pack.preview(plans[KEY])
    assert (out["facts_changed"], out["kept_since_export"]) == ([], ["infant_age_max", "trip_style"])
    without_base = pi.Sheets(tours=sheets.tours)
    await pack.match(_conn(now), without_base, plans, STAFF, report)  # type: ignore[arg-type]
    assert plans[KEY].pack.changed() == ["trip_style", "age_bands"]  # type: ignore[union-attr]  # no base: a change


@pytest.mark.asyncio
async def test_an_edited_cell_that_the_form_also_changed_is_changed_since_export() -> None:
    sheets = pi.Sheets(
        tours=[{"_row": 2, "tour_key": KEY, "trip_style": "Family", "default_channel": "fixed_departure"}],
        base=[_base_tour()],
    )
    plans = {KEY: _plan()}
    report = Problems()
    await pack.match(_conn(_now(trip_style="Private")), sheets, plans, STAFF, report)  # type: ignore[arg-type]
    assert report.seen == [("Tours", 2, "Trip style", "changed_since_export")]
    assert plans[KEY].pack.commercial == {"default_channel": "fixed_departure"}  # type: ignore[union-attr]


@pytest.mark.asyncio
async def test_a_stale_meeting_is_kept_and_a_conflicting_one_refused() -> None:
    base = [
        {"sheet": "Departure meeting", "tour_key": KEY, "start_date": START, "meeting_point": POINT}
        | {"meeting_time": time(7, 45)}
    ]
    dep = _dep(meeting_point="Invented harbour gate", meeting_time=time(8, 15))  # edited on the ops form since
    stale = pi.Sheets(meetings=[_meet(2, meeting_point=POINT, meeting_time=time(7, 45))], base=base)
    plan = _plan()
    report = Problems()
    await pack.match(_deps(ScriptedConn(), [dep]), stale, {KEY: plan}, NO_OPS, report)  # type: ignore[arg-type]
    assert report.seen == [] and plan.pack is not None and plan.pack.meetings == []  # nobody is told anything
    assert plan.pack.kept == ["meeting_point", "meeting_time"]
    edited = pi.Sheets(meetings=[_meet(2, meeting_point="Invented pier", meeting_time=time(7, 45))], base=base)
    await pack.match(_deps(ScriptedConn(), [dep]), edited, {KEY: _plan()}, STAFF, report)  # type: ignore[arg-type]
    assert report.seen == [("Departure meeting", 2, "Meeting point", "changed_since_export")]


@pytest.mark.asyncio
async def test_the_preview_shows_each_change_before_and_after() -> None:
    sheets = pi.Sheets(
        tours=[
            {"_row": 2, "tour_key": KEY, "supplier_code": "SUP-000102", "trip_style": "Private"}
            | {"infant_age_max": 3, "no_hotel_nights": [2, 3], "no_hotel_reason": REASON}
        ],
        meetings=[_meet(3, meeting_time=time(9, 0))],
    )
    plan = _plan()
    conn = _deps(_conn(), [_dep()])
    report = Problems()
    await pack.match(conn, sheets, {KEY: plan}, STAFF, report)  # type: ignore[arg-type]
    assert report.seen == []
    out = pack.preview(plan)
    assert out["facts"] == {
        "supplier": {"before": "SUP-000101", "after": "SUP-000102"},
        "trip_style": {"before": "Small  group", "after": "Private"},
        "age_bands": {
            "before": {"child_age_max": 11, "infant_age_max": 1},
            "after": {"child_age_max": 11, "infant_age_max": 3},
        },
        "no_hotel_nights": {"before": [3], "after": [2, 3]},
    }
    assert out["meetings"] == [
        {
            "start_date": START,
            "before": {"meeting_point": "Invented  Lantern Square, north gate", "meeting_time": "07:45"},
            "after": {"meeting_point": "Invented  Lantern Square, north gate", "meeting_time": "09:00"},
        }
    ]


def test_the_prefilled_export_carries_a_hidden_base_that_reads_back() -> None:
    start = TODAY + timedelta(days=30)
    meeting = {"source_id": KEY, "start_date": start, "meeting_point": POINT, "meeting_time": time(7, 45)}
    data = pi.build_workbook([{"tour_key": KEY, **_facts()}], meetings=[meeting], export_base=True)
    wb = load_workbook(io.BytesIO(data))
    assert wb.sheetnames[-1] == "Export base" and wb["Export base"].sheet_state == "hidden"
    sheets = pi.parse(data)
    assert sheets.problems == [] and sheets.ignored_sheets == []
    tours = [r for r in sheets.base if r["sheet"] == "Tours"]
    assert [{k: r[k] for k in pack.TOUR_FIELDS} for r in tours] == [_facts()]
    (m,) = [r for r in sheets.base if r["sheet"] == "Departure meeting"]
    assert (m["tour_key"], m["start_date"], m["meeting_point"], m["meeting_time"]) == (KEY, start, POINT, time(7, 45))
    assert "Export base" not in load_workbook(io.BytesIO(pi.template())).sheetnames


def test_read_base_leaves_out_a_row_that_does_not_read_back() -> None:
    data = _book(
        {
            "Tours": [["Tour key"], [KEY]],
            "Export base": [
                list(pack.BASE_COLUMNS),
                ["Tours", KEY, None, "SUP-000101", "b2b", "Small group", 11, 1, "3; 4", REASON, None, None],
                ["Tours", OTHER, None, None, None, None, "eleven", None, None, None, None, None],
            ],
        }
    )
    sheets = pi.parse(data)
    assert [r["tour_key"] for r in sheets.base] == [KEY]
    assert pack.read_base(load_workbook(io.BytesIO(data))["Export base"], 0) == []


def test_totals_count_tours_boards_and_meetings() -> None:
    tours = [
        {"facts_changed": ["trip_style"], "boards_changed": 2, "meetings_changed": 1},
        {"facts_changed": [], "boards_changed": 1, "meetings_changed": 0},
    ]
    assert pack.totals(tours) == {"facts_changed": 1, "boards_changed": 3, "meetings_changed": 1}
    assert pack.preview(_plan()) == {
        "facts_changed": [],
        "facts": {},
        "boards_changed": 0,
        "meetings_changed": 0,
        "meetings": [],
        "kept_since_export": [],
    }


# ── Writes ───────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_apply_writes_each_part_through_its_service(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[Any] = []

    async def write_age_bands(conn: Any, staff: Any, key: str, *, child_age_max: Any, infant_age_max: Any) -> bool:
        calls.append(("ages", key, child_age_max, infant_age_max))
        return True

    async def set_no_hotel_nights(conn: Any, staff: Any, key: str, nights: list[int], *, reason: str) -> None:
        calls.append(("nights", key, nights, reason))

    async def update_ops(conn: Any, staff: Any, dep_id: str, changes: dict[str, Any]) -> None:
        calls.append(("ops", dep_id, changes))

    async def check_commercial(conn: Any, new: Any, before: Any, plan_id: Any) -> None:
        calls.append(("check", new["supplier_id"], before["supplier_id"], plan_id))

    monkeypatch.setattr(age_bands, "write_age_bands", write_age_bands)
    monkeypatch.setattr(sell_exceptions, "set_no_hotel_nights", set_no_hotel_nights)
    monkeypatch.setattr(departure_ops, "update_ops", update_ops)
    monkeypatch.setattr(trip_plan_prices, "check_commercial", check_commercial)
    conn = ScriptedConn()
    conn.on(
        "FROM booking.trip_plans WHERE id = $1::uuid FOR UPDATE",
        {"id": "p-1", "sellable": True, "supplier_id": "s-1", "default_channel": "b2b", "trip_style": None},
    )
    conn.on("WHERE p.source_system = 'cis' AND p.source_id = $1 AND d.start_date = $2", "d-new")
    plan = _plan()
    plan.pack = pack.TourFacts(
        commercial={"supplier_id": "s-2", "trip_style": "Private"},
        ages=(12, 2),
        nights=([2], REASON),
        meetings=[
            {"departure_id": "d-1", "start_date": START, "changes": {"meeting_time": time(9, 0)}},
            {"departure_id": None, "start_date": START, "changes": {"meeting_point": "Invented pier"}},
        ],
    )
    await pack.apply(conn, STAFF, plan)  # type: ignore[arg-type]
    assert calls == [
        ("check", "s-2", "s-1", "p-1"),
        ("ages", KEY, 12, 2),
        ("nights", KEY, [2], REASON),
        ("ops", "d-1", {"meeting_time": time(9, 0)}),
        ("ops", "d-new", {"meeting_point": "Invented pier"}),
    ]
    (update,) = conn.sql("UPDATE booking.trip_plans SET supplier_id")
    assert update == ("p-1", "s-2", "b2b", "Private", "it-1187")  # the channel it had stays
    (audit_row,) = conn.sql("INSERT INTO booking.audit_logs")
    assert "trip_plan.updated" in str(audit_row) and "price_setup_workbook" in str(audit_row)


@pytest.mark.asyncio
async def test_apply_without_a_pack_or_ops_write() -> None:
    conn = ScriptedConn()
    await pack.apply(conn, STAFF, _plan())  # type: ignore[arg-type]
    plan = _plan()
    plan.pack = pack.TourFacts()
    await pack.apply(conn, STAFF, plan)  # type: ignore[arg-type]
    assert conn.calls == []
    plan.pack = pack.TourFacts(meetings=[{"departure_id": "d-1", "start_date": START, "changes": {"x": 1}}])
    with pytest.raises(Forbidden):
        await pack.apply(conn, NO_OPS, plan)  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_export_facts_and_meetings() -> None:
    conn = ScriptedConn()
    conn.on(
        "LEFT JOIN booking.suppliers s ON s.id = p.supplier_id",
        [{"source_id": KEY, "supplier_code": "SUP-000101", "no_hotel_nights": [3], "no_hotel_nights_reason": REASON}],
    )
    conn.on("d.status <> 'cancelled' AND d.start_date > $2", [{"source_id": KEY, "start_date": START}])
    assert await pack.export_facts(conn, [KEY]) == {  # type: ignore[arg-type]
        KEY: {"supplier_code": "SUP-000101", "no_hotel_nights": [3], "no_hotel_reason": REASON}
    }
    assert await pack.export_meetings(conn, [KEY], TODAY) == [{"source_id": KEY, "start_date": START}]  # type: ignore[arg-type]
    assert conn.sql("d.status <> 'cancelled'") == [([KEY], TODAY)]


# ── Age bands (one write for the form and the workbook) ──────────────────────


def _age_conn(row: dict[str, Any] | None) -> ScriptedConn:
    return ScriptedConn().on("SELECT id::text AS id, child_age_max, infant_age_max FROM booking.trip_plans", row)


@pytest.mark.asyncio
async def test_write_age_bands() -> None:
    same = _age_conn({"id": "p-1", "child_age_max": 11, "infant_age_max": 1})
    assert await age_bands.write_age_bands(same, STAFF, KEY, child_age_max=11, infant_age_max=1) is False  # type: ignore[arg-type]
    assert same.sql("UPDATE booking.trip_plans") == []
    conn = _age_conn({"id": "p-1", "child_age_max": 11, "infant_age_max": 1})
    assert await age_bands.write_age_bands(conn, STAFF, KEY, child_age_max=12, infant_age_max=None) is True  # type: ignore[arg-type]
    assert conn.sql("UPDATE booking.trip_plans SET child_age_max") == [("p-1", 12, None, "it-1187")]
    assert any("trip_plan.age_bands_set" in str(a) for a in conn.sql("INSERT INTO booking.audit_logs"))


@pytest.mark.asyncio
async def test_write_age_bands_refuses() -> None:
    with pytest.raises(Invalid):
        await age_bands.write_age_bands(_age_conn(None), STAFF, KEY, child_age_max=4, infant_age_max=4)  # type: ignore[arg-type]
    with pytest.raises(NotFound):
        await age_bands.write_age_bands(_age_conn(None), STAFF, KEY, child_age_max=4, infant_age_max=1)  # type: ignore[arg-type]
    broken = _age_conn({"id": "p-1", "child_age_max": None, "infant_age_max": None})
    broken.on("UPDATE booking.trip_plans SET child_age_max", asyncpg.CheckViolationError("trip_plans_age_bands_chk"))
    with pytest.raises(Invalid):
        await age_bands.write_age_bands(broken, STAFF, KEY, child_age_max=4, infant_age_max=1)  # type: ignore[arg-type]
