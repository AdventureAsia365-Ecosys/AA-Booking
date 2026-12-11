"""AA-1408: the stop-sale review shows only live dates; a pending stop-sale whose dates are over has nothing to decide.

- A pending stop-sale waits for a second person (the list ``review=waiting|me`` and the My work tile, one WHERE) only
  while ``date_to`` is on or after today in the ops time zone (bound as a parameter, never the UTC ``current_date``).
- ``review=past`` lists the pending stop-sales whose dates are over; deciding them is still allowed.
- An end request of an approved stop-sale waits whatever its dates.
- The controls stay: no ``system:*`` decider is ever written, approve / reject still needs another person than the
  maker, ``stop_sale.approve`` stays reserved for built-in roles.
"""

from __future__ import annotations

import re
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest

from app.auth.custom_roles import APPROVE_NAMED
from app.errors import Invalid
from app.supply import restrictions
from tests.unit.fakes import ScriptedConn

TODAY = date(2026, 12, 11)
SOURCE = Path(restrictions.__file__).read_text(encoding="utf-8")


def test_waiting_keeps_a_pending_stop_sale_only_while_its_dates_are_not_over() -> None:
    clause, args = restrictions.restriction_filter(kind="stop_sale", review="waiting", today=TODAY)
    assert "r.status = 'pending' AND r.date_to >= $2::date" in clause
    # an end request waits whatever its dates
    assert "r.status = 'approved' AND r.end_requested_by IS NOT NULL AND r.ended_at IS NULL" in clause
    assert args == ["stop_sale", TODAY]


def test_me_is_the_waiting_view_less_what_the_caller_asked_for() -> None:
    clause, args = restrictions.restriction_filter(review="me", reviewer="u-9", today=TODAY)
    assert "r.date_to >= $1::date" in clause and clause.endswith("END) <> $2")
    assert args == [TODAY, "u-9"]


def test_past_lists_the_pending_stop_sales_whose_dates_are_over() -> None:
    clause, args = restrictions.restriction_filter(review="past", reviewer="u-9", today=TODAY)
    assert clause == "true AND (r.inventory_kind = 'stop_sale' AND r.status = 'pending' AND r.date_to < $1::date)"
    assert args == [TODAY]  # every pending past stop-sale, whoever entered it (a view, not a decision queue)


def test_a_review_view_needs_today_and_a_known_value() -> None:
    with pytest.raises(ValueError, match="today"):
        restrictions.restriction_filter(review="waiting")
    with pytest.raises(Invalid, match="past"):
        restrictions.restriction_filter(review="expired", today=TODAY)
    clause, args = restrictions.restriction_filter(kind="stop_sale")  # no review: no date filter
    assert "date_to" not in clause and args == ["stop_sale"]


@pytest.mark.asyncio
async def test_today_is_the_ops_time_zone_date_not_the_utc_one() -> None:
    late_utc = datetime(2026, 12, 10, 18, 30, tzinfo=UTC)  # 01:30 on 11 Dec in Ho Chi Minh City
    conn = (
        ScriptedConn()
        .on("FROM booking.settings", '"Asia/Ho_Chi_Minh"')
        .on("pg_timezone_names", [{"name": "Asia/Ho_Chi_Minh"}])
    )
    assert await restrictions.review_today(conn, now=late_utc) == date(2026, 12, 11)
    fallback = ScriptedConn()  # no setting: Asia/Ho_Chi_Minh
    assert await restrictions.review_today(fallback, now=late_utc) == date(2026, 12, 11)


@pytest.mark.asyncio
async def test_the_list_and_the_tile_bind_the_same_today(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fixed(_conn: Any) -> date:
        return TODAY

    monkeypatch.setattr(restrictions, "review_today", fixed)
    listed = ScriptedConn().on("SELECT count(*)", 2).on("ORDER BY", [])
    await restrictions.list_restrictions(listed, kind="stop_sale", review="me", reviewer="u-9")
    tile = ScriptedConn().on("count(*)::int AS count", {"count": 2, "oldest_at": None})
    await restrictions.review_queue(tile, reviewable_by="u-9")
    list_where = re.sub(r"\$\d+", "$n", listed.calls[0][0].split(" WHERE ", 1)[1])
    tile_where = re.sub(r"\$\d+", "$n", tile.calls[0][0].split(" WHERE ", 1)[1])
    # same WHERE (the list adds only its kind filter in front), same bound today and reviewer
    assert tile_where.removeprefix("true AND ") in list_where
    assert listed.calls[0][1] == ("stop_sale", TODAY, "u-9") and tile.calls[0][1] == (TODAY, "u-9")
    past = ScriptedConn().on("SELECT count(*)", 1).on("ORDER BY", [])
    await restrictions.list_restrictions(past, kind="stop_sale", review="past")
    assert "r.date_to < $2::date" in past.calls[0][0] and past.calls[0][1] == ("stop_sale", TODAY)


def test_no_stop_sale_decision_is_ever_written_by_the_system() -> None:
    assert "system:" not in SOURCE
    decided = re.findall(r"decided_by = \$(\d)", SOURCE)
    assert decided == ["3"]  # decide_stop_sale: the caller (staff.cis_user_id), never a fixed actor
    assert 'me == row["created_by"]' in SOURCE  # the maker never approves or rejects their own stop-sale


def test_stop_sale_approve_stays_reserved_for_built_in_roles() -> None:
    assert "stop_sale.approve" in APPROVE_NAMED
