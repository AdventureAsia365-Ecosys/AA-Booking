"""The supplier payout gate (AA-1362, bk-086; Jira PR-33 pipeline steps 6 and 8, gap analysis §2.3).

AA pays a supplier only after the matching agency payment: a **deposit** bill (``supplier_bills.bill_kind``) once the
agency paid its deposit, a **balance** or **full** bill once the agency paid everything. "Paid" is the agency's own
settlement invoice of the booking (``agency_invoice_line.source_hold_id`` + ``line_role``, per-booking invoices of
bk-084 or an older monthly draft line) in status ``paid``: its approved payments cover it (bk-041 settle; a payment
recorded but not yet approved by a second person does not count, nor does a part payment).

- deposit bill: the agency's deposit line, or a full line, is paid;
- balance / full bill: a full line is paid, or both the deposit and the balance lines are.

A bill's agency bookings are the holds of its lines (``supplier_bookings.b2b_hold_id``, else the hold of the line's
trip case). A bill with no line on an agency booking (a departure's shared costs, a statement of bookings made by
hand) is ``not_applicable``: never blocked. Several holds: each must be paid.

**States** (``payout_gate.state`` on the bill detail): ``open`` | ``blocked`` (``reason`` ``agency_deposit_unpaid`` /
``agency_balance_unpaid`` and a message naming the cases and their invoices) | ``released`` (blocked, but an early
payout was approved: the payout is allowed and flagged ``early_payout`` in its audit row) | ``not_applicable``.
:func:`check_payout` refuses a payout of a blocked bill (409, the same reason and the gate in the body); the
bill detail turns ``actions.pay`` off with ``pay_blocker`` = the reason.

**Early payout** (the business owner may pay a DMC early on purpose; :mod:`app.ops.early_payout`): one admin asks with
a reason, another admin approves (``payout.write``; the business owner may approve her own request under the
self-approval switch, flagged ``early_payout_owner_self``); fixed once approved (bk-086 trigger), audited at each
step. Bills whose payouts are already recorded keep them; the gate only looks at new payouts.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

import asyncpg

from app.auth.staff import Staff
from app.errors import Conflict, Invalid
from app.ops import supplier_schedule

KINDS = ("deposit", "balance", "full")
NEEDS = {"deposit": "deposit", "balance": "balance", "full": "balance"}
EARLY_FIELDS = ("requested_by", "requested_at", "reason", "approved_by", "approved_at", "owner_self")

HOLDS_SQL = """
SELECT DISTINCT coalesce(sb.b2b_hold_id, h.id)::text AS hold_id, tc.code AS trip_case_code
  FROM booking.supplier_bill_items it
  JOIN booking.supplier_bookings sb ON it.supplier_booking_id = sb.id
  LEFT JOIN booking.b2b_holds h ON h.trip_case_id = sb.trip_case_id
  LEFT JOIN booking.trip_cases tc ON tc.id = sb.trip_case_id
 WHERE it.bill_id = $1::uuid AND coalesce(sb.b2b_hold_id, h.id) IS NOT NULL
"""
AGENCY_LINES_SQL = """
SELECT l.source_hold_id::text AS hold_id, l.line_role, i.status, i.number, i.due_date
  FROM booking.agency_invoice_line l
  JOIN booking.agency_invoice i ON i.id = l.invoice_id
 WHERE l.source_hold_id = ANY($1::uuid[]) AND NOT l.voided AND i.status <> 'void'
   AND l.line_role IN ('deposit', 'balance', 'full')
 ORDER BY l.source_hold_id, l.line_role, i.number NULLS LAST
