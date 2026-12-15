"""What the suppliers charge when an agency cancels a confirmed booking (AA-1365 scope 1; AA-1416).

The agency's schedule fee is :mod:`app.b2b.cancellation` (the policy locked on the hold: the agency's own, else the
tour's, else the B2B default). This module is the supplier side: what each **DMC** charges for the cancel by its
contract. AA-1416 (tech lead S312): those fees are passed on to the agency (:mod:`app.b2b.cancel_charge`), so AA's net
on a cancel is never below zero by design; a gap is a contract mismatch to fix, never an AA cost.

- **What a supplier holds for the booking** (:func:`exposures`): every supplier booking of the trip case that the
  supplier was asked for (``requested``) or confirmed; and, for a supplier with no live supplier booking on the case
  yet (AA confirmed the agency before "Generate"), its confirmed supplier request for the hold's quote (net = its new
  net when it confirmed at one, else the asked items' nets). Pending bookings were never sent: nothing to cancel.
- **The supplier's fee** (:func:`supplier_fee`): the cancellation tiers (``{min_days, fee_pct}``) of the supplier's
  newest published contract in force on the service date (:data:`TIERS_SQL`, the order of
  :mod:`app.supply.newest_contract`), read through ``contract_terms.Terms.fee_pct``: days before = service date - the
  cancel day; fee = net x % half-up to the currency unit, never above the net. A request the supplier never answered
  costs nothing (``not_confirmed``); no net or no tiers on the contract = no figure (``no_net`` / ``no_tiers``: staff
  enter the supplier's fee by hand, as before).
- **AA's net** (:func:`aa_view`): the agency fee in USD (the quote's plain rate, as ``v_case_profit``; the fee
  already carries the DMC fees passed on) less the supplier fees in USD (the booking's confirm-time rate, else the
  approved rate in force on the cancel day): zero or more. Null when a fee is unknown or a rate is missing
  (``complete`` false). ``contract_mismatch``: a DMC fee not passed on (unknown, or above the booking's total), the
  case for fixing the terms. Staff only, ``pricing.read`` (nets): never in ``booking.b2b.v1`` (DM-6.11, the B2B data
  filter).
- **A supplier booking cancelled by staff** (:func:`booking_fee`): when staff give no fee, the contract-tier fee is
  recorded on the cancelled booking (``supplier_cancel_fee``; the profit views count it until a bill is approved);
  staff correct it on the booking when the supplier charges something else. AA-1426: after an agency's cancel it is the
  tier of the agency's cancel day, and it never counts as the supplier's answer (the agency is not billed by it).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

import asyncpg

from app.b2b import cancellation
from app.pricing import engine, repository
from app.supply import contract_terms
from app.supply.newest_contract import NEWEST_CONTRACT_FIRST

log = logging.getLogger(__name__)

USD_PLACES = Decimal("0.01")  # technical-constant: cent precision of a USD figure
BASIS_TIERS, BASIS_NOT_CONFIRMED, BASIS_NO_NET, BASIS_NO_TIERS = "contract_tiers", "not_confirmed", "no_net", "no_tiers"
KNOWN_BASES = (BASIS_TIERS, BASIS_NOT_CONFIRMED)  # AA-1426: the estimate of the cancel is a figure
SOURCE_BOOKING, SOURCE_REQUEST = "supplier_booking", "supplier_request"

# Supplier bookings the supplier was asked for or confirmed.
BOOKINGS_SQL = """
SELECT sb.id::text AS id, sb.code AS ref, sb.status, s.company_name AS supplier, sb.supplier_id::text AS supplier_id,
       coalesce(sb.service_date, tc.start_date) AS service_date, sb.net_amount AS net,
       sb.net_currency::text AS currency, sb.fx_rate_per_usd
