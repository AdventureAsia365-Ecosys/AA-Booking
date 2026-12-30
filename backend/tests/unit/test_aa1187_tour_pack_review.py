"""AA-1187 step 3 review fixes, the tour pack without a database: a Room boards change that Import would refuse is a
Check problem (an inactive room type of the row, or an inactive item in the tour's copied set), and a stale prefilled
file (its hidden export base) keeps form edits made after the export, names a conflicting edit and shows each change
before and after. Invented tours, hotels, codes and places only."""

from __future__ import annotations

import io
from datetime import time, timedelta
from typing import Any

import pytest
from openpyxl import load_workbook

from app.catalog import price_import as pi
from app.catalog import price_import_pack as pack
from tests.unit.fakes import ScriptedConn
from tests.unit.test_aa1187_tour_pack import (
    KEY,
    NO_OPS,
    OTHER,
    POINT,
    REASON,
    STAFF,
    START,
    TODAY,
    Problems,
    _board,
    _book,
    _conn,
    _dep,
    _deps,
    _facts,
    _meet,
    _now,
    _plan,
    _rooms,
)

# ── Room boards: what Import would refuse is found at Check ─────────────────────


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
@pytest.mark.parametrize(
    ("file_series", "exported", "now", "outdated"),
    [
        ("1", None, None, True),  # a suggested code, never edited: the export base is empty (AA-1438)
        ("1", "SUP-000101", "s-1", True),  # an edited cell
        ("1", "SUP-000102", "s-1", False),  # as exported: the plan keeps the supplier it has
        ("2", None, None, False),
    ],
)
async def test_a_code_from_before_the_renumbering_never_sets_a_supplier(
    file_series: str, exported: str | None, now: str | None, outdated: bool
) -> None:
    tours = [{"_row": 2, "tour_key": KEY, "supplier_code": "SUP-000102", "trip_style": "Family"}]
    sheets = pi.Sheets(tours=tours, base=[_base_tour(supplier_code=exported)], code_series=file_series)
    current = _now() if now else _now(supplier_id=None, supplier_code=None, supplier_name=None)
    conn = _conn(current).on("supplier_test_code_seq", True)  # bk-115 is applied
    plans, report = {KEY: _plan()}, Problems()
    await pack.match(conn, sheets, plans, STAFF, report)  # type: ignore[arg-type]
    assert report.seen == ([("Tours", 2, "Supplier code", "supplier_code_outdated")] if outdated else [])
    commercial = plans[KEY].pack.commercial  # type: ignore[union-attr]
    assert commercial.get("supplier_id") == ("s-2" if file_series == "2" else None)
    assert commercial["trip_style"] == "Family"
    # Without an export base every code of an old file is refused.
    bare, report = pi.Sheets(tours=tours), Problems()
    await pack.match(conn, bare, plans, STAFF, report)  # type: ignore[arg-type]
    assert [seen[3] for seen in report.seen] == ["supplier_code_outdated"]


def test_every_price_workbook_says_its_code_series() -> None:
    assert pi.parse(pi.template(series="2")).code_series == "2"
    kept = pi.parse(pi.build_workbook([{"tour_key": KEY, "supplier_code": "SUP-000101"}], export_base=True))
    assert kept.code_series == "1" and kept.ignored_sheets == []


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
        "supplier": {"before": "SUP-000101 Amber Quay Travel", "after": "SUP-000102 Birch Lagoon Tours"},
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
    assert wb.sheetnames[-2:] == ["Export base", "Supplier code series"] and wb["Export base"].sheet_state == "hidden"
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
