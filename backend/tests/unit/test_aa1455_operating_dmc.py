"""AA-1455 (S318 tech lead decision 21/12): the can-operate rule N3 also needs the tour's operating DMC
(``trip_plans.supplier_id``) to be active (``app.catalog.operability``). Pure and scripted; the database side is in
``tests/integration/test_aa1149_tour_split.py``."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest

from app.b2b.errors import B2BError
from app.catalog import operability as op
from app.catalog import sell_exceptions
from tests.unit.fakes import ScriptedConn, operable_plan

NOW = datetime(2026, 12, 21, 9, 0, tzinfo=UTC)
DAY = date(2027, 4, 6)
HOTEL = "rt-a"


def comp(day: int, **kw: Any) -> op.Comp:
    base: dict[str, Any] = {
        "room_type_id": HOTEL,
        "service_id": None,
        "active": True,
        "code": "HTL-000001",
        "room_type": "Deluxe",
        "supplier_code": "SUP-000001",
        "supplier_status": "active",
    }
    return op.Comp(day_no=day, **(base | kw))


def plan(*, operator: tuple[str | None, str | None] = (None, None), **kw: Any) -> op.PlanFacts:
    facts = op.PlanFacts("plan-1", "src-1", 2, frozenset(), [comp(1)], **kw)
    facts.operator_code, facts.operator_status = operator
    return facts


RATED = {HOTEL: {"USD"}}


@pytest.mark.parametrize("status", ["pending", "inactive", "suspended", None])
def test_an_operating_dmc_not_active_blocks_and_is_never_overridable(status: str | None) -> None:
    verdict = op.evaluate(plan(operator=("SUP-000077", status)), RATED, NOW)
    assert verdict.status == op.BLOCKED
    [finding] = verdict.findings
    assert (finding.rule, finding.level, finding.key) == ("N3", op.BLOCK, "N3:operator:SUP-000077")
    assert finding.detail == f"the operating DMC SUP-000077 is not active ({status or 'missing'})"
    assert not finding.overridable
    assert sell_exceptions.overridable(verdict) == {}


def test_an_active_operating_dmc_or_none_set_adds_no_finding() -> None:
    assert op.evaluate(plan(operator=("SUP-000077", "active")), RATED, NOW).status == op.READY
    assert op.evaluate(plan(), RATED, NOW).status == op.READY


def test_the_operating_dmc_is_checked_beside_a_component_supplier_of_the_same_code() -> None:
    """The DMC that runs the tour also supplies its hotel: both findings stand, so covering the supplier finding with a
    sale exception never sells a tour whose operating DMC is pending."""
    facts = plan(operator=("SUP-000001", "pending"))
    facts.components = [comp(1, supplier_status="pending")]
    found = [f.key for f in op.findings(facts, RATED)]
    assert found == ["N3:operator:SUP-000001", "N3:supplier:SUP-000001"]
    facts.exception = op.LiveException(
        "ex-1", ("N3",), frozenset({"N3:supplier:SUP-000001"}), NOW + timedelta(days=3), "r", "admin", None, NOW
    )
    verdict = op.evaluate(facts, RATED, NOW)
    assert verdict.status == op.BLOCKED
    assert [f.key for f in verdict.blocking] == ["N3:operator:SUP-000001"]


def test_a_tour_priced_by_its_dmc_package_is_checked_too() -> None:
    package = op.Comp(
        day_no=1,
        room_type_id=None,
        service_id="sv-package",
        active=True,
        code="PKG-000001",
        service_type="package",
        supplier_code="SUP-000077",
        supplier_status="active",
    )
    facts = plan(operator=("SUP-000077", "pending"))
    facts.components = [package]
    verdict = op.evaluate(facts, {"sv-package": {"USD"}}, NOW)
    assert [f.key for f in verdict.blocking] == ["N3:operator:SUP-000077"]


@pytest.mark.asyncio
async def test_the_quote_gate_reads_the_operating_dmc_of_the_plan() -> None:
    conn = ScriptedConn()
    operable_plan(
        conn, "plan-1", "src-1", days=2, components=[(1, HOTEL, None, None)], operator=("SUP-000077", "pending")
    )
    with pytest.raises(B2BError) as refused:
        await op.require_for_quote(conn, [("T", "plan-1", None, DAY)], on=NOW.date(), now=NOW)
    # the refusal reaches the agency: it says why without the DMC's code (root ADR 0024 d13)
    assert "the tour's operator is not active (N3)" in refused.value.message
    assert "SUP-000077" not in refused.value.message and "pending" not in refused.value.message
    operable_plan(
        conn, "plan-1", "src-1", days=2, components=[(1, HOTEL, None, None)], operator=("SUP-000077", "active")
    )
    assert await op.require_for_quote(conn, [("T", "plan-1", None, DAY)], on=NOW.date(), now=NOW) == [None]


def test_the_plans_query_joins_the_operating_dmc() -> None:
    assert "LEFT JOIN booking.suppliers op ON op.id = p.supplier_id" in op.PLANS_SQL
    assert "op.status AS operator_status" in op.PLANS_SQL


OPERATORS = "op.code, op.status"  # app.catalog.operability.OPERATORS_SQL (the lines checked on the operator alone)


def _operators(conn: ScriptedConn, status: str) -> ScriptedConn:
    return conn.on(OPERATORS, [{"plan_id": "plan-1", "code": "SUP-000077", "status": status}])


@pytest.mark.asyncio
@pytest.mark.parametrize(("ref", "departure", "hand"), [("H", None, ("H",)), ("D", "dep-1", ())])
async def test_a_hand_priced_or_departure_line_is_refused_while_the_operating_dmc_is_pending(
    ref: str, departure: str | None, hand: tuple[str, ...]
) -> None:
    """A hand-priced line (no component) and a fixed-departure line skip N1 / N2 but not the operating DMC."""
    conn = _operators(ScriptedConn(), "pending")
    with pytest.raises(B2BError) as refused:
        await op.require_for_quote(conn, [(ref, "plan-1", departure, DAY)], on=NOW.date(), now=NOW, hand=hand)
    assert (
        refused.value.message == f"line {ref}: this tour cannot be sold to agencies yet: {op.OPERATOR_AGENCY_TEXT} (N3)"
    )
    assert not conn.sql("op.status AS operator_status")  # the full check (plans, components, rates) is not read
    conn = _operators(ScriptedConn(), "active")
    assert await op.require_for_quote(conn, [(ref, "plan-1", departure, DAY)], on=NOW.date(), now=NOW, hand=hand) == [
        None
    ]
    assert conn.sql(OPERATORS) == [(["plan-1"],)]


@pytest.mark.asyncio
async def test_a_hand_priced_line_of_a_plan_without_an_operating_dmc_prices() -> None:
    conn = ScriptedConn()  # no row: the plan has no operating DMC set
    assert await op.require_for_quote(conn, [("H", "plan-1", None, DAY)], on=NOW.date(), now=NOW, hand={"H"}) == [None]


def test_the_refusal_names_no_supplier_code_and_says_a_repeated_reason_once() -> None:
    facts = plan(operator=("SUP-000077", "inactive"))
    facts.components = [
        comp(1, supplier_status="pending"),
        comp(1, supplier_code="SUP-000002", supplier_status="pending"),
    ]
    verdict = op.evaluate(facts, RATED, NOW)
    message = op.refusal("T1", verdict).message
    assert message == (
        f"line T1: this tour cannot be sold to agencies yet: {op.OPERATOR_AGENCY_TEXT} (N3); "
        f"{op.SUPPLIER_AGENCY_TEXT} (N3)"
    )
    assert "SUP-" not in message
    # staff keep the full detail (workbench, tour page, sale exception drawer)
    assert [f["detail"] for f in verdict.out()["findings"]][
        0
    ] == "the operating DMC SUP-000077 is not active (inactive)"
