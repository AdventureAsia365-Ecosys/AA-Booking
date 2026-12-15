"""B2B cancellation fees (AA-974, bk-021; root ADR 0005a decision 4; contract booking.b2b.v1 ``/bookings/{id}/cancel``).

- **Policy** (``booking.cancellation_policies``): the fee AA charges an agency when it cancels a confirmed B2B
  booking, as tiers ``{min_days, fee_pct}``: cancelling ``d`` days before departure costs the ``fee_pct`` of the tier
  with the largest ``min_days <= max(d, 0)`` (:func:`fee_pct_for`), so a cancel on or after the start day takes the
  0-day tier. A policy belongs to a trip plan or, with no plan, is the channel default; rows are append-only and in
  force only once a second person approved them (``policy_approvals``, maker-checker like pricing rules and FX rows).
  In force on a day = the newest approved row of the plan dated on or before it, else the newest approved default.
  Not the supplier-side terms (``supplier_contracts.cancellation_policy`` stays free text).
- **An agency's own policy** (AA-1365, bk-095; business owner question 5 of the S302 gap analysis): a row with
  ``party_tenant_id`` (the agency's tenant, no trip plan) is that agency's own schedule. Resolution: the agency's own
  policy in force, else the plan's, else the default (:data:`IN_FORCE_SQL`; ``Policy.scope`` says which). The supplier
  side (what a cancel costs AA) is :mod:`app.b2b.cancel_costs`.
- **Which policy a booking uses**: the one in force when the hold was confirmed, locked on the hold
  (``b2b_holds.cancellation_policy_id``, :func:`policy_for_lines`): the plan of the booking's first ``tp:`` line, else
  the default. A policy approved after the booking never changes its fee (a hold confirmed before the policy was
  locked resolves it among the rows approved by its confirm; bk-021 backfills the seeded default on older ones).
- **Fee** (:func:`compute`): days before departure = the trip case start date minus the UTC day of the cancel; fee =
  the booking's quoted ``total_b2b_price`` x ``fee_pct`` / 100, half-up to the currency unit (cent; whole VND);
  refundable = total - fee. In the quote currency, never re-converted (R17). A booking on a departure AA cancelled
  (staff status ``cancelled``) costs no fee (proposed default for Ms. Thu). A booking whose hold AA priced again from
  its suppliers' confirmed nets (AA-1359 final quote) cancels under the same policy and fees as any other: there is
  no free-cancel right (tech lead decision S305; ``fee_basis.free_cancel`` of contract 1.18 is deprecated, never
  sent).
- **Cancel** (:func:`cancel_booking`, scope ``book``): ``dry_run`` reads only and returns the same numbers. A real
  cancel, in one transaction under a lock of the hold: one ``b2b_cancellations`` row (append-only), the hold lines
  ``cancelled`` (their seats are no longer sold, so the departure gets them back at once), the B2B trip case
  ``confirmed`` (or ``supplier_confirming`` / ``pre_departure`` once supplier bookings moved it, AA-682 critic B2) →
  ``cancelled`` (bk-005 / bk-026 edges; pending supplier bookings cancelled, requested / confirmed ones notified to
  staff; the status note names the client, reason and fee), the supplier requests only this booking needed
  withdrawn (AA-1383, reason ``booking_cancelled``, :mod:`app.b2b.supplier_request_hold_end`), an amendment still
  waiting for its suppliers withdrawn with its requests (AA-1365, :mod:`app.b2b.booking_amend`), an audit row. A
  repeat returns the stored cancellation (idempotent on the booking); another partner's booking is 404.
- **The DMCs' fees are the agency's** (AA-1416, tech lead S312; AA-Booking ADR 0003): the fee the agency is charged is
  its schedule's fee combined with every DMC's contract fee by the rule ``b2b_cancel_fee_rule``
  (:mod:`app.b2b.cancel_charge`; dry run and real cancel alike), so AA never absorbs a supplier fee by design;
  ``fee_basis.fee_pct`` stays the schedule's %. Every DMC of the case is asked to cancel and its confirmation and fee
  are recorded per line (:mod:`app.b2b.supplier_cancels`); a DMC fee the agency's fee could not carry is a contract
  mismatch alert to fix the terms (:mod:`app.b2b.cancel_mismatch`), never an AA cost. A DMC that confirms another fee
  later moves the charge by adjustment rows (AA-1426, :mod:`app.b2b.cancel_adjust`); the stored fee stays.
- **Staff admin** (``/booking/pricing/cancellation-policies``, ``pricing.read`` / ``pricing.write``; approve and
  reject ``pricing.approve``, AA-1155 T4.1): list with the status (pending, in force, scheduled, superseded), create a
  pending row, approve another person's row.
"""

