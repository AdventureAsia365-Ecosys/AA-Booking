"""AA-1320: the year timeline of the season calendars (``app/pricing/season_timeline.py``) without a database: which
calendars it answers, dates cut to the year with inclusive ends, the holiday event behind a festive span, the events
with no approved row in the year, and a country that is null when unknown. Invented names and places."""

from __future__ import annotations

from datetime import date
from typing import Any

import asyncpg
import pytest

from app.auth.staff import Staff
from app.errors import Forbidden
from app.pricing import season_timeline, seasons
from app.pricing.season_timeline import EventRange
from tests.unit.fakes import ScriptedConn

BUYER = Staff("buyer-1320", None, "Invented Buyer", "contracting", True, None)
WRITER = Staff("writer-1320", None, "Invented Writer", "content_creator", True, None)
PLACE = "aa132000-0000-4000-8000-0000000000d1"


def _head(ident: str, *, kind: str = "destination", default: str = "low", plans: int = 0) -> dict[str, Any]:
    return {
        "id": ident,
        "name": f"Invented {ident}",
        "owner_kind": kind,
        "destination_id": PLACE if kind == "destination" else None,
        "plans": plans,
        "default_season": default,
    }


def _range(ident: str, calendar: str, **over: Any) -> dict[str, Any]:
    row = {
        "id": ident,
        "calendar_id": calendar,
        "kind": "season",
        "season_code": "high",
        "date_from": None,
        "date_to": None,
        "holiday_country": None,
        "holiday_code": None,
        "days_before": 0,
        "days_after": 0,
    }
    return {**row, **over}


def _conn(
    heads: list[dict[str, Any]],
    ranges: list[dict[str, Any]],
    events: list[dict[str, Any]],
    places: Any,
) -> ScriptedConn:
    """The fixed reads of one timeline: calendars, their ranges, the event rows (twice) and the places."""
    named = [
        {"range_id": r["id"], "calendar_id": r["calendar_id"], "country": r["holiday_country"],
         "code": r["holiday_code"], "days_before": r["days_before"], "year": e.get("year"), "name": e.get("name")}
        for r in ranges if r["holiday_code"]
        for e in ([e for e in events if (e["country"], e["code"]) == (r["holiday_country"], r["holiday_code"])] or [{}])
    ]  # fmt: skip
    return ScriptedConn(
        [
            ("AS plans FROM booking.season_calendars c", heads),
            ("c.default_season, c.name FROM booking.season_calendars c", heads),
            ("FROM booking.season_ranges r LEFT JOIN booking.holiday_events e", named),
            ("FROM booking.season_ranges r WHERE r.calendar_id = ANY", ranges),
            ("FROM booking.holiday_events e WHERE", events),
            ("FROM catalog.v_destination d", places),
        ]
    )


def _event(first: date, end: date, name: str) -> dict[str, Any]:
    return {"country": "VN", "code": "invented_fest", "date_from": first, "date_to": end, "year": first.year,
            "name": name}  # fmt: skip


VIETNAM = [{"destination_id": PLACE, "name": "Invented Bay", "country": "Vietnam", "country_code": "VN"}]


@pytest.mark.asyncio
async def test_only_calendars_that_say_something_are_answered() -> None:
    heads = [_head("quiet"), _head("fixed", plans=3), _head("closed"), _head("raised", default="high"),
             _head("named"), _head("supplier", kind="supplier_contract", default="peak")]  # fmt: skip
    ranges = [
        _range("r1", "fixed", date_from=date(2031, 7, 1), date_to=date(2031, 9, 1)),
        _range("r2", "closed", kind="stop_sale", season_code=None, date_from=date(2030, 12, 30),
               date_to=date(2031, 1, 3)),
        _range("r3", "named", season_code="festive", holiday_country="VN", holiday_code="invented_fest"),
    ]  # fmt: skip
    out = await season_timeline.timeline(_conn(heads, ranges, [], VIETNAM), BUYER, 2031)
    items = {i["calendar_id"]: i for i in out["items"]}
    assert out["year"] == 2031 and list(items) == ["fixed", "closed", "raised", "named", "supplier"]
    assert items["fixed"] == {
        "calendar_id": "fixed",
        "name": "Invented fixed",
        "owner_kind": "destination",
        "country_iso2": "VN",
        "country_name": "Vietnam",
        "plans": 3,
        "segments": [
            {"from": date(2031, 1, 1), "to": date(2031, 6, 30), "season": "low"},
            {"from": date(2031, 7, 1), "to": date(2031, 8, 31), "season": "high"},
            {"from": date(2031, 9, 1), "to": date(2031, 12, 31), "season": "low"},
        ],
        "stop_sales": [],
        "festive": [],
        "missing_events": [],
    }
    assert items["closed"]["stop_sales"] == [{"from": date(2031, 1, 1), "to": date(2031, 1, 2)}]
    # a festive range whose event has no dates at all still shows, and says what is missing
    assert items["named"]["festive"] == []
    assert items["named"]["missing_events"] == [{"country": "VN", "code": "invented_fest"}]
    assert (items["supplier"]["country_iso2"], items["supplier"]["country_name"]) == (None, None)


