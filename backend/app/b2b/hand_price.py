"""Hand price versions as the agency price (AA-1189 slice D3; S295 pricing decision D3, option A; contract
``booking.b2b.v1`` 1.9 ``price_version_id`` / ``provisional``; root ADR 0005b step 6 for these tours).

- **Which tours.** A trip plan **without a component cost basis** (no ``booking.trip_plan_components`` row) that has
  at least one published price list version (``published`` or ``superseded``, :mod:`app.catalog.price_versions`).
  Such a tour could not be quoted before (422 "no bookable components"); now its published ``b2b`` price is the
  agency price in the version's window. A tour **with** components keeps its live price from the components and the
  supplier rates (its hand versions are compared to that cost on the version's diff:
  :mod:`app.catalog.version_margin`). A tour with neither keeps the 422.
- **Which row.** The ``b2b`` rows of the effective matrix ``booking.trip_plan_prices`` that come from a version
  (``version_id`` set): the matrix holds each version's rows cut to the dates the overlap rule gives it today (root
  ADR 0005b d2, :mod:`app.catalog.version_matrix`) and where the plan's season calendar changes season, so the quote,
  the tariff, the RRP and the from price read the same rows. For a line: the row whose dates hold its service date and
  whose pax band holds its party (adults + children), or (AA-1355, S308) the smallest band's when the party is below
  every band of that date; in the quote currency first, then USD, then any other currency
  (converted to USD at the plain rate, then to the quote currency with the FX buffer, like every sell price). None:
  409 ``price_not_published`` naming every such line (contract 1.9, ``Problem.line_refs``; no partial quote).
- **The price** (:func:`sell`): adults x ``amount`` + children x ``child_amount`` (else the b2b rule's ``child_pct`` of
  ``amount``, else ``amount``) + travellers in a single room x ``single_supplement_amount`` (the rooms asked; without
  rooms one single when the party is odd: a hand row is the twin share it is entered as, contract 1.12) + infants x
  ``infant_amount`` (else the rule's ``infant_flat_usd`` sold at the rule). The quote then takes the agency discount
  (tier or rate card) and a departure price adjustment off / onto it and rounds the line up, exactly like a line priced
  from its components (:func:`app.b2b.quotes.price_line`). No peak uplift (the row is the season's price) and no
  early-booking discount (that is margin points; a hand price has no margin to cut).
- **Provisional.** A row of a ``provisional`` version (``source = 'provisional'``) gives ``provisional = true`` and
  the line is never ``available`` (on request; AA confirms it by hand). The overlap rule already prefers a
  non-provisional version on a date.
- **Quotable** (AA-1256, :data:`QUOTABLE_CONDITION`): such a plan is ready to sell once it is ``sellable``: the price
  workbench shows ``make_sellable`` / ``done`` for it (not "add components"), and the bulk Make sellable and the
  workbook's Sellable column accept it like a plan with components.
- **Never shown to an agency:** a net, a margin, a maker or a checker. The stored line keeps ``price_version_id``; its
  ``net_cost_usd`` is the row's net when the row has one, else 0 (no supplier cost on file).
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING

import asyncpg

from app.b2b import party_note
from app.b2b.components import KIND_PLAN, LineAsk, LineCost
from app.b2b.errors import B2BError
from app.pricing import engine

if TYPE_CHECKING:
    from app.b2b.quotes import PriceBasis

PLANS_SQL = """
SELECT p.id::text AS plan_id, p.sellable
FROM booking.trip_plans p
WHERE p.id = ANY($1::uuid[])
  AND NOT EXISTS (SELECT 1 FROM booking.trip_plan_components c WHERE c.trip_plan_id = p.id)
  AND EXISTS (SELECT 1 FROM booking.price_list_versions v
               WHERE v.trip_plan_id = p.id AND v.status IN ('published', 'superseded'))
"""
# AA-1256: the plans an agency quote prices from their published versions on a day: no component (else the
# components price it) and a b2b row of a published (or superseded) version still valid on that day, the rows
# :func:`resolve` reads. A SQL condition on ``p`` (``booking.trip_plans``) and the day placeholder ``{day}``, so the
# price workbench (next step, bulk Make sellable) and the workbook's Sellable column ask exactly this, in the query
# they already run.
QUOTABLE_CONDITION = """(NOT EXISTS (SELECT 1 FROM booking.trip_plan_components c WHERE c.trip_plan_id = p.id)
  AND EXISTS (SELECT 1 FROM booking.trip_plan_prices r JOIN booking.price_list_versions v ON v.id = r.version_id
              WHERE r.trip_plan_id = p.id AND r.channel = 'b2b' AND r.valid_to >= {day}
                AND v.status IN ('published', 'superseded')))"""


def quotable_condition(day_placeholder: str) -> str:
    """:data:`QUOTABLE_CONDITION` with the query's placeholder of the day (``$1``, ``$2``)."""
    return QUOTABLE_CONDITION.format(day=day_placeholder)


