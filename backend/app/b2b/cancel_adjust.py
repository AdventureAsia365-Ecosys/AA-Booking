"""AA-1426 — the agency's cancellation charge follows the fees its DMCs confirm (tech lead S312; AA-Booking ADR 0003).

The cancel charges the agency what is known that day (:mod:`app.b2b.cancel_charge`). A DMC may confirm another fee
later, or the first figure at all. Each confirmation brings the agency's charge in line with the same rule, so AA never
pays a DMC fee:

- **Recompute, never a per-line difference** (:func:`target_of`, pure): the charge by the cancellation's own rule
  (``b2b_cancellations.fee_rule``; null on a cancel that passed nothing on or is older than bk-099: the rule in force on
  the cancel day), with the confirmed fee of each confirmed DMC line and the estimate of the others, capped at the same
  total. A confirmed fee is converted as at the cancel (:func:`app.b2b.cancel_charge.to_agency`: the supplier booking's
  own rate in its net currency, else the approved rate of the cancel day, else of the day the DMC confirmed).
- **Adjustment** = that charge less everything already charged for the cancellation (its fee plus the earlier
  adjustments). Above zero the agency is billed, below zero credited, zero writes nothing. One append-only row in
  ``booking.b2b_cancel_adjustments`` with one audit row ``b2b_cancellation.fee_adjusted``; the fee of the cancel itself
  is never rewritten. The cancellation row is locked first, so two DMCs confirming at once never bill twice.
- **Waive limit** (Pricing > Policy ``b2b_cancel_adjustment_waive_limit_usd``, seeded 0 = bill everything): an increase
  up to it is recorded as waived and not billed; it counts again with the next confirmation.
- **Not billed**: DMC fees above what is left of the booking's total stay a contract mismatch
  (:mod:`app.b2b.cancel_mismatch`); so does a confirmed fee with no exchange rate (the line keeps its estimate;
  confirming it again once a rate is approved bills it).
- **An approved lower fee** (two-person override, AA-1075) is kept: it covers the charge of the cancel, so only what the
  DMC fees add above that charge is billed on top of it, and a decrease never leaves more than the lowered fee.
  Approving one after an adjustment re-checks the charge (:func:`on_fee_lowered`), so a credit is not given twice.
- **Billed on the monthly settlement** (:mod:`app.agency_billing.drafts`): each adjustment is its own
  ``cancellation_fee`` line, on the agency's draft of the current month (a run is queued in the same transaction),
  whatever happened to the invoice of the original fee. The line says nothing about a supplier (DM-6.11). Finance
  reverses an invoiced line by voiding the invoice; the next run drafts it again.

Staff read (:func:`case_view`, ``pricing.read``): what the agency is charged in all, the DMC fees and AA's net.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import asyncpg

from app import audit
from app.agency_billing import drafts
from app.auth.staff import Staff
from app.b2b import cancel_charge, cancel_costs, cancellation
from app.jobs import queue
from app.pricing import engine, policy_params_cancel, policy_values, repository

ACTION = "b2b_cancellation.fee_adjusted"
WAIVE_KEY = policy_params_cancel.ADJUSTMENT_WAIVE_LIMIT
REASON_CONFIRMED, REASON_LOWERED = "dmc_confirmed", "fee_lowered"
ZERO = Decimal("0")

CANCELLATION_SQL = """
SELECT k.id::text AS id, k.trip_case_id::text AS trip_case_id, c.code AS case_code,
       p.tenant_id::text AS tenant_id, k.currency::text AS currency, k.total_b2b_price, k.fee_pct, k.fee_amount,
       k.fee_rule, (k.cancelled_at AT TIME ZONE 'UTC')::date AS cancelled_on, k.override_approved_at,
       q.fx_rate_per_usd AS quote_rate
