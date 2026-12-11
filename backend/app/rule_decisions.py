"""AA-1405 — the decisions Booking's rules make on their own, and the "Decided by rules" watch row of Today.

The system decides alone only where a listed rule says so (tech lead S311: the system decides, people see the
exceptions; a two-person step on money is never removed). The business owner and the tech lead spot-check those
decisions on Today instead of checking every line:

- **The closed list** (:data:`RULES`): one entry today, the B2B line accepted on its suppliers' full confirmation
  (:mod:`app.b2b.auto_accept`, root ADR 0024 decision 7e), rule code ``supplier_full_confirm`` (governed by the
  policy switch ``b2b_auto_accept_full_confirm`` of Pricing > Policy and the DMC contracts, bk-087). The database
  holds the same list: the CHECK ``audit_logs_auto_rule_chk`` (bk-097) refuses the marker on any other row (a money,
  approval, staff or housekeeping row never carries it); a unit test keeps :data:`RULES` and that CHECK equal. A new
  rule needs a migration and a review.
- **The marker** (:data:`MARKER`): the decision's own audit row carries ``after.auto_rule = <rule code>``, written in
  the decision's transaction (never a separate write).
- **The watch row** (:func:`tile`, My work key ``rule_decisions``, ``audit.read``): how many decisions the rules made
  since the window start, read with the audit list's own WHERE (:func:`app.audit.count_logs`, the reader's hidden
  audit families applied), so the count equals the rows ``/audit-log?auto_decided=true&from=<day>&ops_days=true``
  lists. Watch band: never counted in the badge, never late, no bell, no reminder, hidden on Today when 0.
- **The window** (:func:`window_start`): the policy parameter ``rule_decisions_window_days`` (Pricing > Policy,
  section security, administrator group, seeded 1 by bk-097) days back from today in the ops time zone (ICT); on a
  Monday it reaches back to Saturday at least, so the weekend's decisions are seen. No value in force: the row is
  "not available", never a guessed window.

Reversing a rule decision happens in the record's own drawer (root ADR 0025 decision 3); that staff action writes its
own audit row, which never carries the marker.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import asyncpg

from app import audit
from app.auth.staff import Staff
from app.errors import Unavailable
from app.ops import lifecycle
from app.pricing import policy_values
from app.suppliers import bank_accounts

MARKER = "auto_rule"
POLICY_KEY = "rule_decisions_window_days"
B2B_FULL_CONFIRM = "supplier_full_confirm"
MONDAY = 0
WEEKEND_DAYS = 2  # technical-constant: Saturday and Sunday, the days a Monday window always reaches back over


@dataclass(frozen=True)
class Rule:
    """One decision the system may make alone: the audit action and system actor of its row, and its label."""

    action: str
    actor: str
    label: str


RULES: dict[str, Rule] = {
    B2B_FULL_CONFIRM: Rule(
        action="b2b_line.accepted",
        actor="system:supplier_confirmation",
        label="Line accepted on the suppliers' full confirmation",
    ),
}


def marker(rule: str) -> dict[str, str]:
    """The ``after`` entry of a decision of ``rule`` (a listed rule only)."""
    if rule not in RULES:
        raise ValueError(f"not a listed rule decision: {rule}")
    return {MARKER: rule}


def by_rule_out(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The audit list's ``by_rule`` with each rule's label (a code the list does not know keeps its code)."""
    return [{**r, "label": RULES[r["rule"]].label if r["rule"] in RULES else r["rule"]} for r in rows]


def window_start(today: date, days: int) -> date:
    """The first ops day of the window: ``days`` before ``today``; a Monday reaches back to Saturday at least."""
    start = today - timedelta(days=days)
    if today.weekday() == MONDAY:
        start = min(start, today - timedelta(days=WEEKEND_DAYS))
    return start


async def window_days(conn: asyncpg.Connection) -> int:
    """``rule_decisions_window_days`` in force today; :class:`Unavailable` when none is (the row is not available)."""
    policy = await policy_values.load(conn, await policy_values.today_utc(conn))
    try:
        return policy.integer(POLICY_KEY)
    except policy_values.PolicyUnavailable:
        raise Unavailable("policy_unavailable", f"no approved value of {POLICY_KEY} is in force") from None


async def ops_today(conn: asyncpg.Connection, now: datetime | None = None) -> tuple[date, str]:
    """Today in the ops time zone (ICT) and that zone's name."""
    tz = await lifecycle.ops_timezone(conn)
    return (now or datetime.now(UTC)).astimezone(ZoneInfo(tz)).date(), tz


async def tile(conn: asyncpg.Connection, staff: Staff, now: datetime | None = None) -> dict[str, Any]:
    """The My work count of ``rule_decisions``: the rule decisions since the window start that ``staff`` may read."""
    days = await window_days(conn)
    today, tz = await ops_today(conn, now)
    start = window_start(today, days)
    got = await audit.count_logs(
        conn,
        date_from=start,
        tz=tz,
        auto_decided=True,
        hidden_families=bank_accounts.hidden_audit_families(staff),
    )
    return {**got, "days": days, "filter": {"auto_decided": "true", "from": start.isoformat(), "ops_days": "true"}}
