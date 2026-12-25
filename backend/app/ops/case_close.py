"""Case close and settlement (AA-1364, bk-108; Jira PR-33 step 10 of the B2B flow).

A B2B trip case that is ``completed`` (the day after its end date, :mod:`app.ops.lifecycle`) is **closed** by finance or
an administrator (``trip_case.approve_close``) once its money has moved:

- every supplier bill of the case (bills of the case, or with a line on one of its supplier bookings; cancelled ones
  aside) is ``paid``: a bill still ``received`` or ``approved`` blocks the close (409 ``case_close_blocked``, the open
  bills listed);
- every supplier booking of the case whose cost AA owes is billed, else ``supplier_not_billed`` lists them
  (:data:`UNBILLED_SQL`). Owed: a ``confirmed`` booking (its net), or a ``cancelled`` one with a recorded
  ``supplier_cancel_fee`` (the fee); a zero amount owes nothing, an unknown net (null) still blocks. Billed: a line of
  a bill not cancelled names the booking (the notion of the cost panel, :mod:`app.ops.case_costs`). A bill of the case
  with no line never counts for a booking; it cannot be approved without a line either (bk-030 guard). A booking billed
  in part counts as billed: the amounts are not compared. A departure's shared booking belongs to no case and never
  blocks one: its share is the ``shared_cost`` below;
- the agency is invoiced for the whole booking (a live ``full`` line, or both ``deposit`` and ``balance`` lines, or
  live lines adding up to the booking total as the booking invoices job counts it: the sale less its refunded part)
  and every agency invoice line that bills the case's hold is on a ``paid`` invoice: no line at all blocks with
  ``agency_not_invoiced``, a deposit alone with ``agency_not_fully_invoiced``.

Closing stores one row of ``booking.trip_case_closures`` (final: role ``booking`` has no UPDATE or DELETE, and the
bk-108 guard keeps the case's bills as they were paid) and writes an audit row. The margin is computed from stored
money only, in the case currency:

- ``received`` = the lines (before tax) of the agency's paid invoices that bill the case's hold;
- ``supplier_cost`` = the paid supplier bills of the case, in full (AA never absorbs a supplier fee, AA-1416: there is
  no write-off, a supplier's fee is a cost like any other and the margin shows it); a bill without a trip case (one
  bill may cover bookings of several cases) counts only its lines on this case's supplier bookings;
- ``shared_cost`` = the case's share of departure costs (``booking.v_case_profit.shared_cost_usd``: the billed share
  where the departure cost is billed, else the planned share; the basis records how many shares were of each kind);
- ``margin`` = received - supplier_cost - shared_cost (a loss is stored as it is).

FX: an amount in another currency is brought into the case currency through USD at a rate per USD: a bill's own
snapshot rate (``supplier_bills.fx_rate_per_usd``) when it has one; for the quote's own currency the rate locked on
the quote (``v_case_profit.currency`` / ``fx_rate_per_usd``); for any other currency, the case currency included when it
differs from the quote's, the approved rate in force today (ops time zone; :data:`FX_SQL` of
:mod:`app.pricing.repository`). The quote's rate is never taken as another currency's rate (AA-1364 S321). Each
converted amount is rounded to the cent, then summed. Every currency without a rate blocks the close (``fx_missing``
names them all). The basis (the rate used per currency with its date and source, and every bill and invoice line
counted with its converted amount) is stored with the closure. No threshold or tolerance: amounts are compared exactly.

Reads need ``profit.read`` (admin, finance). Staff only, never in ``booking.b2b.v1``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from zoneinfo import ZoneInfo

import asyncpg

from app import audit
from app.auth.staff import Staff
from app.errors import Conflict, Forbidden, NotFound
from app.ops import lifecycle
from app.ops.supplier_bills import _uuid, jsonable
from app.pricing import repository

CENT = Decimal("0.01")
USD = "USD"
CLOSE_PERMISSION = "trip_case.approve_close"
READ_PERMISSION = "profit.read"

CASE_SQL = """
SELECT tc.id::text AS id, tc.code, tc.status, tc.channel, tc.currency, tc.end_date,
       h.id::text AS hold_id,
       q.total_b2b_price - coalesce((SELECT sum(x.refundable_amount) FROM booking.b2b_line_reductions x
                                      WHERE x.hold_id = h.id), 0) AS billable_total
  FROM booking.trip_cases tc
  LEFT JOIN booking.b2b_holds h ON h.trip_case_id = tc.id AND h.status = 'confirmed'
  LEFT JOIN booking.b2b_quotes q ON q.id = h.quote_id
 WHERE {where} AND tc.deleted_at IS NULL