FROM booking.supplier_bookings sb
JOIN booking.suppliers s ON s.id = sb.supplier_id
JOIN booking.trip_cases tc ON tc.id = sb.trip_case_id
WHERE sb.trip_case_id = $1::uuid AND sb.status IN ('requested', 'confirmed')
ORDER BY sb.code
"""
# Confirmed supplier requests of the hold's quote whose supplier has no live booking on the case yet.
REQUESTS_SQL = """
SELECT r.id::text AS id, r.code AS ref, r.status, s.company_name AS supplier, r.supplier_id::text AS supplier_id,
       min(i.service_date) AS service_date,
       CASE WHEN r.status = 'confirmed_new_net' THEN r.new_net_amount
            WHEN count(DISTINCT i.net_currency) = 1 AND bool_and(i.net_amount IS NOT NULL) THEN sum(i.net_amount)
       END AS net,
       CASE WHEN r.status = 'confirmed_new_net' THEN r.new_net_currency::text
            WHEN count(DISTINCT i.net_currency) = 1 THEN min(i.net_currency::text) END AS currency,
       NULL::numeric AS fx_rate_per_usd
FROM booking.supplier_requests r
JOIN booking.supplier_request_items i ON i.supplier_request_id = r.id AND i.quote_id = $2::uuid
JOIN booking.suppliers s ON s.id = r.supplier_id
WHERE r.status IN ('confirmed', 'confirmed_new_net')
  AND NOT EXISTS (SELECT 1 FROM booking.supplier_bookings sb
                  WHERE sb.trip_case_id = $1::uuid AND sb.supplier_id = r.supplier_id
                    AND sb.status IN ('pending', 'requested', 'confirmed'))
GROUP BY r.id, s.company_name
ORDER BY r.code
"""
# The cancellation tiers of each (supplier, day): its newest published contract in force that day.
TIERS_SQL = f"""
SELECT x.n, k.contract_id, k.tiers
FROM unnest($1::uuid[], $2::date[]) WITH ORDINALITY AS x(supplier_id, day, n)
LEFT JOIN LATERAL (
    SELECT k.id::text AS contract_id, t.cancellation_tiers::text AS tiers
    FROM booking.supplier_contracts k
    LEFT JOIN booking.supplier_contract_terms t ON t.supplier_contract_id = k.id
    WHERE k.supplier_id = x.supplier_id AND k.status = 'published'
      AND k.valid_from <= x.day AND (k.valid_to IS NULL OR k.valid_to >= x.day)
    ORDER BY {NEWEST_CONTRACT_FIRST}
    LIMIT 1
) k ON true
ORDER BY x.n
"""  # noqa: S608 — constant fragment
QUOTE_SQL = """
SELECT h.quote_id::text AS quote_id, q.currency::text AS currency, q.fx_rate_per_usd
FROM booking.b2b_holds h JOIN booking.b2b_quotes q ON q.id = h.quote_id
WHERE h.trip_case_id = $1::uuid AND h.status = 'confirmed'
"""
POLICY_SCOPE_SQL = """
SELECT trip_plan_id::text AS trip_plan_id, party_tenant_id::text AS party_tenant_id
FROM booking.cancellation_policies WHERE id = $1::uuid
"""
ONE_BOOKING_SQL = BOOKINGS_SQL.replace(
    "WHERE sb.trip_case_id = $1::uuid AND sb.status IN ('requested', 'confirmed')", "WHERE sb.id = $1::uuid"
)


@dataclass(frozen=True)
class Exposure:
    """One thing a supplier holds for the booking: a supplier booking or a confirmed supplier request."""

    source: str
    id: str
    ref: str
    status: str
    supplier: str
    service_date: date | None
    net: Decimal | None
    currency: str | None
    fx_rate_per_usd: Decimal | None = None
    contract_id: str | None = None
    terms: contract_terms.Terms = contract_terms.EMPTY
    supplier_id: str | None = None  # AA-1416: the DMC asked to cancel (booking.supplier_cancel_requests)


@dataclass(frozen=True)
class SupplierFee:
    exposure: Exposure
    basis: str
    days_before: int | None = None
    fee_pct: Decimal | None = None
    fee: Decimal | None = None


def supplier_fee(item: Exposure, today: date) -> SupplierFee:
    """The supplier's cancellation fee for one exposure on ``today`` (pure)."""
    if item.status == "requested":
        return SupplierFee(item, BASIS_NOT_CONFIRMED, fee=Decimal("0"))
    if item.net is None or not item.currency:
        return SupplierFee(item, BASIS_NO_NET)
    days = (item.service_date - today).days if item.service_date else 0
    pct = item.terms.fee_pct(days)
    if pct is None:
        return SupplierFee(item, BASIS_NO_TIERS, days_before=days)
    fee = cancellation.compute_fee(Decimal(item.net), pct, item.currency)
    return SupplierFee(item, BASIS_TIERS, days_before=days, fee_pct=pct, fee=fee)


