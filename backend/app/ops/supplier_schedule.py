"""The supplier payment schedule of one booking (AA-1362, bk-086; Jira PR-33 pipeline step 6, gap analysis §2.3).

**One set of terms.** The supplier's payment terms are those of its contract (``booking.supplier_contract_terms``,
bk-060, :mod:`app.supply.contract_terms`): a deposit % of the net due ``deposit_due_days`` after the supplier
confirms, then the balance ``balance_due_days_before`` the service, or the whole amount ``credit_days_after`` the
service (credit terms). The former profile terms (``suppliers.payment_terms``, bk-067) were copied into the contracts
by bk-086 and take no new value (:func:`app.suppliers.profile_options.check_profile`).

**Which contract.** For a supplier's bookings of one agency booking (B2B hold): the contracts of that supplier whose
rates priced the hold's quote (``b2b_quote_lines.supplier_rate_ids`` and the sold parts of its tour lines, like the
agency deposit of decision D4c, :mod:`app.agency_billing.booking_terms`); without one (a booking added by hand, a
statement), the supplier's published contracts valid on the first service day. Several contracts: the strictest
value of each field (highest deposit %, fewest deposit days, most balance days, fewest credit days; ties: the lowest
contract id). A balance-before rule wins over credit terms (AA pays sooner).

**The dates** (ops time zone):

- deposit due = the earliest supplier confirmation day of those bookings + ``deposit_due_days`` (none before the
  supplier confirms, none without a deposit term);
- balance due = the first service day - ``balance_due_days_before``, or with credit terms the last service day (the
  check-out for a hotel) + ``credit_days_after``;
- amounts (``pricing.read`` only): the deposit = the net in the booking currency x the deposit %, the balance = the rest
  (one currency only: a mix of currencies gives no amount).

A bill of kind ``deposit`` is due on the deposit due day, ``balance`` and ``full`` on the balance due day (a ``full``
bill of a supplier with a deposit but no balance rule: the deposit due day). :func:`contract_due` fills the due date
of a new bill entered without one; the bill detail (:func:`app.ops.payout_gate.annotate`) and
``GET /booking/supplier-bills/schedule`` show the schedule. Contract titles are commercial: ``supply.read`` only.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import asyncpg

from app.errors import Invalid
from app.ops import lifecycle

CENT = Decimal("0.01")
HUNDRED = Decimal(100)
LIVE = ("pending", "requested", "confirmed")
MAX_BOOKINGS = 200  # technical-constant: one page of bookings (the billable list's limit)

# The bookings asked, with the agency booking (hold) each belongs to and its confirmation day in the ops time zone.
BOOKINGS_SQL = """
SELECT sb.id::text AS id, sb.supplier_id::text AS supplier_id, sb.service_date, sb.nights, sb.net_amount,
       nullif(btrim(sb.net_currency), '') AS net_currency, sb.status,
       (sb.confirmed_at AT TIME ZONE $2)::date AS confirmed_on,
       coalesce(sb.b2b_hold_id, h.id)::text AS hold_id, tc.code AS trip_case_code
  FROM booking.supplier_bookings sb
  LEFT JOIN booking.b2b_holds h ON h.trip_case_id = sb.trip_case_id
  LEFT JOIN booking.trip_cases tc ON tc.id = sb.trip_case_id
 WHERE sb.id = ANY($1::uuid[])