ROWS_SQL = """
SELECT r.trip_plan_id::text AS plan_id, r.version_id::text AS version_id, v.source = 'provisional' AS provisional,
       r.valid_from, r.valid_to, r.pax_min, r.pax_max, r.currency::text AS currency, r.amount, r.child_amount,
       r.infant_amount, r.single_supplement_amount, r.net_amount, r.net_currency::text AS net_currency
FROM booking.trip_plan_prices r
JOIN booking.price_list_versions v ON v.id = r.version_id
WHERE r.trip_plan_id = ANY($1::uuid[]) AND r.channel = 'b2b' AND r.valid_to >= $2
"""


@dataclass(frozen=True)
class HandRow:
    """One ``b2b`` row of the effective matrix that a published version wrote (inclusive ``valid_to``)."""

    plan_id: str
    version_id: str
    provisional: bool
    valid_from: date
    valid_to: date
    pax_min: int
    pax_max: int | None
    currency: str
    amount: Decimal
    child_amount: Decimal | None = None
    infant_amount: Decimal | None = None
    single_supplement_amount: Decimal | None = None
    net_amount: Decimal | None = None
    net_currency: str | None = None

    def holds(self, day: date, party: int) -> bool:
        in_band = self.pax_min <= party and (self.pax_max is None or party <= self.pax_max)
        return self.valid_from <= day <= self.valid_to and in_band


def row_of(r: asyncpg.Record) -> HandRow:
    return HandRow(
        plan_id=r["plan_id"],
        version_id=r["version_id"],
        provisional=bool(r["provisional"]),
        valid_from=r["valid_from"],
        valid_to=r["valid_to"],
        pax_min=int(r["pax_min"]),
        pax_max=None if r["pax_max"] is None else int(r["pax_max"]),
        currency=str(r["currency"]).strip(),
        amount=r["amount"],
        child_amount=r["child_amount"],
        infant_amount=r["infant_amount"],
        single_supplement_amount=r["single_supplement_amount"],
        net_amount=r["net_amount"],
        net_currency=(r["net_currency"] or "").strip() or None,
    )


def pick(rows: Iterable[HandRow], day: date, party: int, currency: str) -> HandRow | None:
    """The row that prices ``party`` travellers on ``day``: the quote currency first, then USD, then the others in
    code order. AA-1355 (S308): a party below every row of the day (one traveller on a version priced from 2) takes
    the rows of the smallest band, noted by :func:`line_cost` (a gap between bands or a party above the largest band
    still finds nothing)."""
    dated = [r for r in rows if r.valid_from <= day <= r.valid_to]
    found = [r for r in dated if r.holds(day, party)]
    if not found and dated and party < (lowest := min(r.pax_min for r in dated)):
        found = [r for r in dated if r.pax_min == lowest]
    found.sort(key=lambda r: (r.currency != currency, r.currency != engine.BASE_CURRENCY, r.currency, r.valid_from))
    return found[0] if found else None


def line_cost(row: HandRow, ask: LineAsk) -> LineCost:
    """The cost of a line priced from a version: no components (no supply asks); AA-1355 notes a row whose band
    starts above the party (:mod:`app.b2b.party_note`)."""
    note = party_note.add(None, row.pax_min if row.pax_min > ask.party else None, party_note.PRICE_VERSION)
    return LineCost(kind=KIND_PLAN, party=note)


async def hand_plans(conn: asyncpg.Connection, plan_ids: Iterable[str]) -> dict[str, bool]:
    """``{plan id: sellable}`` of the plans among ``plan_ids`` priced from their published versions (no component, a
    published version). A plan staff marked not for sale is listed with False: the quote refuses its line exactly
    like a component plan's (:func:`require_sellable`), the tariff leaves it out."""
    ids = sorted(set(plan_ids))
    if not ids:
        return {}
    return {r["plan_id"]: bool(r["sellable"]) for r in await conn.fetch(PLANS_SQL, ids)}


# AA-1446: the plans among a list that a published (or superseded) version still prices on or after a day (a b2b row of
# the effective matrix ending that day or later); a hand-priced plan outside it waits for new prices.
STILL_PRICED_SQL = """
SELECT DISTINCT r.trip_plan_id::text AS plan_id
FROM booking.trip_plan_prices r JOIN booking.price_list_versions v ON v.id = r.version_id
WHERE r.trip_plan_id = ANY($1::uuid[]) AND r.channel = 'b2b' AND r.valid_to >= $2
  AND v.status IN ('published', 'superseded')
"""