def _row_exposure(source: str, row: Any) -> Exposure:
    return Exposure(
        source=source,
        id=row["id"],
        ref=row["ref"],
        status="confirmed" if row["status"] == "confirmed_new_net" else row["status"],
        supplier=row["supplier"],
        service_date=row["service_date"],
        net=None if row["net"] is None else Decimal(row["net"]),
        currency=(row["currency"] or "").strip() or None,
        fx_rate_per_usd=None if row["fx_rate_per_usd"] is None else Decimal(row["fx_rate_per_usd"]),
        supplier_id=row["supplier_id"],
    )


async def _with_tiers(conn: asyncpg.Connection, rows: list[tuple[Exposure, str]]) -> list[Exposure]:
    """Attach the contract terms in force on each exposure's service date (``rows``: exposure, supplier id)."""
    if not rows:
        return []
    found = await conn.fetch(TIERS_SQL, [sid for _, sid in rows], [x.service_date or date.min for x, _ in rows])
    out = []
    for (item, _), row in zip(rows, found, strict=True):
        raw = row["tiers"]
        terms = contract_terms.Terms(cancellation_tiers=cancellation.parse_tiers(raw)) if raw else contract_terms.EMPTY
        out.append(Exposure(**{**item.__dict__, "contract_id": row["contract_id"], "terms": terms}))
    return out


async def exposures(conn: asyncpg.Connection, case_id: str, quote_id: str | None) -> list[Exposure]:
    """Everything a supplier holds for the case (supplier bookings first, then confirmed requests without one)."""
    rows = [(_row_exposure(SOURCE_BOOKING, r), r["supplier_id"]) for r in await conn.fetch(BOOKINGS_SQL, case_id)]
    if quote_id:
        rows += [
            (_row_exposure(SOURCE_REQUEST, r), r["supplier_id"])
            for r in await conn.fetch(REQUESTS_SQL, case_id, quote_id)
        ]
    return await _with_tiers(conn, rows)


async def booking_fee(conn: asyncpg.Connection, booking_id: str, today: date) -> SupplierFee | None:
    """The contract-tier fee of one confirmed supplier booking cancelled ``today`` (None: not found or not live)."""
    row = await conn.fetchrow(ONE_BOOKING_SQL, booking_id)
    if row is None or row["status"] not in ("requested", "confirmed"):
        return None
    (item,) = await _with_tiers(conn, [(_row_exposure(SOURCE_BOOKING, row), row["supplier_id"])])
    return supplier_fee(item, today)


def _usd(amount: Decimal, currency: str, own_rate: Decimal | None, rates: dict[str, engine.FxRate]) -> Decimal | None:
    if currency == engine.BASE_CURRENCY:
        return amount
    if own_rate:
        return amount / own_rate
    rate = rates.get(currency)
    return amount / rate.rate_per_usd if rate else None


def _q(value: Decimal | None) -> str | None:
    return None if value is None else format(value.quantize(USD_PLACES, rounding=ROUND_HALF_UP), "f")


def fee_out(item: SupplierFee, usd: Decimal | None) -> dict[str, Any]:
    x = item.exposure
    return {
        "source": x.source,
        "ref": x.ref,
        "supplier": x.supplier,
        "status": x.status,
        "service_date": x.service_date,
        "net": cancellation.money(x.net, x.currency) if x.net is not None and x.currency else None,
        "contract_id": x.contract_id,
        "basis": item.basis,
        "days_before": item.days_before,
        "fee_pct": None if item.fee_pct is None else format(item.fee_pct, "f"),
        "fee": cancellation.money(item.fee, x.currency) if item.fee is not None and x.currency else None,
        "fee_usd": _q(usd),
    }


