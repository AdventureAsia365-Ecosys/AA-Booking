"""AA-1318 — My work v2 (open_items.v1): bands, severity, the due split per tile, items, the costed-only margin and
the price setup card's served total. The counts against real lists run in tests/integration/test_aa1318_today.py."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import pytest

from app import my_work
from app import my_work_open_items as oi
from app.auth.staff import Staff
from app.finance import profit
from app.ops import supplier_bills, trip_checks
from app.supply import contract_expiry
from tests.unit.fakes import ScriptedConn

ADMIN = Staff("a-1", None, "Admin", "admin", True, "admin")
NOW = datetime(2026, 12, 8, 3, 0, tzinfo=UTC)  # 10:00 ICT
CLOCK = oi.Clock(now=NOW, today=date(2026, 12, 8), day_end=datetime(2026, 12, 8, 16, 59, 59, 999999, tzinfo=UTC))


# ── band and severity ────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("key", "group", "late", "due_today", "band"),
    [
        ("b2b_on_request", "work", 1, 2, "late"),
        ("b2b_on_request", "work", 0, 2, "due_today"),
        ("b2b_on_request", "work", 0, 0, "do"),
        ("supplier_bills_to_approve", "approve", None, None, "decide"),
        ("my_open_cases", "work", None, None, "do"),
        ("owner_self_approvals", "work", 3, 3, "watch"),
    ],
)
def test_band_of(key: str, group: str, late: int | None, due_today: int | None, band: str) -> None:
    assert oi.band_of(key, group, late, due_today) == band


def test_severity_follows_the_band_and_a_zero_is_none() -> None:
    assert oi.severity_of("late", 2) == "danger"
    assert oi.severity_of("due_today", 1) == "warn" and oi.severity_of("decide", 4) == "warn"
    assert oi.severity_of("do", 1) == "info"
    assert oi.severity_of("late", 0) == "none" and oi.severity_of("watch", 9) == "none"
    assert set(oi.BANDS) == {"late", "due_today", "decide", "do", "watch"}


@pytest.mark.asyncio
async def test_the_clock_reads_today_in_the_ops_time_zone() -> None:
    late_evening = datetime(2026, 12, 8, 18, 30, tzinfo=UTC)  # 01:30 ICT the next day
    at = await oi.clock(ScriptedConn(), late_evening)  # no setting: Asia/Ho_Chi_Minh
    assert at.today == date(2026, 12, 9)
    assert at.day_end == datetime(2026, 12, 9, 16, 59, 59, 999999, tzinfo=UTC)


# ── the due split ────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_overdue_tiles_are_all_late_and_no_due_tiles_are_null() -> None:
    conn = ScriptedConn()
    for key in oi.OVERDUE_TILES:
        got = await oi._due(conn, key, {"count": 3, "earliest_due": date(2026, 12, 1)}, CLOCK)
        assert got == {"late": 3, "due_today": 0, "due_at": date(2026, 12, 1)}
    got = await oi._due(conn, "price_versions_to_approve", {"count": 3}, CLOCK)
    assert got == {"late": None, "due_today": None, "due_at": None}
    assert conn.calls == []


@pytest.mark.asyncio
async def test_on_request_lines_split_by_their_answer_deadline() -> None:
    due = datetime(2026, 12, 8, 1, 0, tzinfo=UTC)
    conn = ScriptedConn().on("AS due_today", {"late": 1, "due_today": 2, "due_at": due})
    got = await oi._due(conn, "b2b_on_request", {"count": 4}, CLOCK)
    assert got == {"late": 1, "due_today": 2, "due_at": due}
    sql, args = conn.calls[-1]
    assert "l.held_as = 'on_request' AND l.status = 'on_request'" in sql  # the On request tab's WHERE
    assert args == (CLOCK.now, CLOCK.day_end)
    # nothing waiting: no query
    empty = ScriptedConn()
    assert await oi._due(empty, "b2b_on_request", {"count": 0}, CLOCK) == {"late": 0, "due_today": 0, "due_at": None}
    assert empty.calls == []


@pytest.mark.asyncio
async def test_bills_due_soon_count_the_ones_due_today_with_the_lists_filter(monkeypatch) -> None:
    calls: list[dict[str, Any]] = []

    async def _queue(_conn: Any, **kw: Any) -> dict[str, Any]:
        calls.append(kw)
        return {"count": 2}

    monkeypatch.setattr(supplier_bills, "queue", _queue)
    later = {"count": 3, "earliest_due": date(2026, 12, 10), "days": 3}
    assert await oi._due(ScriptedConn(), "supplier_bills_due_soon", later, CLOCK) == {
        "late": 0,
        "due_today": 0,
        "due_at": date(2026, 12, 10),
    }
    assert calls == []  # the first one is later than today: none is due today
    now = {"count": 3, "earliest_due": date(2026, 12, 8), "days": 3}
    got = await oi._due(ScriptedConn(), "supplier_bills_due_soon", now, CLOCK)
    assert got["due_today"] == 2 and got["late"] == 0
    assert calls == [{"status": "open", "due_soon_days": 3, "due_before": date(2026, 12, 8)}]


@pytest.mark.asyncio
async def test_contracts_ending_today(monkeypatch) -> None:
    async def _expiring(_conn: Any, **kw: Any) -> dict[str, Any]:
        assert kw == {"today": date(2026, 12, 8), "include_test": False}  # AA-1489
        return {"items": [{"valid_to": date(2026, 12, 8)}, {"valid_to": date(2026, 12, 20)}]}

    monkeypatch.setattr(contract_expiry, "expiring", _expiring)
    tile = {"count": 2, "earliest_due": date(2026, 12, 8)}
    got = await oi._due(ScriptedConn(), "contracts_ending_soon", tile, CLOCK)
    assert got == {"late": 0, "due_today": 1, "due_at": date(2026, 12, 8)}


# ── one tile ─────────────────────────────────────────────────────────────────


def _tile(key: str, group: str = "work", count: int | None = 2, available: bool = True) -> dict[str, Any]:
    return {"key": key, "group": group, "available": available, "count": count}


@pytest.mark.asyncio
async def test_an_unavailable_tile_has_null_due_fields_and_empty_items() -> None:
    tile = _tile("b2b_on_request", available=False)
    out = await oi.extend(ScriptedConn(), my_work_staff(), tile, None, CLOCK, 5, None)
    assert out["band"] == "do" and out["severity"] == "none"
    assert (out["late"], out["due_today"], out["due_at"]) == (None, None, None)
    assert out["items"] == [] and out["counts_toward_total"] is True


@pytest.mark.asyncio
async def test_items_only_when_asked_and_only_with_work() -> None:
    seen: list[int] = []

    async def _items(_c: Any, _s: Any, _raw: Any, n: int) -> list[dict[str, Any]]:
        seen.append(n)
        return [oi._item("x:1", "TC-000001", "/cases/TC-000001")]

    staff = my_work_staff()
    raw = {"count": 2}
    plain = await oi.extend(ScriptedConn(), staff, _tile("my_open_cases"), raw, CLOCK, 0, _items)
    assert "items" not in plain and seen == []
    asked = await oi.extend(ScriptedConn(), staff, _tile("my_open_cases"), raw, CLOCK, 3, _items)
    assert asked["items"][0]["label"] == "TC-000001" and seen == [3]
    zero = await oi.extend(ScriptedConn(), staff, _tile("my_open_cases", count=0), {"count": 0}, CLOCK, 3, _items)
    assert zero["items"] == [] and seen == [3]


@pytest.mark.asyncio
async def test_check_items_read_the_overdue_tabs_where() -> None:
    row = {"id": "c-1", "title": "Call", "due_date": date(2026, 12, 1), "code": "TC-9"}
    conn = ScriptedConn().on("SELECT k.id::text AS id", [row])
    items = await oi.ITEMS["trip_checks_unassigned"](conn, my_work_staff(), {}, 5)
    assert items == [
        {
            "id": "check:c-1",
            "label": "TC-9",
            "reason": "Call",
            "href": "/cases/TC-9?tab=checks",
            "since": None,
            "due_at": "2026-12-01",
        }
    ]
    sql, args = conn.calls[0]
    assert trip_checks.UPCOMING in sql and args[1] == "none" and args[-1] == 5


def test_every_items_key_is_a_tile_and_counts_are_capped() -> None:
    keys = {t.key for t in my_work.TILES}
    assert set(my_work.ITEMS) <= keys
    assert oi.MAX_ITEMS == 5


def test_the_overdue_count_leaves_departed_trips_out() -> None:
    assert trip_checks.UPCOMING in trip_checks.OVERDUE
    assert trip_checks.OVERDUE in trip_checks.COUNTS


@pytest.mark.asyncio
async def test_the_trip_checks_list_upcoming_filter() -> None:
    conn = ScriptedConn().on("SELECT count(*)", 0)
    await trip_checks.list_checks(conn, my_work_staff(), upcoming=True)
    assert all(trip_checks.UPCOMING in sql for sql, _ in conn.calls if "LIMIT $8" in sql)
    plain = ScriptedConn().on("SELECT count(*)", 0)
    await trip_checks.list_checks(plain, my_work_staff())
    listed = [sql for sql, _ in plain.calls if "LIMIT $8" in sql]
    assert listed and trip_checks.UPCOMING not in listed[0]


# ── profit: the costed-only margin ───────────────────────────────────────────


def test_the_margin_of_the_costed_cases_only() -> None:
    rows = [
        {"revenue_usd": Decimal("1000"), "cost_usd": Decimal("600"), "profit_usd": Decimal("400"), "cancelled": False},
        {"revenue_usd": Decimal("1000"), "cost_usd": Decimal("0"), "profit_usd": Decimal("1000"), "cancelled": False},
        {"revenue_usd": Decimal("100"), "cost_usd": Decimal("0"), "profit_usd": Decimal("100"), "cancelled": True},
    ]
    assert profit.totals(rows, ("revenue_usd", "profit_usd"))["margin"] == Decimal("0.7143")
    got = profit.costed_totals(rows)
    assert got == {"costed": 2, "uncosted": 1, "margin_costed_only": Decimal("0.4545")}
    assert profit.costed_totals([])["margin_costed_only"] is None


def my_work_staff() -> Staff:
    return ADMIN