"""

PROFIT_SQL = """
SELECT currency, fx_rate_per_usd, coalesce(shared_cost_usd, 0) AS shared_cost_usd
  FROM booking.v_case_profit WHERE trip_case_id = $1::uuid
"""

# How many of the case's departure cost shares are billed (else planned): the shared cost is final only when billed.
SHARES_SQL = """
SELECT count(*) FILTER (WHERE share_billed_usd IS NOT NULL)::int AS billed,
       count(*) FILTER (WHERE share_billed_usd IS NULL)::int AS planned
  FROM booking.v_departure_cost_share WHERE trip_case_id = $1::uuid
"""

# A bill of the case counts in full; a bill without a trip case (it may cover bookings of several cases) counts only
# its lines on this case's supplier bookings (``case_amount``, ``counted_by`` = 'lines'). The close locks the rows
# (FOR SHARE): a payout void racing the close waits, then the bk-108 guard refuses it.
BILLS_SQL = """
SELECT b.id::text AS id, b.code, b.status, b.currency::text AS currency, b.amount, b.due_date, b.fx_rate_per_usd,
       b.fx_as_of, s.company_name AS supplier_name,
       CASE WHEN b.trip_case_id = $1::uuid THEN 'bill' ELSE 'lines' END AS counted_by,
       CASE WHEN b.trip_case_id = $1::uuid THEN b.amount
            ELSE (SELECT coalesce(sum(it.amount), 0) FROM booking.supplier_bill_items it
                    JOIN booking.supplier_bookings sb ON sb.id = it.supplier_booking_id
                   WHERE it.bill_id = b.id AND sb.trip_case_id = $1::uuid) END AS case_amount
  FROM booking.supplier_bills b
  JOIN booking.suppliers s ON s.id = b.supplier_id
 WHERE b.status <> 'cancelled'
   AND (b.trip_case_id = $1::uuid
        OR EXISTS (SELECT 1 FROM booking.supplier_bill_items it
                     JOIN booking.supplier_bookings sb ON sb.id = it.supplier_booking_id
                    WHERE it.bill_id = b.id AND sb.trip_case_id = $1::uuid))
 ORDER BY b.code
"""
BILLS_LOCK_SQL = BILLS_SQL.rstrip() + " FOR SHARE OF b\n"

# The supplier bookings of the case AA owes money for and no live bill names. Read after the case row and the bills are
# locked: a confirm, a cancel fee and a new bill line all lock the case row first, so the close sees them or they wait
# for it (and are then refused, app.ops.closed_case).
UNBILLED_SQL = """
SELECT x.id, x.code, x.status, x.supplier_name, x.amount, x.currency
  FROM (SELECT sb.id::text AS id, sb.code, sb.status, s.company_name AS supplier_name,
               CASE WHEN sb.status = 'cancelled' THEN sb.supplier_cancel_fee ELSE sb.net_amount END AS amount,
               CASE WHEN sb.status = 'cancelled' THEN sb.supplier_cancel_fee_currency ELSE sb.net_currency END::text
                   AS currency
          FROM booking.supplier_bookings sb
          JOIN booking.suppliers s ON s.id = sb.supplier_id
         WHERE sb.trip_case_id = $1::uuid
           AND (sb.status = 'confirmed' OR (sb.status = 'cancelled' AND sb.supplier_cancel_fee IS NOT NULL))
           AND NOT EXISTS (SELECT 1 FROM booking.supplier_bill_items it
                             JOIN booking.supplier_bills b ON b.id = it.bill_id
                            WHERE it.supplier_booking_id = sb.id AND b.status <> 'cancelled')) x
 WHERE x.amount IS DISTINCT FROM 0
 ORDER BY x.code
