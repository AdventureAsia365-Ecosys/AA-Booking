"""AA-1416 — a contract mismatch on an agency cancellation (tech lead S312; replaces the AA-1412 "AA pays" warning).

By design an agency cancel never leaves AA paying a supplier fee: every DMC booking of the case is cancelled too and
the DMCs' contract fees are passed on to the agency (:mod:`app.b2b.cancel_charge`). A gap can still appear when the
contracts do not fit together, and that is something to **fix in the terms**, never an accepted AA cost:

- **At the cancel** (:func:`record_at_cancel`, in the cancel's transaction, right after the cancellation row): a DMC
  fee that could not be computed (no net, no cancellation tiers on the DMC's contract, no rate: ``fee_unknown``), or
  DMC fees above what is left of the booking's total (``above_booking_total``: the agency's fee is capped there).
- **At the DMC's confirmation** (:func:`record_at_confirm`, :mod:`app.b2b.supplier_cancels`): the DMC confirms a fee
  above the one its contract tiers gave on the cancel day, a fee for a line whose contract fee was unknown, or a fee
  in another currency (``dmc_fee_above_contract``). The agency's charge follows it (AA-1426,
  :mod:`app.b2b.cancel_adjust`): the row, the notification and the tile say what was billed to the agency, or why not
  (``billed`` / ``credited`` / ``waived`` / ``not_billed`` / ``no_rate`` of ``after``). The terms still need fixing.

Each writes one audit row ``b2b_cancellation.contract_mismatch`` on the trip case (actor ``system:cancel_charge``;
reason, the gap, the DMC lines) and one staff notification ``cancel_cost.contract_mismatch`` (family ``cancel_cost``:
only ``audit.read`` holders see it, the business owner and the tech lead, the people who change terms). The check at
the cancel runs in a savepoint: a failure is logged and the agency's cancel goes on with the same answer.

The watch tile ``cancellations_contract_mismatch`` (My work, ``audit.read``; "Cancellations with a contract mismatch
(last N days)") counts these rows with the audit list's WHERE (:func:`app.audit.count_logs`, ``action`` filter) over
the policy window ``cancellation_aa_loss_window_days`` (its key kept from bk-097; ICT days, today included) and lists
each case with the gap and the suppliers (:func:`items`). Watch band: no due date, no reminder, no late count. The
bk-097 rows ``b2b_cancellation.aa_loss`` stay in the audit log as history and are no longer written.
"""

from __future__ import annotations

import logging
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import asyncpg

from app import audit, rule_decisions
from app.auth.staff import Staff
from app.b2b import cancel_adjust, cancellation
from app.b2b.cancel_charge import Charge
from app.errors import ServiceError, Unavailable
from app.notifications import service as notifications
from app.pricing import policy_values
from app.suppliers import bank_accounts

log = logging.getLogger(__name__)

ACTION = "b2b_cancellation.contract_mismatch"
ACTOR = "system:cancel_charge"
NOTIFY_TYPE = "cancel_cost.contract_mismatch"
POLICY_KEY = "cancellation_aa_loss_window_days"  # bk-097 key, relabelled: the window of the mismatch tile
REASON_UNKNOWN, REASON_ABOVE_TOTAL, REASON_DMC_ABOVE = "fee_unknown", "above_booking_total", "dmc_fee_above_contract"
SHOWN_SUPPLIERS = 3  # technical-constant: supplier names in one Today line; the case page lists them all


def _line_out(line: Any) -> dict[str, Any]:
    item, x = line.fee, line.fee.exposure
    return {
        "ref": x.ref,
        "supplier": x.supplier,
        "basis": line.basis,
        "fee": cancellation.money(item.fee, x.currency) if item.fee is not None and x.currency else None,
        "passed_on": None if line.passed_on is None else format(line.passed_on, "f"),
    }


def reason_of(charge: Charge | None) -> str | None:
    """Why the cancel is listed at the cancel; None when the DMC fees were all passed on."""
    if charge is None or not charge.mismatch:
        return None
    return REASON_ABOVE_TOTAL if charge.gap > 0 else REASON_UNKNOWN