from __future__ import annotations

import json
import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

import asyncpg

from app import audit
from app.agency_billing import booking_invoices
from app.auth.staff import Staff
from app.b2b import supplier_request_hold_end
from app.b2b.components import PREFIX_PLAN, parse_component
from app.b2b.errors import B2BError
from app.errors import Conflict, Invalid, NotFound
from app.ops import supplier_bookings
from app.pricing import policy as pricing_policy

log = logging.getLogger(__name__)

CHANNEL = "b2b"
MAX_TIERS = 20
MAX_DAYS = 730
HUNDRED = Decimal("100")
PCT_PLACES = Decimal("0.01")
REASONS = ("client_cancelled", "agency_cancelled", "departure_cancelled", "other")
ZERO_DECIMAL_CURRENCIES = frozenset({"VND", "JPY", "KRW"})
# Case statuses of a confirmed B2B booking (AA-682: the supply track moves it on from confirmed).
CANCELLABLE_CASE_STATUSES = frozenset({"confirmed", "supplier_confirming", "pre_departure"})


class TierError(ValueError):
    """A fee schedule that breaks the policy rules; the message is safe to show to staff."""


@dataclass(frozen=True)
class Tier:
    min_days: int
    fee_pct: Decimal


def parse_tiers(raw: Any) -> tuple[Tier, ...]:
    """Validate a fee schedule and return it sorted by ``min_days`` (descending). Rules: 1 to 20 tiers; ``min_days``
    a whole number 0 to 730, unique, one of them 0; ``fee_pct`` 0 to 100 with at most 2 decimals; the fee never rises
    when there are more days left (a later cancel never costs less)."""
    if isinstance(raw, str):
        raw = json.loads(raw, parse_float=Decimal)
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_TIERS:
        raise TierError(f"a fee schedule has 1 to {MAX_TIERS} tiers")
    tiers: list[Tier] = []
    for item in raw:
        if not isinstance(item, dict) or set(item) != {"min_days", "fee_pct"}:
            raise TierError("each tier is {min_days, fee_pct}")
        days, pct = item["min_days"], item["fee_pct"]
        if isinstance(days, bool) or not isinstance(days, int) or not 0 <= days <= MAX_DAYS:
            raise TierError(f"min_days must be a whole number from 0 to {MAX_DAYS}")
        try:
            pct = Decimal(str(pct)) if not isinstance(pct, bool) else None
        except InvalidOperation:
            pct = None
        if pct is None or not pct.is_finite() or not 0 <= pct <= HUNDRED or pct != pct.quantize(PCT_PLACES):
            raise TierError("fee_pct must be a number from 0 to 100 with at most 2 decimals")
        tiers.append(Tier(days, pct.quantize(PCT_PLACES)))
    days_seen = [t.min_days for t in tiers]
    if len(set(days_seen)) != len(days_seen):
        raise TierError("min_days must be unique")
    if 0 not in days_seen:
        raise TierError("a tier with min_days 0 is required (cancels on or after the start day)")
    ordered = sorted(tiers, key=lambda t: t.min_days, reverse=True)
    for earlier, later in zip(ordered, ordered[1:], strict=False):  # earlier = more days left
        if earlier.fee_pct > later.fee_pct:
            raise TierError("the fee must not fall as the departure gets closer")
    return tuple(ordered)


def tiers_json(tiers: Sequence[Tier]) -> str:
    """The JSONB form (numbers, so the bk-021 CHECK can read them)."""
    return json.dumps([{"min_days": t.min_days, "fee_pct": float(t.fee_pct)} for t in tiers])


def tiers_out(tiers: Sequence[Tier]) -> list[dict[str, Any]]:
    return [{"min_days": t.min_days, "fee_pct": format(t.fee_pct, "f")} for t in tiers]


def fee_pct_for(tiers: Sequence[Tier], days_before: int) -> Decimal:
    """The fee % of the tier with the largest ``min_days <= max(days_before, 0)``."""
    days = max(days_before, 0)
    return max((t for t in tiers if t.min_days <= days), key=lambda t: t.min_days).fee_pct


def unit(currency: str) -> Decimal:
    return Decimal("1") if currency in ZERO_DECIMAL_CURRENCIES else PCT_PLACES


@dataclass(frozen=True)
class Fee:
    days_before: int
    fee_pct: Decimal
    fee: Decimal
    refundable: Decimal


def compute_fee(total: Decimal, pct: Decimal, currency: str) -> Decimal:
    """``total`` x ``pct`` / 100 half-up to the currency unit, never above the total."""
    return min((total * pct / HUNDRED).quantize(unit(currency), rounding=ROUND_HALF_UP), total)


