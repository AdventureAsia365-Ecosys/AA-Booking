"""AA-1469: the DMC suggestion confirm keeps the SYNTHETIC fence, and the one-off repoint script.

- :func:`fence_reason` (pure): a SYNTHETIC plan never gets a DMC that is not the maker's synthetic one, a plan that is
  not SYNTHETIC never gets the maker's synthetic DMC.
- The pick of a confirm skips a fenced plan with its reason: explicit items and "every pending" (before the cap).
- :func:`confirm` reads the fence (two statements, the maker's address) and never fills a fenced plan.
- The fence SQL is the A10e-12 tour rule's supply fragments, without its chosen-DMC clause.
- ``scripts/aa1469_synthetic_supplier_fence.py``: lists the mixed pairs both ways, plans only the known SYNTHETIC
  plans, refuses a target that is not the maker's synthetic DMC, writes nothing without ``--apply``, and repoints
  with an audit row and an unchanged-since guard.

The database behaviour is in tests/integration/test_aa1469_synthetic_supplier_fence.py. All names are invented."""

from __future__ import annotations

import importlib.util
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from app.auth import e2e_staff_sql
from app.auth.e2e_staff import E2E_PRICING_MAKER_EMAIL
from app.auth.staff import Staff
from app.catalog import liveness
from app.catalog import tour_dmc_suggest as sug
from tests.unit.fakes import ScriptedConn

REAL = "aa146900-0000-4000-8000-000000000001"
SYN = "aa146900-0000-4000-8000-000000000002"
OTHER_REAL = "aa146900-0000-4000-8000-000000000003"
STAFF = Staff("u-1469-admin", None, "Invented Admin", "admin", True, None)
PLAN_FENCE = "WHERE tp.id = ANY($1::uuid[])"
SUPPLIER_FENCE = "WHERE s.id = ANY($1::uuid[])"
SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "aa1469_synthetic_supplier_fence.py"


def _item(source_id: str, supplier: str | None, *, state: str = sug.PENDING) -> dict[str, Any]:
    return {
        "plan_id": f"plan-{source_id}",
        "source_id": source_id,
        "sku": None,
        "supplier_id": None,
        "suggested": {"id": supplier, "code": f"C-{source_id}", "name": "Invented DMC"} if supplier else None,
        "reason": sug.CIS_LINK if supplier else None,
        "skip_reason": None if supplier else "not_linked",
        "cis_supplier_id": supplier,
        "state": state,
    }


# ── the rule ─────────────────────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("plan_synthetic", "supplier_synthetic", "why"),
    [
        (True, False, sug.SYNTHETIC_PLAN_REAL_DMC),
        (False, True, sug.SYNTHETIC_DMC_REAL_PLAN),
        (True, True, None),
        (False, False, None),
    ],
)
def test_the_fence_refuses_a_mixed_pair_in_both_directions(
    plan_synthetic: bool, supplier_synthetic: bool, why: str | None
) -> None:
    assert sug.fence_reason(plan_synthetic, supplier_synthetic) == why


def test_the_fence_sql_is_the_a10e12_supply_rule_without_the_chosen_dmc() -> None:
    for fragment in (e2e_staff_sql.PRICED, e2e_staff_sql.COMPONENTS_OK, e2e_staff_sql.PACKAGES_OK):
        assert fragment in sug.PLAN_FENCE_SQL
    assert e2e_staff_sql.CHOSEN_OK not in sug.PLAN_FENCE_SQL  # the chosen DMC is what a confirm sets
    assert "v_tenant_account_v1" not in sug.PLAN_FENCE_SQL  # the agency clause is about bookings, not supply
    assert "LIKE 'SYNTHETIC%'" in sug.SUPPLIER_FENCE_SQL and "lower(su.email) = $2" in sug.SUPPLIER_FENCE_SQL


# ── the pick ─────────────────────────────────────────────────────────────────────────────────────────────────────