FROM booking.b2b_cancellations k
JOIN booking.trip_cases c ON c.id = k.trip_case_id
JOIN booking.b2b_partners p ON p.id = k.partner_id
JOIN booking.b2b_holds h ON h.id = k.hold_id
JOIN booking.b2b_quotes q ON q.id = h.quote_id
"""
# The lock order of every writer here: the hold (when it needs it), the case, the DMC line, the cancellation.
# The cancellation is locked with a transaction advisory lock on its id, not FOR UPDATE: the app role has no UPDATE on
# booking.b2b_cancellations (append-only, bk-047 guard), and a row lock needs UPDATE privilege (S313 CI: "permission
# denied for table b2b_cancellations"). Every adjustment writer takes this lock first, so they still run one at a time.
LOCK_SQL = "SELECT pg_advisory_xact_lock(hashtextextended('booking.b2b_cancellation:' || $1::text, 0))"
LOCKED_SQL = CANCELLATION_SQL + "WHERE k.id = $1::uuid"
BY_CASE_SQL = CANCELLATION_SQL + "WHERE k.trip_case_id = $1::uuid"
# The DMC lines of a cancellation, with the rate the supplier booking took when it was confirmed (in its net currency).
LINES_SQL = """
SELECT x.id::text AS id, x.ref, x.status, x.fee_basis, x.contract_fee, x.contract_fee_currency::text
       AS contract_fee_currency, x.passed_on, x.dmc_fee, x.dmc_fee_currency::text AS dmc_fee_currency,
       (x.confirmed_at AT TIME ZONE 'UTC')::date AS confirmed_on, sb.net_currency::text AS booking_currency,
       sb.fx_rate_per_usd AS booking_rate
FROM booking.supplier_cancel_requests x
LEFT JOIN booking.supplier_bookings sb ON sb.id = x.supplier_booking_id
WHERE x.cancellation_id = $1::uuid
ORDER BY x.ref, x.id
"""
ROWS_SQL = """
SELECT amount, waived_amount, not_billed_amount FROM booking.b2b_cancel_adjustments
WHERE cancellation_id = $1::uuid ORDER BY created_at, id
"""
INSERT_SQL = """
INSERT INTO booking.b2b_cancel_adjustments
    (cancellation_id, trip_case_id, supplier_cancel_request_id, reason, fee_rule, currency, policy_fee, supplier_total,
     charged_before, amount, waived_amount, not_billed_amount, created_by, created_at)
VALUES ($1::uuid, $2::uuid, $3::uuid, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, clock_timestamp())
RETURNING id::text
"""


@dataclass(frozen=True)
class Part:
    """One DMC line in the agency's currency: its estimate at the cancel and its fee now."""

    request_id: str
    estimate: Decimal
    now: Decimal
    known: bool  # False: no figure yet (unconfirmed and unknown), or a confirmed fee with no exchange rate
    no_rate: bool = False


@dataclass(frozen=True)
class Target:
    """What the agency owes for the cancellation now, and how it was made."""

    fee: Decimal
    not_billed: Decimal  # DMC fees above what is left of the booking's total
    supplier_total: Decimal


@dataclass(frozen=True)
class Outcome:
    """What a confirmation did to the agency's charge (``amount`` signed: billed or credited)."""

    currency: str
    amount: Decimal = ZERO
    waived: Decimal = ZERO
    not_billed: Decimal = ZERO
    no_rate: bool = False
    adjustment_id: str | None = None

    def out(self) -> dict[str, Any]:
        """For the contract mismatch alert: ``billed`` / ``credited`` / ``waived`` / ``not_billed`` (money or None)."""

        def shown(value: Decimal) -> dict[str, str] | None:
            return cancellation.money(value, self.currency) if value > 0 else None

        return {
            "billed": shown(self.amount),
            "credited": shown(-self.amount),
            "waived": shown(self.waived),
            "not_billed": shown(self.not_billed),
            "no_rate": self.no_rate,
        }