@pytest.mark.asyncio
async def test_an_unreadable_catalog_leaves_the_country_out() -> None:
    conn = _conn([_head("raised", default="high")], [], [], asyncpg.InsufficientPrivilegeError("no grant"))
    (item,) = (await season_timeline.timeline(conn, BUYER, 2031))["items"]
    assert (item["country_iso2"], item["country_name"]) == (None, None)
    assert [s["season"] for s in item["segments"]] == ["high"]


@pytest.mark.asyncio
async def test_an_event_over_new_year_shows_in_both_years_under_its_own_name() -> None:
    fest = _range("r1", "c", season_code="festive", holiday_country="VN", holiday_code="invented_fest",
                  days_before=2, days_after=1)  # fmt: skip
    events = [_event(date(2030, 12, 30), date(2031, 1, 3), "Fest 2030"),
              _event(date(2032, 1, 2), date(2032, 1, 4), "Fest 2032")]  # fmt: skip
    conn = _conn([_head("c")], [fest], events, VIETNAM)
    who = {"country": "VN", "code": "invented_fest"}
    (item,) = (await season_timeline.timeline(conn, BUYER, 2031))["items"]
    # 30 Dec 2030 to 2 Jan 2031 and one day after; the two days before 2 January 2032 start on 31 December 2031
    assert item["festive"] == [
        {"from": date(2031, 1, 1), "to": date(2031, 1, 3), **who, "name": "Fest 2030"},
        {"from": date(2031, 12, 31), "to": date(2031, 12, 31), **who, "name": "Fest 2032"},
    ]
    assert item["missing_events"] == [who]  # 2031 has no row of its own
    (item,) = (await season_timeline.timeline(conn, BUYER, 2030))["items"]
    assert item["festive"] == [{"from": date(2030, 12, 28), "to": date(2030, 12, 31), **who, "name": "Fest 2030"}]
    assert item["missing_events"] == []


def test_a_missing_event_is_named_once_per_calendar() -> None:
    ranges = {
        "a": EventRange("VN", "tet_like", 0, {2030: "Old"}),
        "b": EventRange("VN", "tet_like", 3, {2030: "Old"}),
        "c": EventRange("LA", "water_fest", 0),
        "d": EventRange("TH", "there", 0, {2031: "There"}),
    }
    assert season_timeline.missing_events(ranges, 2031) == [
        {"country": "LA", "code": "water_fest"},
        {"country": "VN", "code": "tet_like"},
    ]


def test_the_year_is_cut_at_its_edges_and_the_last_allowed_year_works() -> None:
    cal = seasons.Calendar(
        default="low",
        fixed=(seasons.Span(date(2027, 12, 1), date(2028, 3, 1), "peak"),),
        stop_sales=(
            seasons.Span(date(2028, 2, 29), date(2028, 3, 1)),
            seasons.Span(date(2029, 1, 1), date(2029, 2, 1)),
        ),
    )
    assert season_timeline.year_view(cal, 2028) == {
        "segments": [
            {"from": date(2028, 1, 1), "to": date(2028, 2, 29), "season": "peak"},
            {"from": date(2028, 3, 1), "to": date(2028, 12, 31), "season": "low"},
        ],
        "stop_sales": [{"from": date(2028, 2, 29), "to": date(2028, 2, 29)}],
    }
    assert season_timeline.year_view(cal, 2100)["segments"] == [
        {"from": date(2100, 1, 1), "to": date(2100, 12, 31), "season": "low"}
    ]


@pytest.mark.asyncio
async def test_reading_needs_pricing_read() -> None:
    conn = ScriptedConn()
    with pytest.raises(Forbidden):
        await season_timeline.timeline(conn, WRITER, 2031)
    assert conn.calls == []