"""
# The terms of the supplier's contracts whose rates priced each hold's quote (its lines and the sold parts).
QUOTE_TERMS_SQL = """
WITH pairs AS (SELECT DISTINCT * FROM unnest($1::uuid[], $2::uuid[]) AS p(hold_id, supplier_id)),
rates AS (
    SELECT p.hold_id, p.supplier_id, unnest(ql.supplier_rate_ids) AS rate_id
      FROM pairs p JOIN booking.b2b_holds h ON h.id = p.hold_id
      JOIN booking.b2b_quote_lines ql ON ql.quote_id = h.quote_id
    UNION
    SELECT p.hold_id, p.supplier_id, unnest(qp.supplier_rate_ids)
      FROM pairs p JOIN booking.b2b_holds h ON h.id = p.hold_id
      JOIN booking.b2b_quote_line_parts qp ON qp.quote_id = h.quote_id
)
SELECT DISTINCT x.hold_id::text AS hold_id, x.supplier_id::text AS supplier_id, c.id::text AS contract_id, c.title,
       t.deposit_pct, t.deposit_due_days, t.balance_due_days_before, t.credit_days_after
  FROM rates x
  JOIN booking.supplier_rates r ON r.id = x.rate_id
  JOIN booking.supplier_contracts c ON c.id = r.supplier_contract_id AND c.supplier_id = x.supplier_id
  JOIN booking.supplier_contract_terms t ON t.supplier_contract_id = c.id
"""
# The supplier's published contracts with terms (the fallback when no quote names a contract).
PUBLISHED_TERMS_SQL = """
SELECT c.supplier_id::text AS supplier_id, c.id::text AS contract_id, c.title, c.valid_from, c.valid_to,
       t.deposit_pct, t.deposit_due_days, t.balance_due_days_before, t.credit_days_after
  FROM booking.supplier_contracts c
  JOIN booking.supplier_contract_terms t ON t.supplier_contract_id = c.id
 WHERE c.supplier_id = ANY($1::uuid[]) AND c.status = 'published'
"""
CASE_BOOKINGS_SQL = """
SELECT sb.id::text FROM booking.supplier_bookings sb JOIN booking.trip_cases tc ON tc.id = sb.trip_case_id
 WHERE sb.supplier_id = $1::uuid AND (tc.id::text = $2 OR tc.code = upper($2)) AND sb.status = ANY($3::text[])
 ORDER BY sb.service_date NULLS LAST, sb.code LIMIT 200
