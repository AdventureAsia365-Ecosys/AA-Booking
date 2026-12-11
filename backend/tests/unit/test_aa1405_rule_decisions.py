"""AA-1405 — the "Decided by rules" watch row of Booking Today: a watch tile (never late, never in the badge), shown by
``audit.read`` only, its window (ICT days from a policy value; a Monday reaches back to Saturday), the closed list of
rules equal to the bk-097 CHECK, and the marker written only by a listed rule.

The count against its audit list, the marker in the decision's transaction and the CHECK on PostgreSQL:
tests/integration/test_aa1405_rule_decisions.py."""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from app import audit, my_work, rule_decisions
from app import my_work_open_items as open_items
from app.auth.staff import Staff
from app.b2b import auto_accept
from app.errors import Unavailable
from app.pricing import policy_params, policy_values
from tests.unit.fakes import ScriptedConn

APP = Path(__file__).resolve().parents[2] / "app"
MIGRATIONS = Path(__file__).resolve().parents[3] / "migrations"

ADMIN = Staff("a-1", None, "Admin", "admin", True, "admin")
SALES = Staff("u-1", None, "Sales One", "sales", True, "reviewer")
CONTRACTING = Staff("u-5", None, "Product", "contracting", True, "reviewer")
FINANCE = Staff("u-7", None, "Money", "finance", True, "reviewer")


def _desk() -> Staff:
    """The bk-092 "B2B desk" custom role with the capabilities its migration seeds (no audit.read)."""
    text = (MIGRATIONS / "092_b2b_desk_custom_role.sql").read_text(encoding="utf-8")
    block = re.search(r"SELECT 'custom_b2b_desk', c, 'migration:bk-092'\s+FROM unnest\(ARRAY\[(.*?)\]\)", text, re.S)
    assert block is not None
    caps = frozenset(re.findall(r"'([a-z0-9_.]+)'", block.group(1)))
    return replace(Staff("u-2", None, "Desk", "custom_b2b_desk", True, None), custom_permissions=caps)


# ── the watch band ───────────────────────────────────────────────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize("count", [0, 5])
async def test_rule_decisions_is_a_watch_tile_never_late_never_counted(count: int) -> None:
    assert "rule_decisions" in open_items.WATCH_TILES
    tile = {"key": "rule_decisions", "group": "work", "available": True, "count": count}
    end = datetime(2026, 12, 8, 17, tzinfo=UTC)
    at = open_items.Clock(datetime(2026, 12, 8, 3, tzinfo=UTC), date(2026, 12, 8), end)
    out = await open_items.extend(ScriptedConn(), ADMIN, tile, {"count": count}, at, 0, None)
    assert {k: out[k] for k in ("band", "severity", "late", "due_today", "due_at", "counts_toward_total")} == {
        "band": "watch",
        "severity": "none",
        "late": None,
        "due_today": None,
        "due_at": None,
        "counts_toward_total": False,
    }


def test_tile_needs_audit_read_only() -> None:
    tile = my_work.tile_of("rule_decisions")
    assert tile is not None and tile.capability == "audit.read" and tile.group == my_work.WORK
    assert "rule_decisions" in [t.key for t in my_work.tiles_for(ADMIN)]
    for staff in (SALES, CONTRACTING, FINANCE, replace(ADMIN, preview=True)):
        assert "rule_decisions" not in [t.key for t in my_work.tiles_for(staff)], staff.role


def test_the_desk_custom_role_has_no_tile() -> None:
    desk = _desk()
    assert desk.can("b2b_desk.read") and not desk.can("audit.read")
    assert "rule_decisions" not in [t.key for t in my_work.tiles_for(desk)]


# ── the window ───────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("today", "days", "start"),
    [
        (date(2026, 12, 8), 1, date(2026, 12, 7)),  # Tuesday: Monday
        (date(2026, 12, 13), 1, date(2026, 12, 12)),  # Sunday: Saturday
        (date(2026, 12, 14), 1, date(2026, 12, 12)),  # Monday: back to Saturday
        (date(2026, 12, 14), 2, date(2026, 12, 12)),
        (date(2026, 12, 14), 5, date(2026, 12, 9)),  # Monday, 5 days: the Wednesday before
        (date(2026, 12, 10), 3, date(2026, 12, 7)),
    ],
)
def test_window_start(today: date, days: int, start: date) -> None:
    assert rule_decisions.window_start(today, days) == start


