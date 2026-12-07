"""AA-1355 (root ADR 0024, slice "DMC commercial rules", bk-087) without a database.

- the rule registry: one home per key, an AA default (or a written reason) for every key, ranges, pending text;
- the lint guard of decision 4: no module outside ``app/terms`` (and the policy definitions in ``app/pricing``) reads a
  contractable default key from the policy directly;
- the pure resolution order (contract > AA default > not stated), the stored basis and its reading;
- the back-to-back warnings (decision 8) and their direction;
- the API module: a draft only, the upsert names the five rule columns only, the audit row, the resolved answer;
- the supplier request stores the basis and takes the contract's answer hours; the auto-accept skips a line whose
  request was sent under "no auto-accept".

The HTTP flow and the SQL run on PostgreSQL in ``tests/integration/test_aa1355_dmc_rules.py``. Names are invented.
"""

from __future__ import annotations

import ast
import json
from datetime import UTC, date, datetime
from decimal import Decimal as D
from pathlib import Path
from typing import Any

import pytest

from app.auth.staff import Staff
from app.b2b import auto_accept
from app.errors import Conflict, Invalid
from app.pricing import policy_params, policy_values
from app.pricing import policy_params_supplier_requests as sr_params
from app.terms import dmc, registry
from app.terms.resolve import Layer, Resolved, basis, basis_value, merge
from tests.unit.fakes import POLICY_SEED, ScriptedConn, policy_rows

APP = Path(__file__).resolve().parents[2] / "app"
MAKER = Staff("it-1355-maker", None, "Maker", "contracting", True, None)
CONTRACT = "00000000-0000-4000-8000-000000001355"
SUPPLIER = "00000000-0000-4000-8000-000000013551"
ON = date(2027, 3, 1)
NEWEST = "ORDER BY k.published_at DESC NULLS LAST, k.id DESC"


def _policy(**overrides: str) -> policy_values.Policy:
    return policy_values.from_rows(ON, policy_rows(**overrides))


def _row(**values: Any) -> dict[str, Any]:
    row = {key: None for key in registry.DMC_KEYS}
    row.update(values)
    return row


# ── Registry ─────────────────────────────────────────────────────────────────


def test_one_home_per_key_and_a_default_or_a_reason() -> None:
    assert len(registry.RULES) == len(registry.DMC_RULES) == 5
    assert set(registry.DMC_KEYS) == {
        "request_answer_hours",
        "auto_accept_full_confirm",
        "price_hold_hours",
        "surcharge_notice_days",
        "surcharge_free_cancel_pct",
    }
    for rule in registry.DMC_RULES:
        assert rule.owner in registry.OWNERS and not rule.agency_visible, rule.key  # a DMC rule never reaches an agency
        assert rule.schedule_line, rule.key
        if rule.default_key is None:
            assert rule.no_default, rule.key
        else:
            param = policy_params.PARAMS[rule.default_key]
            assert param.type == rule.type, rule.key
            if rule.type != registry.BOOLEAN:  # the default always fits the contract range
                assert rule.minimum <= param.minimum and param.maximum <= rule.maximum, rule.key
        assert rule.enforced or rule.pending, rule.key
    assert registry.DEFAULT_KEYS == (
        "b2b_auto_accept_full_confirm",
        "supplier_request_answer_hours",
        "surcharge_free_cancel_pct",
        "surcharge_notice_days",
    )


def test_the_two_new_defaults_are_policy_parameters_with_a_seed() -> None:
    accept = policy_params.PARAMS["b2b_auto_accept_full_confirm"]
    after = policy_params.PARAMS["b2b_hold_after_price_change_hours"]
    assert (accept.type, accept.group, accept.section, accept.used_by) == ("boolean", "pricing", "desk",
                                                                           "app.terms.registry")  # fmt: skip
    assert (after.type, after.unit, after.section, after.used_by) == ("integer", "hours", "holds",
                                                                      "app.terms.price_hold")  # fmt: skip
    assert not after.pending and (after.minimum, after.maximum) == (D("1"), D("720"))  # AA-1355 bk-089: in use
    assert json.loads(POLICY_SEED["b2b_auto_accept_full_confirm"]) is True
    assert json.loads(POLICY_SEED["b2b_hold_after_price_change_hours"]) == 48
    assert policy_params.PARAMS[sr_params.ANSWER_HOURS].used_by == "app.terms.registry"