def test_explicit_items_skip_a_fenced_plan_with_its_reason() -> None:
    items = [_item("t-syn", REAL), _item("t-real", SYN), _item("t-ok", REAL)]
    wanted = [{"source_id": "t-syn", "supplier_id": REAL}, {"source_id": "t-real", "supplier_id": SYN},
              {"source_id": "t-ok", "supplier_id": REAL}]  # fmt: skip
    fence = {"t-syn": sug.SYNTHETIC_PLAN_REAL_DMC, "t-real": sug.SYNTHETIC_DMC_REAL_PLAN}
    chosen, skipped, remaining = sug._pick(items, wanted, 10, fence)
    assert [c["source_id"] for c in chosen] == ["t-ok"] and remaining == 0
    assert {s["source_id"]: (s["outcome"], s["reason"]) for s in skipped} == {
        "t-syn": ("skipped", sug.SYNTHETIC_PLAN_REAL_DMC),
        "t-real": ("skipped", sug.SYNTHETIC_DMC_REAL_PLAN),
    }


def test_a_changed_suggestion_is_reported_before_the_fence() -> None:
    _, skipped, _ = sug._pick([_item("t-syn", REAL)], [{"source_id": "t-syn", "supplier_id": OTHER_REAL}], 10,
                              {"t-syn": sug.SYNTHETIC_PLAN_REAL_DMC})  # fmt: skip
    assert skipped[0]["reason"] == "suggestion_changed"


def test_every_pending_skips_the_fenced_plans_before_the_cap() -> None:
    items = [_item("t-1", REAL), _item("t-2", REAL), _item("t-3", REAL), _item("t-4", None, state=sug.NONE)]
    chosen, skipped, remaining = sug._pick(items, None, 1, {"t-1": sug.SYNTHETIC_PLAN_REAL_DMC})
    assert [c["source_id"] for c in chosen] == ["t-2"] and remaining == 1
    assert skipped == [{"source_id": "t-1", "outcome": "skipped", "reason": sug.SYNTHETIC_PLAN_REAL_DMC}]


def test_the_pick_without_a_fence_is_unchanged() -> None:
    items = [_item("t-1", REAL), _item("t-2", SYN)]
    assert sug._pick(items, None, 10) == sug._pick(items, None, 10, {})


# ── confirm ──────────────────────────────────────────────────────────────────────────────────────────────────────


def _confirm_conn(plans: dict[str, bool], suppliers: dict[str, bool]) -> ScriptedConn:
    conn = ScriptedConn()
    conn.on(PLAN_FENCE, lambda ids, _email: [{"plan_id": i, "synthetic": plans.get(i)} for i in ids])
    conn.on(SUPPLIER_FENCE, lambda ids, _email: [{"supplier_id": i, "synthetic": suppliers.get(i)} for i in ids])
    conn.on(sug.FILL_SQL, lambda plan_id, *_: plan_id)
    return conn


