"""AA-1360 (bk-082) pure parts: the precedence rule (package or components, never both), the package line's nets and
sell price, the rate sheet's Package sheet and single supplement pax type, the can-operate check of a package tour and
the workbench count the "Need hotels and services" tile shows. All names are invented."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import asyncpg
import pytest
from openpyxl import load_workbook

from app.b2b import package_quote
from app.b2b.components import LineAsk, RoomAsk
from app.b2b.errors import B2BError
from app.catalog import operability, package_rates, price_workbench
from app.errors import Invalid
from app.supply import rate_sheet, rate_sheet_package, rates
from app.supply.rate_sheet_cells import _pax_type

DAY = date(2027, 3, 1)
NOW = datetime(2027, 1, 1)


@dataclass(frozen=True)
class C:
    service_id: str | None
    service_type: str | None
    room_type_id: str | None = None


PKG = C("pkg", "package")
ROOM = C(None, None, "room")
GUIDE = C("guide", "guide")


# ── Precedence ──────────────────────────────────────────────────────────────


def test_a_tour_without_a_package_keeps_its_components() -> None:
    assert package_rates.effective([ROOM, GUIDE], {"room", "guide"}) == [ROOM, GUIDE]
    assert not package_rates.package_only([ROOM, GUIDE])


def test_a_package_alone_prices_the_tour_rated_or_not() -> None:
    assert package_rates.effective([PKG], set()) == [PKG]
    assert package_rates.package_only([PKG])


def test_a_rated_package_wins_over_the_other_components() -> None:
    assert package_rates.effective([ROOM, PKG, GUIDE], {"pkg", "room", "guide"}) == [PKG]


def test_an_unrated_package_leaves_the_tour_to_its_components() -> None:
    assert package_rates.effective([ROOM, PKG, GUIDE], {"room", "guide"}) == [ROOM, GUIDE]


def test_effective_reads_rows_too() -> None:
    rows = [{"service_id": "pkg", "service_type": "package"}, {"service_id": "x", "service_type": "meal"}]
    assert package_rates.effective(rows, {"pkg"}) == rows[:1]


def test_a_preview_id_is_stable_per_dmc_and_tour() -> None:
    a = package_rates.package_service_id("s1", "T-1")
    assert a == package_rates.package_service_id("s1", "T-1") != package_rates.package_service_id("s2", "T-1")


def test_a_new_package_is_named_after_its_tour_title_else_its_key() -> None:
    assert package_rates.package_title("T-1", " Invented Lake Loop ") == "Package: Invented Lake Loop"
    assert package_rates.package_title("T-1", None) == package_rates.package_title("T-1", "  ") == "Package: T-1"
    assert package_rates.package_title("T-1", "Lake", with_key=True) == "Package: Lake (T-1)"
    long = package_rates.package_title("T-1", "x" * 400, with_key=True)
    assert len(long) == package_rates.TITLE_MAX and long.endswith("x (T-1)")


class _TitleConn:
    def __init__(self, taken: set[str]):
        self.taken = taken

    async def fetchval(self, sql: str, supplier_id: str, title: str) -> int | None:
        assert "lower(btrim(title))" in sql and supplier_id == "dmc"
        return 1 if title.lower() in self.taken else None


@pytest.mark.asyncio
async def test_a_title_the_dmc_already_uses_gets_the_tour_key() -> None:
    free = await package_rates.free_title(_TitleConn(set()), "dmc", "T-2", "Lake")  # type: ignore[arg-type]
    assert free == "Package: Lake"
    taken = await package_rates.free_title(_TitleConn({"package: lake"}), "dmc", "T-2", "Lake")  # type: ignore[arg-type]
    assert taken == "Package: Lake (T-2)"


# ── The package line ────────────────────────────────────────────────────────


def _ask(adult: int, child: int = 0, infant: int = 0, rooms: tuple[RoomAsk, ...] = ()) -> LineAsk:
    return LineAsk("l1", "tp:00000000-0000-4000-8000-000000000001", DAY, None, adult, child, infant, rooms)


def _rate(net: str, currency: str = "USD", rid: str = "r") -> dict[str, Any]:
    return {"id": rid, "net_amount": net, "currency": currency, "supplier_id": "dmc"}


def _rule(child_pct: str | None = None, infant: str | None = None) -> Any:
    return SimpleNamespace(
        rule=SimpleNamespace(card_fee_pct=Decimal("0")),
        child_pct=Decimal(child_pct) if child_pct else None,
        infant_flat_usd=Decimal(infant) if infant else None,
    )


def test_nets_need_an_adult_rate_and_a_supplement_for_a_single_room() -> None:
    with pytest.raises(B2BError, match="no package rate in force on 2027-03-01"):
        package_quote.nets_of(_ask(2), [None, None, None, None])
    with pytest.raises(B2BError, match="no single supplement"):
        package_quote.nets_of(_ask(3), [_rate("900"), None, None, None])
    shared = package_quote.nets_of(_ask(3, rooms=(RoomAsk("triple"),)), [_rate("900"), None, None, None])
    assert shared.singles == 0


def test_the_line_costs_are_the_dmc_nets_for_its_travellers() -> None:
    nets = package_quote.nets_of(_ask(3, 1, 1), [_rate("900"), _rate("600"), _rate("50"), _rate("250")])
    # party 4 (infants never count): two doubles, no single
    assert nets.singles == 0
    assert package_quote.costs_of(nets) == [
        (Decimal("2700"), "USD"),
        (Decimal("600"), "USD"),
        (Decimal("50"), "USD"),
    ]
    odd = package_quote.nets_of(_ask(3), [_rate("900"), None, None, _rate("250")])
    assert package_quote.costs_of(odd) == [(Decimal("2700"), "USD"), (Decimal("250"), "USD")]


def test_the_sell_price_takes_the_dmc_nets_and_the_rule_only_where_the_dmc_has_none() -> None:
    nets = package_quote.nets_of(_ask(2), [_rate("900"), _rate("600"), None, _rate("250")])
    margin = Decimal("0.2")
    # adults 2 x 900 = 1800 / 0.8 = 2250
    assert package_quote.sell_usd(nets, None, margin, _rule("0.5"), {}) == (Decimal("2250"), Decimal("1800"))
    # a child with a DMC child rate: 600 / 0.8 = 750, the rule's child % never applies on top
    assert package_quote.sell_usd(nets, (0, 1, 0), margin, _rule("0.5"), {}) == (Decimal("750"), Decimal("600"))
    # an infant without an infant rate: the rule's flat 40 / 0.8 = 50
    assert package_quote.sell_usd(nets, (2, 0, 1), margin, _rule(None, "40"), {}) == (Decimal("2300"), Decimal("1840"))
    without_child = package_quote.nets_of(_ask(2), [_rate("900"), None, None, None])
    # a child without a DMC child rate: the adult sell 1125 x the rule's 50 % (as a component tour)
    sell, net = package_quote.sell_usd(without_child, (0, 1, 0), margin, _rule("0.5"), {})
    assert (sell, net) == (Decimal("562.5"), Decimal("900"))


# ── The rate sheet ──────────────────────────────────────────────────────────


def test_the_template_has_a_package_sheet_keyed_by_tour() -> None:
    import io

    wb = load_workbook(io.BytesIO(rate_sheet.template()), read_only=True)
    header = next(wb["Package"].iter_rows(values_only=True))
    assert header[0] == "Tour key" and "Pax type" in header and "Service code" not in header


def test_a_package_sheet_parses_its_tour_keys_and_single_supplements() -> None:
    data = rate_sheet.build_workbook(
        {"Title": "x", "Valid from": "2027-01-01", "Currency": "USD"},
        service_rows={
            "Package": [
                ("tour-a", None, None, None, None, None, 900, None, None, None, None),
                ("tour-a", None, None, None, None, None, 250, None, "Single supplement", None, None),
                (None, None, None, None, None, None, 1, None, None, None, None),
            ]
        },
    )
    sheet = rate_sheet.parse(data)
    rows = [r for r in sheet.rows if r.sheet == "Package"]
    assert [(r.service_code, r.values.get("pax_type")) for r in rows] == [
        ("TOUR-A", None),
        ("TOUR-A", "single_supplement"),
        (None, None),
    ]
    assert [(p.sheet, p.column, p.code) for p in sheet.problems] == [("Package", "Tour key", "required")]


def test_a_single_supplement_belongs_on_the_package_sheet() -> None:
    row = rate_sheet.RateRow("Activity", 2, service_code="SVC-000001", values={"pax_type": "single_supplement"})
    services = {"SVC-000001": {"id": "s", "service_type": "activity", "status": "active", "unit": "person"}}
    _, why = rate_sheet._service_target(services, row, {})
    assert why is not None and why[1] == "single_supplement_package"
    unknown = rate_sheet.RateRow("Package", 3, service_code="NOPE")
    _, why = rate_sheet._service_target(services, unknown, {})
    assert why is not None and why[1] == "unknown_tour"


def test_pax_type_cells_and_rate_checks() -> None:
    assert _pax_type("Single supplement") == _pax_type("single_supplement") == "single_supplement"
    with pytest.raises(ValueError, match="single supplement"):
        _pax_type("senior")
    rates._check_pax_type({"pax_type": "single_supplement", "unit": "person", "service_type": "package"})
    with pytest.raises(Invalid) as exc:
        rates._check_pax_type({"pax_type": "single_supplement", "unit": "person", "service_type": "meal"})
    assert exc.value.code == "single_supplement_package"
    with pytest.raises(Invalid) as exc:  # fail closed: a caller that does not pass the service type is refused
        rates._check_pax_type({"pax_type": "single_supplement", "unit": "person"})
    assert exc.value.code == "single_supplement_package"
    with pytest.raises(Invalid) as exc:
        rates._check_pax_type({"pax_type": "single_supplement", "unit": "person", "service_type": "package",
                               "age_min": 2})  # fmt: skip
    assert exc.value.code == "age_band_adult"


def test_the_dry_run_lists_one_package_per_tour() -> None:
    matched = [
        {"sheet": "Package", "tour_key": "T-1", "package_new": True, "package_status": None,
         "replaces_supplier_id": None},
        {"sheet": "Package", "tour_key": "T-1", "package_new": True, "package_status": None,
         "replaces_supplier_id": None},
        {"sheet": "Package", "tour_key": "T-2", "package_new": False, "package_status": "inactive",
         "replaces_supplier_id": "other"},
        {"sheet": "Guide", "service_id": "g"},
    ]  # fmt: skip
    matched[0]["tour_title"] = matched[1]["tour_title"] = "Invented Lake Loop"
    assert rate_sheet_package.preview(matched, "active") == [
        {"tour_key": "T-1", "title": "Invented Lake Loop", "package_new": True, "package_status": "active",
         "activates_on_publish": False, "replaces_supplier_id": None, "joins_supplier_id": None,
         "replaces_components": False, "rates": 2},
        {"tour_key": "T-2", "title": None, "package_new": False, "package_status": "inactive",
         "activates_on_publish": False, "replaces_supplier_id": "other", "joins_supplier_id": None,
         "replaces_components": False, "rates": 1},
    ]  # fmt: skip
    # AA-1380: a new package an importer cannot activate goes live with the publish; so does one still waiting.
    waiting = [{**matched[2], "package_waiting": True, "replaces_components": True}]
    assert rate_sheet_package.preview(matched[:1], "inactive")[0]["activates_on_publish"] is True
    assert rate_sheet_package.preview(waiting, "active")[0] | {"title": None} == {
        "tour_key": "T-2", "title": None, "package_new": False, "package_status": "inactive",
        "activates_on_publish": True, "replaces_supplier_id": "other", "joins_supplier_id": None,
        "replaces_components": True, "rates": 1,
    }  # fmt: skip


class _TourConn:
    """Answers targets(): the trip plans of the sheet's keys, then the catalog titles (in a savepoint)."""

    def __init__(self, titles_fail: bool = False):
        self.titles_fail = titles_fail

    def transaction(self) -> Any:
        class _Tx:
            async def __aenter__(self) -> None:
                return None

            async def __aexit__(self, *exc: Any) -> bool:
                return False

        return _Tx()

    async def fetch(self, sql: str, *args: Any) -> list[dict[str, Any]]:
        if "catalog.v_tour" in sql:
            if self.titles_fail:
                raise asyncpg.UndefinedTableError("catalog.v_tour")
            return [{"source_id": "T-1", "title": "Invented Lake Loop"}]
        return [
            {"key": "T-1", "plan_id": "p1", "source_id": "T-1", "service_id": None, "service_status": None,
             "linked_supplier_id": None},
            {"key": "T-2", "plan_id": "p2", "source_id": "T-2", "service_id": "s2", "service_status": "active",
             "linked_supplier_id": "dmc"},
        ]  # fmt: skip


