"""AA-1369: what an AA tour price includes (``app.b2b.includes``), the tariff's ``includes`` block and CSV columns
(contract 1.16), the price workbench's ``inclusions`` check and the ``double_dinner`` warnings of a quote line (the
agency's answer line and the staff confirmation). No database; invented tours, hotels and services only."""

from __future__ import annotations

import csv
import io
import json
from datetime import date
from decimal import Decimal as D
from typing import Any

import asyncpg
import pytest

from app.b2b import includes, tariff
from app.b2b.components import LineCost
from app.catalog import cost_sheet, price_readiness
from app.catalog import price_workbench as pw
from app.routers.b2b import QuoteLine
from app.routers.b2b_tariff import TariffItem
from tests.unit.fakes import ScriptedConn
from tests.unit.test_aa1030_tariff import ON, PLAN_A, Conn, _row
from tests.unit.test_aa1030_tariff import wired as wired  # noqa: F401 — the tariff's priced-lines fixture

PLAN = "13690000-0000-4000-8000-000000000001"
KEY = "aa136900-0000-4000-8000-000000000001"


def _room(day: int, board: str | None = None, plan: str = PLAN) -> dict[str, Any]:
    return {"plan_id": plan, "day_no": day, "room_type_id": f"rt-{day}", "meal_plan": board, "service_type": None,
            "service_title": None}  # fmt: skip


def _meal(day: int, title: str, plan: str = PLAN) -> dict[str, Any]:
    return {"plan_id": plan, "day_no": day, "room_type_id": None, "meal_plan": None, "service_type": "meal",
            "service_title": title}  # fmt: skip


def _service(day: int, kind: str = "transfer", plan: str = PLAN) -> dict[str, Any]:
    return {"plan_id": plan, "day_no": day, "room_type_id": None, "meal_plan": None, "service_type": kind,
            "service_title": "Invented airport transfer"}  # fmt: skip


def _tour(rows: list[dict[str, Any]], inclusions: str = "", exclusions: str = "", board: str = "BB") -> includes.Tour:
    return includes.Tour(includes.basis_from_components(rows, board), inclusions, exclusions)


# ── The basis and the block ──────────────────────────────────────────────────


def test_the_basis_counts_nights_with_their_board_and_meal_services_by_kind() -> None:
    rows = [_room(1), _room(2), _room(3), _room(4), _room(5, "HB"), _room(5, "FB"), _meal(2, "Invented river dinner"),
            _meal(3, "Seafood Dinner"), _meal(4, "Picnic lunch"), _meal(4, "Tea ceremony"), _service(1)]  # fmt: skip
    basis = includes.basis_from_components(rows, "BB")
    assert basis.source == includes.SOURCE_COMPONENTS
    assert [(n.day_no, n.board) for n in basis.nights] == [(1, "BB"), (2, "BB"), (3, "BB"), (4, "BB"), (5, "HB")]
    assert includes.hotel_nights(basis) == [{"meal_plan": "BB", "nights": 4}, {"meal_plan": "HB", "nights": 1}]
    assert includes.meal_services(basis) == {"breakfast": 0, "lunch": 1, "dinner": 2, "other": 1}
    assert includes.summary_text(basis) == "4 nights BB, 1 night HB, 1 lunch, 2 dinners, 1 other meal"


def test_a_tour_without_components_has_no_basis_and_no_summary() -> None:
    basis = includes.basis_from_components([], "BB")
    assert basis == includes.Basis()
    block = includes.block(includes.Tour(basis, "Invented guide\nWater", ""))
    assert block == {
        "source": "none",
        "summary": None,
        "hotel_nights": [],
        "meal_services": {"breakfast": 0, "lunch": 0, "dinner": 0, "other": 0},
        "inclusions": ["Invented guide", "Water"],
        "exclusions": [],
    }
    assert includes.summary_text(includes.basis_from_components([_service(1)], "BB")) is None


def test_the_board_of_a_night_without_one_is_the_default_and_room_only_without_a_default() -> None:
    assert includes.basis_from_components([_room(1)], "HB").nights[0].board == "HB"
    assert includes.basis_from_components([_room(1)], None).nights[0].board == "RO"


