"""AA-1320 on a real PostgreSQL, as role ``booking``: ``GET /booking/pricing/season-timeline?year=``.

1. The timeline gives each calendar the same segments and stop-sale days as the calendar's own route; a pending season
   range is absent, a pending stop-sale range is there, a withdrawn one and an ended range are not.
2. A festive range names its holiday event, also over New Year; an event with no approved row in the year is missing.
3. The number of queries is the same with 1 and with 30 calendars; the route answers JSON dates and refuses a content
   creator (403).

Names, places and dates are invented."""

from __future__ import annotations

from datetime import date

import asyncpg
import httpx
import pytest

from app.auth.staff import Staff, current_staff, get_pool
from app.main import create_app
from app.pricing import season_timeline, seasons_admin
from app.settings import Settings
from tests.integration.test_aa1029_price_chain import (  # noqa: F401 — fixtures used by name
    CHECKER,
    MAKER,
    _staff,
    admin,
    pool,
)
from tests.integration.test_aa1091_price_versions import (  # noqa: F401 — fixtures used by name
    HANOI,
    Y,
    _approved_range,
    _calendar,
    _d,
    seasons_clean,
)

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

ATLANTIS = "d0000000-0000-4000-8000-000000000004"  # a stub place whose country is no ISO country
FEST = {"country": "VN", "code": "invented_fest"}


async def _event(conn: asyncpg.Connection, first: date, last: date, *, approve: bool = True) -> dict:
    made = await seasons_admin.propose_event(
        conn,
        _staff(MAKER),
        {"country_iso2": "VN", "code": "invented_fest", "name": f"Invented festival {first.year}", "date_from": first,
         "date_to": last, "reason": "Invented decree"},
    )  # fmt: skip
    if approve:
        await seasons_admin.decide_event(conn, _staff(CHECKER, "admin"), made["id"], "approve")
    return made


async def _timeline(pool: asyncpg.Pool, year: int) -> dict[str, dict]:  # noqa: F811
    async with pool.acquire() as conn, conn.transaction(isolation="repeatable_read", readonly=True):
        out = await season_timeline.timeline(conn, _staff(MAKER), year)
    assert out["year"] == year
    return {i["calendar_id"]: i for i in out["items"]}


async def test_the_timeline_equals_the_calendar_route_and_names_events(
    admin: asyncpg.Connection,  # noqa: F811
    pool: asyncpg.Pool,  # noqa: F811
    seasons_clean: None,  # noqa: F811
) -> None:
    maker, checker = _staff(MAKER), _staff(CHECKER, "admin")
    async with pool.acquire() as conn, conn.transaction():
        cal = await _calendar(conn)
        quiet = (
            await seasons_admin.create_calendar(
                conn, maker, {"owner_kind": "destination", "destination_id": ATLANTIS, "name": "Invented deep"}
            )
        )["id"]
        for calendar, code, month in ((cal, "high", 3), (cal, "low", 9), (quiet, "peak", 5)):
            await seasons_admin.propose_range(
                conn, maker, calendar,
                {"kind": "season", "season_code": code, "date_from": _d(month, 1), "date_to": _d(month, 20),
                 "note": "Waits"},
            )  # fmt: skip
    assert await _timeline(pool, Y) == {}  # pending season ranges say nothing yet

    async with pool.acquire() as conn, conn.transaction():
        await _approved_range(
            conn, cal, {"kind": "season", "season_code": "high", "date_from": _d(6, 1), "date_to": _d(7, 31)}
        )
        gone = await _approved_range(
            conn, cal, {"kind": "season", "season_code": "peak", "date_from": _d(11, 1), "date_to": _d(11, 9)}
        )
        await seasons_admin.decide_range(conn, maker, gone["id"], "end", "Moved")
        await seasons_admin.decide_range(conn, checker, gone["id"], "end_approve")
        await _approved_range(
            conn, cal,
            {"kind": "season", "season_code": "festive", "holiday_country": "VN", "holiday_code": "invented_fest",
             "days_before": 1, "days_after": 2},
        )  # fmt: skip
        stop = {"kind": "stop_sale", "date_from": _d(8, 1), "date_to": _d(8, 3), "note": "Closed"}
        await seasons_admin.propose_range(conn, maker, cal, stop)  # stays pending: counts
        taken_back = await seasons_admin.propose_range(
            conn, maker, cal, {**stop, "date_from": _d(10, 1), "date_to": _d(10, 2)}
        )
        await seasons_admin.decide_range(conn, maker, taken_back["id"], "withdraw", "Mistake")
        await _event(conn, _d(12, 30), _d(1, 1, Y + 1))  # over New Year
        await _event(conn, _d(2, 1, Y + 1), _d(2, 2, Y + 1), approve=False)  # pending: no dates, no name

    items = await _timeline(pool, Y)
    assert list(items) == [cal]  # the other calendar holds only a pending range
    item = items[cal]
    assert (item["country_iso2"], item["country_name"], item["owner_kind"]) == ("VN", "Vietnam", "destination")
    assert item["segments"] == [
        {"from": _d(1, 1), "to": _d(5, 31), "season": "low"},
        {"from": _d(6, 1), "to": _d(7, 31), "season": "high"},
        {"from": _d(8, 1), "to": _d(12, 28), "season": "low"},
        {"from": _d(12, 29), "to": _d(12, 31), "season": "festive"},
    ]
    assert item["stop_sales"] == [{"from": _d(8, 1), "to": _d(8, 3)}]
    name = f"Invented festival {Y}"
    assert item["festive"] == [{"from": _d(12, 29), "to": _d(12, 31), **FEST, "name": name}]
    assert item["missing_events"] == []

    after = (await _timeline(pool, Y + 1))[cal]
    assert after["festive"] == [{"from": _d(1, 1, Y + 1), "to": _d(1, 3, Y + 1), **FEST, "name": name}]
    assert after["missing_events"] == [FEST]

    for year, shown in ((Y, item), (Y + 1, after)):
        async with pool.acquire() as conn:
            detail = await seasons_admin.get_calendar(conn, maker, cal, year)
        assert (shown["segments"], shown["stop_sales"]) == (detail["segments"], detail["stop_sales"])