"""


@dataclass(frozen=True)
class ContractTerms:
    contract_id: str
    title: str
    deposit_pct: Decimal | None = None
    deposit_due_days: int | None = None
    balance_due_days_before: int | None = None
    credit_days_after: int | None = None

    def source(self, see_contract: bool) -> dict[str, Any]:
        return {"contract_id": self.contract_id, "contract": self.title} if see_contract else {"contract_id": None}


def contract_terms(row: Mapping[str, Any]) -> ContractTerms:
    pct = row["deposit_pct"]
    return ContractTerms(
        contract_id=row["contract_id"],
        title=row["title"],
        deposit_pct=None if pct is None else Decimal(str(pct)),
        deposit_due_days=row["deposit_due_days"],
        balance_due_days_before=row["balance_due_days_before"],
        credit_days_after=row["credit_days_after"],
    )


@dataclass(frozen=True)
class Booking:
    id: str
    supplier_id: str
    hold_id: str | None
    trip_case_code: str | None
    service_date: date | None
    nights: int | None
    net_amount: Decimal | None
    net_currency: str | None
    confirmed_on: date | None


def booking(row: Mapping[str, Any]) -> Booking:
    net = row["net_amount"]
    return Booking(
        id=row["id"],
        supplier_id=row["supplier_id"],
        hold_id=row["hold_id"],
        trip_case_code=row["trip_case_code"],
        service_date=row["service_date"],
        nights=row["nights"],
        net_amount=None if net is None else Decimal(str(net)),
        net_currency=row["net_currency"],
        confirmed_on=row["confirmed_on"],
    )


def _pick(contracts: Iterable[ContractTerms], key: Any) -> ContractTerms | None:
    ranked = [(k, c.contract_id, c) for c in contracts if (k := key(c)) is not None]
    return min(ranked, key=lambda x: (x[0], x[1]))[2] if ranked else None


@dataclass(frozen=True)
class Schedule:
    """The supplier payment schedule of one supplier's bookings of one agency booking (pure)."""

    supplier_id: str
    hold_id: str | None
    trip_case_code: str | None
    booking_ids: tuple[str, ...]
    currency: str | None
    net_total: Decimal | None
    deposit_pct: Decimal | None = None
    deposit_due: date | None = None
    balance_due: date | None = None
    balance_rule: str | None = None  # before_service | credit_after | None
    set_by: dict[str, ContractTerms | None] = field(default_factory=dict)

    @property
    def deposit_amount(self) -> Decimal | None:
        if self.net_total is None or self.deposit_pct is None:
            return None
        return (self.net_total * self.deposit_pct / HUNDRED).quantize(CENT)

    @property
    def balance_amount(self) -> Decimal | None:
        if self.net_total is None:
            return None
        return self.net_total - (self.deposit_amount or Decimal(0))

    def due_for(self, kind: str) -> date | None:
        """The due day of a bill of ``kind`` under these terms (None when the contract does not set one)."""
        if kind == "deposit":
            return self.deposit_due
        return self.balance_due or (self.deposit_due if kind == "full" else None)

    def out(self, *, see_net: bool, see_contract: bool) -> dict[str, Any]:
        def money(v: Decimal | None) -> str | None:
            return format(v, "f") if see_net and v is not None else None

        return {
            "hold_id": self.hold_id,
            "trip_case_code": self.trip_case_code,
            "supplier_id": self.supplier_id,
            "booking_ids": list(self.booking_ids),
            "currency": self.currency,
            "net_total": money(self.net_total),
            "deposit_pct": None if self.deposit_pct is None else format(self.deposit_pct, "f"),
            "deposit_amount": money(self.deposit_amount),
            "deposit_due": self.deposit_due.isoformat() if self.deposit_due else None,
            "balance_amount": money(self.balance_amount),
            "balance_due": self.balance_due.isoformat() if self.balance_due else None,
            "balance_rule": self.balance_rule,
            "source": "contract" if any(self.set_by.values()) else "none",
            "set_by": {k: (c.source(see_contract) if c else None) for k, c in self.set_by.items()},
        }


def _end(b: Booking) -> date | None:
    if b.service_date is None:
        return None
    return b.service_date + timedelta(days=b.nights or 0)


def build(bookings: list[Booking], contracts: Iterable[ContractTerms]) -> Schedule:
    """The schedule of one supplier's bookings of one hold under ``contracts`` (see the module docstring)."""
    rows = list(contracts)
    pct_by = _pick(rows, lambda c: -c.deposit_pct if c.deposit_pct is not None else None)
    due_by = _pick(rows, lambda c: c.deposit_due_days if c.deposit_pct is not None else None)
    before_by = _pick(rows, lambda c: -c.balance_due_days_before if c.balance_due_days_before is not None else None)
    credit_by = None if before_by else _pick(rows, lambda c: c.credit_days_after)
    services = sorted(d for b in bookings if (d := b.service_date) is not None)
    ends = sorted(d for b in bookings if (d := _end(b)) is not None)
    confirmed = sorted(d for b in bookings if (d := b.confirmed_on) is not None)
    currencies = {b.net_currency for b in bookings if b.net_amount is not None}
    single = len(currencies) == 1 and all(b.net_amount is not None for b in bookings)
    net = sum((b.net_amount or Decimal(0) for b in bookings), Decimal(0)) if single else None
    deposit_due = None
    if due_by is not None and due_by.deposit_due_days is not None and confirmed:
        deposit_due = confirmed[0] + timedelta(days=due_by.deposit_due_days)
    balance_due, rule = None, None
    if before_by is not None and before_by.balance_due_days_before is not None and services:
        balance_due, rule = services[0] - timedelta(days=before_by.balance_due_days_before), "before_service"
    elif credit_by is not None and credit_by.credit_days_after is not None and ends:
        balance_due, rule = ends[-1] + timedelta(days=credit_by.credit_days_after), "credit_after"
    first = bookings[0] if bookings else None
    return Schedule(
        supplier_id=first.supplier_id if first else "",
        hold_id=first.hold_id if first else None,
        trip_case_code=first.trip_case_code if first else None,
        booking_ids=tuple(sorted(b.id for b in bookings)),
        currency=next(iter(currencies)) if single else None,
        net_total=net,
        deposit_pct=pct_by.deposit_pct if pct_by else None,
        deposit_due=deposit_due,
        balance_due=balance_due,
        balance_rule=rule,
        set_by={"deposit_pct": pct_by, "deposit_due": due_by, "balance": before_by or credit_by},
    )