@pytest.mark.asyncio
async def test_the_package_targets_carry_the_catalog_title_when_it_can_be_read() -> None:
    found = await rate_sheet_package.targets(_TourConn(), "dmc", {"T-1", "T-2"})  # type: ignore[arg-type]
    assert (found["T-1"]["tour_title"], found["T-2"]["tour_title"]) == ("Invented Lake Loop", None)
    assert found["T-1"]["package_new"] and not found["T-2"]["package_new"]
    blind = await rate_sheet_package.targets(_TourConn(titles_fail=True), "dmc", {"T-1"})  # type: ignore[arg-type]
    assert blind["T-1"]["tour_title"] is None


# ── A draft never links: the package links when ready (active + a published adult rate) ──


@dataclass
class _Staff:
    caps: frozenset[str]
    cis_user_id: str = "maker"

    def can(self, cap: str) -> bool:
        return cap in self.caps


def test_a_new_package_is_active_only_for_an_approver_of_an_active_supplier() -> None:
    approver, maker = _Staff(frozenset({"supplier.activate"})), _Staff(frozenset())
    assert package_rates.new_status(approver, {"status": "active"}) == "active"
    assert package_rates.new_status(approver, {"status": "pending"}) == "inactive"
    assert package_rates.new_status(maker, {"status": "active"}) == "inactive"


