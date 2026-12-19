"""AA-1448: the pure parts of hotels like DMCs (the fit check, the itinerary drop, the agency's hotel options and the
night swap the quote engine prices). Invented ids and names only; the end-to-end path is
tests/integration/test_aa1448_hotel_sources.py."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from app.b2b import booking_amend, dmc_choice, hotel_choice, tariff
from app.b2b.components import KIND_PLAN, LineAsk, LineCost
from app.b2b.errors import B2BError
from app.catalog import tour_hotels as th

PLAN = "a0000000-0000-4000-8000-000000001448"
LAKE, HILLS = "d1000000-0000-4000-8000-000000001448", "d2000000-0000-4000-8000-000000001448"
DMC_ROOM, AA_ROOM = "r1000000-0000-4000-8000-000000001448", "r2000000-0000-4000-8000-000000001448"


def _hotel(**kw: Any) -> dict[str, Any]:
    row = {"hotel_id": "aa-hotel", "destination_id": LAKE, "star_rating": 4, "hotel_status": "active",
           "room_status": "active", "room_hotel_id": "aa-hotel"}  # fmt: skip
    return {**row, **kw}


def _candidate(**kw: Any) -> th.Candidate:
    base: dict[str, Any] = {
        "night_no": 1,
        "duration_days": 3,
        "priced_by_package": False,
        "dmc": {"hotel_id": "dmc-hotel", "star_rating": 4},
        "hotel": _hotel(),
        "room_type_id": AA_ROOM,
        "night_destination_id": LAKE,
    }
    return th.Candidate(**{**base, **kw})


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({}, None),
        ({"hotel": _hotel(destination_id=HILLS)}, th.OTHER_DESTINATION),
        ({"hotel": _hotel(star_rating=3)}, th.CLASS_MISMATCH),
        ({"hotel": _hotel(star_rating=None)}, th.CLASS_UNKNOWN),
        ({"dmc": {"hotel_id": "dmc-hotel", "star_rating": None}}, th.CLASS_UNKNOWN),
        ({"night_no": 3}, th.NOT_IN_ITINERARY),
        ({"night_no": 0}, th.NOT_IN_ITINERARY),
        ({"duration_days": None}, th.NOT_IN_ITINERARY),
        ({"priced_by_package": True}, th.NOT_SEPARATE),
        ({"dmc": None}, th.NOT_SEPARATE),
        ({"night_destination_id": None}, th.DESTINATION_UNKNOWN),
        ({"hotel": _hotel(room_hotel_id="other-hotel")}, th.INACTIVE),
        ({"hotel": _hotel(hotel_status="inactive")}, th.INACTIVE),
        ({"dmc": {"hotel_id": "aa-hotel", "star_rating": 4}}, th.SAME_HOTEL),
    ],
)
def test_an_independent_hotel_fits_only_its_night(change: dict[str, Any], reason: str | None) -> None:
    assert th.write_refusal(_candidate(**change)) == reason
    if reason is not None:
        assert th.refuse(reason).status_code == 422 and th.REASONS[reason]


def _night(**kw: Any) -> dict[str, Any]:
    row = {"night_no": 1, "room_type_id": AA_ROOM, "hotel_id": "aa-hotel", "star_rating": 4, "active": True,
           "dmc_room_type_id": DMC_ROOM, "dmc_hotel_id": "dmc-hotel", "dmc_star_rating": 4,
           "hotel_display": "both"}  # fmt: skip
    return {**row, **kw}


def test_a_stored_night_prices_only_while_it_still_fits() -> None:
    assert th.live_refusal(_night(), False) is None
    assert th.live_refusal(_night(), True) == th.NOT_SEPARATE  # the tour is now priced by a DMC package
    assert th.live_refusal(_night(dmc_room_type_id=None), False) == th.NOT_SEPARATE
    assert th.live_refusal(_night(dmc_star_rating=5), False) == th.CLASS_MISMATCH
    assert th.live_refusal(_night(active=False), False) == th.INACTIVE


@pytest.mark.parametrize(
    ("row", "why"),
    [
        ({"night_no": 2, "duration_days": 3, "night_destination_id": LAKE}, None),
        ({"night_no": 3, "duration_days": 3, "night_destination_id": None}, "night_after_the_last_day"),
        ({"night_no": 1, "duration_days": 3, "night_destination_id": HILLS}, "night_destination_changed"),
        ({"night_no": 9, "duration_days": None, "night_destination_id": None}, None),  # unknown: kept
    ],
)
def test_the_sync_drops_a_night_only_on_evidence(row: dict[str, Any], why: str | None) -> None:
    assert th.off_itinerary({**row, "hotel_destination_id": LAKE}) == why


def test_the_choice_resolves_tour_row_then_every_tour_row_then_the_tour() -> None:
    assert hotel_choice.pick_mode(PLAN, "dmc", []) == "dmc"
    assert hotel_choice.pick_mode(PLAN, "dmc", [(None, "both")]) == "both"
    assert hotel_choice.pick_mode(PLAN, "dmc", [(None, "both"), (PLAN, "aa")]) == "aa"
    assert hotel_choice.pick_mode(PLAN, "aa", [("another-plan", "dmc")]) == "aa"


def test_options_per_choice_are_opaque_and_the_default_first() -> None:
    swaps = ((1, AA_ROOM),)
    assert hotel_choice.resolve(PLAN, "dmc", swaps) == []
    assert hotel_choice.resolve(PLAN, "aa", ()) == []  # no AA night prices: the tour prices as before
    (only,) = hotel_choice.resolve(PLAN, "aa", swaps)
    assert (only.default, only.swaps) == (True, swaps)
    first, second = hotel_choice.resolve(PLAN, "both", swaps)
    assert (first.default, first.swaps, second.default, second.swaps) == (True, (), False, swaps)
    refs = {first.ref, second.ref}
    assert len(refs) == 2 and all(r.startswith("opt_") and AA_ROOM not in r and PLAN not in r for r in refs)
    assert dmc_choice.option_out(dmc_choice.Option(second.ref, "", "", "", False, swaps)) == {
        "price_option_ref": second.ref,
        "default": False,
    }  # the agency sees a reference and the default only, never a hotel or its supplier


def test_swaps_keep_only_the_nights_that_price_today() -> None:
    rows = [_night(), _night(night_no=2, room_type_id="r3", dmc_room_type_id=None)]
    assert hotel_choice.swaps_of(rows, False) == ((1, AA_ROOM),)
    assert hotel_choice.swaps_of(rows, True) == ()


def _ask(swaps: tuple[tuple[int, str], ...]) -> LineAsk:
    return LineAsk("tour", f"tp:{PLAN}", date(2027, 3, 1), None, 2, 0, 0, hotel_swaps=swaps)


def test_the_swap_takes_the_dmc_hotel_part_out_of_the_night() -> None:
    parts = [
        {"day_no": 1, "room_type_id": DMC_ROOM, "service_id": None, "meal_plan": "HB"},
        {"day_no": 1, "room_type_id": "r-second", "service_id": None, "meal_plan": None},
        {"day_no": 1, "room_type_id": None, "service_id": "s-transfer", "meal_plan": None},
        {"day_no": 2, "room_type_id": "r-night2", "service_id": None, "meal_plan": None},
    ]
    assert hotel_choice.swap_nights(parts, _ask(())) == parts
    swapped = hotel_choice.swap_nights(parts, _ask(((1, AA_ROOM),)))
    assert [(p["day_no"], p["room_type_id"], p["service_id"]) for p in swapped] == [
        (1, AA_ROOM, None),  # one AA room for the night, the night's board kept
        (1, None, "s-transfer"),
        (2, "r-night2", None),
    ]
    assert swapped[0]["meal_plan"] == "HB"
    with pytest.raises(B2BError) as refused:  # the night has no hotel of the tour's own any more
        hotel_choice.swap_nights(parts, _ask(((3, AA_ROOM),)))
    assert refused.value.error == "invalid"


def test_an_amendment_reads_back_the_aa_nights() -> None:
    assert hotel_choice.parse_nights(None) == ()
    assert hotel_choice.parse_nights([f"1:{AA_ROOM}", "4:r-x"]) == ((1, AA_ROOM), (4, "r-x"))


def test_the_quote_line_keeps_the_aa_nights_it_was_priced_with() -> None:
    """The price note stores the AA nights (sorted), so an amendment never depends on today's assignments."""
    assert hotel_choice.note_nights(()) is None
    stored = hotel_choice.note_nights(((4, "r-x"), (1, AA_ROOM)))
    assert stored == [f"1:{AA_ROOM}", "4:r-x"]
    assert hotel_choice.parse_nights(stored) == ((1, AA_ROOM), (4, "r-x"))
    assert LineCost(kind=KIND_PLAN, aa_hotels=stored).notes(None) == {"aa_hotels": stored}
    assert LineCost(kind=KIND_PLAN).notes(None) == {}


