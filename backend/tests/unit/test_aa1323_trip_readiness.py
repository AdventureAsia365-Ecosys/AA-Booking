"""AA-1323 — the trip checks readiness board and the overdue rule (B2B trips that have not departed).

The board reads booking.v_trip_check_board (one row per sold, unfinished case); the real counts against seeded cases
run in tests/integration/test_aa1323_trip_readiness.py."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from app.errors import Invalid
from app.ops import trip_checks
from tests.unit.fakes import ScriptedConn


def board_row(**over: Any) -> dict[str, Any]:
    row = {
        "id": "c-1",
        "code": "TC-000101",
        "status": "confirmed",
        "start_date": date(2027, 1, 10),
        "end_date": date(2027, 1, 14),
        "checks_total": 3,
        "checks_open": 1,
        "checks_done": 1,
        "checks_not_applicable": 1,
        "checks_overdue": 1,
        "next_due_date": date(2026, 12, 1),
        "supply_state": "booked",
        "suppliers_confirmed": True,
        "agency_name": "Invented Lantern Travel",
        "sales_name": "Mai",
    }
    return {**row, **over}


def test_overdue_and_the_overdue_tab_count_only_b2b_trips_not_departed() -> None:
    assert "tc.channel = 'b2b'" in trip_checks.UPCOMING
    assert "tc.start_date >= current_date" in trip_checks.UPCOMING
    assert trip_checks.UPCOMING in trip_checks.OVERDUE
    # The board lists the same trips the overdue rule keeps.
    assert trip_checks.UPCOMING in trip_checks.READINESS_WHERE


def test_a_row_is_ready_only_with_no_open_check_and_the_suppliers_confirmed() -> None:
    out = trip_checks.readiness_row_out(board_row())
    assert out["checks"] == {"total": 3, "open": 1, "done": 1, "not_applicable": 1, "overdue": 1}
    assert out["ready"] is False
    assert "checks_open" not in out
    assert trip_checks.readiness_row_out(board_row(checks_open=0, checks_overdue=0))["ready"] is True
    unconfirmed = board_row(checks_open=0, checks_overdue=0, suppliers_confirmed=False, supply_state="pending")
    assert trip_checks.readiness_row_out(unconfirmed)["ready"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("state", "fragment"),
    [("attention", f"AND NOT {trip_checks.READY}"), ("ready", f"AND {trip_checks.READY}"), ("all", None)],
)
async def test_the_board_query_per_tab(state: str, fragment: str | None) -> None:
    conn = (
        ScriptedConn()
        .on("SELECT count(*) FROM booking.v_trip_check_board", 2)
        .on("count(*) FILTER", {"attention": 2, "ready": 5, "all": 7})
        .on("LIMIT $2 OFFSET $3", [board_row()])
    )
    out = await trip_checks.readiness(conn, state=state, q="tc-000_1", limit=10, offset=0)
    assert out["total"] == 2 and out["counts"] == {"attention": 2, "ready": 5, "all": 7}
    assert out["items"][0]["agency_name"] == "Invented Lantern Travel"
    page_sql, page_args = next((s, a) for s, a in conn.calls if "LIMIT $2 OFFSET $3" in s)
    # The search escapes its wildcards; the counts run without the tab filter.
    assert page_args == ("%tc-000\\_1%", 10, 0)
    assert "ORDER BY b.start_date NULLS LAST" in page_sql
    if fragment:
        assert fragment in page_sql
    else:
        assert f"NOT {trip_checks.READY}" not in page_sql
    counts_sql = next(s for s, _ in conn.calls if "count(*) FILTER" in s)
    assert f"AND NOT {trip_checks.READY}" not in counts_sql.split("WHERE", 1)[1]


@pytest.mark.asyncio
async def test_the_board_refuses_an_unknown_tab_or_page() -> None:
    with pytest.raises(Invalid):
        await trip_checks.readiness(ScriptedConn(), state="late")
    with pytest.raises(Invalid):
        await trip_checks.readiness(ScriptedConn(), limit=trip_checks.MAX_PAGE + 1)
