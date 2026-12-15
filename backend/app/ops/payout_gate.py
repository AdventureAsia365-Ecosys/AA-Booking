"""The supplier payout gate (AA-1362, bk-086; Jira PR-33 pipeline steps 6 and 8, gap analysis §2.3).

AA pays a supplier only after the matching agency payment: a **deposit** bill (``supplier_bills.bill_kind``) once the
agency paid its deposit, a **balance** or **full** bill once the agency paid everything. "Paid" is the agency's own
settlement invoice of the booking (``agency_invoice_line.source_hold_id`` + ``line_role``, per-booking invoices of
bk-084 or an older monthly draft line) in status ``paid``: its approved payments cover it (bk-041 settle; a payment
recorded but not yet approved by a second person does not count, nor does a part payment).

- deposit bill: the agency's deposit line, or a full line, is paid;
- balance / full bill: a full line is paid, or both the deposit and the balance lines are;
- a **cancelled** agency booking (``b2b_cancellations``; review S305), whatever the bill's kind: the agency owes its
  cancellation fee (the fee of the cancellation and of its partial cancellations), billed as one ``cancellation_fee``
  line of the monthly settlement (:mod:`app.agency_billing.drafts`, the fee less what was billed, a credit when
  negative; its unpaid booking invoices were voided at the cancel). Settled when no live line of the booking with an
  amount above 0 is unpaid and either that line exists or the paid lines cover the fee (a fee fully covered by the
  deposit already paid gets no line). So the supplier's own cancellation charge is paid once the agency settled its
  fee, without an early payout. AA-1426: the fee includes its adjustments (a DMC confirmed its fee after the cancel,
  ``b2b_cancel_adjustments``), each billed as its own line; an increase not invoiced yet is an unpaid line here
  (status ``unbilled``), so AA never pays that DMC before the agency does.

A bill's agency bookings are the holds of its lines (``supplier_bookings.b2b_hold_id``, else the hold of the line's
trip case). A bill with no line on an agency booking (a departure's shared costs, a statement of bookings made by
hand) is ``not_applicable``: never blocked. Several holds: each must be paid.

**States** (``payout_gate.state`` on the bill detail): ``open`` | ``blocked`` (``reason`` ``agency_deposit_unpaid`` /
``agency_balance_unpaid``, or ``agency_cancellation_fee_unpaid`` when every unpaid booking is cancelled, and a message
naming the cases and their invoices) | ``released`` (blocked, but an early
payout was approved: the payout is allowed and flagged ``early_payout`` in its audit row) | ``not_applicable``.
:func:`check_payout` refuses a payout of a blocked bill (409, the same reason and the gate in the body); the
bill detail turns ``actions.pay`` off with ``pay_blocker`` = the reason.

**Early payout** (the business owner may pay a DMC early on purpose; :mod:`app.ops.early_payout`): one admin asks with
a reason, another admin approves (``payout.write``; the business owner may approve her own request under the
self-approval switch, flagged ``early_payout_owner_self``); fixed once approved (bk-086 trigger), audited at each
step. What it covers is fixed from the request on (:func:`scope_fixed`, 409 ``early_payout_asked``; the bk-086
triggers refuse it too): the bill's kind, amount, currency and lines, so the second admin approves the bill that is
paid. Bills whose payouts are already recorded keep them; the gate only looks at new payouts.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import asyncpg

from app.auth.staff import Staff
from app.errors import Conflict, Invalid
from app.ops import supplier_schedule

KINDS = ("deposit", "balance", "full")
NEEDS = {"deposit": "deposit", "balance": "balance", "full": "balance"}
EARLY_FIELDS = ("requested_by", "requested_at", "reason", "approved_by", "approved_at", "owner_self")
SCOPE_FIELDS = ("bill_kind", "amount", "currency")  # with the lines: what an early payout covers
CANCEL_REASON = "agency_cancellation_fee_unpaid"

HOLDS_SQL = """
SELECT DISTINCT coalesce(sb.b2b_hold_id, h.id)::text AS hold_id, tc.code AS trip_case_code
  FROM booking.supplier_bill_items it
  JOIN booking.supplier_bookings sb ON it.supplier_booking_id = sb.id
  LEFT JOIN booking.b2b_holds h ON h.trip_case_id = sb.trip_case_id
  LEFT JOIN booking.trip_cases tc ON tc.id = sb.trip_case_id
 WHERE it.bill_id = $1::uuid AND coalesce(sb.b2b_hold_id, h.id) IS NOT NULL