def compute(tiers: Sequence[Tier], *, total: Decimal, currency: str, departure: date, today: date) -> Fee:
    days = (departure - today).days
    pct = fee_pct_for(tiers, days)
    fee = compute_fee(total, pct, currency)
    return Fee(days_before=days, fee_pct=pct, fee=fee, refundable=total - fee)


def money(amount: Decimal, currency: str) -> dict[str, str]:
    places = unit(currency)
    return {"amount": format(amount.quantize(places, rounding=ROUND_HALF_UP), "f"), "currency": currency}


# ── Policy in force ──────────────────────────────────────────────────────────

POLICY_COLUMNS = (
    "p.id::text AS id, p.trip_plan_id::text AS trip_plan_id, p.valid_from, p.tiers::text AS tiers,"
    " p.party_tenant_id::text AS party_tenant_id"
)
# AA-1365 (bk-095): the agency's own policy ($5 partner, or $6 its tenant) first, then the plan's, then the default.
IN_FORCE_SQL = f"""
SELECT {POLICY_COLUMNS}
FROM booking.cancellation_policies p
JOIN booking.policy_approvals a ON a.cancellation_policy_id = p.id
WHERE p.channel = $1 AND p.valid_from <= $3 AND ($4::timestamptz IS NULL OR a.approved_at <= $4)
  AND ((p.party_tenant_id IS NULL AND (p.trip_plan_id = $2::uuid OR p.trip_plan_id IS NULL))
       OR p.party_tenant_id = coalesce($6::uuid,
                                       (SELECT bp.tenant_id FROM booking.b2b_partners bp WHERE bp.id = $5::uuid)))
ORDER BY (p.party_tenant_id IS NULL), (p.trip_plan_id IS NULL), p.valid_from DESC, a.approved_at DESC, p.id DESC
LIMIT 1
"""  # noqa: S608 — constant fragment
BY_ID_SQL = f"SELECT {POLICY_COLUMNS} FROM booking.cancellation_policies p WHERE p.id = $1::uuid"  # noqa: S608


SCOPE_AGENCY, SCOPE_TOUR, SCOPE_DEFAULT = "agency", "tour", "default"


@dataclass(frozen=True)
class Policy:
    id: str
    tiers: tuple[Tier, ...]
    scope: str = SCOPE_DEFAULT  # AA-1365: whose schedule it is (agency / tour / default)


def scope_of(row: Any) -> str:
    if row.get("party_tenant_id"):
        return SCOPE_AGENCY
    return SCOPE_TOUR if row.get("trip_plan_id") else SCOPE_DEFAULT


def _policy(row: Any) -> Policy:
    return Policy(id=row["id"], tiers=parse_tiers(row["tiers"]), scope=scope_of(dict(row)))


async def policy_in_force(
    conn: asyncpg.Connection,
    plan_id: str | None,
    on: date,
    *,
    approved_by: datetime | None = None,
    partner_id: str | None = None,
    tenant_id: str | None = None,
) -> Policy | None:
    """The agency's own approved policy dated on or before ``on`` (AA-1365: by ``partner_id`` or ``tenant_id``), else
    the newest of the plan, else the newest approved default. With ``approved_by``, only rows approved by then count
    (a booking confirmed then could not have been made under a row approved later, even one dated earlier)."""
    row = await conn.fetchrow(IN_FORCE_SQL, CHANNEL, plan_id, on, approved_by, partner_id, tenant_id)
    return _policy(row) if row is not None else None


def first_plan(lines: Sequence[Any]) -> str | None:
    """The trip plan of the first ``tp:`` line (by line number), the booking's tour."""
    for line in sorted(lines, key=lambda r: r.get("line_no") or 0):
        try:
            prefix, ident = parse_component(line.get("component_id") or "")
        except ValueError:
            continue
        if prefix == PREFIX_PLAN:
            return ident
    return None


async def policy_for_lines(
    conn: asyncpg.Connection,
    lines: Sequence[Any],
    on: date,
    *,
    approved_by: datetime | None = None,
    partner_id: str | None = None,
) -> Policy | None:
    """The policy a booking of these quote lines is cancelled under, as in force on ``on`` (the confirm day); with
    ``partner_id`` the agency's own policy first (AA-1365)."""
    return await policy_in_force(conn, first_plan(lines), on, approved_by=approved_by, partner_id=partner_id)


# AA-1037 G1 (booking.b2b.v1 1.3): the policy a quote or hold answer shows. ``in_force_today`` = the policy a confirm
# today would lock (a later confirm locks the one in force on its own day); ``locked`` = the policy locked on a
# confirmed hold, the one its cancel charges by.
BASIS_TODAY = "in_force_today"
BASIS_LOCKED = "locked"