async def awaiting_prices(conn: asyncpg.Connection, plans: dict[str, bool], day: date) -> set[str]:
    """AA-1446: the sellable hand-priced plans of ``plans`` (:func:`hand_plans`) whose published prices have all ended
    before ``day`` and that no later published version prices yet: the agency sees the tour waiting for new prices
    (contract 1.23 ``Product.awaiting_prices``) instead of losing it; its quote stays 409 ``price_not_published``
    until the next version is approved, and a quote already made keeps its price until its own ``valid_until``."""
    ids = sorted(pid for pid, sellable in plans.items() if sellable)
    if not ids:
        return set()
    priced = {r["plan_id"] for r in await conn.fetch(STILL_PRICED_SQL, ids, day)}
    return set(ids) - priced


def require_sellable(asks: Sequence[tuple[LineAsk, str]], plans: dict[str, bool]) -> None:
    """422 ``invalid`` "unknown or unsellable trip plan" for the first line of a hand-priced plan that is not for sale:
    the same refusal :func:`app.b2b.components.price_lines` gives a component plan."""
    for ask, plan in asks:
        if not plans.get(plan, False):
            raise B2BError("invalid", f"line {ask.line_ref}: unknown or unsellable trip plan")


async def rows_for(conn: asyncpg.Connection, plan_ids: Iterable[str], since: date) -> list[HandRow]:
    """The version ``b2b`` rows of the plans still valid on or after ``since``."""
    ids = sorted(set(plan_ids))
    if not ids:
        return []
    return [row_of(r) for r in await conn.fetch(ROWS_SQL, ids, since)]


async def resolve(
    conn: asyncpg.Connection, asks: Sequence[tuple[LineAsk, str]], currency: str, on: date
) -> dict[str, HandRow]:
    """``{line_ref: row}`` for the tour lines ``(ask, plan id)`` of hand-priced plans; B2BError
    ``price_not_published`` (409, ``line_refs``) when a line has no published row for its date and party."""
    if not asks:
        return {}
    rows = await rows_for(conn, {plan for _, plan in asks}, on)
    out: dict[str, HandRow] = {}
    missing: list[str] = []
    for ask, plan in asks:
        row = pick((r for r in rows if r.plan_id == plan), ask.service_date, ask.party, currency)
        if row is None:
            missing.append(ask.line_ref)
        else:
            out[ask.line_ref] = row
    if missing:
        raise B2BError(
            "price_not_published",
            "no published agency price for the date and party of line(s) " + ", ".join(missing[:20]),
            line_refs=missing[:200],
        )
    return out


def singles(ask: LineAsk) -> int:
    """Travellers in a single room: the rooms asked, else one when the party is odd (the quote's default mix)."""
    if ask.rooms:
        return sum(r.count for r in ask.rooms if r.occupancy == "single")
    return ask.party % 2


def _to_quote(amount: Decimal, currency: str, basis: PriceBasis) -> Decimal:
    if currency == basis.currency:
        return amount
    return engine.from_usd(engine.to_usd(amount, currency, basis.rates), basis.rates.get(basis.currency))


def sell(basis: PriceBasis, row: HandRow, pax: tuple[int, int, int], single_rooms: int) -> Decimal:
    """The line's price in the quote currency before the agency discount (see the module doc). Raises
    ``engine.MissingFxRate`` when the row's currency has no rate."""
    adults, children, infants = pax
    rule = basis.rule
    child = row.child_amount
    if child is None:
        child = row.amount * rule.child_pct if rule.child_pct is not None else row.amount
    total = row.amount * adults + child * children + (row.single_supplement_amount or engine.ZERO) * single_rooms
    if row.infant_amount is not None:
        total += row.infant_amount * infants
    price = _to_quote(total, row.currency, basis)
    if row.infant_amount is None and infants and rule.infant_flat_usd:
        infant_usd = engine.sell_price_usd(rule.infant_flat_usd * infants, basis.margin, rule.rule.card_fee_pct)
        price += engine.from_usd(infant_usd, basis.rates.get(basis.currency))
    return price


def net_usd(basis: PriceBasis, row: HandRow, pax: tuple[int, int, int]) -> Decimal:
    """The row's net per person for the adults and children (USD at the plain rate), 0 without a net or a rate."""
    if row.net_amount is None or row.net_currency is None:
        return engine.ZERO
    try:
        return engine.to_usd(row.net_amount * (pax[0] + pax[1]), row.net_currency, basis.rates)
    except engine.PricingError:
        return engine.ZERO