"""
UNBILLED = "unbilled"
AGENCY_LINES_SQL = """
SELECT l.source_hold_id::text AS hold_id, l.line_role, l.amount, i.status, i.number, i.due_date,
       l.source_cancel_adjustment_id IS NOT NULL AS adjustment
  FROM booking.agency_invoice_line l
  JOIN booking.agency_invoice i ON i.id = l.invoice_id
 WHERE l.source_hold_id = ANY($1::uuid[]) AND NOT l.voided AND i.status <> 'void'
   AND l.line_role IN ('deposit', 'balance', 'full', 'cancellation_fee')
UNION ALL
SELECT c.hold_id::text, 'cancellation_fee', a.amount, 'unbilled', NULL, NULL, true
  FROM booking.b2b_cancel_adjustments a
  JOIN booking.b2b_cancellations c ON c.id = a.cancellation_id
 WHERE c.hold_id = ANY($1::uuid[]) AND a.amount > 0
   AND NOT EXISTS (SELECT 1 FROM booking.agency_invoice_line il
                    WHERE il.source_cancel_adjustment_id = a.id AND NOT il.voided)
 ORDER BY hold_id, line_role, number NULLS LAST
"""
# The cancelled holds and the fee the agency owes for each (the cancellation's fee with its adjustments, and its partial
# cancellations', the amounts the monthly settlement bills as the cancellation fee: app.agency_billing.drafts).
CANCELLED_SQL = """
SELECT c.hold_id::text AS hold_id, c.fee_amount + coalesce(r.fees, 0) + coalesce(a.adjusted, 0) AS fee
  FROM booking.b2b_cancellations c
  LEFT JOIN LATERAL (
      SELECT sum(x.fee_amount) AS fees FROM booking.b2b_line_reductions x WHERE x.hold_id = c.hold_id
  ) r ON true
  LEFT JOIN LATERAL (
      SELECT sum(x.amount) AS adjusted FROM booking.b2b_cancel_adjustments x WHERE x.cancellation_id = c.id
  ) a ON true
 WHERE c.hold_id = ANY($1::uuid[])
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


def cancel_settled(lines: Iterable[Mapping[str, Any]], fee: Any) -> bool:
    """The agency settled a cancelled booking (pure): no live line above 0 is unpaid, and the cancellation fee line
    exists (its amount is the fee less what was billed; an adjustment's line is not that one) or the paid lines cover
    the fee."""
    mine = list(lines)
    if any(Decimal(x["amount"]) > 0 and x["status"] != "paid" for x in mine):
        return False
    if any(x["line_role"] == "cancellation_fee" and not x.get("adjustment") for x in mine):
        return True
    return sum((Decimal(x["amount"]) for x in mine if x["status"] == "paid"), Decimal(0)) >= Decimal(fee or 0)


def scope_fixed(row: Mapping[str, Any], changed: Iterable[str], lines_changed: bool) -> None:
    """409 ``early_payout_asked`` when a bill edit changes what an early payout covers (its kind, amount, currency or
    lines) while one is asked or approved; the bk-086 triggers refuse the same."""
    if row.get("early_payout_requested_by") is None:
        return
    touched = [k for k in changed if k in SCOPE_FIELDS] + (["lines"] if lines_changed else [])
    if touched:
        approved = row.get("early_payout_approved_by") is not None
        raise Conflict(
            "early_payout_asked",
            f"{row['code']} has an early payout {'approved' if approved else 'request'}: its "
            f"{', '.join(touched)} stay as approved "
            + ("(cancel the bill and enter a new one)" if approved else "(withdraw the request first)"),
        )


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
    if inv["status"] == UNBILLED:
        return "a cancellation fee adjustment not invoiced yet"
    number = inv.get("number") or "draft"
    due = inv.get("due_date")
    return f"{number} {inv['status']}" + (f", due {due.isoformat()}" if due else "")