@pytest.mark.asyncio
async def test_window_uses_the_ops_day_not_the_utc_day(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _load(_conn: Any, on: date) -> policy_values.Policy:
        return policy_values.Policy(on=on, values={"rule_decisions_window_days": 1}, versions={})

    async def _tz(_conn: Any) -> str:
        return "Asia/Ho_Chi_Minh"

    async def _today(_conn: Any) -> date:
        return date(2026, 12, 13)

    seen: dict[str, Any] = {}

    async def _count(_conn: Any, **filters: Any) -> dict[str, Any]:
        seen.update(filters)
        return {"count": 4, "oldest_at": None}

    monkeypatch.setattr(policy_values, "load", _load)
    monkeypatch.setattr(policy_values, "today_utc", _today)
    monkeypatch.setattr(rule_decisions.lifecycle, "ops_timezone", _tz)
    monkeypatch.setattr(audit, "count_logs", _count)
    # 2026-12-13T18:30Z is Monday 01:30 in ICT: the window starts on Saturday 12/12, not on Friday or Sunday.
    got = await rule_decisions.tile(ScriptedConn(), ADMIN, now=datetime(2026, 12, 13, 18, 30, tzinfo=UTC))
    assert got["filter"] == {"auto_decided": "true", "from": "2026-12-12", "ops_days": "true"}
    assert got["count"] == 4 and got["days"] == 1
    assert seen == {
        "date_from": date(2026, 12, 12),
        "tz": "Asia/Ho_Chi_Minh",
        "auto_decided": True,
        "hidden_families": (),
    }


@pytest.mark.asyncio
async def test_no_policy_value_is_not_available(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _load(_conn: Any, on: date) -> policy_values.Policy:
        return policy_values.Policy(on=on, values={}, versions={})

    async def _today(_conn: Any) -> date:
        return date(2026, 12, 13)

    monkeypatch.setattr(policy_values, "load", _load)
    monkeypatch.setattr(policy_values, "today_utc", _today)
    with pytest.raises(Unavailable):
        await rule_decisions.window_days(ScriptedConn())


def test_policy_param_is_an_admin_security_window() -> None:
    param = policy_params.PARAMS["rule_decisions_window_days"]
    assert (param.type, param.unit, param.group, param.section) == ("integer", "days", "admin", "security")
    assert (param.minimum, param.maximum) == (Decimal("1"), Decimal("31"))
    assert param.used_by == "app.rule_decisions"


# ── the closed list ──────────────────────────────────────────────────────────


def test_rules_registry_matches_the_migration_check() -> None:
    found = sorted(MIGRATIONS.glob("*_rule_decisions_audit.sql"))
    if not found:  # MIG-4: the code PR is pushed before its migration is on main; CI runs on the merged tree
        pytest.skip("the bk-097 migration is not on this branch yet")
    text = found[0].read_text(encoding="utf-8")
    check = text[text.index("ADD CONSTRAINT audit_logs_auto_rule_chk") :]
    check = check[: check.index("NOT VALID")]
    pairs = set(re.findall(r"\('([a-z0-9_.]+)', '([a-z0-9_:]+)', '([a-z0-9_]+)'\)", check))
    assert pairs == {(r.action, r.actor, code) for code, r in rule_decisions.RULES.items()}


def test_a_marker_only_for_a_listed_rule() -> None:
    assert rule_decisions.marker("supplier_full_confirm") == {"auto_rule": "supplier_full_confirm"}
    with pytest.raises(ValueError):
        rule_decisions.marker("supplier_payout")


def test_auto_accept_is_the_listed_rules_actor() -> None:
    rule = rule_decisions.RULES[rule_decisions.B2B_FULL_CONFIRM]
    assert auto_accept.ACTOR == rule.actor == "system:supplier_confirmation"
    assert rule.action == "b2b_line.accepted"


def test_only_listed_modules_name_the_marker() -> None:
    allowed = {"rule_decisions.py", "audit.py"}
    found = {
        str(p.relative_to(APP))
        for p in APP.rglob("*.py")
        if re.search(r"""["']auto_rule["']|after->>'auto_rule'""", p.read_text(encoding="utf-8"))
    }
    assert found <= allowed, found - allowed


@pytest.mark.asyncio
async def test_auto_accept_writes_the_marker(monkeypatch: pytest.MonkeyPatch) -> None:
    written: list[dict[str, Any]] = []

    async def _record(_conn: Any, **kwargs: Any) -> None:
        written.append(kwargs)

    monkeypatch.setattr(audit, "record", _record)
    hold = {"trip_case_id": "c-1", "code": "TC-000001"}
    await auto_accept._audit(ScriptedConn(), hold, "L1", "supplier_answer")
    (row,) = written
    assert row["actor_type"] == "system" and row["actor_ref"] == "system:supplier_confirmation"
    assert row["action"] == "b2b_line.accepted"
    assert row["after"]["auto_rule"] == "supplier_full_confirm"


def test_by_rule_carries_the_label() -> None:
    out = rule_decisions.by_rule_out([{"rule": "supplier_full_confirm", "count": 3}, {"rule": "x", "count": 1}])
    assert out == [
        {
            "rule": "supplier_full_confirm",
            "count": 3,
            "label": "Line accepted on the suppliers' full confirmation",
        },
        {"rule": "x", "count": 1, "label": "x"},
    ]


# ── the audit list filters ───────────────────────────────────────────────────


def test_count_and_list_share_one_where() -> None:
    hidden = ("supplier_bank_account",)
    w = audit._filters(date_from=date(2026, 12, 12), tz="Asia/Ho_Chi_Minh", auto_decided=True, hidden_families=hidden)
    assert audit.AUTO_DECIDED in w.where
    # the ICT midnight of 12/12 is 17:00 UTC on 11/12
    assert w.args[0] == datetime(2026, 12, 11, 17, tzinfo=UTC)
    assert w.args[1] == ["supplier_bank_account"]
    one = audit._filters(auto_rule="supplier_full_confirm")
    assert audit.AUTO_DECIDED in one.where and one.args == ["supplier_full_confirm"]
    utc = audit._filters(date_from=date(2026, 12, 12))
    assert utc.args == [datetime(2026, 12, 12, tzinfo=UTC)]  # without tz: the UTC day, as before


@pytest.mark.asyncio
async def test_count_logs_reads_the_list_where() -> None:
    conn = ScriptedConn().on("count(*)::int AS count", {"count": 2, "oldest_at": None})
    got = await audit.count_logs(conn, auto_decided=True, date_from=date(2026, 12, 12), tz="UTC")
    assert got == {"count": 2, "oldest_at": None}
    sql, args = conn.calls[0]
    assert audit.AUTO_DECIDED in sql and audit.LOG_FROM in sql and args == (datetime(2026, 12, 12, tzinfo=UTC),)