"""

INVOICE_LINES_SQL = """
SELECT i.id::text AS invoice_id, i.number, i.status, i.currency::text AS currency, i.due_date, l.line_no,
       l.line_role, l.amount
  FROM booking.agency_invoice_line l
  JOIN booking.agency_invoice i ON i.id = l.invoice_id
 WHERE l.source_hold_id = $1::uuid AND NOT l.voided AND i.status <> 'void'
 ORDER BY i.created_at, l.line_no
"""

CLOSURE_SQL = """
SELECT c.currency::text AS currency, c.received, c.supplier_cost, c.shared_cost, c.margin, c.fx_basis, c.closed_by,
       c.closed_at, su.name AS closed_by_name
  FROM booking.trip_case_closures c
  LEFT JOIN booking.staff_users su ON su.cis_user_id = c.closed_by
 WHERE c.trip_case_id = $1::uuid
"""

INSERT_SQL = """
INSERT INTO booking.trip_case_closures (trip_case_id, currency, received, supplier_cost, shared_cost, margin, fx_basis,
                                        closed_by)
VALUES ($1::uuid, $2, $3, $4, $5, $6, $7::jsonb, $8)
"""


BLOCKER_KEYS = ("reasons", "open_bills", "unbilled_bookings", "open_invoices", "fx_missing")


class FxMissing(Exception):
    """A currency to convert has no rate per USD."""

    def __init__(self, currencies: set[str]) -> None:
        super().__init__(", ".join(sorted(currencies)))
        self.currencies = currencies


@dataclass
class Rates:
    """Rates per USD by currency: ``{currency: (rate, as_of, source)}``; USD is always 1."""

    known: dict[str, tuple[Decimal, date | None, str]] = field(default_factory=dict)
    used: dict[str, dict[str, Any]] = field(default_factory=dict)
    missing: set[str] = field(default_factory=set)

    def get(self, currency: str, own: tuple[Decimal, date | None, str] | None = None) -> Decimal | None:
        if currency == USD:
            return Decimal(1)
        found = own or self.known.get(currency)
        if found is None:
            self.missing.add(currency)
            return None
        rate, as_of, source = found
        if own is None:
            self.used[currency] = {"rate_per_usd": rate, "as_of": as_of, "source": source}
        return rate


def _wire(value: Any) -> Any:
    """Decimals and dates as strings, so the value travels as JSON (a 409's extra fields, the stored basis)."""
    return json.loads(json.dumps(jsonable(value), default=str))


def convert(amount: Decimal, from_rate: Decimal, to_rate: Decimal) -> Decimal:
    """``amount`` at ``from_rate`` units per USD, in the currency of ``to_rate`` units per USD, to the cent."""
    return (Decimal(amount) / from_rate * to_rate).quantize(CENT, rounding=ROUND_HALF_UP)


FULL_ROLE_SETS = ({"full"}, {"deposit", "balance"})


def fully_invoiced(lines: list[dict[str, Any]], total: Decimal | None) -> bool:
    """Whether the live invoice lines of a booking bill all of it: a ``full`` line, a ``deposit`` and a ``balance``
    line, or lines adding up to the booking ``total`` (a deposit that already covers a reduced sale)."""
    roles = {line["line_role"] for line in lines}
    if any(wanted <= roles for wanted in FULL_ROLE_SETS):
        return True
    return total is not None and sum((Decimal(line["amount"]) for line in lines), Decimal(0)) >= Decimal(total)


def blockers(
    bills: list[dict[str, Any]], lines: list[dict[str, Any]], total: Decimal | None = None
) -> dict[str, list[dict[str, Any]]]:
    """What keeps a case from closing: the supplier bills not paid yet and the agency invoices not paid yet (one entry
    per invoice), plus ``agency_not_invoiced`` when no invoice line bills the booking at all, or
    ``agency_not_fully_invoiced`` when the lines do not bill the whole booking (``total``) yet."""
    open_bills = [
        {
            "id": b["id"],
            "code": b["code"],
            "status": b["status"],
            "supplier_name": b["supplier_name"],
            "currency": b["currency"],
            "amount": b["amount"],
            "due_date": b["due_date"],
        }
        for b in bills
        if b["status"] != "paid"
    ]
    invoices: dict[str, dict[str, Any]] = {}
    for line in lines:
        if line["status"] == "paid":
            continue
        inv = invoices.setdefault(
            line["invoice_id"],
            {
                "id": line["invoice_id"],
                "number": line["number"],
                "status": line["status"],
                "currency": line["currency"],
                "amount": Decimal(0),
                "due_date": line["due_date"],
            },
        )
        inv["amount"] += Decimal(line["amount"])
    return {
        "open_bills": open_bills,
        "open_invoices": list(invoices.values()),
        "not_invoiced": _not_invoiced(lines, total),
    }


def _not_invoiced(lines: list[dict[str, Any]], total: Decimal | None) -> list[dict[str, Any]]:
    if not lines:
        return [{"reason": "agency_not_invoiced"}]
    if fully_invoiced(lines, total):
        return []
    billed = sum((Decimal(line["amount"]) for line in lines), Decimal(0))
    return [{"reason": "agency_not_fully_invoiced", "billed": billed, "total": total}]


Rate = tuple[Decimal, date | None, str]


class Converter:
    """Amounts into the case ``currency`` through USD; the case rate is looked up once, on the first conversion."""

    def __init__(self, currency: str, rates: Rates) -> None:
        self.currency = currency
        self.rates = rates
        self._target: Decimal | None = None

    def target(self) -> Decimal | None:
        if self._target is None:
            self._target = self.rates.get(self.currency)
        return self._target

    def in_case(self, amount: Decimal, cur: str, own: Rate | None = None) -> Decimal | None:
        if cur == self.currency:
            return Decimal(amount).quantize(CENT, rounding=ROUND_HALF_UP)
        src, dst = self.rates.get(cur, own), self.target()
        return None if src is None or dst is None else convert(amount, src, dst)


def _bill_rate(b: dict[str, Any]) -> Rate | None:
    """A bill's own snapshot rate per USD (entered with the bill), if any."""
    if b["fx_rate_per_usd"] is None or b["currency"] == USD:
        return None
    return Decimal(b["fx_rate_per_usd"]), b["fx_as_of"], "bill"


def _count_bills(conv: Converter, bills: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], Decimal]:
    counted, total = [], Decimal(0)
    for b in (x for x in bills if x["status"] == "paid"):
        own = _bill_rate(b) if b["currency"] != conv.currency else None
        value = conv.in_case(Decimal(b["case_amount"]), b["currency"], own)
        counted.append(
            {
                "code": b["code"],
                "currency": b["currency"],
                "bill_amount": b["amount"],
                "counted_by": b["counted_by"],
                "amount": b["case_amount"],
                "rate_per_usd": own[0] if own else None,
                "rate_as_of": own[1] if own else None,
                "amount_in_case_currency": value,
            }
        )
        total += value or 0
    return counted, total