def policy_out(policy: Policy | None, *, basis: str) -> dict[str, Any] | None:
    """The contract ``CancellationPolicy``: id, basis and the tiers (``min_days`` descending, ``fee_pct`` text)."""
    if policy is None:
        return None
    return {"policy_id": policy.id, "basis": basis, "tiers": tiers_out(policy.tiers)}


async def policy_of_booking(
    conn: asyncpg.Connection, *, policy_id: str | None, quote_id: str, confirmed_at: datetime | None
) -> Policy | None:
    """The policy a confirmed booking is cancelled under: the one locked on its hold, else (a hold confirmed before
    the policy was locked) the one in force at the confirm among the rows approved by then."""
    if policy_id:
        row = await conn.fetchrow(BY_ID_SQL, policy_id)
        if row is not None:
            return _policy(row)
    at = confirmed_at or datetime.now(UTC)
    return await policy_for_lines(
        conn, await conn.fetch(QUOTE_LINES_SQL, quote_id), at.astimezone(UTC).date(), approved_by=at
    )


# ── Cancel (POST /booking/b2b/v1/bookings/{id}/cancel) ───────────────────────

BOOKING_SQL = """
SELECT h.id::text AS hold_id, h.quote_id::text AS quote_id, h.status AS hold_status, h.confirmed_at,
       h.cancellation_policy_id::text AS cancellation_policy_id, c.id::text AS trip_case_id, c.code, c.status,
       c.start_date
FROM booking.b2b_holds h
JOIN booking.trip_cases c ON c.id = h.trip_case_id
WHERE h.trip_case_id = $1::uuid AND h.partner_id = $2::uuid
"""
STORED_SQL = """
SELECT policy_id::text AS policy_id, days_before_departure, fee_pct, currency::text AS currency, fee_amount,
       refundable_amount, cancelled_at
FROM booking.b2b_cancellations WHERE hold_id = $1::uuid
"""
# A departure of the booking that AA cancelled (staff status 'cancelled'): the agency pays no fee.
AA_CANCELLED_SQL = """
SELECT EXISTS (
    SELECT 1 FROM booking.b2b_hold_lines l JOIN booking.departures d ON d.id = l.departure_id
    WHERE l.hold_id = $1::uuid AND d.status = 'cancelled'
)
"""
QUOTE_SQL = (
    "SELECT total_b2b_price, currency::text AS currency, fx_rate_per_usd FROM booking.b2b_quotes WHERE id = $1::uuid"
)
QUOTE_LINES_SQL = "SELECT line_no, component_id FROM booking.b2b_quote_lines WHERE quote_id = $1::uuid"
INSERT_SQL = """
INSERT INTO booking.b2b_cancellations
    (hold_id, trip_case_id, partner_id, m2m_client_id, policy_id, reason_code, idempotency_key, departure_date,
     days_before_departure, fee_pct, currency, total_b2b_price, fee_amount, refundable_amount, cancelled_at,
     entered_via, entered_by, fee_rule)
VALUES ($1::uuid, $2::uuid, $3::uuid, $4, $5::uuid, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15, $16, $17, $18)
RETURNING id::text
"""


def _result(
    booking_id: str,
    *,
    dry_run: bool,
    policy_id: str,
    fee: Fee,
    currency: str,
    cancelled_at: datetime | None,
) -> dict[str, Any]:
    return {
        "booking_id": booking_id,
        "dry_run": dry_run,
        "fee": money(fee.fee, currency),
        "refundable_b2b_amount": money(fee.refundable, currency),
        "fee_basis": {
            "policy_id": policy_id,
            "days_before_departure": fee.days_before,
            "fee_pct": format(fee.fee_pct.quantize(PCT_PLACES), "f"),
        },
        "cancelled_at": cancelled_at.isoformat() if cancelled_at is not None else None,
    }


def _stored(booking_id: str, row: Any) -> dict[str, Any]:
    fee = Fee(
        days_before=int(row["days_before_departure"]),
        fee_pct=Decimal(row["fee_pct"]),
        fee=Decimal(row["fee_amount"]),
        refundable=Decimal(row["refundable_amount"]),
    )
    currency = row["currency"].strip()
    return _result(
        booking_id,
        dry_run=False,
        policy_id=row["policy_id"],
        fee=fee,
        currency=currency,
        cancelled_at=row["cancelled_at"],
    )


async def _booking_policy(conn: asyncpg.Connection, booking: Any) -> Policy:
    # No locked policy (confirmed by the AA-973 code after bk-021 was applied; bk-021 backfills the older ones): the
    # one in force at the confirm, counting only rows approved by then, so a row approved later (even backdated)
    # never re-prices the booking.
    found = await policy_of_booking(
        conn,
        policy_id=booking["cancellation_policy_id"],
        quote_id=booking["quote_id"],
        confirmed_at=booking["confirmed_at"],
    )
    if found is None:
        raise B2BError("unavailable", "no cancellation policy is in force for this booking")
    return found


