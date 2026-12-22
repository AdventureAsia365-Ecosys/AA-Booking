"""AA-1465: the tours sellable today. One scripted state is read twice, by the price workbench and by
``GET /booking/catalog/sellable-today``, and must give one number; the missing pieces agree with the workbench's next
step and with the quote's own gate. Invented tours, codes and countries only."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any, get_args

import asyncpg
import pytest

from app.b2b.errors import B2BError
from app.catalog import cost_sheet, operability, sellable_today
from app.catalog import price_workbench as pw
from app.pricing import engine
from app.routers import operability as route
from tests.unit.fakes import (
    OPERABLE_COMPONENTS_FRAGMENT,
    OPERABLE_PLANS_FRAGMENT,
    SPANS_FRAGMENT,
    VIEW_READY_FRAGMENT,
    ScriptedConn,
)

pytestmark = pytest.mark.asyncio

ON = date(2027, 3, 1)
NOW = datetime(2027, 3, 1, 8, tzinfo=UTC)
FOREVER = date(9999, 12, 31)
# plan id -> (country, live, sale switch, priced from, operating DMC status)
STATE: dict[str, tuple[str, bool, bool, str | None, str | None]] = {
    "p-package": ("Avaland", True, True, "package", "active"),
    "p-hand": ("Avaland", True, True, "hand", None),
    "p-hand-dmc-pending": ("Avaland", True, True, "hand", "pending"),
    "p-switch-off": ("Borduria", True, False, "package", "active"),
    "p-unrated": ("Borduria", True, True, "unrated", "active"),
    "p-empty": ("Borduria", True, False, None, "inactive"),
    "p-retired": ("Avaland", False, True, "package", "active"),
}
EXPECTED: dict[str, list[str]] = {
    "p-package": [],
    "p-hand": [],
    "p-hand-dmc-pending": ["operating_dmc"],
    "p-switch-off": ["sell_switch"],
    "p-unrated": ["price"],
    "p-empty": ["components", "hotel_nights", "price", "operating_dmc", "sell_switch"],
    "p-retired": ["live_tour"],
}


def _key(plan: str) -> str:
    return f"tour-{plan}"


def _parts(kind: str | None) -> bool:
    return kind in ("package", "unrated")


def _plan_row(plan: str) -> dict[str, Any]:
    country, live, sellable, kind, _ = STATE[plan]
    return {
        "plan_id": plan,
        "source_id": _key(plan),
        "sellable": sellable,
        "components": int(_parts(kind)),
        "computed_rows": 4 if kind == "package" else 0,
        "hand_rows": 2 if kind == "hand" else 0,
        "hand_rows_expired": 0,
        "from_amount": "610.00" if kind in ("package", "hand") else None,
        "from_currency": "USD",
        "from_season": None,
        "title": f"Invented {plan}" if live else None,
        "country": country if live else None,
        "duration_days": 3 if live else None,
        "in_catalog": live,
    }


def _extra_row(plan: str) -> dict[str, Any]:
    kind = STATE[plan][3]
    empty = ("reference_price_raw", "reference_amount", "reference_currency", "next_start")
    hints = ("price_hint_amount", "price_hint_currency", "price_hint_basis")
    return {
        "plan_id": plan,
        "hand_quotable": kind == "hand",
        "reference_reviewed": False,
        "departures": 0,
        "b2b_rows": 4 if kind in ("package", "hand") else 0,
        **dict.fromkeys(empty + hints),
    }


def _component(plan: str) -> dict[str, Any]:
    """One DMC package of an active supplier; ``p-unrated``'s has no published rate."""
    return {
        "plan_id": plan,
        "day_no": 1,
        "room_type_id": None,
        "service_id": f"svc-{plan}",
        "status": "active",
        "hotel_status": "active",
        "code": "SVC-000001",
        "hotel_code": None,
        "room_type": None,
        "service_code": "SVC-000001",
        "service_type": "package",
        "destination_id": None,
        "supplier_code": "SUP-000001",
        "supplier_status": "active",
    }


