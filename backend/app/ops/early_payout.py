"""The early payout of a supplier bill (AA-1362, bk-086): paying a supplier before the agency paid, on purpose.

The payout gate (:mod:`app.ops.payout_gate`) holds a supplier payout until the matching agency payment; the business
owner may still pay a DMC early (a season deal, a new partner's first booking). That takes two people, like every
money step (``payout.write``, admin):

- **ask** (``POST /booking/supplier-bills/{bill}/early-payout``, a reason of 1-500 characters): only while the bill is
  open (received or approved) and its gate blocks; asking again with the same reason returns the bill as it is;
- **approve** (``.../early-payout/approve``): another admin than the one who asked (403 ``maker_checker``); the
  business owner may approve her own request while the self-approval switch is on (Pricing > Policy,
  ``owner_self_approval_allowed``; flagged ``early_payout_owner_self`` and in the audit row). Fixed once approved;
- **withdraw** (``.../early-payout/withdraw``, a reason): any admin, before the approval.

From the ask on, the bill's kind, amount, currency and lines are fixed (409 ``early_payout_asked`` on an edit,
:func:`app.ops.payout_gate.scope_fixed`, and the bk-086 triggers): the approver approves the bill as it is paid.
Withdraw a pending request to correct the bill; an approved one stays (cancel the bill and enter a new one).

Each step is one audit row (``supplier_bill.early_payout_requested`` / ``_approved`` / ``_withdrawn``); the ask
notifies staff (``supplier_bill.early_payout_requested``) so another admin approves it. The database keeps the same
rules (bk-086 CHECKs and ``supplier_bills_kind_guard``; the owner flag through ``owner_self_approval_guard``).
"""

from __future__ import annotations

from typing import Any

import asyncpg

from app.auth import self_approval
from app.auth.staff import Staff
from app.errors import Conflict, Invalid
from app.notifications import service as notifications
from app.ops import payout_gate
from app.ops import supplier_bills as bills

OPEN = ("received", "approved")


def _reason(value: Any) -> str:
    text = " ".join(str(value or "").split())
    if not text:
        raise Invalid("reason_required", "say why the supplier is paid before the agency")
    return text[:500]


async def _bill(conn: asyncpg.Connection, ident: str) -> Any:
    row = await bills._find(conn, ident, lock=True)
    if row["status"] not in OPEN:
        raise Conflict("supplier_bill_closed", f"{row['code']} is {row['status']}: an early payout needs an open bill")
    return row


async def request(conn: asyncpg.Connection, staff: Staff, ident: str, reason: Any) -> dict[str, Any]:
    text = _reason(reason)
    row = await _bill(conn, ident)
    if row["early_payout_requested_by"] is not None:
        if row["early_payout_reason"] == text and row["early_payout_approved_by"] is None:
            return await bills.detail(conn, staff, row["id"])  # the same ask again
        raise Conflict("early_payout_exists", f"{row['code']} already has an early payout request")
    gate = await payout_gate.gate_for(conn, row)
    if not gate.blocks:
        raise Conflict("payout_not_blocked", f"{row['code']} can be paid now: no early payout is needed")
    await conn.execute(
        "UPDATE booking.supplier_bills SET early_payout_requested_by = $2, early_payout_requested_at = now(),"
        " early_payout_reason = $3, updated_by = $2 WHERE id = $1::uuid",
        row["id"],
        staff.cis_user_id,
        text,
    )
    label = f"{row['code']} {row['supplier_name']}"
    await bills._audit(
        conn,
        staff,
        "supplier_bill.early_payout_requested",
        "supplier_bill",
        row["id"],
        label,
        f"Asked to pay {row['code']} before the agency payment ({gate.reason}): {text[:200]}",
        after={"reason": text, "gate": gate.reason, "bill_kind": row["bill_kind"]},
    )
    await notifications.notify_staff(
        conn,
        type="supplier_bill.early_payout_requested",
        title=f"Approve an early payout: {row['code']} to {row['supplier_name']}"[:200],
        message=f"Asked by {staff.name or staff.cis_user_id}: {text[:300]}. Another admin approves it.",
        entity_type="supplier_bill",
        entity_id=row["id"],
        data={"code": row["code"]},
    )
    return await bills.detail(conn, staff, row["id"])


async def approve(conn: asyncpg.Connection, staff: Staff, ident: str) -> dict[str, Any]:
    row = await _bill(conn, ident)
    if row["early_payout_requested_by"] is None:
        raise Conflict("no_early_payout_request", f"{row['code']} has no early payout request to approve")
    if row["early_payout_approved_by"] is not None:
        return await bills.detail(conn, staff, row["id"])  # the same answer again
    flagged = await self_approval.check(
        conn,
        staff,
        [row["early_payout_requested_by"]],
        message=f"you asked for the early payout of {row['code']}: another admin approves it",
    )
    await conn.execute(
        "UPDATE booking.supplier_bills SET early_payout_approved_by = $2, early_payout_approved_at = now(),"
        " early_payout_owner_self = $3, updated_by = $2 WHERE id = $1::uuid",
        row["id"],
        staff.cis_user_id,
        flagged,
    )
    await bills._audit(
        conn,
        staff,
        "supplier_bill.early_payout_approved",
        "supplier_bill",
        row["id"],
        f"{row['code']} {row['supplier_name']}",
        f"Approved paying {row['code']} before the agency payment"
        + (" (business-owner self-approval)" if flagged else ""),
        before={"early_payout": "requested"},
        after={
            "early_payout": "approved",
            "bill_kind": row["bill_kind"],
            "amount": str(row["amount"]),
            "currency": row["currency"],
            **self_approval.flag(flagged),
        },  # what it covers (fixed, bk-086)
    )
    return await bills.detail(conn, staff, row["id"])


async def withdraw(conn: asyncpg.Connection, staff: Staff, ident: str, reason: Any) -> dict[str, Any]:
    text = _reason(reason)
    row = await _bill(conn, ident)
    if row["early_payout_requested_by"] is None:
        return await bills.detail(conn, staff, row["id"])  # nothing to withdraw
    if row["early_payout_approved_by"] is not None:
        raise Conflict("early_payout_approved", f"the early payout of {row['code']} is approved: it stays recorded")
    await conn.execute(
        "UPDATE booking.supplier_bills SET early_payout_requested_by = NULL, early_payout_requested_at = NULL,"
        " early_payout_reason = NULL, updated_by = $2 WHERE id = $1::uuid",
        row["id"],
        staff.cis_user_id,
    )
    await bills._audit(
        conn,
        staff,
        "supplier_bill.early_payout_withdrawn",
        "supplier_bill",
        row["id"],
        f"{row['code']} {row['supplier_name']}",
        f"Withdrew the early payout request of {row['code']}: {text[:200]}",
        before={"reason": row["early_payout_reason"], "requested_by": row["early_payout_requested_by"]},
        after={"withdrawn": True, "reason": text},
    )
    return await bills.detail(conn, staff, row["id"])