@pytest.fixture
def stubbed(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    items = [_item("t-syn", REAL), _item("t-real", SYN), _item("t-ok", OTHER_REAL), _item("t-syn-ok", SYN)]

    async def _items(_conn: Any, source_ids: Any = None, _include_test: bool = False) -> list[dict[str, Any]]:
        return [it for it in items if source_ids is None or it["source_id"] in source_ids]

    async def _ready(*_: Any) -> bool:
        return True

    async def _cap(*_: Any) -> int:
        return 500

    monkeypatch.setattr(sug, "_items", _items)
    monkeypatch.setattr(liveness, "view_ready", _ready)
    monkeypatch.setattr(sug, "confirm_cap", _cap)
    return items


PLANS = {"plan-t-syn": True, "plan-t-real": False, "plan-t-ok": False, "plan-t-syn-ok": True}
SUPPLIERS = {REAL: False, SYN: True, OTHER_REAL: False}


@pytest.mark.asyncio
async def test_confirm_every_pending_never_fills_a_fenced_plan(stubbed: list[dict[str, Any]]) -> None:
    conn = _confirm_conn(PLANS, SUPPLIERS)
    out = await sug.confirm(conn, STAFF, None, date(2027, 3, 1))
    assert out["confirmed"] == 2
    by_source = {r["source_id"]: (r["outcome"], r.get("reason")) for r in out["results"]}
    assert by_source == {
        "t-syn": ("skipped", sug.SYNTHETIC_PLAN_REAL_DMC),
        "t-real": ("skipped", sug.SYNTHETIC_DMC_REAL_PLAN),
        "t-ok": ("confirmed", sug.CIS_LINK),
        "t-syn-ok": ("confirmed", sug.CIS_LINK),
    }
    assert sorted(a[0] for a in conn.sql(sug.FILL_SQL)) == ["plan-t-ok", "plan-t-syn-ok"]
    (plan_args,) = conn.sql(PLAN_FENCE)
    (supplier_args,) = conn.sql(SUPPLIER_FENCE)
    assert plan_args[1] == supplier_args[1] == E2E_PRICING_MAKER_EMAIL
    assert sorted(supplier_args[0]) == sorted({REAL, SYN, OTHER_REAL})


@pytest.mark.asyncio
async def test_confirm_an_explicit_synthetic_plan_with_a_real_dmc_is_refused(stubbed: list[dict[str, Any]]) -> None:
    conn = _confirm_conn(PLANS, SUPPLIERS)
    out = await sug.confirm(conn, STAFF, [{"source_id": "t-syn", "supplier_id": REAL}], date(2027, 3, 1))
    assert (out["confirmed"], out["batch_id"]) == (0, None)
    assert out["results"] == [{"source_id": "t-syn", "outcome": "skipped", "reason": sug.SYNTHETIC_PLAN_REAL_DMC}]
    assert conn.sql(sug.FILL_SQL) == []


@pytest.mark.asyncio
async def test_confirm_an_explicit_real_plan_with_the_synthetic_dmc_is_refused(stubbed: list[dict[str, Any]]) -> None:
    conn = _confirm_conn(PLANS, SUPPLIERS)
    out = await sug.confirm(conn, STAFF, [{"source_id": "t-real", "supplier_id": SYN}], date(2027, 3, 1))
    assert out["results"] == [{"source_id": "t-real", "outcome": "skipped", "reason": sug.SYNTHETIC_DMC_REAL_PLAN}]
    assert conn.sql(sug.FILL_SQL) == []


@pytest.mark.asyncio
async def test_an_unknown_fence_row_counts_as_not_synthetic(stubbed: list[dict[str, Any]]) -> None:
    conn = _confirm_conn({}, {})  # NULL / missing: neither side is synthetic, so nothing is fenced
    out = await sug.confirm(conn, STAFF, None, date(2027, 3, 1))
    assert out["confirmed"] == 4


# ── the one-off script ───────────────────────────────────────────────────────────────────────────────────────────


@pytest.fixture(scope="module")
def script() -> Any:
    spec = importlib.util.spec_from_file_location("aa1469_synthetic_supplier_fence", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


KNOWN = ("k-1", "k-2")


def _pair(source_id: str, supplier: str, *, plan: bool, sup: bool) -> dict[str, Any]:
    return {"plan_id": f"plan-{source_id}", "source_id": source_id, "supplier_id": supplier,
            "supplier_code": f"C-{supplier[-1]}", "plan_synthetic": plan, "supplier_synthetic": sup}  # fmt: skip


ROWS = [
    _pair("k-1", REAL, plan=True, sup=False),  # known, mixed: repointed
    _pair("k-2", SYN, plan=True, sup=True),  # known, already synthetic: left alone
    _pair("u-1", OTHER_REAL, plan=True, sup=False),  # mixed but not known: listed only
    _pair("u-2", SYN, plan=False, sup=True),  # the reverse: listed only
    _pair("u-3", REAL, plan=False, sup=False),
]
TARGET = {"id": SYN, "code": "SUP-SYN", "status": "active", "hidden": False, "categories": ["dmc"], "synthetic": True}


def test_the_script_lists_mixed_pairs_both_ways_and_plans_only_known_ones(script: Any) -> None:
    pairs = script.mixed(ROWS)
    assert {p["source_id"]: p["reason"] for p in pairs} == {
        "k-1": sug.SYNTHETIC_PLAN_REAL_DMC,
        "u-1": sug.SYNTHETIC_PLAN_REAL_DMC,
        "u-2": sug.SYNTHETIC_DMC_REAL_PLAN,
    }
    assert [(p["source_id"], p["from"], p["to"]) for p in script.planned(pairs, KNOWN, SYN)] == [("k-1", REAL, SYN)]


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        ({"synthetic": False}, "target_not_synthetic"),
        ({"synthetic": None}, "target_not_synthetic"),
        ({"hidden": True}, "target_hidden"),
        ({"status": "inactive"}, "target_inactive"),
        ({"categories": ["hotel"]}, "target_not_dmc"),
        ({}, None),
    ],
)
def test_the_script_target_must_be_the_makers_synthetic_dmc(
    script: Any, change: dict[str, Any], problem: str | None
) -> None:
    assert script.target_problem({**TARGET, **change}) == problem
    assert script.target_problem(None) == "target_not_found"