def test_cis_text_is_split_into_bounded_lines() -> None:
    text = "• Accommodation in twin share\r\n- Daily breakfast; Invented boat trip\n\n * English speaking guide · Water"
    assert includes.lines(text) == [
        "Accommodation in twin share",
        "Daily breakfast",
        "Invented boat trip",
        "English speaking guide",
        "Water",
    ]
    many = "\n".join(f"Line {i} " + "x" * 400 for i in range(includes.MAX_LINES + 5))
    out = includes.lines(many)
    assert len(out) == includes.MAX_LINES and all(len(line) == includes.MAX_LINE_CHARS for line in out)
    assert includes.lines(None) == [] and includes.lines("  \n ") == []


def test_a_route_with_a_spaced_hyphen_stays_one_line() -> None:
    text = "- Private transfer Hanoi - Halong Bay by car\n* Invented cruise * 2 days"
    assert includes.lines(text) == ["Private transfer Hanoi - Halong Bay by car", "Invented cruise * 2 days"]


# Invented sample in the style of a hard-wrapped CIS inclusions text (S303 live check, no real tour data).
WRAPPED = (
    "Accommodation in twin share rooms at the invented hotels listed or similar\n"
    "Daily breakfast at the hotel\n"
    "Private Airport Transfer and\n"
    "Hotel transfers by air-conditioned car\n"
    "English speaking guide on the days listed in the itinerary,\n"
    "provided for a minimum of 4 full paying person. .\n"
    "Entrance fees to the sites in the programme\n"
    "and one bottle of water per person per day"
)


def test_hard_wrapped_inclusions_are_joined_into_whole_lines() -> None:
    assert includes.lines(WRAPPED) == [
        "Accommodation in twin share rooms at the invented hotels listed or similar",
        "Daily breakfast at the hotel",
        "Private Airport Transfer and Hotel transfers by air-conditioned car",
        "English speaking guide on the days listed in the itinerary, provided for a minimum of 4 full paying person.",
        "Entrance fees to the sites in the programme and one bottle of water per person per day",
    ]


@pytest.mark.parametrize(
    ("text", "out"),
    [
        # A line that ends a sentence keeps its break, even before a lower-case line.
        ("Invented cruise on day 2.\nlunch on board", ["Invented cruise on day 2.", "lunch on board"]),
        ("Hotel nights: \ntwin share", ["Hotel nights:", "twin share"]),
        # A bullet is never joined to the line before it.
        ("Transfer and\n- airport pick-up", ["Transfer and", "airport pick-up"]),
        ("Daily breakfast\n• lunch on day 2", ["Daily breakfast", "lunch on day 2"]),
        # A capitalised line without a full stop before it is a new item (CIS lists often have no full stops) ...
        (
            "Daily breakfast\nA welcome dinner\nPlan A\nDaily water",
            ["Daily breakfast", "A welcome dinner", "Plan A", "Daily water"],
        ),
        # ... unless it starts with and / or / &, or the line before ends with a word that cannot end an item.
        ("Boat trip\nAnd kayaking\nBikes\n& helmets", ["Boat trip And kayaking", "Bikes & helmets"]),
        ("Two nights in the\nInvented Lodge", ["Two nights in the Invented Lodge"]),
        # A list written in lower case without full stops keeps one item per line ...
        (
            "Not included:\ninternational flights\nvisa fees\npersonal expenses and tips",
            ["Not included:", "international flights", "visa fees", "personal expenses and tips"],
        ),
        ("breakfast daily\nlunch on day 2", ["breakfast daily", "lunch on day 2"]),
        # ... a lower-case line carries on only after a comma or when it starts with a connective (lower case only).
        ("Guide on the days listed,\nprovided on request", ["Guide on the days listed, provided on request"]),
        ("One bottle of water\nper person per day", ["One bottle of water per person per day"]),
        ("Hotels\nincluding taxes\nboat tickets", ["Hotels including taxes", "boat tickets"]),
        ("Private car\nWith driver", ["Private car", "With driver"]),
        ("Daily breakfast,\nLunch on day 2", ["Daily breakfast,", "Lunch on day 2"]),
        # Windows line breaks and blank lines; a blank line is a real break.
        ("Transfers by car\r\nwith driver\r\n\r\nguide fees", ["Transfers by car with driver", "guide fees"]),
        # A doubled full stop reads as one; an ellipsis and decimals stay.
        ("Minimum 2 persons. . Water 0.5L...", ["Minimum 2 persons. Water 0.5L..."]),
    ],
)
def test_unwrap_keeps_real_breaks_bullets_and_new_items(text: str, out: list[str]) -> None:
    assert includes.lines(text) == out