class _Conn:
    """Answers link_ready's reads: the package service, its published adult spans and the plan's package links."""

    def __init__(self, service: dict[str, Any] | None, spans: list[dict[str, Any]], links: list[dict[str, Any]]):
        self.service, self.spans, self.links = service, spans, links
        self.executed: list[str] = []

    async def fetchrow(self, sql: str, *args: Any) -> dict[str, Any] | None:
        return self.service

    async def fetch(self, sql: str, *args: Any) -> list[dict[str, Any]]:
        return self.spans if "supplier_rates" in sql else self.links

    async def execute(self, sql: str, *args: Any) -> str:
        self.executed.append(sql.split()[0])
        return "OK"


def _service(**kw: Any) -> dict[str, Any]:
    return {"service_id": "pkg", "supplier_id": "dmc", "source_id": "T-1", "status": "active",
            "service_type": "package", "plan_id": "plan", **kw}  # fmt: skip


def _span(start: date, stop: date) -> dict[str, Any]:
    return {"room_type_id": None, "service_id": "pkg", "currency": "USD", "start": start, "stop": stop}


@pytest.fixture
def _today(monkeypatch: pytest.MonkeyPatch) -> date:
    monkeypatch.setattr(package_rates.cost_sheet, "today", lambda: DAY)
    recorded: list[dict[str, Any]] = []

    async def record(conn: Any, **kw: Any) -> None:
        recorded.append(kw)

    monkeypatch.setattr(package_rates.audit, "record", record)
    return DAY


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "service",
    [None, _service(status="inactive"), _service(plan_id=None), _service(service_type="activity")],
)
async def test_a_package_not_ready_never_links(_today: date, service: dict[str, Any] | None) -> None:
    conn = _Conn(service, [_span(DAY, date(2027, 12, 31))], [])
    assert await package_rates.link_ready(conn, _Staff(frozenset()), "pkg") is False  # type: ignore[arg-type]
    assert conn.executed == []