async def cancel_booking(
    pool: asyncpg.Pool,
    *,
    partner_id: str,
    client_id: str,
    booking_id: str,
    reason_code: str,
    dry_run: bool,
    idempotency_key: str,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Cancel (or preview the cancel of) a confirmed B2B booking; the contract ``CancellationResult``."""
    if reason_code not in REASONS:
        raise B2BError("invalid", f"reason_code must be one of {', '.join(REASONS)}")
    try:
        ident = str(uuid.UUID(booking_id))
    except ValueError:
        raise B2BError("not_found", "booking not found") from None
    now = now or datetime.now(UTC)
    async with pool.acquire() as conn, conn.transaction():
        result = await cancel_in(
            conn,
            partner_id=partner_id,
            client_id=client_id,
            booking_id=ident,
            reason_code=reason_code,
            dry_run=dry_run,
            idempotency_key=idempotency_key,
            now=now,
        )
    if not dry_run:
        log.info("b2b_booking_cancelled booking=%s partner=%s fee_pct=%s", ident, partner_id, result["fee_basis"])
    return result


async def _charged(
    conn: asyncpg.Connection, booking: Any, quote: Any, fee: Fee, *, total: Decimal, currency: str, now: datetime
) -> tuple[Fee, Any]:
    """The fee the agency is charged and the :class:`app.b2b.cancel_charge.Charge` behind it (None on a departure AA
    cancelled: no fee, whatever reason_code the agency sends). AA-1416: the DMCs' contract fees are passed on to the
    agency by the rule of ``b2b_cancel_fee_rule``."""
    from app.b2b import cancel_charge  # noqa: PLC0415 — cancel_charge reads cancel_costs, which reads this module

    if await conn.fetchval(AA_CANCELLED_SQL, booking["hold_id"]):
        zero = Decimal("0")
        return Fee(days_before=fee.days_before, fee_pct=zero, fee=zero, refundable=fee.fee + fee.refundable), None
    rate = quote.get("fx_rate_per_usd")
    charge = await cancel_charge.compute(
        conn,
        case_id=booking["trip_case_id"],
        quote_id=booking["quote_id"],
        currency=currency,
        quote_rate=None if rate is None else Decimal(rate),
        total=total,
        policy_fee=fee.fee,
        today=now.astimezone(UTC).date(),
    )
    return Fee(days_before=fee.days_before, fee_pct=fee.fee_pct, fee=charge.fee, refundable=total - charge.fee), charge


def _status_note(head: str, fee: Fee, currency: str, passed: Any) -> str:
    """The case status note of the cancel; with DMC fees passed on (AA-1416) it names the schedule fee and them."""
    if passed is None:
        return f"{head}; fee {fee.fee_pct}% = {fee.fee} {currency}"
    return (
        f"{head}; fee {fee.fee} {currency} (schedule {fee.fee_pct}% = {passed.policy_fee}, supplier fees passed on"
        f" {passed.supplier_total})"
    )


# AA-1075 (bk-14): the removed seats of partial cancellations (app.b2b.reductions) leave the total a later cancel
# charges by.
REDUCED_SQL = "SELECT coalesce(sum(removed_amount), 0) FROM booking.b2b_line_reductions WHERE hold_id = $1::uuid"


async def cancel_in(
    conn: asyncpg.Connection,
    *,
    partner_id: str,
    client_id: str,
    booking_id: str,
    reason_code: str,
    dry_run: bool,
    idempotency_key: str,
    now: datetime,
    entered_by: str | None = None,
    charge_out: list[Any] | None = None,
) -> dict[str, Any]:
    """:func:`cancel_booking` inside the caller's transaction. ``entered_by`` (AA-1075, bk-14): AA staff cancel for
    the agency (an e-mailed request); the row says ``entered_via = 'staff'`` and the audit names the staff member.
    ``charge_out`` (AA-1416, staff only): receives the :class:`app.b2b.cancel_charge.Charge` behind the fee (none on
    a departure AA cancelled), for the staff dry run's AA view; never part of the agency's answer."""

    ident = booking_id
    booking = await conn.fetchrow(BOOKING_SQL + ("" if dry_run else " FOR UPDATE OF h"), ident, partner_id)
    if booking is None:
        raise B2BError("not_found", "booking not found")
    stored = await conn.fetchrow(STORED_SQL, booking["hold_id"])
    if stored is not None:
        return _stored(ident, stored)
    # AA-682 (critic B2): once supplier bookings move the case along the supply track it is still the same
    # confirmed booking for the agency, so supplier_confirming and pre_departure cancel too.
    if booking["hold_status"] != "confirmed" or booking["status"] not in CANCELLABLE_CASE_STATUSES:
        raise B2BError("invalid", f"the booking is {booking['status']}; only a confirmed booking can be cancelled")
    if booking["start_date"] is None:
        raise B2BError("unavailable", "the booking has no departure date")
    quote = await conn.fetchrow(QUOTE_SQL, booking["quote_id"])
    policy = await _booking_policy(conn, booking)
    currency = quote["currency"].strip()
    total = Decimal(quote["total_b2b_price"]) - Decimal(await conn.fetchval(REDUCED_SQL, booking["hold_id"]) or 0)
    fee = compute(
        policy.tiers,
        total=total,
        currency=currency,
        departure=booking["start_date"],
        today=now.astimezone(UTC).date(),
    )
    fee, charge = await _charged(conn, booking, quote, fee, total=total, currency=currency, now=now)
    if charge_out is not None and charge is not None:
        charge_out.append(charge)
    if dry_run:
        return _result(ident, dry_run=True, policy_id=policy.id, fee=fee, currency=currency, cancelled_at=None)
    cancellation_id = await conn.fetchval(
        INSERT_SQL,
        booking["hold_id"],
        ident,
        partner_id,
        client_id,
        policy.id,
        reason_code,
        idempotency_key,
        booking["start_date"],
        fee.days_before,
        fee.fee_pct,
        currency,
        total,
        fee.fee,
        fee.refundable,
        now,
        "staff" if entered_by else "api",
        entered_by,
        None if charge is None else charge.rule,  # AA-1426: a later DMC confirmation recomputes by the same rule
    )
    # AA-1416: a DMC fee the agency's fee could not carry (unknown, or above the booking's total) is a contract
    # mismatch for the business owner and the tech lead to fix the terms (its own savepoint; never stops the cancel).
    from app.b2b import cancel_mismatch, supplier_cancels  # noqa: PLC0415 — both read cancel_charge (this module)

    if charge is not None:
        await cancel_mismatch.record_at_cancel(conn, case_id=ident, case_code=booking["code"], charge=charge)
    await conn.execute(
        "UPDATE booking.b2b_hold_lines SET status = 'cancelled' WHERE hold_id = $1::uuid"
        " AND status IN ('available', 'on_request', 'confirmed')",
        booking["hold_id"],
    )
    actor = entered_by or f"m2m:{client_id}"
    await conn.execute("SELECT set_config('booking.actor', $1, true)", entered_by or "")
    passed = charge is not None and charge.supplier_total > 0
    note = _status_note(f"B2B cancel by {actor} ({reason_code})", fee, currency, charge if passed else None)
    await conn.execute("SELECT set_config('booking.status_note', $1, true)", note[:500])
    await conn.execute("UPDATE booking.trip_cases SET status = 'cancelled' WHERE id = $1::uuid", ident)
    # AA-682: pending supplier bookings are cancelled; requested / confirmed ones raise "cancel with supplier".
    cascade = await supplier_bookings.on_case_cancelled(
        conn, case_id=ident, case_code=booking["code"], cause=f"agency cancel ({reason_code})"
    )
    # AA-1361: the unpaid per-booking deposit / balance / full invoices of the booking are voided (no reminder or
    # credit stop on a cancelled booking); the monthly draft then bills the whole cancellation fee.
    await booking_invoices.release_cancelled(conn, booking["hold_id"])
    # AA-1383 (bk-088): the supplier requests still open (or confirmed) for this booking end with it.
    withdrawn = await supplier_request_hold_end.withdraw_for_hold(
        conn, booking["hold_id"], reason="booking_cancelled", actor_type="staff" if entered_by else "system",
        actor_ref=actor,
    )  # fmt: skip
    # AA-1416: every DMC of the booking is asked to cancel (its request's cancel e-mail, else the desk); its
    # confirmation and fee are recorded per line on the case.
    if charge is not None and cancellation_id:
        await supplier_cancels.open_for_cancel(
            conn, cancellation_id=cancellation_id, case_id=ident, case_code=booking["code"], charge=charge,
            withdrawn=list(withdrawn or []), actor_type="staff" if entered_by else "system", actor_ref=actor,
        )  # fmt: skip
    # AA-1365 (bk-095): an amendment waiting for its suppliers ends with the booking, with its own requests.
    from app.b2b import booking_amend  # noqa: PLC0415 — booking_amend reads quotes, which read this module

    await booking_amend.on_booking_cancelled(
        conn, booking["hold_id"], actor, actor_type="staff" if entered_by else "system"
    )
    await audit.record(
        conn,
        actor_type="staff" if entered_by else "system",
        actor_ref=actor,
        action="b2b_booking.cancelled",
        entity_type="trip_case",
        entity_id=ident,
        before={"status": booking["status"]},
        after={
            "status": "cancelled",
            "hold_id": booking["hold_id"],
            "supplier_bookings": cascade,
            "reason_code": reason_code,
            "policy_id": policy.id,
            "days_before_departure": fee.days_before,
            "fee_pct": fee.fee_pct,
            "fee": fee.fee,
            "currency": currency,
            "idempotency_key": idempotency_key,
        }
        | (
            {
                "fee_rule": charge.rule,
                "policy_fee": charge.policy_fee,
                "supplier_fees_passed_on": charge.supplier_total,
            }
            if passed
            else {}
        ),
        entity_label=booking["code"],
        summary=f"B2B booking {booking['code']} cancelled ({reason_code}), fee {fee.fee} {currency}"
        + (" (entered by AA staff)" if entered_by else ""),
    )
    return _result(ident, dry_run=False, policy_id=policy.id, fee=fee, currency=currency, cancelled_at=now)


# ── Staff admin (/booking/pricing/cancellation-policies) ─────────────────────

MAX_ROWS = pricing_policy.MAX_ROWS
LIST_SQL = f"""
WITH in_force AS (
    SELECT DISTINCT ON (p.channel, p.trip_plan_id, p.party_tenant_id) p.id
    FROM booking.cancellation_policies p
    JOIN booking.policy_approvals ap ON ap.cancellation_policy_id = p.id
    WHERE p.valid_from <= $1
    ORDER BY p.channel, p.trip_plan_id, p.party_tenant_id, p.valid_from DESC, ap.approved_at DESC, p.id DESC
)
SELECT p.id::text AS id, p.channel, p.trip_plan_id::text AS trip_plan_id, tp.source_id, p.valid_from, p.title,
       p.party_tenant_id::text AS party_tenant_id,
       (SELECT bp.agency_name FROM booking.b2b_partners bp WHERE bp.tenant_id = p.party_tenant_id
         ORDER BY bp.created_at LIMIT 1) AS agency_name,
       p.tiers::text AS tiers, p.note, p.created_at, p.created_by, cs.name AS created_by_name,
       a.approved_by, aps.name AS approved_by_name, a.approved_at, {pricing_policy.CLOSURE_COLUMNS},
       {pricing_policy._STATUS.format(day="valid_from")} AS status,
       {pricing_policy.DAY_PASSED.format(day="valid_from")} AS day_passed
FROM booking.cancellation_policies p
LEFT JOIN booking.trip_plans tp ON tp.id = p.trip_plan_id
LEFT JOIN booking.policy_approvals a ON a.cancellation_policy_id = p.id
{pricing_policy.CLOSURE_JOIN.format(column="cancellation_policy_id")}
LEFT JOIN booking.staff_users cs ON cs.cis_user_id = p.created_by
LEFT JOIN booking.staff_users aps ON aps.cis_user_id = a.approved_by
WHERE ($2::text IS NULL OR tp.source_id = $2) AND ($3::uuid IS NULL OR p.id = $3)
  AND ($5::uuid IS NULL OR p.party_tenant_id = $5)
ORDER BY p.valid_from DESC, p.trip_plan_id NULLS FIRST, p.party_tenant_id NULLS FIRST, p.created_at DESC
LIMIT $4
"""  # noqa: S608 — constant fragments only


def _row_out(row: Any, staff: Staff) -> dict[str, Any]:
    return {
        **pricing_policy._common(row, staff),
        **pricing_policy.closable(row, staff),
        "channel": row["channel"],
        "trip_plan_id": row["trip_plan_id"],
        "source_id": row["source_id"],
        "agency_tenant_id": row["party_tenant_id"],
        "agency_name": row["agency_name"],
        "scope": scope_of(dict(row)),
        "valid_from": row["valid_from"],
        "title": row["title"],
        "tiers": tiers_out(parse_tiers(row["tiers"])),
        "note": row["note"],
    }


async def list_policies(
    conn: asyncpg.Connection,
    staff: Staff,
    *,
    today: date,
    source_id: str | None = None,
    limit: int = MAX_ROWS,
    agency_tenant_id: str | None = None,
) -> list[dict[str, Any]]:
    rows = await conn.fetch(LIST_SQL, today, source_id, None, min(limit, MAX_ROWS), agency_tenant_id)
    return [_row_out(r, staff) for r in rows]


async def _by_id(conn: asyncpg.Connection, staff: Staff, policy_id: str, today: date) -> dict[str, Any]:
    row = await conn.fetchrow(LIST_SQL, today, None, policy_id, 1, None)
    if row is None:
        raise NotFound("cancellation_policy_not_found", "no cancellation policy with this id")
    return _row_out(row, staff)


def _label(row: dict[str, Any]) -> str:
    scope = row["source_id"] or (
        f"agency {row['agency_name'] or row['agency_tenant_id']}" if row.get("agency_tenant_id") else "default"
    )
    return f"{scope[:60]} from {row['valid_from']}"


async def create_policy(conn: asyncpg.Connection, staff: Staff, data: dict[str, Any], *, today: date) -> dict[str, Any]:
    """A new pending policy row. ``data``: title, source_id (None = the B2B default), valid_from, tiers, note; AA-1365
    ``agency_tenant_id``: an agency's own policy (agency-wide: never with a ``source_id``)."""
    pricing_policy.check_effective_day(data["valid_from"], today)
    try:
        tiers = parse_tiers(data["tiers"])
    except TierError as exc:
        raise Invalid("invalid_tiers", str(exc)) from None
    plan_id = None
    agency = await _agency_scope(conn, data)
    if data.get("source_id"):
        plan_id = await conn.fetchval(
            "SELECT id::text FROM booking.trip_plans WHERE source_system = 'cis' AND source_id = $1", data["source_id"]
        )
        if plan_id is None:
            raise NotFound("trip_plan_not_found", "save the commercial row of this tour first")
    title = (data.get("title") or "").strip()
    if not title:
        raise Invalid("title_required", "a cancellation policy needs a title")
    note = (data.get("note") or "").strip() or None
    try:
        policy_id = await conn.fetchval(
            "INSERT INTO booking.cancellation_policies (channel, trip_plan_id, valid_from, title, tiers, note,"
            " created_by, party_tenant_id) VALUES ($1, $2::uuid, $3, $4, $5::jsonb, $6, $7, $8::uuid)"
            " RETURNING id::text",
            CHANNEL,
            plan_id,
            data["valid_from"],
            title,
            tiers_json(tiers),
            note,
            staff.cis_user_id,
            agency,
        )
    except asyncpg.UniqueViolationError:
        raise Conflict(
            "cancellation_policy_exists", f"a policy for this scope dated {data['valid_from']} exists; use another date"
        ) from None
    row = await _by_id(conn, staff, policy_id, today)
    await audit.record(
        conn,
        actor_type="staff",
        actor_ref=staff.cis_user_id,
        action="cancellation_policy.created",
        entity_type="cancellation_policy",
        entity_id=policy_id,
        after={k: row[k] for k in ("source_id", "agency_tenant_id", "valid_from", "title", "tiers", "note")},
        entity_label=_label(row),
        summary=f"New cancellation policy {_label(row)}: "
        + ", ".join(f"{t['min_days']}+ d {t['fee_pct']}%" for t in row["tiers"])
        + " (pending approval)",
    )
    return row


async def _agency_scope(conn: asyncpg.Connection, data: dict[str, Any]) -> str | None:
    """AA-1365: the agency tenant of a new policy (None: a tour's or the default), checked against the registry."""
    tenant = data.get("agency_tenant_id")
    if not tenant:
        return None
    if data.get("source_id"):
        raise Invalid("agency_policy_is_agency_wide", "an agency's own policy covers all its tours: leave the tour out")
    found = await conn.fetchval("SELECT tenant_id::text FROM booking.b2b_partners WHERE tenant_id = $1::uuid LIMIT 1",
                                str(tenant))  # fmt: skip
    if found is None:
        raise NotFound("agency_not_found", "no agency with this tenant id")
    return found


async def approve_policy(conn: asyncpg.Connection, staff: Staff, policy_id: str, *, today: date) -> dict[str, Any]:
    await pricing_policy.approve_row(conn, staff, "cancellation_policy", policy_id, today=today)
    row = await _by_id(conn, staff, policy_id, today)
    await audit.record(
        conn,
        actor_type="staff",
        actor_ref=staff.cis_user_id,
        action="cancellation_policy.approved",
        entity_type="cancellation_policy",
        entity_id=policy_id,
        before={"status": "pending"},
        after={"status": row["status"], "created_by": (row["created_by"] or {}).get("id")},
        entity_label=_label(row),
        summary=f"Approved cancellation policy {_label(row)} ({row['status'].replace('_', ' ')})",
    )
    return row


async def close_policy(
    conn: asyncpg.Connection, staff: Staff, policy_id: str, *, event: str, reason: str | None, today: date
) -> dict[str, Any]:
    """S280 (bk-058): reject (a second person, with a reason) or withdraw (its maker) a pending cancellation policy."""
    await pricing_policy.close_row(conn, staff, "cancellation_policy", policy_id, event=event, reason=reason)
    row = await _by_id(conn, staff, policy_id, today)
    await pricing_policy.record_close(conn, staff, "cancellation_policy", policy_id, row, _label(row))
    return row