@pytest.mark.parametrize(
    ("key", "value", "stored"),
    [
        ("request_answer_hours", 48, 48),
        ("request_answer_hours", "36", 36),
        ("auto_accept_full_confirm", False, False),
        ("price_hold_hours", 720, 720),
        ("surcharge_notice_days", 0, 0),
        ("surcharge_free_cancel_pct", "10.5", D("10.50")),
        ("surcharge_free_cancel_pct", 100, D("100.00")),
        ("price_hold_hours", None, None),
    ],
)
def test_parse_value_accepts(key: str, value: Any, stored: Any) -> None:
    assert registry.parse_value(key, value) == stored


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("request_answer_hours", 0),
        ("request_answer_hours", 721),
        ("request_answer_hours", 1.5),
        ("request_answer_hours", True),
        ("auto_accept_full_confirm", "yes"),
        ("price_hold_hours", "abc"),
        ("surcharge_notice_days", 366),
        ("surcharge_notice_days", -1),
        ("surcharge_free_cancel_pct", 0),
        ("surcharge_free_cancel_pct", "100.01"),
        ("surcharge_free_cancel_pct", "5.555"),
        ("surcharge_free_cancel_pct", "NaN"),
    ],
)
def test_parse_value_refuses(key: str, value: Any) -> None:
    with pytest.raises(Invalid) as exc:
        registry.parse_value(key, value)
    assert exc.value.code == f"invalid_{key}"


def test_parse_refuses_an_unknown_key_and_fills_the_missing_ones() -> None:
    with pytest.raises(Invalid) as exc:
        registry.parse({"deposit_pct": "30"})
    assert exc.value.code == "not_editable"
    assert registry.parse({"price_hold_hours": 48}) == {**dict.fromkeys(registry.DMC_KEYS), "price_hold_hours": 48}


# ── Lint guard (ADR 0024 decision 4: contractable keys are read through app/terms only) ──────────────


def _docstrings(tree: ast.AST) -> set[int]:
    ids = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                ids.add(id(first.value))
    return ids


def contractable_reads(rel: str, source: str) -> list[str]:
    """Where a module names a contractable AA default key in code (a string or a policy-module constant)."""
    tree = ast.parse(source)
    skip = _docstrings(tree)
    constants = {
        name
        for name, value in vars(sr_params).items()
        if name.isupper() and isinstance(value, str) and value in registry.DEFAULT_KEYS
    }
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and id(node) not in skip and node.value in registry.DEFAULT_KEYS:
            found.append(f"{rel}:{node.lineno}: {node.value}")
        elif isinstance(node, ast.Attribute) and node.attr in constants:
            found.append(f"{rel}:{node.lineno}: {ast.unparse(node)}")
    return found


def test_no_contractable_default_is_read_outside_app_terms() -> None:
    hits = []
    for path in sorted(APP.rglob("*.py")):
        rel = str(path.relative_to(APP))
        if rel.startswith(("terms/", "pricing/")):
            continue
        hits.extend(contractable_reads(rel, path.read_text(encoding="utf-8")))
    assert hits == []


def test_the_lint_catches_a_planted_read() -> None:
    planted = (
        "from app.pricing import policy_params_supplier_requests as p\n"
        'x = p.ANSWER_HOURS\ny = "surcharge_notice_days"\n'
    )
    assert len(contractable_reads("b2b/x.py", planted)) == 2
    assert contractable_reads("b2b/x.py", '"""Reads supplier_request_answer_hours (docs only)."""\n') == []


# ── Resolution ───────────────────────────────────────────────────────────────


def test_merge_contract_then_default_then_not_stated() -> None:
    out = merge(
        [
            Layer(registry.CONTRACT, CONTRACT, {"a": 48, "b": None, "c": None}),
            Layer(registry.DEFAULT, None, {"a": 24, "b": True, "c": None}),
        ],
        ("a", "b", "c"),
    )
    assert out == {
        "a": Resolved(48, registry.CONTRACT, CONTRACT),
        "b": Resolved(True, registry.DEFAULT, None),
        "c": Resolved(None, registry.NOT_STATED, None),
    }


def test_a_false_contract_value_still_wins() -> None:
    out = merge([Layer(registry.CONTRACT, CONTRACT, {"b": False}), Layer(registry.DEFAULT, None, {"b": True})], ("b",))
    assert out["b"] == Resolved(False, registry.CONTRACT, CONTRACT)