@pytest.mark.asyncio
async def test_a_package_without_a_published_rate_in_the_horizon_never_links(_today: date) -> None:
    conn = _Conn(_service(), [_span(date(2026, 1, 1), date(2026, 12, 31))], [{"id": "c1", "service_id": "old"}])
    assert await package_rates.link_ready(conn, _Staff(frozenset()), "pkg") is False  # type: ignore[arg-type]
    assert conn.executed == []


@pytest.mark.asyncio
async def test_a_ready_package_replaces_another_dmcs_link(_today: date) -> None:
    conn = _Conn(_service(), [_span(DAY, date(2027, 12, 31))], [{"id": "c1", "service_id": "old"}])
    assert await package_rates.link_ready(conn, _Staff(frozenset()), "pkg") is True  # type: ignore[arg-type]
    assert conn.executed == ["SELECT", "DELETE", "INSERT", "UPDATE"]


@pytest.mark.asyncio
async def test_a_package_already_linked_changes_nothing(_today: date) -> None:
    conn = _Conn(_service(), [_span(DAY, date(2027, 12, 31))], [{"id": "c1", "service_id": "pkg"}])
    assert await package_rates.link_ready(conn, _Staff(frozenset()), "pkg") is False  # type: ignore[arg-type]
    assert conn.executed == ["SELECT"]


