"""Pricing > Seasons, the year timeline (AA-1320): every calendar that says something, for one year, in one read.

``GET /booking/pricing/season-timeline?year=``. A calendar is in the answer when its season differs from ``low`` on
some date (an approved range or its default season), when it has a stop-sale range (pending ones count, as in
:mod:`app.pricing.seasons`), or when an approved festive range names a holiday event, even one without dates yet.

The seasons come from :func:`app.pricing.seasons.load_many` and :meth:`~app.pricing.seasons.Calendar.segments` (THE
season function); :func:`year_view` is also what ``GET /booking/pricing/season-calendars/{id}?year=`` answers, so the
timeline and the calendar's own page cannot differ. ``festive`` names the holiday event behind each festive span;
``missing_events`` lists the events a calendar names that have no approved row in the year: no festive price then.

The number of queries is fixed, whatever the number of calendars. The caller runs it in one repeatable-read
transaction, so a range approved meanwhile is in all of the reads or in none. Inclusive end dates.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

import asyncpg

from app.auth.staff import Staff
from app.catalog import destinations
from app.errors import Forbidden
from app.pricing import seasons

CALENDARS_SQL = """
SELECT c.id::text AS id, c.name, c.owner_kind, c.destination_id::text AS destination_id,
       (SELECT count(*) FROM booking.trip_plans p WHERE p.season_calendar_id = c.id) AS plans
FROM booking.season_calendars c
ORDER BY c.owner_kind, c.name, c.id
"""
# The approved, not ended ranges that name a holiday event, one row per approved, not ended event row (year and name
# are NULL when the event has none): what a Span does not carry.
EVENT_RANGES_SQL = """
SELECT r.id::text AS range_id, r.calendar_id::text AS calendar_id, r.holiday_country::text AS country,
       r.holiday_code AS code, r.days_before, e.year, e.name
FROM booking.season_ranges r
LEFT JOIN booking.holiday_events e ON e.country_iso2 = r.holiday_country AND e.code = r.holiday_code
     AND e.status = 'approved' AND e.ended_at IS NULL
WHERE r.holiday_code IS NOT NULL AND r.status = 'approved' AND r.ended_at IS NULL
"""


@dataclass
class EventRange:
    """An approved festive range that names a holiday event; ``names`` = the event's name by year."""

    country: str
    code: str
    days_before: int
    names: dict[int, str] = field(default_factory=dict)


def _bounds(year: int) -> tuple[date, date]:
    return date(year, 1, 1), date(year + 1, 1, 1)


def _cut(spans: tuple[seasons.Span, ...], year: int) -> list[tuple[seasons.Span, dict[str, date]]]:
    """The spans that touch ``year``, each with its inclusive ``from`` / ``to`` inside the year."""
    start, end = _bounds(year)
    return [
        (s, {"from": max(s.start, start), "to": min(s.end, end) - seasons.ONE_DAY})
        for s in spans
        if s.start < end and start < s.end
    ]


def year_view(cal: seasons.Calendar, year: int) -> dict[str, Any]:
    """``segments`` (the season of every date of ``year``) and ``stop_sales`` of a calendar."""
    return {
        "segments": [
            {"from": s.start, "to": s.end - seasons.ONE_DAY, "season": s.code} for s in cal.segments(*_bounds(year))
        ],
        "stop_sales": [days for _, days in _cut(cal.stop_sales, year)],
    }


def festive_days(cal: seasons.Calendar, ranges: dict[str, EventRange], year: int) -> list[dict[str, Any]]:
    """The holiday event spans of ``year`` with their event. An event belongs to the year of its first day, so one
    over New Year, or its days before, also shows in the neighbour year under its own name."""
    out = []
    for span, days in _cut(cal.festive, year):
        rng = ranges[span.range_id or ""]
        first_day = span.start + timedelta(days=rng.days_before)
        out.append({**days, "country": rng.country, "code": rng.code, "name": rng.names[first_day.year]})
    return out


def missing_events(ranges: dict[str, EventRange], year: int) -> list[dict[str, str]]:
    missing = {(r.country, r.code) for r in ranges.values() if year not in r.names}
    return [{"country": country, "code": code} for country, code in sorted(missing)]


async def _event_ranges(conn: asyncpg.Connection) -> dict[str, dict[str, EventRange]]:
    """``{calendar_id: {range_id: EventRange}}``."""
    out: dict[str, dict[str, EventRange]] = {}
    for r in await conn.fetch(EVENT_RANGES_SQL):
        rng = out.setdefault(r["calendar_id"], {}).setdefault(
            r["range_id"], EventRange(r["country"], r["code"], int(r["days_before"]))
        )
        if r["year"] is not None:
            rng.names[int(r["year"])] = r["name"]
    return out


async def timeline(conn: asyncpg.Connection, staff: Staff, year: int) -> dict[str, Any]:
    """The calendars with something to show and their ``year`` (see the module doc)."""
    if not staff.can("pricing.read"):
        raise Forbidden("forbidden", "seasons are pricing data (pricing.read)")
    rows = await conn.fetch(CALENDARS_SQL)
    calendars = await seasons.load_many(conn, [r["id"] for r in rows])
    ranges = await _event_ranges(conn)
    shown = [r for r in rows if calendars[r["id"]].configured or calendars[r["id"]].stop_sales or ranges.get(r["id"])]
    places = await destinations.destinations_by_id(conn, [r["destination_id"] for r in shown])
    items = []
    for r in shown:
        cal, named = calendars[r["id"]], ranges.get(r["id"], {})
        place = places.get(r["destination_id"], {})
        items.append(
            {
                "calendar_id": r["id"],
                "name": r["name"],
                "owner_kind": r["owner_kind"],
                "country_iso2": place.get("country_code"),
                "country_name": place.get("country"),
                "plans": int(r["plans"]),
                **year_view(cal, year),
                "festive": festive_days(cal, named, year),
                "missing_events": missing_events(named, year),
            }
        )
    return {"year": year, "items": items}
