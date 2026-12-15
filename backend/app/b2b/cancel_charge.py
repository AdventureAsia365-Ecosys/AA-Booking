"""AA-1416 — what an agency pays when it cancels: its own fee, and the DMCs' fees passed on (tech lead S312, final).

The rule (AA-Booking ADR 0003, Proposed; root ADR 0005a decision 4): when an agency cancels a confirmed booking, every
DMC booking of the case is cancelled at the DMC too, whatever a DMC charges under its contract is charged on to the
agency, and AA never absorbs a supplier fee by design (AA's net on the case is never below zero).

- **The DMC lines** (:func:`compute`): every exposure of the case (:func:`app.b2b.cancel_costs.exposures`: a supplier
  booking asked for or confirmed, or a confirmed supplier request with no booking yet) and its fee by the contract
  tiers on the cancel day (:func:`app.b2b.cancel_costs.supplier_fee`). Read before the cancel withdraws anything.
- **Passed on** (:func:`passed_on`): each known DMC fee in the agency's currency (the quote's): the same currency as
  is; else through USD (the supplier booking's own rate, else the approved rate in force on the cancel day) and the
  quote's rate; **rounded up** to the currency unit, so rounding never leaves AA a cent short. A fee that cannot be
  computed (no net, no tiers on the contract, no rate) passes nothing and is a contract gap (below).
- **The agency's fee** (:func:`apply_rule`), by the Pricing > Policy parameter ``b2b_cancel_fee_rule`` (read only when
  a DMC fee is passed on; there is no default in code): ``max_policy_or_supplier`` = the higher of the agency's own
  fee (its cancellation schedule, :mod:`app.b2b.cancellation`) and the DMC fees passed on; ``supplier_plus_policy`` =
  the DMC fees plus the agency's own fee (AA's fee). Never above what is left of the booking's total (the
  ``b2b_cancellations`` CHECK: fee + refundable = total).
- **Contract mismatch** (:attr:`Charge.mismatch`): a DMC fee that could not be computed, or DMC fees above what the
  agency's total can carry. That is never an accepted AA cost: :mod:`app.b2b.cancel_mismatch` alerts the business owner
  and the tech lead to fix the terms.

**After the cancel** (AA-1426): a DMC that confirms another fee moves the agency's charge by the same rule
(:mod:`app.b2b.cancel_adjust`); the rule read here is stored on the cancellation (``fee_rule``, bk-099).

The agency sees only its fee (``booking.b2b.v1`` ``CancellationResult``): never a supplier name, net or fee (DM-6.11,
the FIT middle layer). Pure parts (:func:`apply_rule`, :func:`passed_on`) are unit tested without a database.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import ROUND_CEILING, Decimal

import asyncpg

from app.b2b import cancel_costs, cancellation
from app.b2b.errors import B2BError
from app.pricing import engine, policy_params_cancel, policy_values, repository

RULE_KEY = policy_params_cancel.CANCEL_FEE_RULE
RULE_MAX, RULE_PLUS = policy_params_cancel.CANCEL_FEE_RULES
BASIS_NO_RATE = "no_rate"  # a fee known in the supplier's currency with no rate into the agency's currency
ZERO = Decimal("0")


@dataclass(frozen=True)
class Line:
    """One DMC exposure and the part of its fee charged on to the agency (``None``: unknown, nothing passed)."""

    fee: cancel_costs.SupplierFee
    passed_on: Decimal | None

    @property
    def basis(self) -> str:
        if self.fee.fee is not None and self.passed_on is None:
            return BASIS_NO_RATE
        return self.fee.basis


@dataclass(frozen=True)
class Charge:
    """The agency's cancellation fee and how it was made."""

    policy_fee: Decimal  # the agency's own fee (its cancellation schedule)
    supplier_total: Decimal  # the DMC fees passed on, in the agency's currency
    fee: Decimal  # what the agency is charged
    gap: Decimal  # DMC fees the agency's total could not carry (> 0 only when capped at the total)
    currency: str
    rule: str | None = None  # the rule read (None: no DMC fee passed on, the rule was not needed)
    lines: tuple[Line, ...] = ()

    @property
    def unknown(self) -> tuple[Line, ...]:
        """The DMC lines whose fee could not be passed on (no net, no tiers, no rate)."""
        return tuple(x for x in self.lines if x.passed_on is None)

    @property
    def mismatch(self) -> bool:
        """A contract gap: a DMC fee not computable, or more DMC fees than the booking's total."""
        return self.gap > 0 or bool(self.unknown)