# ── Can-operate check ───────────────────────────────────────────────────────


def _comp(day: int, service_type: str | None, item: str, room: bool = False) -> operability.Comp:
    return operability.Comp(
        day, item if room else None, None if room else item, True, item.upper(), service_type=service_type,
        supplier_code="SUP-1", supplier_status="active",
    )  # fmt: skip


def test_a_package_tour_needs_no_hotel_night() -> None:
    plan = operability.PlanFacts("p", "T-1", 4, components=[_comp(1, "package", "pkg")])
    assert operability.evaluate(plan, {"pkg": {"USD"}}, NOW).status == operability.READY


def test_an_unrated_package_beside_components_leaves_the_night_rule() -> None:
    comps = [_comp(1, "package", "pkg"), _comp(1, None, "room", room=True)]
    plan = operability.PlanFacts("p", "T-1", 3, components=comps)
    keys = {f.key for f in operability.findings(plan, {"room": {"USD"}})}
    assert keys == {"N1:night:2"}  # the package is out (not rated), the room's tour misses night 2


# ── The workbench tile ──────────────────────────────────────────────────────


def _row(**kw: Any) -> dict[str, Any]:
    base = {
        "tour_key": "T", "title": None, "country": None, "status": "no_components", "reason": "no_components",
        "components": 0, "components_without_rate": [], "missing_fx": [], "computed_rows": 0, "hand_rows": 0,
        "sellable": False, "in_catalog": True,
    }  # fmt: skip
    return {**base, **kw}


def test_the_components_tile_counts_the_plans_whose_next_step_is_components() -> None:
    rows = [
        price_workbench.workbench_row(_row(), price_workbench.Extra(), has_rule=True),
        price_workbench.workbench_row(_row(in_catalog=False), price_workbench.Extra(), has_rule=True),
        price_workbench.workbench_row(_row(), price_workbench.Extra(hand_quotable=True), has_rule=True),
    ]
    out = price_workbench.summary(rows)
    # Every plan without components misses the check, but only one still needs components: the tile shows that one
    # (the rail's "Add hotels & services" count), not the missing check (the old 890 vs 889 gap).
    assert out["by_missing"]["components"] == 3
    assert out["by_next_step"]["add_components"] == 1