def _conn(plans: tuple[str, ...] = tuple(STATE)) -> ScriptedConn:
    live = [p for p in plans if STATE[p][1]]
    with_parts = [p for p in plans if _parts(STATE[p][3])]
    dmcs = {p: ("SUP-000009", STATE[p][4]) for p in plans if STATE[p][4]}

    def operable(ids: list[str]) -> list[dict[str, Any]]:
        blank = {"no_hotel_nights": (), "no_hotel_nights_reason": None}
        return [
            {
                "plan_id": p,
                "source_id": _key(p),
                "operator_code": dmcs.get(p, (None, None))[0],
                "operator_status": dmcs.get(p, (None, None))[1],
                **blank,
            }
            for p in ids
        ]

    def spans(_rooms: list[str], services: list[str]) -> list[dict[str, Any]]:
        rated = [s for s in services if s != "svc-p-unrated"]
        blank = {"room_type_id": None, "currency": "USD", "start": date(2000, 1, 1), "stop": FOREVER}
        return [{"service_id": s, **blank} for s in rated]

    conn = ScriptedConn()
    conn.on("AS in_catalog FROM booking.trip_plans p LEFT JOIN catalog.v_tour t", [_plan_row(p) for p in plans])
    conn.on("AS hand_quotable, p.reference_currency", [_extra_row(p) for p in plans])
    conn.on("s.code AS service_code, su.code AS supplier_code", [_component(p) for p in with_parts])
    conn.on(OPERABLE_COMPONENTS_FRAGMENT, [_component(p) for p in with_parts])
    conn.on(OPERABLE_PLANS_FRAGMENT, operable)
    conn.on(SPANS_FRAGMENT, spans)
    conn.on(VIEW_READY_FRAGMENT, False)
    conn.on("SELECT DISTINCT t.source_id, t.country", [{"source_id": _key(p), "country": STATE[p][0]} for p in live])
    conn.on("SELECT t.source_id, t.photo_count", [{"source_id": _key(p), "photo_count": 7} for p in live])
    conn.on(
        "s.company_name AS name, s.status",
        [{"plan_id": p, "code": c, "name": "Invented DMC", "status": st} for p, (c, st) in dmcs.items()],
    )
    return conn


@pytest.fixture(autouse=True)
def _a_rule_in_force(monkeypatch: pytest.MonkeyPatch) -> None:
    async def load(_conn: Any, on: date) -> cost_sheet.Pricing:
        rule: Any = object()
        band: Any = object()
        return cost_sheet.Pricing(on=on, rules={engine.Channel.B2B: rule}, fx={}, bands=(band,), board="BB")

    monkeypatch.setattr(cost_sheet, "load_pricing", load)


async def test_the_count_is_the_workbench_number_for_the_same_state() -> None:
    report = await sellable_today.build(_conn(), on=ON)  # type: ignore[arg-type]
    bench = await pw.build(_conn(), on=ON)  # type: ignore[arg-type]
    assert report["sellable_today"] == bench["summary"]["sellable_today"] == 2
    assert {i["tour_key"]: i["missing"] for i in report["items"]} == {_key(p): m for p, m in EXPECTED.items()}
    # the plans it counts are "done" on the workbench; the pending DMC is the one "done" plan the gate refuses
    done = {r["tour_key"] for r in bench["items"] if r["next_step"] == pw.DONE}
    counted = {i["tour_key"] for i in report["items"] if i["sellable_today"]}
    assert done - counted == {_key("p-hand-dmc-pending")} and counted <= done


async def test_live_tours_are_the_catalog_rows_and_countries_add_up() -> None:
    report = await sellable_today.build(_conn(), on=ON)  # type: ignore[arg-type]
    assert (report["contract"], report["live_tours"], report["plans"]) == ("sellable_today.v1", 6, 7)
    assert report["degraded"] == []
    assert [(c["country"], c["live_tours"], c["sellable_today"]) for c in report["countries"]] == [
        ("Avaland", 3, 2),
        ("Borduria", 3, 0),
    ]
    assert sum(c["live_tours"] for c in report["countries"]) == report["live_tours"]
    assert sum(c["sellable_today"] for c in report["countries"]) == report["sellable_today"]
    assert report["missing"]["price"] == 2 and "live_tour" not in report["missing"]
    assert report["operating_dmc_not_set"] == 1  # the hand-priced tour: sellable, the rules check a DMC that is set
    first = report["items"][0]
    assert first["sellable_today"] and first["photos"] == 7
    assert first["price"] == {"amount": "610.00", "currency": "USD", "season": None}
    assert first["price_kind"] in ("rates", "hand")


async def test_a_live_tour_without_a_plan_is_live_but_not_sellable() -> None:
    conn = _conn(("p-hand",))
    conn.on(
        "SELECT DISTINCT t.source_id, t.country",
        [{"source_id": _key("p-hand"), "country": "Avaland"}, {"source_id": "tour-new", "country": None}],
    )
    report = await sellable_today.build(conn, on=ON)  # type: ignore[arg-type]
    assert (report["live_tours"], report["sellable_today"]) == (2, 1)
    assert [c["country"] for c in report["countries"]] == ["(no country)", "Avaland"]