def target_of(
    *, rule: str | None, policy_fee: Decimal, total: Decimal, fee: Decimal, lowered: bool, parts: Iterable[Part]
) -> Target:
    """The agency's charge by the rule with the fees known now (pure). ``fee``: the fee stored on the cancellation;
    ``lowered``: a second person approved a lower one, which is kept (a DMC increase comes on top of it)."""
    parts = tuple(parts)
    supplier_total = sum((p.now for p in parts), start=ZERO)
    wanted, gap = cancel_charge.apply_rule(rule, policy_fee, supplier_total, total)
    if lowered:
        estimate = sum((p.estimate for p in parts), start=ZERO)
        at_cancel = cancel_charge.apply_rule(rule, policy_fee, estimate, total)[0]
        wanted = fee + wanted - at_cancel if wanted >= at_cancel else min(fee, wanted)
    return Target(fee=wanted, not_billed=gap, supplier_total=supplier_total)


def waive(delta: Decimal, quote_rate: Decimal | None, currency: str, limit_usd: Decimal) -> bool:
    """Is an increase of ``delta`` (the agency's currency) at or below the waive limit (pure)? A credit never is."""
    if delta <= 0 or limit_usd <= 0:
        return False
    if currency == engine.BASE_CURRENCY:
        return delta <= limit_usd
    return bool(quote_rate) and delta / Decimal(quote_rate) <= limit_usd


def _code(value: Any) -> str:
    return (value or "").strip()


def _part(
    row: Any, currency: str, quote_rate: Decimal | None, rates: dict[date, dict[str, Decimal]], cancelled_on: date
) -> Part:
    """One DMC line now: its confirmed fee in the agency's currency, else its estimate (pure)."""
    estimate = Decimal(row["passed_on"])
    if row["status"] != "confirmed":
        return Part(row["id"], estimate, estimate, known=row["fee_basis"] in cancel_costs.KNOWN_BASES)
    fee, own = Decimal(row["dmc_fee"]), _code(row["dmc_fee_currency"])
    if row["fee_basis"] == cancel_costs.BASIS_TIERS and (fee, own) == (
        row["contract_fee"],
        _code(row["contract_fee_currency"]),
    ):
        return Part(row["id"], estimate, estimate, known=True)  # confirmed as estimated: the same figure, no new rate
    own_rate = row["booking_rate"] if own == _code(row["booking_currency"]) else None
    for day in (cancelled_on, row["confirmed_on"]):
        value = cancel_charge.to_agency(fee, own, own_rate, currency, quote_rate, rates.get(day, {}))
        if value is not None:
            return Part(row["id"], estimate, value, known=True)
    return Part(row["id"], estimate, estimate, known=False, no_rate=True)


async def _rates(conn: asyncpg.Connection, rows: Sequence[Any], k: Any) -> dict[date, dict[str, Decimal]]:
    """The approved rates per USD of the confirmed fees' currencies, on the cancel day and the confirmation days."""
    base = {_code(k["currency"]), engine.BASE_CURRENCY}
    wanted: dict[date, set[str]] = {}
    for row in rows:
        own = _code(row["dmc_fee_currency"])
        if row["status"] == "confirmed" and own not in base:
            for day in (k["cancelled_on"], row["confirmed_on"]):
                wanted.setdefault(day, set()).add(own)
    out = {}
    for day, codes in wanted.items():
        found = await repository.fx_rates_in_force(conn, codes, day)
        out[day] = {c: Decimal(d.rate.rate_per_usd) for c, d in found.items()}
    return out


async def _parts(conn: asyncpg.Connection, k: Any) -> list[Part]:
    rows = await conn.fetch(LINES_SQL, k["id"])
    rates = await _rates(conn, rows, k)
    quote_rate = None if k["quote_rate"] is None else Decimal(k["quote_rate"])
    return [_part(r, _code(k["currency"]), quote_rate, rates, k["cancelled_on"]) for r in rows]