def _valid_on(row: Mapping[str, Any], day: date | None) -> bool:
    if day is None:
        return True
    return row["valid_from"] <= day and (row["valid_to"] is None or day <= row["valid_to"])


async def schedules(conn: asyncpg.Connection, booking_ids: list[str]) -> list[Schedule]:
    """One schedule per (hold, supplier) among ``booking_ids`` (a booking with no hold: one per supplier)."""
    if not booking_ids:
        return []
    tz = await lifecycle.ops_timezone(conn)
    groups: dict[tuple[str | None, str], list[Booking]] = {}
    for row in await conn.fetch(BOOKINGS_SQL, sorted(set(booking_ids)), tz):
        b = booking(row)
        groups.setdefault((b.hold_id, b.supplier_id), []).append(b)
    if not groups:
        return []
    held = [k for k in groups if k[0] is not None]
    by_pair: dict[tuple[str | None, str], list[ContractTerms]] = {}
    if held:
        rows = await conn.fetch(QUOTE_TERMS_SQL, [k[0] for k in held], [k[1] for k in held])
        for r in rows:
            by_pair.setdefault((r["hold_id"], r["supplier_id"]), []).append(contract_terms(r))
    published = await conn.fetch(PUBLISHED_TERMS_SQL, sorted({k[1] for k in groups}))
    out = []
    for key, bookings in sorted(groups.items(), key=lambda kv: (kv[0][0] or "", kv[0][1])):
        first_day = min((b.service_date for b in bookings if b.service_date), default=None)
        contracts = by_pair.get(key) or [
            contract_terms(r) for r in published if r["supplier_id"] == key[1] and _valid_on(r, first_day)
        ]
        out.append(build(bookings, contracts))
    return out


async def contract_due(conn: asyncpg.Connection, booking_ids: list[str], kind: str, issue: date | None) -> date:
    """The due date of a new bill of ``kind`` entered without one: the earliest contract due day of its bookings
    (never before the issue day: a date already passed is due at once); 422 when no contract sets one."""
    days = [d for s in await schedules(conn, booking_ids) if (d := s.due_for(kind)) is not None]
    if not days:
        raise Invalid(
            "due_date_required",
            f"enter the due date: no supplier contract of these bookings sets one for a {kind} bill",
        )
    due = min(days)
    return max(due, issue) if isinstance(issue, date) else due


async def for_request(
    conn: asyncpg.Connection, staff: Any, *, supplier: str, case: str | None, bookings: list[str] | None
) -> dict[str, Any]:
    """``GET /booking/supplier-bills/schedule``: the schedule of a supplier's live bookings of a case, or of the
    bookings named (the lines a bill form picked)."""
    ids = list(bookings or [])[:MAX_BOOKINGS]
    if case:
        ids += [r[0] for r in await conn.fetch(CASE_BOOKINGS_SQL, supplier, case.strip(), list(LIVE))]
    if not ids:
        if not case and not bookings:
            raise Invalid("invalid_filter", "name a trip case or the bookings")
        return {"items": []}
    items = [s for s in await schedules(conn, ids) if s.supplier_id == supplier]
    see_net, see_contract = staff.can("pricing.read"), staff.can("supply.read")
    return {"items": [s.out(see_net=see_net, see_contract=see_contract) for s in items]}