def test_unwrapped_text_still_feeds_the_coverage_mentions() -> None:
    assert includes.unwrap("Accommodation with\nbreakfast and\ndinner") == "Accommodation with breakfast and dinner"
    assert includes.unwrap(None) == "" and includes.unwrap("") == ""


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("Mineral water 0.5L per day", set()),
        ("Drinking water (1.5 l) on the bus", set()),
        ("1L water per person", set()),
        ("Meals: 3B, 2L, 1D", {"breakfast", "lunch", "dinner", "meals"}),
        ("4B/2L/3D", {"breakfast", "lunch", "dinner"}),
        ("2l and 3d", set()),  # lower case is not a meal count
        ("Accommodation on half-board basis", {"hotel", "breakfast", "dinner"}),
        ("Full-board on the cruise", {"breakfast", "lunch", "dinner"}),
        ("Half board", {"breakfast", "dinner"}),
    ],
)
def test_mentions_read_meal_counts_and_board_spellings_without_bottle_sizes(text: str, said: set[str]) -> None:
    assert includes.mentions(text) == said


def test_half_board_spelled_with_a_hyphen_matches_priced_half_board_nights() -> None:
    tour = _tour([_room(1, "HB"), _room(2, "HB")], "Accommodation on half-board basis")
    assert includes.coverage(tour) == []
    water = _tour([_room(1)], "Hotel, daily breakfast, mineral water 0.5L per day")
    assert includes.coverage(water) == []  # the bottle size is not a lunch


@pytest.mark.parametrize(
    ("title", "kind"),
    [("Invented Breakfast buffet", "breakfast"), ("LUNCH at a farm", "lunch"), ("Farewell supper", "dinner"),
     ("Cooking class", "other"), (None, "other")],
)  # fmt: skip
def test_a_meal_service_kind_comes_from_its_title(title: str | None, kind: str) -> None:
    assert includes.meal_kind(title) == kind


# ── The check: CIS inclusions against what is priced ─────────────────────────


def test_inclusions_that_match_the_priced_nights_and_meals_raise_nothing() -> None:
    tour = _tour([_room(1), _room(2, "HB")], "Hotel accommodation\nDaily breakfast\nDinner on day 2")
    assert includes.coverage(tour) == []


def test_a_meal_or_hotel_the_inclusions_mention_but_nothing_prices_is_flagged() -> None:
    found = includes.coverage(_tour([_meal(1, "Invented dinner")], "3 nights hotel, 2L, daily breakfast, dinner"))
    codes = {(f["code"], f["item"]) for f in found}
    assert ("inclusion_not_priced", "hotel") in codes
    assert ("inclusion_not_priced", "breakfast") in codes
    assert ("inclusion_not_priced", "lunch") in codes
    assert ("inclusion_not_priced", "dinner") not in codes  # the dinner service covers it
    lunch = next(f for f in found if f["item"] == "lunch")
    assert lunch["reason"] == (
        "The CIS inclusions mention lunch, but no priced hotel night includes lunch (FB or AI)"
        " and no lunch service is priced"
    )


def test_generic_meals_are_flagged_only_when_no_meal_is_priced() -> None:
    assert [f["item"] for f in includes.coverage(_tour([_room(1)], "Hotel; meals as per itinerary", board="RO"))] == [
        "meals"
    ]
    assert includes.coverage(_tour([_room(1)], "Hotel; meals as per itinerary")) == []  # BB nights price breakfasts


def test_what_is_priced_but_not_in_the_inclusions_is_flagged_the_other_way() -> None:
    found = includes.coverage(_tour([_room(1, "HB"), _room(2)], "Daily breakfast\nEnglish speaking guide"))
    assert [(f["code"], f["item"]) for f in found] == [
        ("priced_not_included", "hotel"),
        ("priced_not_included", "dinner"),
    ]
    assert found[0]["reason"] == "A hotel is priced (2 hotel nights), but the CIS inclusions do not mention it"
    assert found[1]["reason"] == "Dinner is priced (HB nights), but the CIS inclusions do not mention it"


