"""The payment terms of one confirmed agency booking (AA-1361 rework, business owner decision D4c of 04/12/2026: "the
deposit deadline follows the DMC, and AA applies it again to the agency").

The supplier side already states its payment terms per contract (``booking.supplier_contract_terms``, bk-060,
:mod:`app.supply.contract_terms`): a deposit % due ``deposit_due_days`` after the supplier confirms, then the balance
``balance_due_days_before`` the service (or the whole amount on credit after it). The contracts of a booking are those
of the supplier rates that priced its quote: ``b2b_quote_lines.supplier_rate_ids`` and, for a tour line, the rates of
its sold parts (``b2b_quote_line_parts.supplier_rate_ids``). The agency then gets the same rule from AA:

- **deposit %**: the highest deposit % among those contracts;
- **deposit due**: the AA confirmation day (ops time zone) + the fewest ``deposit_due_days`` among them (the earliest
  due day);
- **balance due**: departure - the most ``balance_due_days_before`` among them (the earliest balance date).

Each value records the contract that set it (ties: the lowest contract id, so a rerun picks the same). A contract that
sets nothing (no row, or credit terms only) takes no part: credit after the service is how AA pays the supplier, never
credit AA gives the agency. When no contract sets a value, the **AA default** stays: the deposit % and balance days of
the agency's terms (:func:`app.agency_billing.config.plan_terms`) and the deposit due
``agency_deposit_due_business_days`` business days after the confirmation (Pricing > Policy). A supplier deposit
replaces the agency deposit % (it can be higher or lower): the decision is to follow the DMC.

The result is written on each per-booking invoice (``agency_invoice.terms_basis``, :meth:`Resolved.basis`) and shown to
staff on the invoice and the booking ("DMC terms: <supplier>" or "AA default"). Supplier names and their terms are
commercial: never in the agency contract (booking.b2b.v1).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import asyncpg

from app.agency_billing import config
from app.pricing import policy_params_agency_billing, policy_values

AA_DEFAULT = "AA default"
HUNDRED = Decimal(100)

# The payment terms of every supplier contract whose rates priced the hold's quote (its lines, and the sold parts of
# its tour lines). A contract with no deposit and no balance-before rule takes no part.
CONTRACT_TERMS_SQL = """
WITH rates AS (
    SELECT unnest(ql.supplier_rate_ids) AS rate_id
      FROM booking.b2b_holds sh JOIN booking.b2b_quote_lines ql ON ql.quote_id = sh.quote_id
     WHERE sh.id = $1::uuid
    UNION
    SELECT unnest(qp.supplier_rate_ids)
      FROM booking.b2b_holds sh JOIN booking.b2b_quote_line_parts qp ON qp.quote_id = sh.quote_id
     WHERE sh.id = $1::uuid
)
SELECT c.id::text AS contract_id, c.title, s.company_name AS supplier, t.deposit_pct, t.deposit_due_days,
       t.balance_due_days_before
  FROM booking.supplier_contract_terms t
  JOIN booking.supplier_contracts c ON c.id = t.supplier_contract_id
  JOIN booking.suppliers s ON s.id = c.supplier_id
 WHERE t.supplier_contract_id IN (SELECT r.supplier_contract_id FROM booking.supplier_rates r
                                   WHERE r.id IN (SELECT rate_id FROM rates))
   AND (t.deposit_pct IS NOT NULL OR t.balance_due_days_before IS NOT NULL)
 ORDER BY c.id
