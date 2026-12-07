"""S303 live check (AA-1357): the B2B desk's Supplier requests list carries the ops time zone (``time_zone``, setting
``b2b_ops_timezone``) so the Due column shows its times in that zone with a label ("GMT+7"), like the CRM."""

from __future__ import annotations

from typing import Any

import pytest

from app.b2b import supplier_request_desk as desk_requests
from app.ops import lifecycle
from tests.unit.fakes import ScriptedConn
from tests.unit.test_b2b_desk import SALES, staff_client


def test_the_list_carries_the_ops_time_zone(monkeypatch: pytest.MonkeyPatch) -> None:
    async def listed(conn: Any, *, status: str, limit: int, include_test: bool, q: str | None) -> list[dict[str, Any]]:
        assert (status, limit, include_test, q) == ("open", 200, False, None)
        return []

    async def counted(conn: Any, *, include_test: bool) -> dict[str, int]:
        return {"open": 0, "overdue": 0, "answered": 0, "all": 0}

    async def zone(conn: Any) -> str:
        return "Asia/Bangkok"

    monkeypatch.setattr(desk_requests, "list_requests", listed)
    monkeypatch.setattr(desk_requests, "counts", counted)
    monkeypatch.setattr(lifecycle, "ops_timezone", zone)
    answer = staff_client(SALES).get("/booking/b2b-desk/supplier-requests")
    assert answer.status_code == 200
    assert answer.json() == {
        "items": [],
        "time_zone": "Asia/Bangkok",
        "counts": {"open": 0, "overdue": 0, "answered": 0, "all": 0},
    }


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("stored", "zone"),
    [('"Asia/Bangkok"', "Asia/Bangkok"), (None, lifecycle.DEFAULT_TZ), ('"Mars/Olympus"', lifecycle.DEFAULT_TZ)],
)
async def test_the_zone_is_the_setting_else_vietnam_time(
    stored: str | None, zone: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(lifecycle, "_ZONES", {})
    names = [{"name": n} for n in ("Asia/Bangkok", "Asia/Ho_Chi_Minh", "UTC")]
    conn = ScriptedConn([("FROM booking.settings", lambda *_: stored), ("pg_timezone_names", lambda *_: names)])
    assert await lifecycle.ops_timezone(conn) == zone  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_the_zone_names_are_read_once_per_process(monkeypatch: pytest.MonkeyPatch) -> None:
    """S307 (AA-1209, C4.3 W50 finding 7): pg_timezone_names is read on the first check only; an empty answer is not
    kept; the match is exact, as the old ``WHERE name = $1``."""
    monkeypatch.setattr(lifecycle, "_ZONES", {})
    empty = ScriptedConn([("pg_timezone_names", lambda *_: [])])
    assert await lifecycle.known_zone(empty, "UTC") is False  # type: ignore[arg-type]
    assert lifecycle._ZONES == {}
    conn = ScriptedConn([("pg_timezone_names", lambda *_: [{"name": "Asia/Bangkok"}, {"name": "UTC"}])])
    for name, known in (("Asia/Bangkok", True), ("asia/bangkok", False), ("Mars/Olympus", False), ("UTC", True)):
        assert await lifecycle.known_zone(conn, name) is known  # type: ignore[arg-type]
    assert len(conn.sql("pg_timezone_names")) == 1