def test_resolve_with_no_contract_is_the_defaults() -> None:
    out = dmc.resolve(None, None, _policy())
    assert {k: (r.value, r.source) for k, r in out.items()} == {
        "request_answer_hours": (24, "default"),
        "auto_accept_full_confirm": (True, "default"),
        "price_hold_hours": (None, "not_stated"),
        "surcharge_notice_days": (20, "default"),
        "surcharge_free_cancel_pct": (D("8.00"), "default"),
    }


def test_day_one_nothing_changes_for_a_contract_without_rules() -> None:
    """ADR 0024 golden rule: with no override set, a contract resolves to exactly today's AA defaults."""
    empty = dmc.resolve(CONTRACT, _row(), _policy())
    assert {k: r.value for k, r in empty.items()} == {k: r.value for k, r in dmc.resolve(None, None, _policy()).items()}
    assert all(r.source != registry.CONTRACT for r in empty.values())


def test_basis_shape_and_reading() -> None:
    resolved = dmc.resolve(CONTRACT, _row(request_answer_hours=48, surcharge_free_cancel_pct=D("10")), _policy())
    stored = json.loads(json.dumps(basis(resolved, CONTRACT)))
    assert stored["contract_id"] == CONTRACT
    assert stored["rules"]["request_answer_hours"] == {"value": 48, "source": "contract", "ref": CONTRACT}
    assert stored["rules"]["surcharge_free_cancel_pct"]["value"] == "10.00"
    assert stored["rules"]["price_hold_hours"] == {"value": None, "source": "not_stated", "ref": None}
    assert basis_value(stored, "request_answer_hours") == 48
    assert basis_value(None, "request_answer_hours") is None
    assert basis_value({"rules": {}}, "auto_accept_full_confirm") is None


# ── Warnings ─────────────────────────────────────────────────────────────────

AGENCY = {"b2b_hold_hours": 48, "b2b_hold_after_price_change_hours": 48, "surcharge_notice_days": 20,
          "surcharge_free_cancel_pct": "8"}  # fmt: skip


def _codes(**rules: Any) -> list[str]:
    return [w["code"] for w in dmc.warnings(dmc.resolve(CONTRACT, _row(**rules), _policy()), AGENCY)]


def test_warnings_back_to_back() -> None:
    assert _codes() == ["price_hold_not_stated"]
    assert _codes(price_hold_hours=48) == []
    assert _codes(price_hold_hours=24) == ["price_hold_short"]
    assert _codes(price_hold_hours=48, request_answer_hours=72) == ["answer_after_hold"]
    assert _codes(price_hold_hours=48, surcharge_notice_days=14) == ["surcharge_notice_short"]
    assert _codes(price_hold_hours=48, surcharge_free_cancel_pct=D("10")) == ["surcharge_free_cancel_above_agency"]
    assert _codes(price_hold_hours=48, surcharge_free_cancel_pct=D("5")) == []  # AA is covered: no warning


def test_warnings_skip_a_missing_agency_default() -> None:
    resolved = dmc.resolve(CONTRACT, _row(price_hold_hours=1, request_answer_hours=720), _policy())
    assert [w["code"] for w in dmc.warnings(resolved, {})] == []


# ── API module ───────────────────────────────────────────────────────────────


def _contract(status: str = "draft") -> dict[str, Any]:
    return {"id": CONTRACT, "status": status, "title": "Invented Heron 2027"}


def _conn(status: str = "draft", rules: dict[str, Any] | None = None) -> ScriptedConn:
    conn = ScriptedConn()
    conn.on("FROM booking.supplier_contracts k", _contract(status))
    stored = {**_row(**(rules or {})), "created_by": MAKER.cis_user_id, "updated_by": None, "updated_at": None}
    conn.on("FROM booking.supplier_contract_terms WHERE supplier_contract_id", stored if rules is not None else None)
    return conn


@pytest.mark.asyncio
async def test_get_rules_answers_set_resolved_and_warnings() -> None:
    out = await dmc.get_rules(_conn(rules={"auto_accept_full_confirm": False}), CONTRACT)
    assert out["rules"]["auto_accept_full_confirm"] is False and out["rules"]["price_hold_hours"] is None
    assert out["resolved"]["auto_accept_full_confirm"] == {"value": False, "source": "contract", "ref": CONTRACT,
                                                           "default": True}  # fmt: skip
    assert out["resolved"]["surcharge_free_cancel_pct"]["default"] == "8.00"
    assert [w["code"] for w in out["warnings"]] == ["price_hold_not_stated"]
    assert out["updated_by"] == MAKER.cis_user_id
    # The drawer's hints name the agency-side defaults from the policy, never a number of their own.
    assert out["agency_defaults"] == {"b2b_hold_hours": 48, "b2b_hold_after_price_change_hours": 48,
                                      "surcharge_notice_days": 20, "surcharge_free_cancel_pct": "8"}  # fmt: skip


