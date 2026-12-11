"""An on-request line is accepted on its suppliers' confirmation (B2B desk UX, phase 1; tech lead decision 2 of
05/12/2026, approval-UX advisory S305).

Before, staff recorded the supplier's yes on the "Supplier requests" tab and then clicked Accept on the same line again
on the "On request" tab. Now, once every supplier of an on-request line of a confirmed agency booking confirmed (as
asked or at a new net: the line's supplier state is ``confirmed`` or ``price_changed``, the same rule the confirm gate
and the desk accept use, :mod:`app.b2b.confirm_gate`), the line is accepted by the system:

- **When**: in the agency's confirm (:func:`app.b2b.holds.confirm_in`, before the desk is told, so the staff
  notification counts only the lines still open) and after each supplier answer (:func:`accept_for_request`, in the
  answer's transaction) for every confirmed booking whose quote carries the request.
- **Only a full confirmation**: a line with a supplier still open, declined or never asked stays on the desk for
  staff (``blocking``), as does a line on an AA departure or with nothing to ask (no supplier yes exists for those).
- **Unless a DMC's contract says no** (root ADR 0024 decision 7e, bk-087): a line one of whose live supplier requests
  was sent under ``auto_accept_full_confirm = false`` (its ``terms_basis``: the DMC contract's own rule, else the AA
  default of Pricing > Policy, ``b2b_auto_accept_full_confirm``) stays on the desk for staff (:func:`held_by_rules`).
  A request sent before bk-087 has no basis and keeps today's behaviour (accepted).
- **Not a line with a live supplier booking**: that one answers from the case's Suppliers tab (AA-682 D13), as the
  desk accept does.
- **Still the Suppliers tab's line**: a pending / requested supplier booking of such a line may be cancelled by
  staff (:func:`withdrawable`) and the booking's decline still declines it (:func:`app.b2b.desk.answer_line`).
- **Audit**: ``b2b_line.accepted`` with actor type ``system`` and :data:`ACTOR`, summary "accepted on the supplier's
  confirmation"; the line keeps ``answered_at`` with no ``answered_by`` (a staff member's id only: it references
  ``booking.staff_users``), which is how the desk tells it apart (:func:`is_auto_accepted`: "Accepted on the
  supplier's yes"). The bk-022 trigger sends ``line.confirmed`` to the agency, as for a staff accept. AA-1405: the row
  also carries ``after.auto_rule = supplier_full_confirm`` (:mod:`app.rule_decisions`), in the same
  transaction as the line update, so the decision is listed under "Decided by rules" on Today and in the audit log
  (the bk-097 CHECK lets only this rule's row carry it).

Lock order as the desk answer: the hold, then its lines.
"""

from __future__ import annotations

import logging
from typing import Any

import asyncpg

from app import audit, rule_decisions
from app.b2b import confirm_gate

log = logging.getLogger(__name__)

ACTOR = rule_decisions.RULES[rule_decisions.B2B_FULL_CONFIRM].actor
HOLD_SQL = """
SELECT h.id::text AS id, h.status, h.quote_id::text AS quote_id, h.trip_case_id::text AS trip_case_id, c.code
FROM booking.b2b_holds h LEFT JOIN booking.trip_cases c ON c.id = h.trip_case_id
WHERE h.id = $1::uuid
FOR UPDATE OF h
"""
# The hold's open on-request lines without a departure and without a live supplier booking.
OPEN_LINES_SQL = """
SELECT l.line_no, l.line_ref, l.held_as, l.departure_id::text AS departure_id
FROM booking.b2b_hold_lines l
WHERE l.hold_id = $1::uuid AND l.held_as = 'on_request' AND l.status = 'on_request' AND l.departure_id IS NULL
  AND NOT EXISTS (SELECT 1 FROM booking.supplier_bookings sb
                  WHERE sb.b2b_hold_id = l.hold_id AND sb.b2b_line_ref = l.line_ref
                    AND sb.status IN ('pending', 'requested', 'confirmed'))
ORDER BY l.line_no
FOR UPDATE OF l
"""
ACCEPT_SQL = """
UPDATE booking.b2b_hold_lines SET status = 'confirmed', answered_at = now(), answered_by = NULL
WHERE hold_id = $1::uuid AND line_ref = ANY($2::text[]) AND status = 'on_request'
RETURNING line_ref
"""
# Confirmed bookings whose quote carries the request (a supplier answer may complete their lines).
REQUEST_HOLDS_SQL = """
SELECT h.id::text AS id FROM booking.b2b_holds h
WHERE h.status = 'confirmed'
  AND h.quote_id IN (SELECT i.quote_id FROM booking.supplier_request_items i WHERE i.supplier_request_id = $1::uuid)
ORDER BY h.id
"""