def _count_lines(conv: Converter, lines: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], Decimal]:
    counted, total = [], Decimal(0)
    for line in (x for x in lines if x["status"] == "paid"):
        value = conv.in_case(Decimal(line["amount"]), line["currency"])
        counted.append(
            {
                "invoice": line["number"],
                "line_no": line["line_no"],
                "role": line["line_role"],
                "currency": line["currency"],
                "amount": line["amount"],
                "amount_in_case_currency": value,
            }
        )
        total += value or 0
    return counted, total


def margin_pct(margin: Decimal, received: Decimal) -> Decimal | None:
    """The margin as a percentage of what the agency paid (None when nothing was received)."""
    return (margin / received * 100).quantize(CENT, rounding=ROUND_HALF_UP) if received else None


def settle(
    currency: str,
    locked: dict[str, Rate] | None,
    bills: list[dict[str, Any]],
    lines: list[dict[str, Any]],
    shared_cost_usd: Decimal,
    in_force: dict[str, Rate],
    shares: dict[str, int] | None = None,
) -> dict[str, Any]:
    """The settlement of a case from its paid bills, its paid agency invoice lines and its share of departure costs,
    in ``currency``. ``locked`` holds the rate locked on the quote, keyed by the quote's currency (which may differ from
    ``currency``; None or empty when there is none): it is used for that currency only. ``in_force`` the approved rates
    in force by currency; ``shares`` how many departure cost shares are billed or still planned. Raises
    :class:`FxMissing` naming every currency an amount needs and has no rate for."""
    rates = Rates(known={**in_force, **(locked or {})})
    conv = Converter(currency, rates)
    counted_bills, supplier_cost = _count_bills(conv, bills)
    counted_lines, received = _count_lines(conv, lines)
    shared = conv.in_case(Decimal(shared_cost_usd), USD) if shared_cost_usd else Decimal(0)
    if rates.missing:
        raise FxMissing(rates.missing)
    shared = shared or Decimal(0)
    margin = received - supplier_cost - shared
    basis = {
        "case_currency": currency,
        "rates_per_usd": rates.used,
        "bills": counted_bills,
        "invoice_lines": counted_lines,
        "shared_cost_usd": Decimal(shared_cost_usd or 0),
        "shared_cost_shares": shares or {"billed": 0, "planned": 0},
    }
    return {
        "currency": currency,
        "received": received,
        "supplier_cost": supplier_cost,
        "shared_cost": shared,
        "margin": margin,
        "margin_pct": margin_pct(margin, received),
        "fx_basis": basis,
    }