def round_up(amount: Decimal, currency: str) -> Decimal:
    """Up to the currency unit (cent; whole VND, JPY, KRW): a fee passed on never leaves AA short by rounding."""
    return amount.quantize(cancellation.unit(currency), rounding=ROUND_CEILING)


def apply_rule(
    rule: str | None, policy_fee: Decimal, supplier_total: Decimal, total: Decimal
) -> tuple[Decimal, Decimal]:
    """(fee, gap) for the agency (pure). No DMC fee passed on: the agency's own fee, whatever the rule."""
    if supplier_total <= 0:
        return min(policy_fee, total), ZERO
    if rule == RULE_MAX:
        wanted = max(policy_fee, supplier_total)
    elif rule == RULE_PLUS:
        wanted = supplier_total + policy_fee
    else:
        raise ValueError(f"unknown cancellation fee rule {rule!r}")
    fee = min(wanted, total)
    return fee, max(supplier_total - fee, ZERO)


def passed_on(
    item: cancel_costs.SupplierFee,
    currency: str,
    quote_rate: Decimal | None,
    rates: dict[str, Decimal],
) -> Decimal | None:
    """One DMC fee by its contract in the agency's ``currency`` (:func:`to_agency`); None when not known (pure)."""
    x = item.exposure
    return to_agency(item.fee, x.currency, x.fx_rate_per_usd, currency, quote_rate, rates)


def to_agency(
    fee: Decimal | None,
    own: str | None,
    own_rate: Decimal | None,
    currency: str,
    quote_rate: Decimal | None,
    rates: dict[str, Decimal],
) -> Decimal | None:
    """A DMC fee in its ``own`` currency as the agency's ``currency`` (rounded up), or None when it cannot be computed
    (pure). ``own_rate``: the supplier booking's rate per USD; ``rates``: the approved rate per USD in force by
    currency; ``quote_rate``: the quote's rate per USD (its currency). AA-1426 converts a confirmed fee the same way."""
    if fee is not None and fee == 0:
        return ZERO  # nothing to pass on, whatever the currency (a requested booking may carry no net or currency)
    if fee is None or not own:
        return None
    if own == currency:
        return round_up(fee, currency)
    if own == engine.BASE_CURRENCY:
        usd = fee
    elif own_rate:
        usd = fee / own_rate
    elif own in rates:
        usd = fee / rates[own]
    else:
        return None
    if currency == engine.BASE_CURRENCY:
        return round_up(usd, currency)
    if not quote_rate:
        return None
    return round_up(usd * quote_rate, currency)


async def _rule(conn: asyncpg.Connection, today: date) -> str:
    try:
        policy = await policy_values.require(conn, today, RULE_KEY)
    except policy_values.PolicyUnavailable:
        raise B2BError("unavailable", f"no approved value of {RULE_KEY} is in force") from None
    return str(policy.get(RULE_KEY))


async def compute(
    conn: asyncpg.Connection,
    *,
    case_id: str,
    quote_id: str,
    currency: str,
    quote_rate: Decimal | None,
    total: Decimal,
    policy_fee: Decimal,
    today: date,
) -> Charge:
    """The agency's fee for cancelling the booking of ``case_id`` on ``today`` (reads only; run before the cancel
    withdraws the requested supplier bookings and requests)."""
    items = [cancel_costs.supplier_fee(x, today) for x in await cancel_costs.exposures(conn, case_id, quote_id)]
    foreign = (None, currency, engine.BASE_CURRENCY)
    wanted = {
        i.exposure.currency
        for i in items
        if i.fee and i.exposure.currency not in foreign and not i.exposure.fx_rate_per_usd
    }
    rates: dict[str, Decimal] = {}
    if wanted:
        found = await repository.fx_rates_in_force(conn, wanted, today)
        rates = {c: Decimal(d.rate.rate_per_usd) for c, d in found.items()}
    lines = tuple(Line(i, passed_on(i, currency, quote_rate, rates)) for i in items)
    supplier_total = sum((x.passed_on for x in lines if x.passed_on is not None), start=ZERO)
    rule = await _rule(conn, today) if supplier_total > 0 else None
    fee, gap = apply_rule(rule, policy_fee, supplier_total, total)
    return Charge(
        policy_fee=policy_fee,
        supplier_total=supplier_total,
        fee=fee,
        gap=gap,
        currency=currency,
        rule=rule,
        lines=lines,
    )
