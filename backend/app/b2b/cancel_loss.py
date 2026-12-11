"""AA-1412 — warn AA when an agency's cancellation leaves AA paying supplier fees (S311 owner agenda item 2).

When an agency cancels a confirmed booking, the suppliers (DMCs) may still charge AA their cancellation fees by
contract tier while the agency's own policy charges less, or nothing. The tech lead's decision: never change the agency
fee or its cancel flow; only tell AA, so AA can talk to the DMC and keep both sides. So, in the cancel's own
transaction, right after the ``booking.b2b_cancellations`` row (:func:`app.b2b.cancellation.cancel_in`, before the
cancel withdraws the requested supplier bookings and requests):

- **The AA view** of that cancel is computed the way the staff dry run shows it (:func:`app.b2b.cancel_costs.aa_view`:
  the agency fee less the supplier fees by contract tier, in USD; the same cancel day).
- **AA loses money, or the loss is unknown** (a supplier fee or a rate could not be computed): one audit row
  ``b2b_cancellation.aa_loss`` on the trip case (actor ``system:cancel_costs``) with the amounts, the supplier fee
  lines and the policy scope, and one staff notification ``cancel_cost.aa_loss`` (the shared queue; its family is money,
  so only ``audit.read`` holders see it: the business owner and the tech lead, the people of the watch tile). AA keeps
  money: nothing is written.
- **Never in the agency's way**: the whole check runs in a savepoint; a failure is logged and the cancel goes on with
  the same answer, byte for byte (the agency's response is built before and without it). The agency never sees
  supplier names, nets or AA's loss (FIT middle layer): nothing here reaches ``booking.b2b.v1``.

The watch tile ``cancellations_aa_loss`` (My work, ``audit.read``; "Cancellations where AA pays supplier fees (last N
days)") counts these rows with the audit list's WHERE (:func:`app.audit.count_logs`, ``action`` filter) over the
policy window ``cancellation_aa_loss_window_days`` (ICT days, today included) and lists each case with AA's net, the
suppliers and a link (:func:`items`). Watch band: no due date, no reminder, no late count.
"""

from __future__ import annotations

import logging
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import asyncpg

from app import audit, rule_decisions
from app.auth.staff import Staff
from app.errors import ServiceError, Unavailable
from app.notifications import service as notifications
from app.pricing import policy_values
from app.suppliers import bank_accounts

log = logging.getLogger(__name__)

ACTION = "b2b_cancellation.aa_loss"
ACTOR = "system:cancel_costs"
NOTIFY_TYPE = "cancel_cost.aa_loss"
POLICY_KEY = "cancellation_aa_loss_window_days"
REASON_LOSS, REASON_UNKNOWN = "aa_loses", "fee_unknown"
SHOWN_SUPPLIERS = 3  # technical-constant: supplier names in one Today line; the case page lists them all


def reason_of(view: dict[str, Any] | None) -> str | None:
    """Why the cancel is listed: AA loses money, or a supplier fee is unknown; None when AA keeps money (no row)."""
    if view is None:
        return None
    if not view.get("complete"):
        return REASON_UNKNOWN
    return REASON_LOSS if view.get("aa_loses") else None


def paying_suppliers(view: dict[str, Any]) -> list[str]:
    """The suppliers AA pays (or may pay: fee unknown), in the order of the view, each once."""
    out: list[str] = []
    for line in view.get("supplier_fees") or []:
        fee = line.get("fee")
        if (fee is None or Decimal(fee["amount"]) != 0) and line["supplier"] not in out:
            out.append(line["supplier"])
    return out