"""


@dataclass(frozen=True)
class ContractTerms:
    """The payment terms of one supplier contract (bk-060 units: the deposit in % 0-100, days as whole numbers)."""

    contract_id: str
    supplier: str
    title: str
    deposit_pct: Decimal | None = None
    deposit_due_days: int | None = None
    balance_due_days_before: int | None = None

    def source(self) -> dict[str, str]:
        return {"contract_id": self.contract_id, "supplier": self.supplier, "contract": self.title}


@dataclass(frozen=True)
class Resolved:
    """The terms one booking is billed on, each with the contract that set it (None = the AA default)."""

    deposit_pct: Decimal  # a fraction of the total (0.3 = 30 %), like the agency terms
    deposit_due: date
    balance_days_before_departure: int
    deposit_pct_by: ContractTerms | None = None
    deposit_due_by: ContractTerms | None = None
    balance_by: ContractTerms | None = None

    @property
    def source(self) -> str:
        """``dmc`` (every value from supplier contracts), ``aa_default`` (none) or ``mixed``."""
        set_by = (self.deposit_pct_by, self.deposit_due_by, self.balance_by)
        if all(s is not None for s in set_by):
            return "dmc"
        return "aa_default" if all(s is None for s in set_by) else "mixed"

    def suppliers(self) -> list[str]:
        """The suppliers whose contracts set a value, each once, in a stable order."""
        names = (s.supplier for s in (self.deposit_pct_by, self.deposit_due_by, self.balance_by) if s is not None)
        return sorted(set(names))

    @property
    def label(self) -> str:
        """ "DMC terms: <suppliers>", "AA default", or both parts when mixed (English: logs and exports)."""
        deposit_dmc = self.deposit_pct_by is not None or self.deposit_due_by is not None
        return _label(self.source, self.suppliers(), deposit_dmc=deposit_dmc)

    def apply(self, terms: Mapping[str, Any]) -> dict[str, Any]:
        """The agency terms with the deposit % and balance days of this result (the invoice rules read the rest)."""
        return {
            **terms,
            "deposit_pct": self.deposit_pct,
            "balance_days_before_departure": self.balance_days_before_departure,
        }

    def basis(self, departure: date | None = None) -> dict[str, Any]:
        """The JSON snapshot kept on a per-booking invoice (``agency_invoice.terms_basis``) and shown to staff."""
        balance_due = departure - timedelta(days=self.balance_days_before_departure) if departure else None
        return {
            "source": self.source,
            "label": self.label,
            "deposit_pct": format((self.deposit_pct * HUNDRED).quantize(Decimal("0.01")), "f"),
            "deposit_due_on": self.deposit_due.isoformat(),
            "balance_days_before_departure": self.balance_days_before_departure,
            "balance_due_on": balance_due.isoformat() if balance_due else None,
            "deposit_pct_set_by": self.deposit_pct_by.source() if self.deposit_pct_by else None,
            "deposit_due_set_by": self.deposit_due_by.source() if self.deposit_due_by else None,
            "balance_set_by": self.balance_by.source() if self.balance_by else None,
        }


def _label(source: str, suppliers: list[str], *, deposit_dmc: bool) -> str:
    """The label of :attr:`Resolved.label`; no supplier names = "DMC terms" alone (:func:`without_suppliers`)."""
    if source == "aa_default":
        return AA_DEFAULT
    dmc = f"DMC terms: {', '.join(suppliers)}" if suppliers else "DMC terms"
    if source == "dmc":
        return dmc
    return f"{dmc} (deposit); {AA_DEFAULT} (balance)" if deposit_dmc else f"{AA_DEFAULT} (deposit); {dmc} (balance)"


SET_BY_KEYS = ("deposit_pct_set_by", "deposit_due_set_by", "balance_set_by")


def without_suppliers(basis: Mapping[str, Any]) -> dict[str, Any]:
    """A terms basis (:meth:`Resolved.basis`, ``agency_invoice.terms_basis``) for a reader without ``supply.read``: the
    values and which of them a supplier contract set stay; the supplier names, contract titles and ids (commercial)
    become null and the label says "DMC terms" without names."""
    out = dict(basis)
    for key in SET_BY_KEYS:
        if out.get(key) is not None:
            out[key] = {"contract_id": None, "supplier": None, "contract": None}
    deposit_dmc = out.get("deposit_pct_set_by") is not None or out.get("deposit_due_set_by") is not None
    out["label"] = _label(str(out.get("source")), [], deposit_dmc=deposit_dmc)
    return out


def _pick(contracts: Iterable[ContractTerms], key: Any) -> ContractTerms | None:
    """The contract with the smallest ``key`` (ties: the lowest contract id), among those where it is set."""
    ranked = [(k, c.contract_id, c) for c in contracts if (k := key(c)) is not None]
    return min(ranked, key=lambda x: (x[0], x[1]))[2] if ranked else None


def resolve(
    contracts: Iterable[ContractTerms],
    *,
    confirmed_on: date,
    agency_terms: Mapping[str, Any],
    aa_deposit_due: date,
) -> Resolved:
    """The strictest supplier terms (pure; see the module docstring), the AA default for anything no contract sets.
    ``confirmed_on`` = the AA confirmation day in the ops time zone; ``aa_deposit_due`` = the AA default deposit due
    day (the policy's business days after the confirmation)."""
    rows = list(contracts)
    by_pct = _pick(rows, lambda c: -c.deposit_pct if c.deposit_pct is not None else None)
    by_due = _pick(rows, lambda c: c.deposit_due_days)
    by_balance = _pick(rows, lambda c: -c.balance_due_days_before if c.balance_due_days_before is not None else None)
    pct = Decimal(agency_terms["deposit_pct"])
    if by_pct is not None and by_pct.deposit_pct is not None:
        pct = by_pct.deposit_pct / HUNDRED
    due = aa_deposit_due
    if by_due is not None and by_due.deposit_due_days is not None:
        due = confirmed_on + timedelta(days=by_due.deposit_due_days)
    balance_days = int(agency_terms["balance_days_before_departure"])
    if by_balance is not None and by_balance.balance_due_days_before is not None:
        balance_days = by_balance.balance_due_days_before
    return Resolved(pct, due, balance_days, by_pct, by_due, by_balance)


def contract_terms(row: Mapping[str, Any]) -> ContractTerms:
    return ContractTerms(
        contract_id=row["contract_id"],
        supplier=row["supplier"],
        title=row["title"],
        deposit_pct=None if row["deposit_pct"] is None else Decimal(str(row["deposit_pct"])),
        deposit_due_days=row["deposit_due_days"],
        balance_due_days_before=row["balance_due_days_before"],
    )


async def for_hold(conn: asyncpg.Connection, hold_id: str) -> list[ContractTerms]:
    """The payment terms of the supplier contracts that priced the hold's quote (those that set something)."""
    return [contract_terms(r) for r in await conn.fetch(CONTRACT_TERMS_SQL, hold_id)]


async def aa_default(conn: asyncpg.Connection) -> dict[str, Any] | None:
    """The AA default payment terms an agency booking takes for every value its supplier contracts leave empty
    (AA-1355, S307 finding: the Contracts tab showed "—" for a DMC added by Quick add): the deposit % (0-100, text)
    and balance days before departure of the default agency terms (Agency billing > Settings) and the deposit due
    ``agency_deposit_due_business_days`` (Pricing > Policy). None when there are no default terms; a value without an
    approved policy version is None."""
    terms = await config.terms_for(conn, None)
    if terms is None or terms.get("party_tenant_id") is not None:
        return None
    key = policy_params_agency_billing.DEPOSIT_DUE_BUSINESS_DAYS
    try:
        due = (await policy_values.require(conn, await policy_values.today_utc(conn), key)).integer(key)
    except policy_values.PolicyUnavailable:
        due = None
    pct = terms.get("deposit_pct")
    return {
        "deposit_pct": None if pct is None else format((Decimal(str(pct)) * HUNDRED).normalize(), "f"),
        "deposit_due_business_days": due,
        "balance_days_before_departure": terms.get("balance_days_before_departure"),
    }