def _script_conn(script: Any, rows: list[dict[str, Any]], target: dict[str, Any] | None) -> ScriptedConn:
    conn = ScriptedConn()
    conn.on("JOIN booking.suppliers s ON s.id = tp.supplier_id", lambda *_: rows)
    conn.on("WHERE s.code = $1", target)

    def repoint(plan_id: str, old: str, new: str) -> str:
        for r in rows:
            if r["plan_id"] == plan_id and r["supplier_id"] == old:
                r.update(supplier_id=new, supplier_code="C-SYN", supplier_synthetic=True)
                return plan_id
        return None  # type: ignore[return-value]

    conn.on("SET supplier_id = $3::uuid", repoint)
    return conn


@pytest.mark.asyncio
async def test_the_script_dry_run_writes_nothing(script: Any) -> None:
    conn = _script_conn(script, [dict(r) for r in ROWS], TARGET)
    report = await script.run(conn, apply=False, target_code="SUP-SYN", known=KNOWN)
    assert (report["ok"], report["mode"], report["mixed_before"], report["mixed_synthetic_plan_real_dmc"]) == (
        True, "dry_run", 3, 2)  # fmt: skip
    assert [p["source_id"] for p in report["planned"]] == ["k-1"] and report["repointed"] == 0
    assert conn.sql("SET supplier_id") == [] and conn.sql("INSERT INTO booking.audit_logs") == []


@pytest.mark.asyncio
async def test_the_script_apply_repoints_with_an_audit_row(script: Any) -> None:
    conn = _script_conn(script, [dict(r) for r in ROWS], TARGET)
    report = await script.run(conn, apply=True, target_code="SUP-SYN", known=KNOWN)
    assert (report["ok"], report["repointed"], report["mixed_after"]) == (True, 1, 2)
    assert conn.sql("SET supplier_id = $3::uuid") == [("plan-k-1", REAL, SYN)]
    (audit_args,) = conn.sql("INSERT INTO booking.audit_logs")
    assert audit_args[0] == "system" and audit_args[3] == script.REPOINTED and SYN in audit_args[7]


@pytest.mark.asyncio
async def test_the_script_apply_refuses_a_target_that_is_not_synthetic(script: Any) -> None:
    conn = _script_conn(script, [dict(r) for r in ROWS], {**TARGET, "synthetic": False})
    report = await script.run(conn, apply=True, target_code="SUP-SYN", known=KNOWN)
    assert (report["ok"], report["target_problem"], report["planned"]) == (False, "target_not_synthetic", [])
    assert conn.sql("SET supplier_id") == []


@pytest.mark.asyncio
async def test_the_script_skips_a_plan_changed_since_the_read(script: Any) -> None:
    conn = _script_conn(script, [dict(r) for r in ROWS], TARGET)
    conn.on("SET supplier_id = $3::uuid", None)  # someone changed the supplier in between
    report = await script.run(conn, apply=True, target_code="SUP-SYN", known=KNOWN)
    assert (report["ok"], report["repointed"]) == (False, 0)
    assert report["skipped"] == [{"source_id": "k-1", "reason": "changed_since"}]


def test_the_script_repoints_only_the_three_s318_tours_to_one_target(script: Any) -> None:
    assert len(set(script.KNOWN_PLANS)) == 3 and script.TARGET_CODE.startswith("TEST-")
