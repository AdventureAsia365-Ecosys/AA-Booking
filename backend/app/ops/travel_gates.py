"""The travel gates of a sold trip case, pure (bk-027 lifecycle plan; AA-1363 pre-travel hard gates, bk-094).

:func:`plan` turns the facts of one case and today's date into the moves the travel dates allow, in order, and the
first gate that is due but blocked. :mod:`app.ops.lifecycle` reads the facts, applies the moves and notifies staff of a
blocked gate (moved here from it: file size limit). The gates:

- ``pre_departure`` once ``start_date - pre_departure_days`` is reached, when the supply is ``booked`` or ``none``
  (AA-1363: the supply state counts an agency line still on the B2B desk and a part-less tour line without a confirmed
  booking as not ready, bk-094) and, for a B2C case, the case is ``paid``. A B2B case moves from ``confirmed`` /
  ``supplier_confirming``;
- ``on_trip`` from ``pre_departure`` on the start date, **and** (AA-1363) the supply is still ready (a booking
  re-requested, declined or added after pre_departure stops the trip) and every confirmed supplier booking of the travel
  window was confirmed or reconfirmed at most ``supplier_reconfirm_days`` before the start date (PR-33 step 9, T-7;
  :func:`app.ops.pretravel.unreconfirmed`);
- ``completed`` from ``on_trip`` the day after the end date.

Reasons of a blocked gate: ``not_booked`` (the supply; :attr:`CaseFacts.blocking` names the lines),
``not_reconfirmed`` (:attr:`CaseFacts.unreconfirmed` names the bookings), ``not_paid``, ``no_start_date``,
``no_end_date``; the lifecycle adds ``refused`` when the database guard refuses a move.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

# Statuses a case leaves for pre_departure (bk-026 edges: B2B from confirmed / supplier_confirming, B2C from paid
# once bk-028 adds that edge); the money statuses are listed so a B2C case waiting for its money shows as blocked.
PRE_SOURCES = ("confirmed", "supplier_confirming", "invoice_sent", "payment_pending", "paid")
B2B_PRE_SOURCES = frozenset({"confirmed", "supplier_confirming"})
B2C_PRE_SOURCES = frozenset({"paid"})
ACTIVE = (*PRE_SOURCES, "pre_departure", "on_trip")
READY = ("booked", "none")
TARGET_LABEL = {"pre_departure": "Pre-departure", "on_trip": "On trip", "completed": "Completed"}
REASON_LABEL = {
    "not_booked": "lines or suppliers not all confirmed",
    "not_reconfirmed": "suppliers not reconfirmed before travel",
    "not_paid": "not paid in full",
    "no_start_date": "no start date",
    "no_end_date": "no end date",
    "refused": "refused by the database guard",
}
MAX_NAMED = 10  # technical-constant: how many blocking lines a notice names (the count covers every one)
ALERT_KIND = "bk_open_lines_alert"  # the daily alert of open lines near travel (app.ops.open_lines_alert)
RECONFIRM_DAYS = "supplier_reconfirm_days"  # Pricing > Policy (bk-094): the T-N of the on_trip reconfirmation
# SQL fragments over the case ``tc`` (read by app.ops.lifecycle, app.ops.pretravel and app.ops.open_lines_alert):
# "<kind> <ref>" of every blocker (booking.v_trip_case_supply_blockers, bk-094), and the codes of the confirmed
# supplier bookings of the travel window (service date from the start to the end date, or none) neither confirmed nor
# reconfirmed on or after start_date - ``$2`` days, dates in the zone ``$3`` (the caller's $2 and $3).
BLOCKING_ARRAY = (
    "ARRAY(SELECT x.kind || ' ' || x.ref FROM booking.v_trip_case_supply_blockers x"
    " WHERE x.trip_case_id = tc.id ORDER BY x.kind, x.ref)"
)
UNRECONFIRMED_ARRAY = """ARRAY(
    SELECT sb.code FROM booking.supplier_bookings sb
     WHERE sb.trip_case_id = tc.id AND sb.status = 'confirmed' AND tc.start_date IS NOT NULL
       AND (sb.service_date IS NULL OR sb.service_date BETWEEN tc.start_date AND coalesce(tc.end_date, tc.start_date))
       AND (coalesce(sb.reconfirmed_at, sb.confirmed_at) AT TIME ZONE $3)::date < tc.start_date - $2::int
     ORDER BY sb.code)"""


@dataclass(frozen=True)
class CaseFacts:
    id: str
    code: str
    status: str
    channel: str
    start_date: date | None
    end_date: date | None
    supply_state: str
    open_checks: int = 0
    # AA-1363: what keeps the supply from being ready ("<kind> <ref>", app.ops.pretravel.BLOCKERS_SQL) and the
    # confirmed supplier bookings of the travel window not (re)confirmed within supplier_reconfirm_days (codes).
    blocking: tuple[str, ...] = ()
    unreconfirmed: tuple[str, ...] = ()


Gate = tuple[str, tuple[str, ...]]  # (target, reasons)


@dataclass
class Plan:
    moves: list[str] = field(default_factory=list)
    blocked: Gate | None = None


def _on_trip_reasons(facts: CaseFacts) -> tuple[str, ...]:
    """AA-1363: why a case in pre_departure may not go on_trip on its start date (empty = it may)."""
    reasons = []
    if facts.supply_state not in READY:
        reasons.append("not_booked")
    if facts.unreconfirmed:
        reasons.append("not_reconfirmed")
    return tuple(reasons)


def _step(
    facts: CaseFacts, start: date, status: str, today: date, pre_departure_days: int
) -> tuple[str | None, Gate | None]:
    """The next move from ``status`` today (``start`` = the case's start date), or (None, the gate that is due but
    blocked) / (None, None) when nothing is due yet."""
    if status in PRE_SOURCES:
        if start - timedelta(days=pre_departure_days) > today:
            return None, None
        reasons = [] if facts.supply_state in READY else ["not_booked"]
        if status not in (B2B_PRE_SOURCES if facts.channel == "b2b" else B2C_PRE_SOURCES):
            reasons.append("not_paid")
        # Once the trip has started, the notice says so (a second, sharper notice).
        blocked = ("on_trip" if start <= today else "pre_departure", tuple(reasons))
        return (None, blocked) if reasons else ("pre_departure", None)
    if status == "pre_departure":
        if start > today:
            return None, None
        reasons = _on_trip_reasons(facts)
        return (None, ("on_trip", reasons)) if reasons else ("on_trip", None)
    if status == "on_trip":
        if facts.end_date is None:
            return None, (("completed", ("no_end_date",)) if start < today else None)
        return ("completed", None) if facts.end_date < today else (None, None)
    return None, None


def plan(facts: CaseFacts, today: date, pre_departure_days: int) -> Plan:
    """The moves the facts allow today, in order, and the first gate that is due but blocked."""
    out = Plan()
    if facts.start_date is None:
        if facts.status in PRE_SOURCES:
            out.blocked = ("pre_departure", ("no_start_date",))
        return out
    start = facts.start_date
    status: str | None = facts.status
    while status is not None:
        status, out.blocked = _step(facts, start, status, today, pre_departure_days)
        if status is not None:
            out.moves.append(status)
    return out


def gate_text(facts: CaseFacts, target: str, reasons: tuple[str, ...], status: str) -> tuple[str, str]:
    """(title, message) of the staff notice of a blocked gate: the reasons, and the lines and bookings that block."""
    why = ", ".join(REASON_LABEL.get(r, r) for r in reasons)
    title = f"{facts.code} cannot move to {TARGET_LABEL[target]}: {why}"[:200]
    message = (
        f"The travel date for {TARGET_LABEL[target]} is reached but the case is {status.replace('_', ' ')} ({why})."
        f" Open checks: {facts.open_checks}."
    )
    if "not_booked" in reasons and facts.blocking:
        message += f" Blocking: {', '.join(facts.blocking[:MAX_NAMED])}."
    if "not_reconfirmed" in reasons and facts.unreconfirmed:
        message += f" Reconfirm with the supplier: {', '.join(facts.unreconfirmed[:MAX_NAMED])}."
    return title, message


# One blocker ("<kind> <ref>", booking.v_trip_case_supply_blockers) as a sentence for staff: line refs, booking codes,
# item positions only (never traveller data).
KIND_TEXT = {
    "desk_open": "line {ref} is still on the B2B desk",
    "tour_no_parts": "tour line {ref} has no confirmed supplier booking",
    "booking_waiting": "{ref} waits for the supplier",
    "item_not_booked": "item {ref} has no supplier booking",
    "part_not_booked": "tour component {ref} has no supplier booking",
}


def blocker_text(kind: str, ref: str) -> str:
    return KIND_TEXT.get(kind, "{ref} is not ready").format(ref=ref)


def blocking_text(item: str) -> str:
    """:func:`blocker_text` of one "<kind> <ref>" item of :data:`BLOCKING_ARRAY`."""
    kind, _, ref = item.partition(" ")
    return blocker_text(kind, ref)