async def _rule(conn: asyncpg.Connection, k: Any, parts: Sequence[Part]) -> str | None:
    """The rule the cancellation was charged by; None when no DMC fee counts (the rule is not needed)."""
    if k["fee_rule"]:
        return k["fee_rule"]
    if not any(p.estimate > 0 or p.now > 0 for p in parts):
        return None
    policy = await policy_values.require_staff(conn, k["cancelled_on"], cancel_charge.RULE_KEY)
    return str(policy.get(cancel_charge.RULE_KEY))


def _policy_fee(k: Any) -> Decimal:
    """The agency's own fee by its schedule: the stored % of the stored total (both fixed at the cancel)."""
    return cancellation.compute_fee(Decimal(k["total_b2b_price"]), Decimal(k["fee_pct"]), _code(k["currency"]))


async def _target(conn: asyncpg.Connection, k: Any, parts: Sequence[Part]) -> tuple[Target, str | None, Decimal]:
    rule, policy_fee = await _rule(conn, k, parts), _policy_fee(k)
    target = target_of(
        rule=rule,
        policy_fee=policy_fee,
        total=Decimal(k["total_b2b_price"]),
        fee=Decimal(k["fee_amount"]),
        lowered=k["override_approved_at"] is not None,
        parts=parts,
    )
    return target, rule, policy_fee


async def _settle(
    conn: asyncpg.Connection, staff: Staff, cancellation_id: str, *, request_id: str | None, cause: str
) -> Outcome:
    """Bring the agency's charge in line (see the module docstring), in the caller's transaction."""
    await conn.execute(LOCK_SQL, cancellation_id)
    k = await conn.fetchrow(LOCKED_SQL, cancellation_id)
    # Read after the lock: a confirmation of another DMC that held it is now visible with its adjustment.
    parts = await _parts(conn, k)
    rows = await conn.fetch(ROWS_SQL, cancellation_id)
    currency = _code(k["currency"])
    target, rule, policy_fee = await _target(conn, k, parts)
    charged = Decimal(k["fee_amount"]) + sum((Decimal(r["amount"]) for r in rows), start=ZERO)
    amount, waived = target.fee - charged, ZERO
    if amount > 0:
        today = await policy_values.today_utc(conn)
        limit = (await policy_values.require_staff(conn, today, WAIVE_KEY)).decimal(WAIVE_KEY)
        if waive(amount, k["quote_rate"], currency, limit):
            amount, waived = ZERO, amount
    no_rate = any(p.no_rate and p.request_id == request_id for p in parts)
    last = (Decimal(rows[-1]["waived_amount"]), Decimal(rows[-1]["not_billed_amount"])) if rows else (ZERO, ZERO)
    if amount == 0 and (waived, target.not_billed) == last:
        return Outcome(currency, waived=waived, not_billed=target.not_billed, no_rate=no_rate)
    adjustment_id = await conn.fetchval(
        INSERT_SQL,
        k["id"],
        k["trip_case_id"],
        request_id,
        REASON_CONFIRMED if request_id else REASON_LOWERED,
        rule,
        currency,
        policy_fee,
        target.supplier_total,
        charged,
        amount,
        waived,
        target.not_billed,
        staff.cis_user_id,
    )
    out = Outcome(currency, amount, waived, target.not_billed, no_rate, adjustment_id)
    await audit.record(
        conn,
        actor_type="staff",
        actor_ref=staff.cis_user_id,
        action=ACTION,
        entity_type="trip_case",
        entity_id=k["trip_case_id"],
        before={"charged": cancellation.money(charged, currency)},
        after={
            "charged": cancellation.money(charged + amount, currency),
            **out.out(),
            "reason": REASON_CONFIRMED if request_id else REASON_LOWERED,
            "cause": cause,
            "fee_rule": rule,
            "policy_fee": policy_fee,
            "supplier_fees": target.supplier_total,
            "adjustment_id": adjustment_id,
        },
        entity_label=k["case_code"],
        summary=f"{k['case_code']}: {text(out.out()) or 'cancellation charge checked'} ({cause})",
    )
    if amount != 0:
        await _queue_settlement(conn, str(k["tenant_id"]), str(adjustment_id))
    return out