def _closure_out(row: Any) -> dict[str, Any]:
    out = dict(row)
    basis = out.get("fx_basis")
    out["fx_basis"] = json.loads(basis) if isinstance(basis, str) else basis
    out["margin_pct"] = margin_pct(Decimal(out["margin"]), Decimal(out["received"]))
    out["closed_by"] = {"id": out.pop("closed_by"), "name": out.pop("closed_by_name")}
    return out


async def _case(conn: asyncpg.Connection, ref: str, *, lock: bool = False) -> Any:
    ident = _uuid(ref)
    sql = CASE_SQL.format(where="tc.id = $1::uuid" if ident else "tc.code = $1") + (" FOR UPDATE OF tc" if lock else "")
    row = await conn.fetchrow(sql, ident or (ref or "").strip().upper())
    if row is None:
        raise NotFound("trip_case_not_found", f"trip case {ref} not found")
    return row


async def _today(conn: asyncpg.Connection) -> date:
    tz = await lifecycle.ops_timezone(conn)
    return datetime.now(UTC).astimezone(ZoneInfo(tz)).date()


def _quote_rate(profit: Any) -> dict[str, Rate]:
    """The rate locked on the case's quote, keyed by the quote's currency (``v_case_profit.currency``): the rate of
    that currency only, never of the case currency when the two differ. Empty for a USD quote or without a rate."""
    if profit is None or profit["fx_rate_per_usd"] is None:
        return {}
    cur = (profit["currency"] or "").strip()
    if not cur or cur == USD:
        return {}
    return {cur: (Decimal(profit["fx_rate_per_usd"]), None, "quote")}