def after_of(charge: Charge, reason: str) -> dict[str, Any]:
    """The audit row's ``after`` at the cancel: the agency's fee and its parts, the gap, the DMC lines."""
    unknown = [x.fee.exposure.supplier for x in charge.unknown]
    above = [x.fee.exposure.supplier for x in charge.lines if x.passed_on] if charge.gap > 0 else []
    suppliers = list(dict.fromkeys([*unknown, *above]))
    return {
        "reason": reason,
        "rule": charge.rule,
        "agency_fee": cancellation.money(charge.fee, charge.currency),
        "policy_fee": cancellation.money(charge.policy_fee, charge.currency),
        "supplier_fees_passed_on": cancellation.money(charge.supplier_total, charge.currency),
        "gap": cancellation.money(charge.gap, charge.currency) if charge.gap > 0 else None,
        "lines": [_line_out(x) for x in charge.lines],
        "suppliers": suppliers,
    }


def _summary(code: str, after: dict[str, Any]) -> str:
    who = ", ".join(after["suppliers"]) or "the suppliers"
    if after["reason"] == REASON_UNKNOWN:
        return f"Cancelled booking {code}: a supplier fee could not be computed from the contract terms ({who})"
    if after["reason"] == REASON_DMC_ABOVE:
        done = cancel_adjust.text(after) or "The agency's fee already covers it"
        return f"Cancelled booking {code}: {who} confirmed a fee above its contract terms. {done}"
    gap = after["gap"] or {}
    over = f"{gap.get('amount')} {gap.get('currency')}"
    return f"Cancelled booking {code}: supplier fees exceed the booking total by {over}"


async def _write(conn: asyncpg.Connection, *, case_id: str, case_code: str, after: dict[str, Any]) -> None:
    summary = _summary(case_code, after)
    await audit.record(
        conn,
        actor_type="system",
        actor_ref=ACTOR,
        action=ACTION,
        entity_type="trip_case",
        entity_id=case_id,
        after=after,
        entity_label=case_code,
        summary=summary,
    )
    await notifications.notify_staff(
        conn,
        type=NOTIFY_TYPE,
        title=f"Contract mismatch: {case_code}",
        message=f"{summary}. Fix the supplier or agency terms.",
        entity_type="trip_case",
        entity_id=case_id,
        data={"case_code": case_code, "reason": after["reason"], "gap": after.get("gap")},
    )


async def record_at_cancel(conn: asyncpg.Connection, *, case_id: str, case_code: str, charge: Charge) -> str | None:
    """After the cancellation row, in the cancel's transaction: the mismatch row and notification when a DMC fee
    could not be passed on. Returns the reason written, None when nothing was. Never raises."""
    reason = reason_of(charge)
    if reason is None:
        return None
    try:
        async with conn.transaction():
            await _write(conn, case_id=case_id, case_code=case_code, after=after_of(charge, reason))
            return reason
    except (asyncpg.PostgresError, asyncpg.InterfaceError, ServiceError, ArithmeticError, LookupError,
            TypeError, ValueError) as exc:  # fmt: skip
        # The agency's cancel never waits on this alert.
        log.error("b2b_cancel_mismatch_failed case=%s error=%s", case_id, type(exc).__name__)
        return None


def dmc_gap(row: dict[str, Any], fee: Decimal, currency: str) -> bool:
    """Is the DMC's confirmed fee a contract mismatch? Above the contract fee in the same currency, a fee where the
    contract gave none, or any fee in another currency (pure)."""
    if fee <= 0:
        return False
    contract, contract_currency = row.get("contract_fee"), row.get("contract_fee_currency")
    if contract is None or (contract_currency or "").strip() != currency:
        return True
    return fee > Decimal(contract)