def test_a_meal_the_exclusions_list_while_it_is_priced_is_flagged() -> None:
    tour = _tour([_room(1), _meal(1, "Invented night market dinner")], "Hotel, breakfast", "Dinners; drinks")
    assert [(f["code"], f["item"], f["reason"]) for f in includes.coverage(tour)] == [
        ("excluded_but_priced", "dinner", "The CIS exclusions list dinner, but it is priced (1 dinner service)")
    ]


def test_nothing_is_compared_without_components_or_without_inclusions_text() -> None:
    assert includes.coverage(_tour([], "Hotel, all meals")) == []
    assert includes.coverage(_tour([_room(1, "FB")], "   ")) == []


# ── The database part ────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_for_plans_reads_components_and_cis_text_per_plan() -> None:
    conn = ScriptedConn().on("s.title AS service_title", [_room(1), _meal(1, "Dinner")])
    conn.on("FROM catalog.v_tour t", [{"source_id": KEY, "inclusions": "Hotel", "exclusions": "Tips"}])
    out = await includes.for_plans(conn, {PLAN: KEY}, "HB")  # type: ignore[arg-type]
    tour = out[PLAN]
    assert tour.catalog and tour.inclusions == "Hotel" and tour.exclusions == "Tips"
    assert includes.summary_text(tour.basis) == "1 night HB, 1 dinner"
    assert await includes.for_plans(conn, {}, "BB") == {}  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_an_unreadable_catalog_leaves_the_cis_text_out() -> None:
    conn = ScriptedConn().on("s.title AS service_title", [_room(1)])
    conn.on("FROM catalog.v_tour t", asyncpg.InsufficientPrivilegeError("denied"))
    tour = (await includes.for_plans(conn, {PLAN: KEY}, "BB"))[PLAN]  # type: ignore[arg-type]
    assert not tour.catalog and tour.inclusions == "" and includes.summary_text(tour.basis) == "1 night BB"


# ── The tariff (contract 1.16) ───────────────────────────────────────────────


@pytest.mark.asyncio
async def test_the_tariff_row_carries_what_the_price_includes_and_the_csv_the_same(
    wired: dict[str, Any],
) -> None:
    parts = [_room(1, plan=PLAN_A), _room(2, plan=PLAN_A), _meal(2, "Invented dinner", plan=PLAN_A)]
    texts = [{"source_id": "tour-a", "inclusions": "=2 nights hotel\nDinner on day 2", "exclusions": "Drinks"}]
    out = await tariff.build(
        Conn([_row(PLAN_A, "tour-a", 2, 2)], tour_parts=parts, texts=texts), partner_id="p", currency="USD", on=ON
    )
    (item,) = out["items"]
    assert item["includes"] == {
        "source": "components",
        "summary": "2 nights BB, 1 dinner",
        "hotel_nights": [{"meal_plan": "BB", "nights": 2}],
        "meal_services": {"breakfast": 0, "lunch": 0, "dinner": 1, "other": 0},
        "inclusions": ["=2 nights hotel", "Dinner on day 2"],
        "exclusions": ["Drinks"],
    }
    TariffItem.model_validate(tariff.agency_view({**out, "fx": _fx()})["items"][0])
    rows = list(csv.reader(io.StringIO(tariff.to_csv(out))))
    assert rows[0][-5:] == ["includes", "cis_inclusions", "cis_exclusions", "dmc_ref", "dmc_name"]
    assert rows[1][-5:] == ["2 nights BB, 1 dinner", "'=2 nights hotel | Dinner on day 2", "Drinks", "", ""]


def _fx() -> dict[str, str]:
    return {"base_currency": "USD", "quote_currency": "USD", "rate_per_usd": "1", "rate_date": ON, "source": "base"}


def test_attach_leaves_a_tour_it_has_no_read_for_without_a_block() -> None:
    items = [{"tour": {"source_system": "cis", "source_id": "tour-x"}}]
    assert includes.attach(items, [{"source_id": "tour-x", "plan_id": "p-x"}], {})[0]["includes"] is None


# ── The price workbench ──────────────────────────────────────────────────────