@pytest.mark.asyncio
async def test_put_rules_on_a_draft_upserts_only_the_rule_columns_and_audits() -> None:
    conn = _conn(rules={})
    await dmc.put_rules(conn, MAKER, CONTRACT, {"price_hold_hours": 48, "surcharge_free_cancel_pct": "7.5"})
    (args,) = conn.sql("INSERT INTO booking.supplier_contract_terms")
    insert = next(flat for flat, _ in conn.calls if "INSERT INTO booking.supplier_contract_terms" in flat)
    assert "deposit_pct" not in insert and "cancellation_tiers" not in insert and "child_pct" not in insert
    assert args == (CONTRACT, MAKER.cis_user_id, None, None, 48, None, D("7.50"))
    (audit,) = conn.sql("INSERT INTO booking.audit_logs")
    assert "supplier_contract.rules_set" in audit
    assert conn.sql("UPDATE booking.supplier_contracts SET updated_by")


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["published", "expired"])
async def test_put_rules_refuses_a_fixed_contract(status: str) -> None:
    conn = _conn(status=status, rules={})
    with pytest.raises(Conflict) as exc:
        await dmc.put_rules(conn, MAKER, CONTRACT, {"price_hold_hours": 48})
    assert exc.value.code == "contract_locked"
    assert conn.sql("INSERT INTO booking.supplier_contract_terms") == []


@pytest.mark.asyncio
async def test_put_rules_validates_before_touching_the_contract() -> None:
    conn = _conn(rules={})
    with pytest.raises(Invalid):
        await dmc.put_rules(conn, MAKER, CONTRACT, {"price_hold_hours": 0})
    assert conn.calls == []


@pytest.mark.asyncio
async def test_basis_for_supplier_reads_the_newest_published_contract_in_force() -> None:
    conn = ScriptedConn()
    conn.on(NEWEST, {"contract_id": CONTRACT, **_row(request_answer_hours=6)})
    stored = await dmc.basis_for_supplier(conn, SUPPLIER, ON, _policy())
    assert stored["contract_id"] == CONTRACT and basis_value(stored, "request_answer_hours") == 6
    (args,) = conn.sql(NEWEST)
    assert args == (SUPPLIER, ON)
    none = await dmc.basis_for_supplier(ScriptedConn(), SUPPLIER, ON, _policy())
    assert none["contract_id"] is None and basis_value(none, "request_answer_hours") == 24


# ── Supplier request and auto-accept ─────────────────────────────────────────


@pytest.mark.asyncio
async def test_a_new_request_keeps_the_contract_answer_hours_and_its_basis() -> None:
    from app.b2b import supplier_requests

    conn = ScriptedConn()
    conn.on(NEWEST, {"contract_id": CONTRACT, **_row(request_answer_hours=6)})
    conn.on("INSERT INTO booking.supplier_requests", {"id": "r1", "code": "SR-001355"})
    now = datetime(2027, 2, 1, 8, tzinfo=UTC)
    key = ("p1", "crm-line:it-1355", SUPPLIER, "c" * 64)
    out = await supplier_requests._ensure(conn, key, "q1", now, _policy(), "b2b:it", ON)
    assert out == ("r1", "SR-001355", True, 6)
    (args,) = conn.sql("INSERT INTO booking.supplier_requests")
    assert args[6] - args[5] == (now.replace(hour=14) - now)  # due 6 h after it is sent
    assert args[7] == 6 and args[8] is None  # the first reminder (12 h) is not before the due time: none
    assert json.loads(args[10])["rules"]["request_answer_hours"]["source"] == "contract"


@pytest.mark.asyncio
async def test_auto_accept_leaves_a_line_whose_dmc_said_no() -> None:
    conn = ScriptedConn()
    conn.on("terms_basis -> 'rules' -> 'auto_accept_full_confirm'", [{"line_ref": "L2"}])
    assert await auto_accept.held_by_rules(conn, "q1", ["L1", "L2"]) == {"L2"}
    (args,) = conn.sql("terms_basis -> 'rules'")
    assert args == ("q1", ["L1", "L2"])
    assert await auto_accept.held_by_rules(ScriptedConn(), "q1", []) == set()