def _hold_paid(mine: list[Mapping[str, Any]], need: str, fee: Any) -> bool:
    if fee is not None:  # a cancelled booking: its cancellation fee settles every need
        return cancel_settled(mine, fee)
    return agency_paid((x["line_role"] for x in mine if x["status"] == "paid" and x["line_role"] in KINDS), need)


def _message(need: str, unpaid: list[str], cancelled_only: bool) -> str:
    if cancelled_only:
        return (
            f"The agency has not settled the cancellation fee of {', '.join(unpaid)}: AA pays the supplier after it, "
            "or an admin asks for an early payout that another admin approves."
        )
    part = "deposit" if need == "deposit" else "full amount"
    return (
        f"The agency has not paid the {part} of {', '.join(unpaid)}: AA pays the supplier "
        f"{'deposit' if need == 'deposit' else 'balance'} after it, or an admin asks for an early payout that "
        "another admin approves."
    )


def evaluate(
    bill_kind: str,
    holds: list[Mapping[str, Any]],
    lines: list[Mapping[str, Any]],
    released: bool,
    cancelled: Mapping[str, Any] | None = None,
) -> Gate:
    """The gate of a bill of ``bill_kind`` whose lines belong to ``holds``, given the agency invoice ``lines`` of those
    holds and the fee of each ``cancelled`` hold (hold id -> fee) (pure). ``released``: an early payout of the bill was
    approved."""
    need, fees = NEEDS.get(bill_kind, "balance"), dict(cancelled or {})
    if not holds:
        return Gate("not_applicable", need, None, None, ())
    by_hold: dict[str, list[Mapping[str, Any]]] = {}
    for line in lines:
        by_hold.setdefault(line["hold_id"], []).append(line)
    out, unpaid, unpaid_live = [], [], 0
    for h in holds:
        mine = by_hold.get(h["hold_id"], [])
        is_cancelled = h["hold_id"] in fees
        paid = _hold_paid(mine, need, fees.get(h["hold_id"]) if is_cancelled else None)
        invoices = [
            {"role": x["line_role"], "number": x["number"], "status": x["status"],
             "due_date": x["due_date"].isoformat() if x["due_date"] else None}
            for x in mine
        ]  # fmt: skip
        out.append({"hold_id": h["hold_id"], "trip_case_code": h["trip_case_code"], "paid": paid,
                    "cancelled": is_cancelled, "invoices": invoices})  # fmt: skip
        if not paid:
            what = "; ".join(_invoice_text(x) for x in mine) or "no invoice yet"
            unpaid.append(f"{h['trip_case_code'] or 'its booking'} ({what})")
            unpaid_live += not is_cancelled
    if not unpaid:
        return Gate("open", need, None, None, tuple(out))
    reason = f"agency_{need}_unpaid" if unpaid_live else CANCEL_REASON
    return Gate("released" if released else "blocked", need, reason, _message(need, unpaid, not unpaid_live),
                tuple(out))  # fmt: skip


async def gate_for(conn: asyncpg.Connection, bill: Mapping[str, Any]) -> Gate:
    holds = [dict(r) for r in await conn.fetch(HOLDS_SQL, bill["id"])]
    ids = [h["hold_id"] for h in holds]
    lines = [dict(r) for r in await conn.fetch(AGENCY_LINES_SQL, ids)] if holds else []
    cancelled = {r["hold_id"]: r["fee"] for r in await conn.fetch(CANCELLED_SQL, ids)} if holds else {}
    released = bill.get("early_payout_approved_by") is not None
    return evaluate(bill.get("bill_kind") or "full", holds, lines, released, cancelled)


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