async def test_a_default_season_shows_and_an_unknown_country_stays_open(
    admin: asyncpg.Connection,  # noqa: F811
    pool: asyncpg.Pool,  # noqa: F811
    seasons_clean: None,  # noqa: F811
) -> None:
    async with pool.acquire() as conn, conn.transaction():
        cal = (
            await seasons_admin.create_calendar(
                conn, _staff(MAKER), {"owner_kind": "destination", "destination_id": ATLANTIS, "name": "Invented deep"}
            )
        )["id"]
        await seasons_admin.propose_default(conn, _staff(MAKER), cal, "high", "Busy")
    assert await _timeline(pool, Y) == {}  # a waiting default changes nothing
    async with pool.acquire() as conn, conn.transaction():
        await seasons_admin.decide_default(conn, _staff(CHECKER, "admin"), cal, approve=True)
    item = (await _timeline(pool, Y))[cal]
    assert item["segments"] == [{"from": _d(1, 1), "to": _d(12, 31), "season": "high"}]
    assert (item["country_iso2"], item["country_name"]) == (None, "Nowhere")


async def _queries(pool: asyncpg.Pool) -> tuple[int, int]:  # noqa: F811
    """How many calendars one timeline answers and how many reads it sends."""
    sent: list[str] = []

    def log(q: object) -> None:
        if q.query.lstrip().upper().startswith("SELECT"):  # type: ignore[attr-defined]
            sent.append(q.query)  # type: ignore[attr-defined]

    async with pool.acquire() as conn:
        await season_timeline.timeline(conn, _staff(MAKER), Y)  # asyncpg reads the types of a new connection once
        conn.add_query_logger(log)
        try:
            out = await season_timeline.timeline(conn, _staff(MAKER), Y)
        finally:
            conn.remove_query_logger(log)
    return len(out["items"]), len(sent)


async def test_the_number_of_queries_does_not_grow_and_the_route_answers(
    admin: asyncpg.Connection,  # noqa: F811
    pool: asyncpg.Pool,  # noqa: F811
    seasons_clean: None,  # noqa: F811
) -> None:
    fest = {"kind": "season", "season_code": "festive", "holiday_country": "VN", "holiday_code": "invented_fest"}
    async with pool.acquire() as conn, conn.transaction():
        await _event(conn, _d(2, 10), _d(2, 12))
        await _approved_range(conn, await _calendar(conn), fest)
    one = await _queries(pool)
    async with pool.acquire() as conn, conn.transaction():
        for n in range(29):
            made = await seasons_admin.create_calendar(
                conn,
                _staff(MAKER),
                {"owner_kind": "destination", "destination_id": f"aa132000-0000-4000-8000-{n:012d}",
                 "name": f"Invented place {n:02d}"},
            )  # fmt: skip
            await _approved_range(conn, made["id"], fest)
    many = await _queries(pool)
    assert (one[0], many[0]) == (1, 30)
    assert one[1] == many[1]

    app = create_app(Settings(database_url=None, environment="test"))
    who = {"staff": _staff(MAKER)}
    app.dependency_overrides[current_staff] = lambda: who["staff"]
    app.dependency_overrides[get_pool] = lambda: pool
    url = f"/booking/pricing/season-timeline?year={Y}"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://booking") as client:
        res = await client.get(url)
        assert res.status_code == 200, res.text
        items = res.json()["items"]
        assert len(items) == 30
        assert items[0]["festive"] == [
            {"from": f"{Y}-02-10", "to": f"{Y}-02-12", **FEST, "name": f"Invented festival {Y}"}
        ]
        who["staff"] = Staff("writer-1320", None, "Invented Writer", "content_creator", True, None)
        assert (await client.get(url)).status_code == 403