async def record_at_confirm(
    conn: asyncpg.Connection,
    *,
    row: dict[str, Any],
    fee: Decimal,
    currency: str,
    agency: dict[str, Any] | None = None,
) -> str | None:
    """The DMC confirmed ``fee`` for the cancel line ``row`` (``booking.supplier_cancel_requests`` joined with its
    case and supplier): the mismatch row when it is above its contract terms. ``agency`` (AA-1426): what the
    confirmation did to the agency's charge (:meth:`app.b2b.cancel_adjust.Outcome.out`). In the caller's transaction."""
    if not dmc_gap(row, fee, currency):
        return None
    contract = row.get("contract_fee")
    after = {
        "reason": REASON_DMC_ABOVE,
        "ref": row["ref"],
        "supplier": row["supplier"],
        "contract_fee": None
        if contract is None
        else cancellation.money(Decimal(contract), (row.get("contract_fee_currency") or "").strip()),
        "dmc_fee": cancellation.money(fee, currency),
        "passed_on": None if row.get("passed_on") is None else format(Decimal(row["passed_on"]), "f"),
        "gap": None,
        "suppliers": [row["supplier"]],
        **(agency or {}),
    }
    await _write(conn, case_id=row["trip_case_id"], case_code=row["case_code"], after=after)
    return REASON_DMC_ABOVE


# ── The watch tile ───────────────────────────────────────────────────────────


async def window_days(conn: asyncpg.Connection) -> int:
    """``cancellation_aa_loss_window_days`` in force today; :class:`Unavailable` when none is."""
    policy = await policy_values.load(conn, await policy_values.today_utc(conn))
    try:
        return policy.integer(POLICY_KEY)
    except policy_values.PolicyUnavailable:
        raise Unavailable("policy_unavailable", f"no approved value of {POLICY_KEY} is in force") from None


def window_start(today: date, days: int) -> date:
    """The first ops day of a window of ``days`` days that ends today (today included)."""
    return today - timedelta(days=max(days, 1) - 1)


async def _filters(conn: asyncpg.Connection, staff: Staff) -> tuple[dict[str, Any], int, date]:
    days = await window_days(conn)
    today, tz = await rule_decisions.ops_today(conn)
    start = window_start(today, days)
    filters = {
        "action": ACTION,
        "date_from": start,
        "tz": tz,
        "hidden_families": bank_accounts.hidden_audit_families(staff),
    }
    return filters, days, start


async def tile(conn: asyncpg.Connection, staff: Staff) -> dict[str, Any]:
    """The My work count of ``cancellations_contract_mismatch``: the mismatch rows of the window ``staff`` may read."""
    filters, days, start = await _filters(conn, staff)
    got = await audit.count_logs(conn, **filters)
    return {**got, "days": days, "filter": {"action": ACTION, "from": start.isoformat(), "ops_days": "true"}}


def _reason_text(after: dict[str, Any]) -> str:
    """One Today line: the gap (``?`` when a fee is unknown), the suppliers and what the agency was billed (AA-1426)."""
    gap = after.get("gap") or after.get("dmc_fee")
    names = list(after.get("suppliers") or [])
    more = len(names) - SHOWN_SUPPLIERS
    shown = ", ".join(names[:SHOWN_SUPPLIERS]) + (f" +{more}" if more > 0 else "")
    amount = f"{gap['amount']} {gap['currency']}" if gap else "?"
    return " · ".join(x for x in (amount, shown, cancel_adjust.text(after)) if x)


async def items(conn: asyncpg.Connection, staff: Staff, _f: dict[str, Any], n: int) -> list[dict[str, Any]]:
    """The first ``n`` cases of the tile, in the audit list's order (newest first): the case code, the gap and the
    suppliers, a link to the case."""
    filters, _, _ = await _filters(conn, staff)
    listed = await audit.list_logs(conn, limit=n, **filters)
    out = []
    for row in listed["items"]:
        after = row["after"] or {}
        code = row["entity_label"] or ""
        out.append(
            {
                "id": f"contract_mismatch:{row['id']}",
                "label": code,
                "reason": _reason_text(after),
                "href": f"/cases/{code}" if code else "/audit-log",
                "since": row["at"].isoformat() if row["at"] is not None else None,
                "due_at": None,
            }
        )
    return out