async def _queue_settlement(conn: asyncpg.Connection, tenant_id: str, adjustment_id: str) -> None:
    """The agency's settlement draft of the current month, queued with the adjustment (it starts once this commits)."""
    await queue.enqueue(
        conn,
        drafts.SETTLEMENT_KIND,
        {"trigger": "cancel_adjustment", "period": datetime.now(UTC).strftime("%Y-%m"), "tenant_id": tenant_id},
        idempotency_key=f"{drafts.SETTLEMENT_KIND}:cancel_adjustment:{adjustment_id}",
        max_attempts=drafts.MAX_ATTEMPTS,
        created_by=drafts.SCHEDULER,
    )


async def on_confirmed(conn: asyncpg.Connection, staff: Staff, row: dict[str, Any]) -> Outcome:
    """The DMC of cancel line ``row`` (``booking.supplier_cancel_requests``) confirmed its fee (already written)."""
    return await _settle(
        conn, staff, row["cancellation_id"], request_id=row["id"], cause=f"{row['supplier']} confirmed {row['ref']}"
    )


async def on_fee_lowered(conn: asyncpg.Connection, staff: Staff, cancellation_id: str) -> None:
    """A lower fee was approved (its row already updated): only a cancellation adjusted before needs a check."""
    if await conn.fetch(ROWS_SQL, cancellation_id):
        await _settle(conn, staff, cancellation_id, request_id=None, cause="a lower fee was approved")


def _amount(value: dict[str, str]) -> str:
    return f"{value['amount']} {value['currency']}"


def text(after: dict[str, Any]) -> str:
    """What happened to the agency's charge, in words ('' when nothing is recorded): the alert and the My work row."""
    parts = []
    if after.get("billed"):
        parts.append(f"Billed to the agency {_amount(after['billed'])}")
    if after.get("credited"):
        parts.append(f"Credited to the agency {_amount(after['credited'])}")
    if after.get("waived"):
        parts.append(f"Not billed {_amount(after['waived'])} (waive limit)")
    if after.get("not_billed"):
        parts.append(f"Not billed {_amount(after['not_billed'])} (above the booking total)")
    if after.get("no_rate"):
        parts.append("Not billed (no exchange rate)")
    return ", ".join(parts)


async def case_view(conn: asyncpg.Connection, staff: Staff, case_id: str) -> dict[str, Any] | None:
    """Staff with ``pricing.read``: what the agency is charged for the cancellation in all, the DMC fees (confirmed,
    else the estimate of the cancel) and AA's net, in the agency's currency; ``complete`` is false (no net) while a DMC
    fee has no figure. None without a cancellation or the permission."""
    k = await conn.fetchrow(BY_CASE_SQL, case_id) if staff.can("pricing.read") else None
    if k is None:
        return None
    parts = await _parts(conn, k)
    rows = await conn.fetch(ROWS_SQL, k["id"])
    currency, fee = _code(k["currency"]), Decimal(k["fee_amount"])
    adjusted = sum((Decimal(r["amount"]) for r in rows), start=ZERO)
    supplier_total = sum((p.now for p in parts), start=ZERO)
    complete = all(p.known for p in parts)
    waived, not_billed = (rows[-1]["waived_amount"], rows[-1]["not_billed_amount"]) if rows else (ZERO, ZERO)
    return {
        "fee": cancellation.money(fee, currency),
        "adjusted": cancellation.money(adjusted, currency),
        "charged": cancellation.money(fee + adjusted, currency),
        "supplier_fees": cancellation.money(supplier_total, currency),
        "aa_net": cancellation.money(fee + adjusted - supplier_total, currency) if complete else None,
        "complete": complete,
        "waived": cancellation.money(Decimal(waived), currency) if waived > 0 else None,
        "not_billed": cancellation.money(Decimal(not_billed), currency) if not_billed > 0 else None,
    }