async def test_an_unreadable_catalog_gives_no_number_instead_of_zero() -> None:
    broken = asyncpg.UndefinedTableError("catalog.v_tour")
    fragment = "AS in_catalog FROM booking.trip_plans p LEFT JOIN catalog.v_tour t"
    blind = [_plan_row(p) | {"in_catalog": None} for p in STATE]

    def conn() -> ScriptedConn:
        return _conn().on(fragment, broken).on("NULL::boolean AS in_catalog", blind)

    report = await sellable_today.build(conn(), on=ON)  # type: ignore[arg-type]
    assert (report["live_tours"], report["sellable_today"], report["degraded"]) == (None, None, ["catalog"])
    assert (await pw.build(conn(), on=ON))["summary"]["sellable_today"] is None  # type: ignore[arg-type]


async def test_unreadable_photos_only_lose_the_photos() -> None:
    conn = _conn().on("SELECT t.source_id, t.photo_count", TimeoutError())
    report = await sellable_today.build(conn, on=ON)  # type: ignore[arg-type]
    assert (report["sellable_today"], report["degraded"]) == (2, ["photos"])
    assert {i["photos"] for i in report["items"]} == {None}


@pytest.mark.parametrize("plan", ["p-package", "p-hand", "p-hand-dmc-pending", "p-unrated", "p-empty"])
async def test_the_blocking_findings_are_what_the_quote_gate_refuses(plan: str) -> None:
    kind = STATE[plan][3]
    conn = _conn((plan,))
    [found] = (await operability.verdicts(conn, [plan], on=ON, now=NOW, duration={plan: 3})).values()  # type: ignore[arg-type]
    blocking = operability.sale_blocking(found, hand=kind == "hand")
    if STATE[plan][4] is not None:
        conn.on("SELECT p.id::text AS plan_id, op.code, op.status", [_operator(plan)])
    conn.on("coalesce(max(c.day_no), 1) AS days", [{"id": plan, "source_id": _key(plan), "days": 3}])
    line = ("tour", plan, None, ON)
    hand = {"tour"} if kind == "hand" else set()
    if blocking:
        with pytest.raises(B2BError):
            await operability.require_for_quote(conn, [line], on=ON, now=NOW, hand=hand)  # type: ignore[arg-type]
    else:
        assert await operability.require_for_quote(conn, [line], on=ON, now=NOW, hand=hand) == [None]  # type: ignore[arg-type]


def _operator(plan: str) -> dict[str, Any]:
    return {"plan_id": plan, "code": "SUP-000009", "status": STATE[plan][4]}


async def test_every_blocking_finding_has_a_piece() -> None:
    keys = {
        "N1:night:2": "hotel_nights",
        "N2:none": "components",
        "N2:day:1:SVC-1": "price",
        "N3:operator:SUP-1": "operating_dmc",
        "N3:supplier:SUP-1": "supplier",
        "N3:item:1:HTL-1": "components",
    }
    for key, piece in keys.items():
        assert operability.piece_of(operability.Finding(key[:2], operability.BLOCK, key, "x")) == piece
    assert set(keys.values()) | {pw.LIVE_TOUR, pw.SELL_SWITCH} == set(pw.SALE_PIECES)
    assert get_args(route.SalePiece) == pw.SALE_PIECES


@pytest.mark.parametrize(
    ("over", "missing"),
    [
        ({"pending_recompute": True, "computed_rows": 0}, ["price"]),  # quotable, but no stored price yet
        ({"reason": "missing_fx", "status": "missing_fx"}, ["price"]),
        ({"reason": "no_rule"}, ["price"]),  # stored prices of a rule that ended
        ({"reason": "inactive_component", "status": "inactive_component"}, ["components", "price"]),
        ({}, []),
    ],
)
async def test_what_the_gate_does_not_see_is_missing_too(over: dict[str, Any], missing: list[str]) -> None:
    ready = operability.Verdict(operability.READY, (), frozenset(), None)
    row = {"tour_key": "t", "title": "Invented", "country": "Avaland", "duration_days": 3, "in_catalog": True}
    row |= {"sellable": True, "status": "priced", "reason": None, "components": 2, "components_without_rate": []}
    row |= {"missing_fx": [], "computed_rows": 4, "hand_rows": 0, "from_price": None, "pending_recompute": False}
    bench = pw.workbench_row(row | over, pw.Extra(hint_amount=Decimal("1")), has_rule=True)
    assert pw.sale_missing(bench, ready) == missing
    assert (bench["next_step"] == pw.DONE) == (not missing)
    assert pw.sale_missing(bench, None) == ["live_tour"]  # the plan is gone


async def test_the_route_filters_items_and_keeps_the_counts() -> None:
    staff: Any = object()
    whole: Any = await route.get_sellable_today(staff, _conn(), None, None)  # type: ignore[arg-type]
    some = await route.get_sellable_today(staff, _conn(), " borduria ", "price")  # type: ignore[arg-type]
    assert len(whole["items"]) == len(STATE)
    assert {i["tour_key"] for i in some["items"]} == {_key("p-unrated"), _key("p-empty")}
    assert some["sellable_today"] == whole["sellable_today"] == 2