"""
BILL_LINES_SQL = "SELECT supplier_booking_id::text FROM booking.supplier_bill_items WHERE bill_id = $1::uuid"
NAMES_SQL = "SELECT cis_user_id, name FROM booking.staff_users WHERE cis_user_id = ANY($1::text[])"


def kind(value: Any) -> str:
    """A bill kind from a request body (None = ``full``, the default)."""
    if value is None:
        return "full"
    if value not in KINDS:
        raise Invalid("invalid_bill_kind", "a bill is a deposit, a balance or the full amount")
    return value


def kind_change(changes: Mapping[str, Any]) -> dict[str, str]:
    """The ``bill_kind`` part of a bill edit (empty when the edit leaves it)."""
    return {"bill_kind": kind(changes["bill_kind"])} if changes.get("bill_kind") is not None else {}


def agency_paid(roles_paid: Iterable[str], need: str) -> bool:
    """The agency paid what a supplier payout of ``need`` (deposit | balance) waits for (pure)."""
    paid = set(roles_paid)
    if "full" in paid:
        return True
    if need == "deposit":
        return "deposit" in paid
    return {"deposit", "balance"} <= paid


@dataclass(frozen=True)
class Gate:
    state: str  # open | blocked | released | not_applicable
    need: str
    reason: str | None
    message: str | None
    holds: tuple[dict[str, Any], ...]

    def out(self) -> dict[str, Any]:
        return {
            "state": self.state,
            "need": self.need,
            "reason": self.reason,
            "message": self.message,
            "holds": list(self.holds),
        }

    @property
    def blocks(self) -> bool:
        return self.state == "blocked"


def _invoice_text(inv: Mapping[str, Any]) -> str:
    number = inv.get("number") or "draft"
    due = inv.get("due_date")
    return f"{number} {inv['status']}" + (f", due {due.isoformat()}" if due else "")


def evaluate(bill_kind: str, holds: list[Mapping[str, Any]], lines: list[Mapping[str, Any]], released: bool) -> Gate:
    """The gate of a bill of ``bill_kind`` whose lines belong to ``holds``, given the agency invoice ``lines`` of those
    holds (pure). ``released``: an early payout of the bill was approved."""
    need = NEEDS.get(bill_kind, "balance")
    if not holds:
        return Gate("not_applicable", need, None, None, ())
    by_hold: dict[str, list[Mapping[str, Any]]] = {}
    for line in lines:
        by_hold.setdefault(line["hold_id"], []).append(line)
    out, unpaid = [], []
    for h in holds:
        mine = by_hold.get(h["hold_id"], [])
        paid = agency_paid((x["line_role"] for x in mine if x["status"] == "paid"), need)
        invoices = [
            {"role": x["line_role"], "number": x["number"], "status": x["status"],
             "due_date": x["due_date"].isoformat() if x["due_date"] else None}
            for x in mine
        ]  # fmt: skip
        out.append({"hold_id": h["hold_id"], "trip_case_code": h["trip_case_code"], "paid": paid,
                    "invoices": invoices})  # fmt: skip
        if not paid:
            what = "; ".join(_invoice_text(x) for x in mine) or "no invoice yet"
            unpaid.append(f"{h['trip_case_code'] or 'its booking'} ({what})")
    if not unpaid:
        return Gate("open", need, None, None, tuple(out))
    reason = f"agency_{need}_unpaid"
    part = "deposit" if need == "deposit" else "full amount"
    message = (
        f"The agency has not paid the {part} of {', '.join(unpaid)}: AA pays the supplier "
        f"{'deposit' if need == 'deposit' else 'balance'} after it, or an admin asks for an early payout that "
        "another admin approves."
    )
    return Gate("released" if released else "blocked", need, reason, message, tuple(out))


async def gate_for(conn: asyncpg.Connection, bill: Mapping[str, Any]) -> Gate:
    holds = [dict(r) for r in await conn.fetch(HOLDS_SQL, bill["id"])]
    lines = [dict(r) for r in await conn.fetch(AGENCY_LINES_SQL, [h["hold_id"] for h in holds])] if holds else []
    released = bill.get("early_payout_approved_by") is not None
    return evaluate(bill.get("bill_kind") or "full", holds, lines, released)


async def check_payout(conn: asyncpg.Connection, bill: Mapping[str, Any]) -> dict[str, Any]:
    """Refuse a payout while the matching agency payment is missing (409 with the reason and the gate); the audit
    ``after`` fields of an allowed payout (``early_payout`` when an approved early payout let it through)."""
    gate = await gate_for(conn, bill)
    if gate.blocks:
        raise Conflict(gate.reason or "agency_payment_missing", gate.message or "", payout_gate=gate.out())
    return {"early_payout": True} if gate.state == "released" else {}


def early_out(out: dict[str, Any]) -> dict[str, Any] | None:
    """Pop the ``early_payout_*`` columns of a bill row into one object (None when no early payout was asked)."""
    values = {f: out.pop(f"early_payout_{f}", None) for f in EARLY_FIELDS}
    return values if values["requested_by"] else None


def early_actions(staff: Staff, status: str, gate: Gate, early: dict[str, Any] | None) -> dict[str, bool]:
    """Which early payout steps ``staff`` may take on the bill now (the API checks again)."""
    payer, open_bill = staff.can("payout.write"), status in ("received", "approved")
    asked = early is not None and early.get("approved_by") is None
    return {
        "early_payout_request": payer and open_bill and gate.blocks and early is None,
        "early_payout_approve": payer and open_bill and asked,
        "early_payout_withdraw": payer and open_bill and asked,
    }


async def annotate(conn: asyncpg.Connection, staff: Staff, out: dict[str, Any]) -> dict[str, Any]:
    """The bill detail with its payout gate, its early payout (with names), its contract schedule and the actions."""
    gate = await gate_for(conn, {**out, "early_payout_approved_by": (out.get("early_payout") or {}).get("approved_by")})
    early = out.get("early_payout")
    if early:
        refs = [r for r in (early.get("requested_by"), early.get("approved_by")) if r]
        names = {r["cis_user_id"]: r["name"] for r in await conn.fetch(NAMES_SQL, refs)}
        for who in ("requested_by", "approved_by"):
            ref = early.get(who)
            early[who] = {"id": ref, "name": names.get(ref)} if ref else None
    out["payout_gate"] = gate.out()
    if gate.blocks:
        out["actions"] = {**out["actions"], "pay": False, "pay_flagged": False}
        out["actions"].setdefault("pay_blocker", gate.reason)
    raw = early if not early else {k: (v["id"] if isinstance(v, dict) else v) for k, v in early.items()}
    out["actions"] = {**out["actions"], **early_actions(staff, out["status"], gate, raw)}
    booking_ids = [r[0] for r in await conn.fetch(BILL_LINES_SQL, out["id"])]
    items = [s for s in await supplier_schedule.schedules(conn, booking_ids) if s.supplier_id == out["supplier"]["id"]]
    see = {"see_net": staff.can("pricing.read"), "see_contract": staff.can("supply.read")}
    out["schedule"] = [s.out(**see) for s in items]
    return out
