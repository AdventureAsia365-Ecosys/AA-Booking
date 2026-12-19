"""AA-1447 (bk-NEXT_bk): several DMCs per tour; AA chooses per tour and per agency which DMC prices agencies see.

- A tour with two DMCs shows only the chosen one by default; "show all" lists both (the chosen one first, the default).
- An agency override wins for that agency only: a tour row beats the agency's every-tour row, which beats the tour.
- An override naming a DMC without a ready package offers nothing (never a fallback to a DMC AA did not choose).
- A quote line may name only one of the agency's own options: a hidden DMC's ref is the same 422 as an unknown one.
- The DMC's name is shown only while the setting is on; refs are opaque.
- A package line is priced by the DMC its ask names; a newly ready package never replaces a still ready link.

All names are invented."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace
from typing import Any

import pytest

from app.b2b import dmc_choice, package_quote
from app.b2b.components import LineAsk
from app.b2b.dmc_choice import ALL, ONE, Dmc, Override, TourDmcs
from app.b2b.errors import B2BError
from app.catalog import package_rates
from app.pricing import policy_guides, policy_params

PLAN = "00000000-0000-4000-8000-00000000a001"
OTHER_PLAN = "00000000-0000-4000-8000-00000000a002"
DMC_A = "00000000-0000-4000-8000-0000000d000a"
DMC_B = "00000000-0000-4000-8000-0000000d000b"
DMC_C = "00000000-0000-4000-8000-0000000d000c"
DAY = date(2027, 3, 1)
END = date(2027, 12, 31)


def _tour(mode: str = ONE, chosen: str = DMC_A) -> TourDmcs:
    dmcs = (Dmc(DMC_A, "pkg-a", "Lotus Lantern Travel"), Dmc(DMC_B, "pkg-b", "Jade Gate Journeys"))
    return TourDmcs(PLAN, mode, chosen, tuple(sorted(dmcs, key=lambda d: d.supplier_id != chosen)))


def _ids(options: list[dmc_choice.Option]) -> list[tuple[str, bool]]:
    return [(o.supplier_id, o.default) for o in options]


# ── Resolution ───────────────────────────────────────────────────────────────


def test_a_tour_with_two_dmcs_shows_only_the_chosen_one_by_default() -> None:
    assert _ids(dmc_choice.resolve(_tour(), None)) == [(DMC_A, True)]


def test_show_all_lists_both_with_the_chosen_dmc_first_as_the_default() -> None:
    assert _ids(dmc_choice.resolve(_tour(ALL), None)) == [(DMC_A, True), (DMC_B, False)]


def test_an_agency_override_beats_the_tours_choice() -> None:
    assert _ids(dmc_choice.resolve(_tour(ONE), Override(None, ALL))) == [(DMC_A, True), (DMC_B, False)]
    assert _ids(dmc_choice.resolve(_tour(ALL), Override(PLAN, ONE))) == [(DMC_A, True)]
    assert _ids(dmc_choice.resolve(_tour(ONE), Override(PLAN, ONE, DMC_B))) == [(DMC_B, True)]


def test_a_tour_override_beats_the_agencys_every_tour_override() -> None:
    overrides = [Override(None, ALL), Override(PLAN, ONE, DMC_B)]
    assert dmc_choice.pick_override(PLAN, overrides) == Override(PLAN, ONE, DMC_B)
    assert dmc_choice.pick_override(OTHER_PLAN, overrides) == Override(None, ALL)
    assert dmc_choice.pick_override(PLAN, []) is None


def test_an_override_naming_a_dmc_without_a_ready_package_offers_nothing() -> None:
    assert dmc_choice.resolve(_tour(), Override(PLAN, ONE, DMC_C)) == []


def test_refs_are_opaque_stable_and_per_tour() -> None:
    ref = dmc_choice.dmc_ref(PLAN, DMC_A)
    assert ref == dmc_choice.dmc_ref(PLAN, DMC_A) and ref.startswith("dmc_")
    assert DMC_A not in ref and ref != dmc_choice.dmc_ref(OTHER_PLAN, DMC_A) != dmc_choice.dmc_ref(PLAN, DMC_B)


def test_the_dmc_name_is_shown_only_while_the_setting_is_on() -> None:
    option = dmc_choice.resolve(_tour(), None)[0]
    assert dmc_choice.option_out(option, show_name=False) == {"dmc_ref": option.ref, "dmc_name": None, "default": True}
    assert dmc_choice.option_out(option, show_name=True)["dmc_name"] == "Lotus Lantern Travel"


def _row(supplier: str, service: str, **kw: Any) -> dict[str, Any]:
    return {"plan_id": PLAN, "dmc_display": ALL, "service_id": service, "supplier_id": supplier,
            "service_status": "active", "company_name": f"Invented DMC {service}", "supplier_code": None,
            "supplier_status": "active", "hidden": False, **kw}  # fmt: skip


def test_other_dmcs_need_an_active_visible_supplier_and_a_rated_active_package() -> None:
    rows = [
        _row(DMC_B, "pkg-b"),
        _row(DMC_A, "pkg-a", supplier_status="inactive"),  # the chosen DMC stays whatever its supplier's state
        _row(DMC_C, "pkg-c", hidden=True),
        _row("d", "pkg-d", service_status="inactive"),
        _row("e", "pkg-e"),  # no rate in the horizon
        _row("f", "pkg-f", supplier_status="pending"),
    ]
    packaged = {PLAN: package_rates.PlanPackage(PLAN, "pkg-a", DMC_A, True)}
    tour = dmc_choice.tours_of(rows, packaged, {"pkg-a", "pkg-b", "pkg-c", "pkg-d", "pkg-f"})[PLAN]
    assert (tour.dmc_display, tour.chosen) == (ALL, DMC_A)
    assert [d.supplier_id for d in tour.dmcs] == [DMC_A, DMC_B]


# ── Quote lines ──────────────────────────────────────────────────────────────


@pytest.fixture
def offered(monkeypatch: pytest.MonkeyPatch) -> dict[str, list[dmc_choice.Option]]:
    out = {PLAN: dmc_choice.resolve(_tour(ONE), None)}

    async def for_partner(_conn: Any, _partner: str, plan_ids: list[str], _on: date) -> dict[str, Any]:
        return {p: o for p, o in out.items() if p in plan_ids}

    monkeypatch.setattr(dmc_choice, "for_partner", for_partner)
    return out


@pytest.mark.asyncio
async def test_a_quote_line_naming_no_dmc_takes_the_agencys_default(offered: dict[str, Any]) -> None:
    picked = await dmc_choice.pick_for_quote(None, "p", [("t", f"tp:{PLAN}", None), ("r", "sv:x", None)], DAY)  # type: ignore[arg-type]
    assert list(picked) == ["t"] and picked["t"].supplier_id == DMC_A


@pytest.mark.asyncio
@pytest.mark.parametrize("ref", [dmc_choice.dmc_ref(PLAN, DMC_B), "dmc_unknown", dmc_choice.dmc_ref(OTHER_PLAN, DMC_A)])
async def test_a_hidden_or_unknown_dmc_is_refused_the_same_way(offered: dict[str, Any], ref: str) -> None:
    with pytest.raises(B2BError) as refused:
        await dmc_choice.pick_for_quote(None, "p", [("t", f"tp:{PLAN}", ref)], DAY)  # type: ignore[arg-type]
    assert (refused.value.error, refused.value.message) == ("invalid", "line t: dmc_ref is not offered for this line")


@pytest.mark.asyncio
async def test_a_dmc_ref_on_a_line_without_a_dmc_choice_is_refused(offered: dict[str, Any]) -> None:
    with pytest.raises(B2BError) as refused:
        await dmc_choice.pick_for_quote(None, "p", [("t", f"tp:{OTHER_PLAN}", "dmc_x")], DAY)  # type: ignore[arg-type]
    assert refused.value.error == "invalid"


@pytest.mark.asyncio
async def test_a_tour_with_no_option_for_the_agency_is_refused(offered: dict[str, Any]) -> None:
    offered[PLAN] = []
    with pytest.raises(B2BError) as refused:
        await dmc_choice.pick_for_quote(None, "p", [("t", f"tp:{PLAN}", None)], DAY)  # type: ignore[arg-type]
    assert "no DMC price is offered" in refused.value.message


# ── Pricing by the named DMC ─────────────────────────────────────────────────


class _PkgConn:
    def __init__(self, rows: list[dict[str, Any]]):
        self.rows = rows

    async def fetch(self, _sql: str, *_args: Any) -> list[dict[str, Any]]:
        return self.rows


def _ask(plan: str = PLAN, dmc: str | None = None) -> LineAsk:
    return LineAsk("t", f"tp:{plan}", DAY, None, 2, 0, 0, dmc_supplier_id=dmc)


@pytest.mark.asyncio
async def test_a_package_line_is_priced_by_the_dmc_its_ask_names() -> None:
    linked = {PLAN: package_rates.PlanPackage(PLAN, "pkg-a", DMC_A, True)}
    conn = _PkgConn([{"plan_id": PLAN, "service_id": "pkg-b", "supplier_id": DMC_B, "status": "active"}])
    chosen = await package_quote._chosen(conn, [_ask(), _ask(dmc=DMC_A), _ask(dmc=DMC_B)], [PLAN] * 3, linked)  # type: ignore[arg-type]
    assert [(p.service_id, p.supplier_id) for p in chosen.values()] == [
        ("pkg-a", DMC_A),
        ("pkg-a", DMC_A),
        ("pkg-b", DMC_B),
    ]
    with pytest.raises(B2BError):
        await package_quote._chosen(_PkgConn([]), [_ask(dmc=DMC_C)], [PLAN], linked)  # type: ignore[arg-type]
    with pytest.raises(B2BError):
        await package_quote._chosen(_PkgConn([]), [_ask(OTHER_PLAN, DMC_A)], [OTHER_PLAN], linked)  # type: ignore[arg-type]


class _LinkConn:
    """link_ready's reads: the new package, its spans and the old link's spans, the plan's links, the active set."""

    def __init__(self, old_ready: bool):
        self.old_ready = old_ready
        self.executed: list[str] = []

    async def fetchrow(self, _sql: str, *_args: Any) -> dict[str, Any]:
        return {"service_id": "pkg", "supplier_id": DMC_B, "source_id": "T-1", "status": "active",
                "service_type": "package", "plan_id": PLAN}  # fmt: skip

    async def fetch(self, sql: str, *args: Any) -> list[dict[str, Any]]:
        if "supplier_rates" in sql:
            ids = args[1]
            out = [{"room_type_id": None, "service_id": "pkg", "currency": "USD", "start": DAY, "stop": END}]
            if self.old_ready and "old" in ids:
                out.append({"room_type_id": None, "service_id": "old", "currency": "USD", "start": DAY,
                            "stop": date(2027, 12, 31)})  # fmt: skip
            return [r for r in out if r["service_id"] in ids]
        if "status = 'active'" in sql:
            return [{"id": "old"}]
        return [{"id": "c1", "service_id": "old"}]

    async def execute(self, sql: str, *_args: Any) -> str:
        self.executed.append(sql.split()[0])
        return "OK"


@pytest.mark.asyncio
@pytest.mark.parametrize(("old_ready", "linked"), [(True, False), (False, True)])
async def test_a_new_ready_package_replaces_only_a_link_that_is_no_longer_ready(
    monkeypatch: pytest.MonkeyPatch, old_ready: bool, linked: bool
) -> None:
    monkeypatch.setattr(package_rates.cost_sheet, "today", lambda: DAY)

    async def record(_conn: Any, **_kw: Any) -> None:
        return None

    monkeypatch.setattr(package_rates.audit, "record", record)
    conn = _LinkConn(old_ready)
    staff = SimpleNamespace(cis_user_id="invented-staff")
    assert await package_rates.link_ready(conn, staff, "pkg") is linked  # type: ignore[arg-type]
    assert ("DELETE" in conn.executed) is linked


def test_the_dmc_name_setting_is_registered_off_with_a_guide() -> None:
    param = policy_params.PARAMS[dmc_choice.SHOW_NAME_PARAM]
    assert (param.section, policy_params.normalise(dmc_choice.SHOW_NAME_PARAM, False)) == ("prices", False)
    assert policy_guides.guide(dmc_choice.SHOW_NAME_PARAM) is not None