def _case_reasons(case: Any, found: dict[str, Any], unbilled: list[dict[str, Any]]) -> list[str]:
    """The reasons to refuse the close, the currency and FX ones aside."""
    not_invoiced = found["not_invoiced"][0]["reason"] if found["not_invoiced"] else ""
    checks = (
        ("not_a_b2b_booking", case["channel"] != "b2b" or not case["hold_id"]),
        ("case_not_completed", case["status"] != "completed"),
        ("supplier_bills_open", found["open_bills"]),
        ("supplier_not_billed", unbilled),
        ("agency_invoices_open", found["open_invoices"]),
        (not_invoiced, not_invoiced and case["hold_id"]),
    )
    return [reason for reason, blocked in checks if blocked]


async def _evaluate(conn: asyncpg.Connection, case: Any, *, lock: bool = False) -> dict[str, Any]:
    """Blockers and, when nothing blocks, the settlement of an open case (``lock``: the bills read FOR SHARE)."""
    bills = [dict(r) for r in await conn.fetch(BILLS_LOCK_SQL if lock else BILLS_SQL, case["id"])]
    unbilled = [dict(r) for r in await conn.fetch(UNBILLED_SQL, case["id"])]
    lines = [dict(r) for r in await conn.fetch(INVOICE_LINES_SQL, case["hold_id"])] if case["hold_id"] else []
    found = blockers(bills, lines, case["billable_total"])
    reasons = _case_reasons(case, found, unbilled)
    profit = await conn.fetchrow(PROFIT_SQL, case["id"])
    currency = (case["currency"] or (profit["currency"] if profit else None) or "").strip() or None
    settlement = None
    missing: list[str] = []
    if currency is None:
        reasons.append("case_currency_missing")
    elif case["hold_id"]:
        locked = _quote_rate(profit)
        wanted = {b["currency"] for b in bills} | {line["currency"] for line in lines} | {currency}
        today = await _today(conn)
        in_force = {
            cur: (dated.rate.rate_per_usd, dated.as_of, "fx_rates")
            for cur, dated in (await repository.fx_rates_in_force(conn, wanted, today)).items()
        }
        shares = dict(await conn.fetchrow(SHARES_SQL, case["id"]))
        try:
            settlement = settle(
                currency, locked, bills, lines, Decimal(profit["shared_cost_usd"] if profit else 0), in_force, shares
            )
        except FxMissing as exc:
            missing = sorted(exc.currencies)
            reasons.append("fx_missing")
    return {
        "reasons": reasons,
        "open_bills": found["open_bills"],
        "unbilled_bookings": unbilled,
        "open_invoices": found["open_invoices"],
        "fx_missing": missing,
        "settlement": settlement,
    }


async def preview(conn: asyncpg.Connection, staff: Staff, ref: str) -> dict[str, Any]:
    """``GET /booking/trip-cases/{ref}/close``: the stored closure of a closed case, else what blocks the close and the
    settlement a close would store now."""
    if not staff.can(READ_PERMISSION):
        raise Forbidden("forbidden", "the case close shows the margin: it needs profit.read")
    case = await _case(conn, ref)
    head = {"trip_case": {"id": case["id"], "code": case["code"], "status": case["status"]}}
    stored = await conn.fetchrow(CLOSURE_SQL, case["id"])
    if stored is not None:
        return jsonable({**head, "closed": True, "closure": _closure_out(stored), "can_close": False, "blockers": None})
    ev = await _evaluate(conn, case)
    return jsonable(
        {
            **head,
            "closed": False,
            "closure": None,
            "can_close": not ev["reasons"] and staff.can(CLOSE_PERMISSION),
            "blockers": {k: ev[k] for k in BLOCKER_KEYS},
            "preview": ev["settlement"],
        }
    )