def summarise(
    agency_fee: Decimal, currency: str, quote_rate: Decimal, fees: list[tuple[SupplierFee, Decimal | None]]
) -> dict[str, Any]:
    """AA's side of a cancel (pure): the agency fee and the supplier fees in USD, and AA's net."""
    agency_usd = agency_fee if currency == engine.BASE_CURRENCY else agency_fee / quote_rate
    known = [usd for item, usd in fees if item.fee is not None]
    complete = all(item.fee is not None and usd is not None for item, usd in fees)
    total = sum((usd for usd in known if usd is not None), start=Decimal("0"))
    net_usd = agency_usd - total if complete else None
    net_local = None
    if net_usd is not None:
        net_local = net_usd if currency == engine.BASE_CURRENCY else net_usd * quote_rate
    return {
        "agency_fee": cancellation.money(agency_fee, currency),
        "agency_fee_usd": _q(agency_usd),
        "supplier_fees": [fee_out(item, usd) for item, usd in fees],
        "supplier_fee_total_usd": _q(total),
        "complete": complete,
        "aa_net_usd": _q(net_usd),
        "aa_net": cancellation.money(net_local, currency) if net_local is not None else None,
        "contract_mismatch": net_usd is None or net_usd < 0,
    }


async def policy_scope(conn: asyncpg.Connection, policy_id: str | None) -> str | None:
    row = await conn.fetchrow(POLICY_SCOPE_SQL, policy_id) if policy_id else None
    return cancellation.scope_of(dict(row)) if row else None


def charge_out(out: dict[str, Any], charge: Any) -> dict[str, Any]:
    """AA-1416: how the agency's fee was made (:class:`app.b2b.cancel_charge.Charge`): the schedule fee, the DMC fees
    passed on, the rule, the gap, and each line's share passed on."""
    if charge is None:
        return {**out, "fee_rule": None, "policy_fee": None, "supplier_fees_passed_on": None, "gap": None}
    passed = {(x.fee.exposure.source, x.fee.exposure.ref): x.passed_on for x in charge.lines}
    for line in out["supplier_fees"]:
        value = passed.get((line["source"], line["ref"]))
        line["passed_on"] = None if value is None else cancellation.money(value, charge.currency)
    return {
        **out,
        "fee_rule": charge.rule,
        "policy_fee": cancellation.money(charge.policy_fee, charge.currency),
        "supplier_fees_passed_on": cancellation.money(charge.supplier_total, charge.currency),
        "gap": cancellation.money(charge.gap, charge.currency) if charge.gap > 0 else None,
        "contract_mismatch": bool(out["contract_mismatch"] or charge.mismatch),
    }


async def aa_view(
    conn: asyncpg.Connection, case_id: str, result: dict[str, Any], today: date, charge: Any = None
) -> dict[str, Any] | None:
    """The staff dry run's AA side for a cancel ``result`` (``cancellation.cancel_in``'s answer) and the ``charge``
    behind its fee (AA-1416); None without a confirmed hold. Read before the cancel writes (a real cancel withdraws
    the requested bookings)."""
    quote = await conn.fetchrow(QUOTE_SQL, case_id)
    if quote is None:
        return None
    currency = quote["currency"].strip()
    items = [supplier_fee(x, today) for x in await exposures(conn, case_id, quote["quote_id"])]
    wanted = {i.exposure.currency for i in items if i.exposure.currency and not i.exposure.fx_rate_per_usd}
    rates = {c: d.rate for c, d in (await repository.fx_rates_in_force(conn, wanted, today)).items()}
    fees = [
        (i, None if i.fee is None else _usd(i.fee, i.exposure.currency or "", i.exposure.fx_rate_per_usd, rates))
        for i in items
    ]
    out = summarise(Decimal(result["fee"]["amount"]), currency, Decimal(quote["fx_rate_per_usd"]), fees)
    out = charge_out(out, charge)
    out["policy_scope"] = await policy_scope(conn, result["fee_basis"]["policy_id"])
    if not out["complete"]:
        log.info("b2b_cancel_aa_view_incomplete case=%s items=%s", case_id, len(items))
    return out