def after_of(view: dict[str, Any], reason: str, result: dict[str, Any]) -> dict[str, Any]:
    """The audit row's ``after``: the amounts, the supplier fee lines and the policy scope (no agency-side change)."""
    return {
        "reason": reason,
        "aa_loses": bool(view.get("aa_loses")),
        "complete": bool(view.get("complete")),
        "aa_net_usd": view.get("aa_net_usd"),
        "aa_net": view.get("aa_net"),
        "agency_fee": view.get("agency_fee"),
        "agency_fee_usd": view.get("agency_fee_usd"),
        "supplier_fee_total_usd": view.get("supplier_fee_total_usd"),
        "supplier_fees": view.get("supplier_fees") or [],
        "suppliers": paying_suppliers(view),
        "policy_id": result["fee_basis"]["policy_id"],
        "policy_scope": view.get("policy_scope"),
        "days_before_departure": result["fee_basis"]["days_before_departure"],
    }


def _summary(code: str, after: dict[str, Any]) -> str:
    who = ", ".join(after["suppliers"]) or "the suppliers"
    if after["reason"] == REASON_UNKNOWN:
        return f"Cancelled booking {code}: a supplier fee could not be computed; AA may pay {who}"
    return f"Cancelled booking {code}: AA pays supplier fees, AA net {after['aa_net_usd']} USD ({who})"


async def record(
    conn: asyncpg.Connection, *, case_id: str, case_code: str, result: dict[str, Any], today: date
) -> str | None:
    """After the cancellation row, in the cancel's transaction: the AA loss row and notification when AA pays supplier
    fees (or may: a fee unknown). Returns the reason written, None when nothing was. Never raises."""
    from app.b2b import cancel_costs  # noqa: PLC0415 — cancel_costs reads app.b2b.cancellation, which calls this

    try:
        async with conn.transaction():
            view = await cancel_costs.aa_view(conn, case_id, result, today)
            reason = reason_of(view)
            if reason is None or view is None:
                return None
            after = after_of(view, reason, result)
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
                title=f"AA pays supplier fees: {case_code}"
                if reason == REASON_LOSS
                else f"Supplier fee unknown: {case_code}",
                message=summary,
                entity_type="trip_case",
                entity_id=case_id,
                data={"case_code": case_code, "reason": reason, "aa_net_usd": after["aa_net_usd"]},
            )
            return reason
    except (
        asyncpg.PostgresError,
        asyncpg.InterfaceError,
        ServiceError,
        ArithmeticError,
        LookupError,
        TypeError,
        ValueError,
    ) as exc:
        # The agency cancel never waits on this warning (ServiceError covers Unavailable: no FX rate or policy):
        log.error("b2b_cancel_aa_loss_failed case=%s error=%s", case_id, type(exc).__name__)
        return None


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
    """The My work count of ``cancellations_aa_loss``: the AA-loss rows of the window ``staff`` may read."""
    filters, days, start = await _filters(conn, staff)
    got = await audit.count_logs(conn, **filters)
    return {**got, "days": days, "filter": {"action": ACTION, "from": start.isoformat(), "ops_days": "true"}}


def _reason_text(after: dict[str, Any]) -> str:
    """One Today line: AA's net in USD (``?`` when unknown) and the suppliers AA pays (no words: any UI language)."""
    net = after.get("aa_net_usd")
    names = list(after.get("suppliers") or [])
    more = len(names) - SHOWN_SUPPLIERS
    shown = ", ".join(names[:SHOWN_SUPPLIERS]) + (f" +{more}" if more > 0 else "")
    return " · ".join(x for x in (f"{net if net is not None else '?'} USD", shown) if x)


async def items(conn: asyncpg.Connection, staff: Staff, _f: dict[str, Any], n: int) -> list[dict[str, Any]]:
    """The first ``n`` cases of the tile, in the audit list's order (newest first): the case code, AA's net and the
    suppliers, a link to the case."""
    filters, _, _ = await _filters(conn, staff)
    listed = await audit.list_logs(conn, limit=n, **filters)
    out = []
    for row in listed["items"]:
        after = row["after"] or {}
        code = row["entity_label"] or ""
        out.append(
            {
                "id": f"aa_loss:{row['id']}",
                "label": code,
                "reason": _reason_text(after),
                "href": f"/cases/{code}" if code else "/audit-log",
                "since": row["at"].isoformat() if row["at"] is not None else None,
                "due_at": None,
            }
        )
    return out