def test_an_amendment_keeps_the_aa_hotel_of_the_original_quote() -> None:
    """The amendment reads the AA nights from the original line's price note (not from the assignments as they are
    today), like the DMC of a package-priced line."""
    assert "trip_plan_hotel_assignments" not in booking_amend.QUOTE_LINES_SQL
    assert "price_note->'aa_hotels'" in booking_amend.QUOTE_LINES_SQL
    line = {"line_no": 1, "line_ref": "tour", "component_id": f"tp:{PLAN}", "service_date": date(2031, 6, 1),
            "nights": None, "pax_adult": 2, "pax_child": 0, "pax_infant": 0, "rooms": "[]", "departure_id": None,
            "availability": "on_request", "meal_plan": None, "hotel_children": 0,
            "aa_hotel_nights": [f"1:{AA_ROOM}"]}  # fmt: skip
    party = booking_amend.Party(3, 0, 0)
    wanted = booking_amend.plan([line], old_start=date(2031, 6, 1), new_start=None, party=party)
    assert wanted.lines[0].ask.hotel_swaps == ((1, AA_ROOM),)
    plain = booking_amend.plan([{**line, "aa_hotel_nights": []}], old_start=date(2031, 6, 1), new_start=None,
                               party=party)  # fmt: skip
    assert plain.lines[0].ask.hotel_swaps == ()


def test_a_tariff_row_of_the_aa_hotels_shows_no_rrp() -> None:
    aa = dmc_choice.Option("opt_aa", "", "", "", False, ((1, AA_ROOM),))
    dmc = dmc_choice.Option("opt_dmc", "", "", "", True)
    item: dict[str, Any] = {"rrp_per_person": "100"}
    tariff._with_dmc(item, dmc, "")
    assert item == {"rrp_per_person": "100", "price_option_ref": "opt_dmc"}
    tariff._with_dmc(item, aa, "")
    assert item == {"rrp_per_person": None, "price_option_ref": "opt_aa"}
