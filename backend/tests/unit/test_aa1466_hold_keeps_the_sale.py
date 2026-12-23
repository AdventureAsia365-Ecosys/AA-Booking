"""AA-1466 (bk-107, contract 1.26): a sale cannot change under a hold. One test per refusal.

- The quote line keeps the DMC of its sale: a DMC package line its package part's DMC, any other tour line the tour's
  operating DMC, a room or service line none.
- A live sale: every active hold, a confirmed one until its trip ended.
- A tour's DMC cannot move to another one or to none under a live sale (409 ``dmc_change_blocked_by_hold``); a first
  DMC or no change passes without reading anything; the undo of a suggestion batch skips such a tour.
- At the hold: a withdrawn price option is 409 ``price_option_withdrawn``, a moved operator 409 ``price_changed``;
  N1-N3 at the hold and the confirm are 409 ``not_operable`` naming the line, never the DMC's code.
- Before a hold, a ref AA withdrew waits for a new pick; an unknown ref stays 422.

All names are invented."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import pytest

from app.b2b import dmc_choice, sale_dmc
from app.b2b.components import LineCost, PartCost
from app.b2b.errors import STATUS, B2BError
from app.catalog import operability
from app.errors import Conflict

PLAN = "00000000-0000-4000-8000-00000000b001"
DMC_A = "00000000-0000-4000-8000-0000000e000a"
DMC_B = "00000000-0000-4000-8000-0000000e000b"
TODAY = date(2027, 3, 1)
NOW = datetime(2027, 3, 1, 9, 0)


def _package_cost(dmc: str) -> LineCost:
    part = PartCost(1, 1, TODAY, None, "pkg", dmc, 2, 2, None, Decimal("100"), "USD", [])
    return LineCost(kind="trip_plan", parts=[part], package=object())


# ── The DMC a quote line stores ──────────────────────────────────────────────


def test_a_package_line_keeps_its_options_dmc_and_another_tour_line_the_tours() -> None:
    plan_dmc = {PLAN: DMC_A}
    assert sale_dmc.line_dmc(f"tp:{PLAN}", _package_cost(DMC_B), plan_dmc) == DMC_B
    assert sale_dmc.line_dmc(f"tp:{PLAN}", LineCost(kind="trip_plan"), plan_dmc) == DMC_A
    assert sale_dmc.line_dmc(f"tp:{PLAN}", LineCost(kind="trip_plan"), {PLAN: None}) is None
    assert sale_dmc.line_dmc("sv:00000000-0000-4000-8000-0000000f0001", LineCost(kind="transfer"), plan_dmc) is None


# ── Live sales ───────────────────────────────────────────────────────────────


def test_a_live_sale_is_an_active_hold_or_a_confirmed_trip_not_over() -> None:
    rows = [
        {"plan_id": PLAN, "hold_id": "h1", "status": "active", "service_date": date(2026, 1, 1)},
        {
            "plan_id": PLAN,
            "hold_id": "h2",
            "status": "confirmed",
            "service_date": date(2027, 2, 26),
        },  # 4 days: ends 1/3
        {"plan_id": PLAN, "hold_id": "h3", "status": "confirmed", "service_date": date(2027, 2, 25)},  # ended 28/2
    ]
    assert [r["hold_id"] for r in sale_dmc.live(rows, {PLAN: 4}, TODAY)] == ["h1", "h2"]


@pytest.mark.asyncio
async def test_a_first_dmc_or_no_change_reads_nothing() -> None:
    await sale_dmc.guard_change(None, PLAN, None, DMC_A, TODAY)  # type: ignore[arg-type]
    await sale_dmc.guard_change(None, PLAN, DMC_A, DMC_A, TODAY)  # type: ignore[arg-type]


@pytest.mark.asyncio
@pytest.mark.parametrize("after", [DMC_B, None])
async def test_no_dmc_change_under_a_live_sale(monkeypatch: pytest.MonkeyPatch, after: str | None) -> None:
    async def live_sales(_conn: Any, plans: Any, _today: date) -> list[dict[str, Any]]:
        return [{"plan_id": PLAN, "hold_id": "hold-1"}] if PLAN in plans else []

    monkeypatch.setattr(sale_dmc, "live_sales", live_sales)
    with pytest.raises(Conflict) as refused:
        await sale_dmc.guard_change(None, PLAN, DMC_A, after, TODAY)  # type: ignore[arg-type]
    assert refused.value.status_code == 409 and refused.value.code == "dmc_change_blocked_by_hold"
    assert refused.value.extra["hold_ids"] == ["hold-1"]


@pytest.mark.asyncio
async def test_the_undo_of_a_suggestion_skips_a_held_tour(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.catalog import tour_dmc_suggest

    rows = [{"plan_id": PLAN, "supplier_id": DMC_A, "source_id": "tour-held"}]

    class Conn:
        async def fetch(self, *_a: Any) -> list[dict[str, Any]]:
            return rows

        async def fetchval(self, *_a: Any) -> Any:  # pragma: no cover — a held tour is never cleared
            raise AssertionError("cleared a held tour")

    async def live_sales(_conn: Any, plans: Any, _today: date) -> list[dict[str, Any]]:
        return [{"plan_id": p, "hold_id": "hold-1"} for p in plans]

    monkeypatch.setattr(sale_dmc, "live_sales", live_sales)
    staff = SimpleNamespace(cis_user_id="it-1466")
    out = await tour_dmc_suggest.undo(Conn(), staff, "batch-1")  # type: ignore[arg-type]
    assert out["undone"] == 0
    assert out["results"] == [{"source_id": "tour-held", "outcome": "skipped", "reason": "held_by_agency"}]


# ── The hold and the confirm ─────────────────────────────────────────────────


def _row(ref: str, dmc: str | None, *, version: str | None = None, dep: str | None = None) -> dict[str, Any]:
    return {"line_ref": ref, "component_id": f"tp:{PLAN}", "operating_supplier_id": dmc, "departure_id": dep,
            "service_date": TODAY, "price_version_id": version}  # fmt: skip


def _offer(mode: str, chosen: str = DMC_A) -> dict[str, Any]:
    tour = dmc_choice.TourDmcs(PLAN, mode, chosen, (dmc_choice.Dmc(DMC_A, "pa", "A"), dmc_choice.Dmc(DMC_B, "pb", "B")))
    return {PLAN: (tour, dmc_choice.resolve(tour, None))}


def test_a_withdrawn_option_and_a_moved_operator_are_told_apart() -> None:
    lines = [_row("kept", DMC_A), _row("gone", DMC_B)]
    assert sale_dmc.changed_lines(lines, {PLAN: DMC_A}, _offer(dmc_choice.ONE), dmc_choice.option_ref) == (["gone"], [])
    assert sale_dmc.changed_lines(lines, {PLAN: DMC_A}, _offer(dmc_choice.ALL), dmc_choice.option_ref) == ([], [])
    # A tour with no DMC choice (a hand price): the line moves when the tour's operator is not the quoted one.
    assert sale_dmc.changed_lines([_row("hand", DMC_A)], {PLAN: DMC_B}, {}, dmc_choice.option_ref) == ([], ["hand"])
    assert sale_dmc.changed_lines([_row("hand", DMC_A)], {PLAN: DMC_A}, {}, dmc_choice.option_ref) == ([], [])
    # A package line quoted before bk-107 (no stored DMC) is re-quoted, never judged withdrawn.
    old = [_row("old", None)]
    assert sale_dmc.changed_lines(old, {PLAN: None}, _offer(dmc_choice.ONE), dmc_choice.option_ref) == ([], ["old"])


@pytest.fixture
def at_hold(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    state: dict[str, Any] = {"offered": _offer(dmc_choice.ONE), "current": {PLAN: DMC_A}, "gate": []}

    async def offer(_conn: Any, _partner: str, _plans: Any, _on: date) -> dict[str, Any]:
        return state["offered"]

    async def plan_dmcs(_conn: Any, _plans: Any) -> dict[str, Any]:
        return state["current"]

    async def require_for_quote(_conn: Any, lines: Any, **kwargs: Any) -> list[None]:
        state["gate"].append((list(lines), kwargs))
        return [None] * len(lines)

    monkeypatch.setattr(dmc_choice, "offer", offer)
    monkeypatch.setattr(sale_dmc, "plan_dmcs", plan_dmcs)
    monkeypatch.setattr(operability, "require_for_quote", require_for_quote)
    return state


@pytest.mark.asyncio
async def test_a_hold_on_a_withdrawn_option_is_refused(at_hold: dict[str, Any]) -> None:
    with pytest.raises(B2BError) as refused:
        await sale_dmc.check_at_hold(None, "p", {"price_hash": "e" * 64}, [_row("tour", DMC_B)], NOW)  # type: ignore[arg-type]
    assert (refused.value.error, refused.value.extra) == ("price_option_withdrawn", {"line_refs": ["tour"]})
    assert DMC_B not in refused.value.message and not at_hold["gate"]


@pytest.mark.asyncio
async def test_a_hold_after_the_operator_moved_is_re_quoted(at_hold: dict[str, Any]) -> None:
    at_hold["offered"] = {}
    at_hold["current"] = {PLAN: DMC_B}
    with pytest.raises(B2BError) as refused:
        await sale_dmc.check_at_hold(None, "p", {"price_hash": "e" * 64}, [_row("tour", DMC_A, version="v1")], NOW)  # type: ignore[arg-type]
    assert (refused.value.error, refused.value.extra) == ("price_changed", {"price_hash": "e" * 64})


@pytest.mark.asyncio
async def test_the_hold_and_the_confirm_run_the_gate_on_every_tour_line(at_hold: dict[str, Any]) -> None:
    lines = [_row("tour", DMC_A), _row("dep", DMC_A, dep="dep-1"), _row("hand", DMC_A, version="v1")]
    await sale_dmc.check_at_hold(None, "p", {"price_hash": "e" * 64}, lines, NOW)  # type: ignore[arg-type]
    await sale_dmc.check_at_confirm(None, lines, NOW)  # type: ignore[arg-type]
    for gate, kwargs in at_hold["gate"]:
        assert [g[0] for g in gate] == ["tour", "dep", "hand"]  # fixed departures included
        assert kwargs["sale"] is True and kwargs["hand"] == frozenset({"hand"})


def test_n1_n3_at_a_sale_is_409_naming_the_line_never_the_dmc() -> None:
    finding = operability.Finding("N3", operability.BLOCK, "N3:operator:DMC-SECRET", "the operating DMC DMC-SECRET")
    finding = operability.replace(finding, agency="the tour's operator is not active")
    verdict = operability.Verdict(operability.BLOCKED, (finding,), frozenset(), None)
    refused = operability.refusal("tour", verdict, sale=True)
    assert (refused.error, refused.status_code, refused.extra) == ("not_operable", 409, {"line_refs": ["tour"]})
    assert "DMC-SECRET" not in refused.message
    assert operability.refusal("tour", verdict).error == "invalid"  # the quote's own gate is unchanged


def test_the_new_codes_are_409() -> None:
    assert STATUS["not_operable"] == STATUS["price_option_withdrawn"] == 409


# ── Before a hold: a withdrawn ref waits for a new pick ──────────────────────


def test_a_ref_aa_withdrew_waits_and_an_unknown_ref_stays_refused() -> None:
    ref_a, ref_b = dmc_choice.option_ref(PLAN, DMC_A), dmc_choice.option_ref(PLAN, DMC_B)
    offered = {PLAN: dmc_choice.resolve(_offer(dmc_choice.ONE)[PLAN][0], None)}
    known = {PLAN: {ref_a, ref_b}}
    asked = [("gone", f"tp:{PLAN}", ref_b), ("kept", f"tp:{PLAN}", ref_a), ("odd", f"tp:{PLAN}", "opt_unknown"),
             ("none", f"tp:{PLAN}", None)]  # fmt: skip
    withdrawn = dmc_choice.withdrawn_of(asked, offered, known)
    assert list(withdrawn) == ["gone"]
    assert [(o.ref, o.default) for o in withdrawn["gone"]] == [(ref_a, True)]
    # A tour AA no longer offers any DMC price for: the line still waits (with no option to pick).
    assert dmc_choice.withdrawn_of([("gone", f"tp:{PLAN}", ref_b)], {}, known) == {"gone": []}