def _refusal(ev: dict[str, Any]) -> Conflict:
    """409 ``case_close_blocked`` in staff wording, with the open bills, the unbilled bookings and the open
    invoices."""
    parts: list[str] = []
    if ev["open_bills"]:
        n = len(ev["open_bills"])
        codes = ", ".join(b["code"] for b in ev["open_bills"])
        parts.append(f"{n} supplier bill{'s are' if n > 1 else ' is'} not paid yet ({codes})")
    if ev["unbilled_bookings"]:
        n = len(ev["unbilled_bookings"])
        names = ", ".join(f"{b['code']} {b['supplier_name']}" for b in ev["unbilled_bookings"])
        parts.append(f"{n} supplier booking{'s have' if n > 1 else ' has'} no supplier bill yet ({names})")
    if ev["open_invoices"]:
        n = len(ev["open_invoices"])
        names = ", ".join(i["number"] or "draft" for i in ev["open_invoices"])
        parts.append(f"{n} agency invoice{'s are' if n > 1 else ' is'} not paid yet ({names})")
    if "agency_not_invoiced" in ev["reasons"]:
        parts.append("the agency has not been invoiced for this booking")
    if "agency_not_fully_invoiced" in ev["reasons"]:
        parts.append("the agency has not been invoiced for the whole booking yet (the balance is not billed)")
    if ev["fx_missing"]:
        parts.append(f"no approved FX rate for {', '.join(ev['fx_missing'])}")
    if "case_currency_missing" in ev["reasons"]:
        parts.append("the trip has no currency")
    message = "This trip cannot be closed yet: " + "; ".join(parts) + "."
    return Conflict(
        "case_close_blocked",
        message,
        reasons=ev["reasons"],
        open_bills=_wire(ev["open_bills"]),
        unbilled_bookings=_wire(ev["unbilled_bookings"]),
        open_invoices=_wire(ev["open_invoices"]),
        fx_missing=ev["fx_missing"],
    )


async def close(conn: asyncpg.Connection, staff: Staff, ref: str) -> dict[str, Any]:
    """``POST /booking/trip-cases/{ref}/close`` (inside the caller's transaction): lock the case, refuse what is not
    settled, store the closure and its audit row."""
    if not staff.can(CLOSE_PERMISSION):
        raise Forbidden("forbidden", "closing a trip needs trip_case.approve_close (finance or an administrator)")
    case = await _case(conn, ref, lock=True)
    if await conn.fetchval("SELECT 1 FROM booking.trip_case_closures WHERE trip_case_id = $1::uuid", case["id"]):
        raise Conflict("case_already_closed", f"Trip {case['code']} is already closed.")
    if case["channel"] != "b2b" or not case["hold_id"]:
        raise Conflict(
            "not_a_b2b_booking", f"Trip {case['code']} is not a confirmed agency booking: it has nothing to settle."
        )
    if case["status"] != "completed":
        raise Conflict(
            "case_not_completed",
            f"Trip {case['code']} can be closed only once it is completed (it is {case['status'].replace('_', ' ')}).",
            status=case["status"],
        )
    ev = await _evaluate(conn, case, lock=True)
    if ev["reasons"] or ev["settlement"] is None:
        raise _refusal(ev)
    s = ev["settlement"]
    basis = json.dumps(_wire(s["fx_basis"]))
    await conn.execute(
        INSERT_SQL,
        case["id"],
        s["currency"],
        s["received"],
        s["supplier_cost"],
        s["shared_cost"],
        s["margin"],
        basis,
        staff.cis_user_id,
    )
    # No money in the audit row: the case activity feed (trip_case.read: sales, contracting, preview sessions) lists
    # every trip_case audit row; the amounts stay in booking.trip_case_closures, behind profit.read.
    await audit.record(
        conn,
        actor_type="staff",
        actor_ref=staff.cis_user_id,
        action="trip_case.closed",
        entity_type="trip_case",
        entity_id=case["id"],
        after={"closed": True},
        entity_label=case["code"],
        summary=f"Closed {case['code']}",
    )
    return await preview(conn, staff, case["id"])
