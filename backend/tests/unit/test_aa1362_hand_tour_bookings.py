"""AA-1362 (S306 B2B rehearsal finding): Generate books a tour sold at a hand price with its operating DMC.

The rehearsal's Generate made a booking for the contract tour's DMC package part but none for the hand-priced tour
(no component part: listed ``sold_before_split``), so its DMC could never be billed. :mod:`app.ops.hand_tour_bookings`
books the whole tour on the line's item of the approved version, with the DMC's confirmed net. Without a database
(scripted rows); the SQL runs on PostgreSQL in tests/integration/test_aa1362_hand_tour_bookings.py. Names invented."""

from __future__ import annotations

from datetime import date
from decimal import Decimal as D
from typing import Any

import pytest

from app.ops import component_bookings as cb
from app.ops import hand_tour_bookings as ht

DMC = "00000000-0000-4000-8000-000000001362"
ITEM = "00000000-0000-4000-8000-0000000013a2"
START = date(2027, 5, 10)


def line(**kw: Any) -> dict[str, Any]:
    base = {
        "line_no": 2,
        "line_ref": "H",
        "service_date": START,
        "line_status": "confirmed",
        "version_item_id": ITEM,
        "item_title": "Mekong  Lantern Trail",
        "day_from": 3,
        "day_to": 5,
        "supplier_id": DMC,
        "supplier_code": "SUP-000013",
        "supplier_name": "Lotus Ground Works",
        "supplier_status": "active",
        "line_pax": 2,
        "live_booking": None,
        "request_status": "confirmed",
        "new_net_amount": None,
        "new_net_currency": None,
        "item_net_amount": D("640.00"),
        "item_net_currency": "USD",
        "request_items": 1,
    }
    return base | kw


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({}, None),
        ({"live_booking": "SB-000042"}, "booked"),
        ({"line_status": "declined"}, "b2b_line_closed"),
        ({"line_status": "cancelled"}, "b2b_line_closed"),
        ({"line_status": "on_request"}, "line_not_confirmed"),
        ({"supplier_id": None, "supplier_status": None}, "no_operating_dmc"),
        ({"supplier_status": "inactive"}, "supplier_not_active"),
    ],
)
def test_skip_reasons(changes: dict[str, Any], reason: str | None) -> None:
    assert ht.skip_reason(line(**changes)) == reason


def test_the_net_is_the_dmc_answer_for_this_tour() -> None:
    # confirmed as asked: the item's net (the hand price row's supplier cost)
    assert ht.net(line()) == (D("640.00"), "USD", None)
    # confirmed at a new net, on a request that asked only this tour: the new net
    new = line(request_status="confirmed_new_net", new_net_amount=D("720.00"), new_net_currency="USD ")
    assert ht.net(new) == (D("720.00"), "USD", None)
    # one new net over this tour and other items: not split, staff enter the share
    assert ht.net(new | {"request_items": 3}) == (None, None, ht.SPLIT_NET_NOTE)
    # no supplier cost on file and confirmed as asked, or no confirmed request: no net, a note
    assert ht.net(line(item_net_amount=None, item_net_currency=None)) == (None, None, ht.NO_NET_NOTE)
    assert ht.net(line(request_status=None, item_net_amount=None)) == (None, None, ht.NO_NET_NOTE)


def test_the_row_books_the_whole_tour_on_its_start_date() -> None:
    row = ht.row(line())
    assert row == {
        "version_item_id": ITEM,
        "supplier_id": DMC,
        "item_description": "Mekong Lantern Trail · whole tour, 3 days · 2 pax",
        "service_date": START,
        "pax": 2,
        "net_amount": D("640.00"),
        "net_currency": "USD",
        "notes": None,
    }
    assert ht.description(line(day_from=1, day_to=1, line_pax=0, item_title=None)) == "Tour · whole tour, 1 day · 1 pax"
    assert ht.pax(line(line_pax=500)) == 120


class _Conn:
    """Answers the hand-tour read with ``hand`` and the part read with nothing; records every insert."""

    def __init__(self, hand: list[dict[str, Any]]) -> None:
        self.hand = hand
        self.inserted: list[tuple[Any, ...]] = []

    async def fetch(self, sql: str, *args: Any) -> list[dict[str, Any]]:
        return self.hand if sql == ht.LINES_SQL else []

    async def fetchval(self, sql: str, *args: Any) -> str | None:
        assert sql == ht.INSERT_SQL
        self.inserted.append(args)
        return f"sb-{len(self.inserted)}"


class _Staff:
    cis_user_id = "it-ops"


@pytest.mark.asyncio
async def test_generate_books_each_bookable_tour_once_through_the_part_generate() -> None:
    conn = _Conn([line(), line(line_no=3, line_ref="J", live_booking="SB-1"), line(line_no=4, supplier_id=None)])
    created = await cb.generate(conn, _Staff(), "case-1")  # type: ignore[arg-type]
    assert created == ["sb-1"]
    [args] = conn.inserted
    assert args == ("case-1", ITEM, DMC, ht.description(line()), START, 2, D("640.00"), "USD", None, "it-ops")


@pytest.mark.asyncio
async def test_a_concurrent_generate_that_lost_creates_nothing() -> None:
    class Lost(_Conn):
        async def fetchval(self, sql: str, *args: Any) -> None:
            self.inserted.append(args)
            return None

    conn = Lost([line()])
    assert await ht.generate(conn, _Staff(), "case-1") == []  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_the_suppliers_tab_lists_the_tour_like_a_part() -> None:
    case = {"id": "case-1", "code": "TC-000001", "channel": "b2b"}
    conn = _Conn([line(), line(line_no=3, live_booking="SB-1"), line(line_no=4, supplier_id=None)])
    rows = await cb.unbooked(conn, case)  # type: ignore[arg-type]
    seen = [(r["position"], r["bookable"], r["skip_reason"]) for r in rows]
    assert seen == [(2, True, None), (4, False, "no_operating_dmc")]
    first = rows[0]
    assert first["version_item_id"] is None and first["quote_part_id"] is None  # the UI's tour-part shape
    assert first["supplier"] == {"id": DMC, "code": "SUP-000013", "name": "Lotus Ground Works"}
    assert rows[1]["supplier"] is None
    assert await cb.unbooked(conn, case | {"channel": "b2c"}) == []  # type: ignore[arg-type]