def test_the_workbench_check_lists_the_reasons_and_never_moves_the_next_step() -> None:
    from tests.unit.test_aa1091_price_workbench import _row as wb_row

    tour = _tour([_room(1)], "Hotel; daily breakfast; dinner every night")
    row = pw.workbench_row(wb_row(), pw.Extra(), has_rule=True, tour=tour)
    check = row["checks"]["inclusions"]
    assert check["ok"] is False and check["compared"] is True
    assert [r["item"] for r in check["reasons"]] == ["dinner"]
    assert "inclusions" in row["missing"]
    assert row["next_step"] == pw.workbench_row(wb_row(), pw.Extra(), has_rule=True)["next_step"]
    assert pw.inclusions_check(None) == {"ok": True, "compared": False, "reasons": []}
    unread = includes.Tour(tour.basis, "Hotel", "", catalog=False)
    assert pw.inclusions_check(unread)["compared"] is False


@pytest.mark.asyncio
async def test_the_workbench_read_compares_every_plan_and_counts_the_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.unit.test_aa1091_price_workbench import _row as wb_row

    plan = price_readiness.Plan(PLAN, KEY, False)
    pricing = cost_sheet.Pricing(ON, {}, {}, board="BB")
    facts = price_readiness.Facts(ON, pricing, [plan], {}, [])

    async def load(conn: Any, on: date, plan_ids: Any = None) -> Any:
        return facts

    async def resolve(conn: Any, f: Any, rated: Any) -> list[dict[str, Any]]:
        return [wb_row(tour_key=KEY)]

    monkeypatch.setattr(price_readiness, "load", load)
    monkeypatch.setattr(price_readiness, "resolve", resolve)
    conn = ScriptedConn().on("s.title AS service_title", [_room(1), _room(2)])
    conn.on("FROM catalog.v_tour t", [{"source_id": KEY, "inclusions": "Hotel, lunch", "exclusions": ""}])
    conn.on("FROM booking.trip_plans p LEFT JOIN (SELECT trip_plan_id, count(*) AS n, min(start_date)", [])
    out = await pw.build(conn, on=ON, missing_check="inclusions")  # type: ignore[arg-type]
    (item,) = out["items"]
    assert [r["item"] for r in item["checks"]["inclusions"]["reasons"]] == ["lunch", "breakfast"]
    assert out["summary"]["by_missing"]["inclusions"] == 1
    rows, _ = await pw.rows(conn, ON)  # type: ignore[arg-type]  # the My work card: no comparison
    assert rows[0]["checks"]["inclusions"]["compared"] is False


# ── double_dinner on the quote line and the staff confirmation ───────────────


def test_line_warnings_keep_the_double_dinner_warnings_of_the_price_note() -> None:
    warn = {"code": "double_dinner", "date": "2027-01-02", "meal_plan": "HB"}
    note = {"board": {"meal_plan": None, "warnings": [warn]}}
    assert includes.line_warnings(note) == [{"code": "double_dinner", "date": "2027-01-02", "meal_plan": "HB"}]
    assert includes.line_warnings(None) == [] and includes.line_warnings({"supply": {"x": 1}}) == []
    line = QuoteLine.model_validate(
        {"line_ref": "l1", "b2b_price": {"amount": "1.00", "currency": "USD"}, "unit": "per_person",
         "availability": "available", "warnings": includes.line_warnings(note)}
    )  # fmt: skip
    assert line.warnings[0].meal_plan == "HB" and QuoteLine.model_validate(
        {"line_ref": "l2", "b2b_price": {"amount": "1.00", "currency": "USD"}, "unit": "per_person",
         "availability": "available"}
    ).warnings == []  # fmt: skip


def test_the_warning_never_changes_the_cost_of_the_line() -> None:
    warn = [{"code": "double_dinner", "date": "2027-01-02", "meal_plan": "HB"}]
    plain = LineCost(kind="trip_plan", costs=[(D("82"), "USD")])
    flagged = LineCost(kind="trip_plan", costs=[(D("82"), "USD")], board={"meal_plan": None, "warnings": warn})
    assert plain.costs == flagged.costs
    assert includes.line_warnings(flagged.notes(None)) == warn and includes.line_warnings(plain.notes(None)) == []


def test_the_stored_warnings_read_for_the_confirmation_and_the_desk() -> None:
    stored = json.dumps([{"code": "double_dinner", "date": "2027-01-02", "meal_plan": "FB"}])
    assert includes.stored_warnings(stored) == [{"code": "double_dinner", "date": "2027-01-02", "meal_plan": "FB"}]
    assert includes.stored_warnings(None) == []