# The lines of a quote that a live supplier request (not cancelled) asks under a rule that turns the auto-accept off.
HELD_BY_RULES_SQL = """
SELECT DISTINCT i.line_ref
FROM booking.supplier_request_items i
JOIN booking.supplier_requests r ON r.id = i.supplier_request_id
WHERE i.quote_id = $1::uuid AND i.line_ref = ANY($2::text[]) AND r.status <> 'cancelled'
  AND r.terms_basis -> 'rules' -> 'auto_accept_full_confirm' ->> 'value' = 'false'
"""


async def held_by_rules(conn: asyncpg.Connection, quote_id: str, refs: list[str]) -> set[str]:
    """The line refs of ``refs`` whose supplier request was sent under "no auto-accept" (they wait for staff)."""
    if not refs:
        return set()
    return {r["line_ref"] for r in await conn.fetch(HELD_BY_RULES_SQL, quote_id, refs)}


def is_auto_accepted(row: Any) -> bool:
    """A desk line the system accepted: confirmed and answered, with no staff member (a staff accept names one)."""
    return row["status"] == "confirmed" and row["answered_at"] is not None and row["answered_by"] is None


LINE_SQL = """
SELECT status, answered_at, answered_by FROM booking.b2b_hold_lines WHERE hold_id = $1::uuid AND line_ref = $2
"""


async def withdrawable(conn: asyncpg.Connection, booking: Any) -> bool:
    """May staff cancel this supplier booking of a confirmed B2B line (:func:`app.ops.supplier_bookings.cancel`)? Yes
    for a pending / requested booking of a line the system accepted (a wrong or duplicate booking made after the
    agency's confirm): the line keeps ``confirmed``, so the agency is told nothing new. A confirmed booking, or a line
    a staff member answered, stays answered once (409 ``b2b_line_answered``)."""
    if booking["status"] not in ("pending", "requested"):
        return False
    line = await conn.fetchrow(LINE_SQL, booking["b2b_hold_id"], booking["b2b_line_ref"])
    return line is not None and is_auto_accepted(line)


def ready_lines(found: list[confirm_gate.Verdict]) -> list[str]:
    """The lines whose every supplier said yes (a supplier line that does not block the confirm gate)."""
    return [v.line_ref for v in found if v.basis == "supplier" and not v.blocking]


async def accept_confirmed_lines(conn: asyncpg.Connection, hold_id: str, *, cause: str) -> list[str]:
    """Accept the confirmed booking's on-request lines whose suppliers all confirmed (call inside a transaction).
    Returns the line refs accepted (none for a hold that is not confirmed)."""
    hold = await conn.fetchrow(HOLD_SQL, hold_id)
    if hold is None or hold["status"] != "confirmed":
        return []
    lines = await conn.fetch(OPEN_LINES_SQL, hold["id"])
    if not lines:
        return []
    refs = ready_lines(await confirm_gate.verdicts(conn, hold["quote_id"], lines))
    held = await held_by_rules(conn, hold["quote_id"], refs)
    refs = [ref for ref in refs if ref not in held]
    if held:
        log.info("b2b_line_auto_accept_off hold=%s lines=%s cause=%s", hold["id"], len(held), cause)
    if not refs:
        return []
    accepted = [r["line_ref"] for r in await conn.fetch(ACCEPT_SQL, hold["id"], refs)]
    for ref in accepted:
        await _audit(conn, hold, ref, cause)
    log.info("b2b_line_auto_accepted hold=%s lines=%s cause=%s", hold["id"], len(accepted), cause)
    return accepted


async def _audit(conn: asyncpg.Connection, hold: Any, line_ref: str, cause: str) -> None:
    await audit.record(
        conn,
        actor_type="system",
        actor_ref=ACTOR,
        action="b2b_line.accepted",
        entity_type="trip_case",
        entity_id=hold["trip_case_id"],
        before={"line_ref": line_ref, "status": "on_request"},
        after={
            "line_ref": line_ref,
            "status": "confirmed",
            "accepted_by": "supplier_confirmation",
            "cause": cause,
            **rule_decisions.marker(rule_decisions.B2B_FULL_CONFIRM),
        },
        entity_label=hold["code"],
        summary=f"On-request line {line_ref} accepted on the supplier's confirmation",
    )


async def accept_for_request(conn: asyncpg.Connection, request_id: str) -> int:
    """After a supplier's yes: accept the lines it completes on every confirmed booking whose quote carries the
    request. Returns how many lines were accepted."""
    total = 0
    for row in await conn.fetch(REQUEST_HOLDS_SQL, request_id):
        total += len(await accept_confirmed_lines(conn, row["id"], cause="supplier_answer"))
    return total
