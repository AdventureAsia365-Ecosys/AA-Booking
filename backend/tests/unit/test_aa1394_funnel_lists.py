"""AA-1394 — every number of the business owner's Today opens a list with the same total (live check of 09/12/2026):
the B2B funnel's quotes priced and holds placed open the B2B desk tabs "Quotes" and "Holds"
(:mod:`app.b2b.funnel_lists`), the sellable card's served counts open the price workbench filtered to the served tours,
the agency terms queue opens the draft clauses. Here: the tile's count query is the list's own (same FROM, same WHERE,
same arguments), and the served filter of the workbench gives the card's numbers. Real rows:
tests/integration/test_aa1394_owner_today.py."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any

import pytest

from app.auth.staff import Staff
from app.b2b import funnel_lists
from app.catalog import price_workbench
from app.owner_today import business
from tests.unit.fakes import VIEW_READY_FRAGMENT, ScriptedConn

DEC_1 = datetime(2026, 12, 1, tzinfo=UTC)
JAN_1 = datetime(2027, 1, 1, tzinfo=UTC)


def _where_of(sql: str, what: str) -> str:
    """The FROM ... WHERE part of a list statement (from its main FROM up to ORDER BY)."""
    body = sql[sql.index(f"FROM booking.b2b_{what} x") :]
    return body.split(" ORDER BY ")[0]


def test_period_args_cover_whole_utc_days() -> None:
    assert funnel_lists.period_args(date(2026, 12, 1), date(2026, 12, 31)) == [DEC_1, JAN_1]
    assert funnel_lists.period_args(None, None) == [None, None]


@pytest.mark.asyncio
@pytest.mark.parametrize("what", ["quotes", "holds"])
async def test_the_tile_count_is_the_list_total_query(what: str) -> None:
    """The funnel number (:func:`business.funnel`) and the list page (:func:`funnel_lists.page`) run the same count:
    same FROM, same WHERE, same bounds; the page only adds its columns, order and paging."""
    tile_conn = ScriptedConn().on("count(*)::int FROM booking.", 3).on("FROM booking.trip_cases tc", {"count": 0})
    got = await business.funnel(tile_conn, _owner(), date(2026, 12, 8))
    assert got is not None and got[what] == 3
    [tile_sql] = [sql for sql, _ in tile_conn.calls if f"FROM booking.b2b_{what} x" in sql]

    list_conn = ScriptedConn().on("count(*)::int FROM booking.", 3).on("ORDER BY x.created_at DESC", [])
    page = await funnel_lists.page(list_conn, what, start=date(2026, 12, 1), end=date(2026, 12, 31), include_test=True)
    assert page["total"] == 3
    count_sql, rows_sql = (sql for sql, _ in list_conn.calls if f"FROM booking.b2b_{what} x" in sql)
    assert count_sql == tile_sql
    assert _where_of(rows_sql, what) == _where_of(count_sql, what)
    assert list_conn.sql(f"FROM booking.b2b_{what} x")[0] == tile_conn.sql(f"FROM booking.b2b_{what} x")[0]


@pytest.mark.asyncio
async def test_the_desk_list_hides_test_agencies_unless_asked() -> None:
    conn = ScriptedConn().on(VIEW_READY_FRAGMENT, True).on("count(*)::int", 0)
    await funnel_lists.page(conn, "holds", start=date(2026, 12, 1), end=date(2026, 12, 31))
    count_sql = next(sql for sql, _ in conn.calls if "count(*)::int" in sql)
    assert "is_synthetic IS TRUE" in count_sql
    shown = ScriptedConn().on(VIEW_READY_FRAGMENT, True).on("count(*)::int", 0)
    await funnel_lists.page(shown, "holds", include_test=True)
    assert "is_synthetic IS TRUE" not in next(sql for sql, _ in shown.calls if "count(*)::int" in sql)


@pytest.mark.asyncio
async def test_a_page_says_its_period_and_paging() -> None:
    row = {"id": "q-1", "agency_name": "Juniper Ridge", "held": True}
    conn = ScriptedConn().on("count(*)::int", 1).on("ORDER BY x.created_at DESC", [row])
    got = await funnel_lists.page(conn, "quotes", start=date(2026, 12, 1), end=date(2026, 12, 31), limit=10, offset=0)
    assert got == {"from": "2026-12-01", "to": "2026-12-31", "total": 1, "limit": 10, "offset": 0, "items": [row]}
    assert conn.sql("ORDER BY x.created_at DESC")[0] == (DEC_1, JAN_1, 10, 0)
    rows_sql = next(sql for sql, _ in conn.calls if "ORDER BY" in sql)
    for confidential in ("margin_applied", "card_fee_pct", "fx_buffer_pct", "tier_discount_pct"):
        assert confidential not in rows_sql


def _plans() -> list[dict[str, Any]]:
    return [
        {"country": "Vietnam", "next_step": "done"},
        {"country": "Vietnam", "next_step": "load_rates"},
        {"country": "Vietnam", "next_step": "not_served"},
        {"country": "Laos", "next_step": "done"},
        {"country": None, "next_step": "make_sellable"},
    ]


def _workbench_rows() -> list[dict[str, Any]]:
    extra = {"status": "priced", "title": "Tour", "missing": []}
    return [{**p, **extra, "tour_key": f"k{i}"} for i, p in enumerate(_plans())]


def _listed(**filters: Any) -> int:
    base = {"status": None, "country": None, "q": None, "missing_check": None, "step": None}
    return sum(price_workbench.matches(r, **{**base, **filters}) for r in _workbench_rows())


def test_each_served_and_sellable_number_equals_its_workbench_filter() -> None:
    countries = business.by_country(_plans())
    for c in countries:
        assert c["served"] == _listed(country=c["country"], served=True), c["country"]
        assert c["sellable"] == _listed(country=c["country"], step="done"), c["country"]
    assert sum(c["served"] for c in countries) == _listed(served=True) == 4
    assert sum(c["sellable"] for c in countries) == _listed(step="done") == 2
    assert _listed(served=False) == 1  # the tour no longer served


def _owner() -> Staff:
    return Staff("bo-1", None, "Business owner", "admin", True, "admin", cognito_sub="sub-bo")


class _Pool:
    """``pool.acquire()`` as an async context manager handing out one marker connection."""

    def __init__(self) -> None:
        self.conn = object()

    def acquire(self) -> Any:
        pool = self

        class _Ctx:
            async def __aenter__(self) -> object:
                return pool.conn

            async def __aexit__(self, *exc: object) -> None:
                return None

        return _Ctx()


@pytest.mark.asyncio
@pytest.mark.parametrize("what", ["quotes", "holds"])
async def test_the_routes_page_the_list_of_their_kind(what: str, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.routers import b2b_funnel_lists as routes

    seen: dict[str, Any] = {}

    async def fake_page(conn: Any, kind: str, **kw: Any) -> dict[str, Any]:
        seen.update(conn=conn, kind=kind, **kw)
        return {"total": 0, "items": []}

    monkeypatch.setattr(routes.funnel_lists, "page", fake_page)
    pool = _Pool()
    route = routes.get_funnel_quotes if what == "quotes" else routes.get_funnel_holds
    staff = Staff("u-1394", None, "admin", "admin", True, None)
    got = await route(staff, pool, date(2026, 12, 1), date(2026, 12, 31), True, 20, 40)  # type: ignore[arg-type]
    assert got == {"total": 0, "items": []}
    assert seen == {
        "conn": pool.conn,
        "kind": what,
        "start": date(2026, 12, 1),
        "end": date(2026, 12, 31),
        "include_test": True,
        "limit": 20,
        "offset": 40,
    }


@pytest.mark.asyncio
async def test_a_period_that_ends_before_it_starts_is_refused() -> None:
    from app.errors import Invalid
    from app.routers import b2b_funnel_lists as routes

    with pytest.raises(Invalid):
        await routes.get_funnel_holds(
            Staff("u-1394", None, "admin", "admin", True, None),
            _Pool(),
            date(2026, 12, 31),
            date(2026, 12, 1),  # type: ignore[arg-type]
        )
