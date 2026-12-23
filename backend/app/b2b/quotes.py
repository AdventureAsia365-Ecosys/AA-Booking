"""``POST /booking/b2b/v1/quotes``: price lines at the B2B channel rule, lock FX, hash, store (AA-972, bk-019).

- **Currencies** (:data:`QUOTE_CURRENCIES`): the engine's selling currencies plus VND (AA-974, ADR 0005a d3).
- **Rule and FX**: the approved ``b2b`` pricing rule in force on the quote day (UTC) and the approved FX row in force
  that day for the quote currency and every cost currency (``app.pricing.repository``, maker-checker rows only).
  Missing = 503 ``unavailable`` (AA-side data; the CRM shows an indicative price and allows no deposit).
- **Formula**: the AA-810 engine's building blocks (``app.pricing.engine``): every net to USD at the plain rate, sell
  ``= net / (1 - margin - card fee)`` with the rule's margin (plus its peak uplift on a ``tp:`` line whose service
  date is a peak or festive date of the plan's season calendar, AA-1091 bk-055, :mod:`app.pricing.seasons`), then
  to the quote currency x rate x (1 + buffer). One formula for B2C and B2B (memo seam 7): no second engine. The
  per-line step is :func:`price_line` over a :class:`PriceBasis` (:func:`price_basis`), shared with the agency
  tariff (AA-1030 G3, ``app.b2b.tariff``), so a tariff row is exactly what a quote of that party and day charges.
- **Rounding** (:func:`round_line`): each line's ``b2b_price`` is rounded UP to the cent (never lowers the margin),
  a VND line UP to 1,000 VND (AA-974, :data:`LINE_INCREMENTS`); ``total_b2b_price`` is the exact sum of the lines.
  The B2C "total up to 5" rule does not apply: a B2B price is not customer-facing (the agency sets its own price).
- **price_hash** (:func:`price_hash`): SHA-256 of a canonical JSON of the currency, the FX lock, the rule, the rounding
  rule, every line (what was asked + its price) and the total. Not the quote id, time, validity or proposal ref, so
  the same request on the same data gives the same hash, and any price change gives a new one.
- **Availability** (AA-973, ``app.b2b.departures``): per line, ``available`` on a fixed departure with seats that
  auto-confirms, ``on_request`` without a departure or on one that does not auto-confirm, ``sold_out`` when the
  departure is full, cancelled or started. A quote reserves nothing; the hold re-checks under a lock. The line's
  ``departure_id`` is stored and hashed (hash version 2). The seats of the live ``active`` hold of the same
  ``(partner, proposal_ref, proposal_version)`` are not counted (AA-950, :data:`OWN_HOLD_SQL`): one version has one
  hold set, so a new quote for it replaces that hold (the caller releases it before ``POST /holds``, which counts
  every hold under the departure lock); counting it would answer ``sold_out`` for seats the same client holds.
- **Served tours only** (AA-986 L5, root ADR 0015): a ``tp:`` line whose tour is not served (retired, paused or not
  in ``catalog.v_tour``) is 409 ``tour_not_served`` before anything is priced (``app.b2b.served``).
- **Agency tier / rate card** (AA-1030, bk-043, root ADR 0019 b15, ``app.b2b.agency_pricing``): each line's
  ``b2b_price`` is the rule's price less the partner's discount in force on the quote day (the plan's contract rate
  card, else a catalogue card, else the tier's approved discount), then rounded up. The quote stores the tier and its
  discount, each line the discount applied and the card behind it. A line with a discount hashes it
  (``agency_discount``, ``rate_card_id``); a line without one hashes exactly as before, so a standard (0 %) partner's
  hash is unchanged.
- **Cancellation policy** (AA-1037 G1, contract 1.3): the answer carries ``cancellation_policy``, the fee schedule a
  confirm today would lock (``app.b2b.cancellation``: the plan of the first ``tp:`` line, else the B2B default), so
  the agency sees the fees before it books. Not hashed: the policy is locked at confirm, not at the quote; null when
  no approved policy is in force.
- **Departure price adjustment and early booking** (AA-1073 rest, bk-048, :mod:`app.b2b.price_adjustments`): on a
  ``tp:`` line on a departure, a quote made on or before ``start - early_days`` of the b2b rule prices at the rule's
  margin less ``early_discount_pts``; then, after the agency discount, the departure's adjustment in force adds its
  fraction of the line price or its amount per traveller (adults + children; converted at the plain rate when its
  currency is not the quote's). A line that then sells under the floor margin is still sold (``below_floor`` in its
  ``price_note``, a warning log). Each line stores what applied in ``price_note`` (NULL when nothing); a line with an
  adjustment or an early discount hashes it (``price_note``), any other line hashes exactly as before.
- **Policy** (AA-1091, bk-050, root ADR 0005b d14 / d15, :mod:`app.pricing.policy_values`): ``valid_until`` = now +
  ``quote_validity_days`` of the pricing policy in force on the quote day (staff change it on Pricing > Policy), or
  ``quote_validity_festive_days`` when a ``tp:`` line's service date is festive in its plan's season calendar (d14:
  one festive line shortens the whole quote); a ``tp:`` line on a stop-sale date of its plan's calendar is
  ``on_request`` (bk-055: stop-sale changes availability, never the price). No policy value is a constant here (CI
  guard ``test_aa1091_policy_guard``). **No party-size rule** (AA-1356, PR-33 R1; AA-1355 S308, PR-35 item 1): the
  number of travellers never refuses, surcharges or puts a line on request; a supplier's own minimum is a staff note
  (``price_note.party``, :mod:`app.b2b.party_note`).
- **Supply restrictions** (AA-1145, bk-060, :mod:`app.supply.restrictions`): the one availability engine is asked for
  every night and component of every line (a ``tp:`` line for each component of its plan on its date). A stop-sale in
  effect on any of them (pending or approved, not ended: T13) puts an available line ``on_request`` and its
  ``price_note.supply`` names the stop-sale dates; a sold-out line stays sold out. AA-1153 part 2 (B8): an ``rt:``
  room line is ``available`` when every night has an allotment of the pricing DMC with rooms left and not released
  (rooms held by others and by earlier lines of the quote counted) or a free-sale term the party fits, else
  ``on_request`` (``price_note.supply`` says why); a ``tp:`` / ``sv:`` line without a departure stays on request
  (:func:`app.supply.availability.line_availability`). **Children on an ``sv:`` line** (B4,
  :mod:`app.supply.child_price`): the supplier's child rate, else the contract's child %, else the policy's
  ``child_price_pct_by_service_type``, else the adult price; ``price_note.child`` says which (not hashed: the price
  is).
- **Board basis and hotel children** (AA-1153, bk-069, :mod:`app.b2b.components`): a line may ask a board
  (``meal_plan``: RO, BB, HB, FB, AI; default BB, or the tour night's) and give the children's ages (``child_ages``);
  both are hashed only when sent, so a request without them hashes as before. ``price_note.board`` keeps the board and
  its ``double_dinner`` warnings (1.16, AA-1369: also each answer line's ``warnings``; the price is the rates'),
  ``price_note.child_room`` how the children beyond the room mix were priced.
- **Hand price versions** (AA-1189 D3, contract 1.9, :mod:`app.b2b.hand_price`): a tour without components is priced
  from its published b2b version row (``price_version_id``, ``provisional``, hashed; of the operability check only the
  operating DMC must be active, AA-1455).
- **Stored append-only** (``b2b_quotes`` + ``b2b_quote_lines``): the net behind each line is kept as ``net_cost_usd``
  (``conf:commercial``) and never serialised. Nothing named ``supplier_net`` exists (ADR 0005a decision 2, Fix B19).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP, Decimal
from typing import Any

import asyncpg

from app.b2b import (
    agency_pricing,
    cancellation,
    departures,
    hand_price,
    includes,
    package_quote,
    party_note,
    price_adjustments,
    quote_parts,
    quote_store,
    sale_dmc,
    served,
)
from app.b2b.components import PREFIX_PLAN, PREFIX_SERVICE, LineAsk, LineCost, parse_component
from app.b2b.errors import B2BError
from app.b2b.quote_hash import (  # noqa: F401 — re-exported: callers and tests read them from this module
    HASH_VERSION,
    ROUNDING,
    _discount_hash,
    _note_hash,
    decimal_text,
    price_hash,
)
from app.catalog import operability
from app.pricing import engine, policy_values, repository, seasons
from app.supply import addon_rules
from app.supply import availability as supply

log = logging.getLogger(__name__)

# AA-950: the live active hold set of the quote's own proposal version (at most one: the version's unique set).
OWN_HOLD_SQL = """
SELECT id::text FROM booking.b2b_holds
WHERE partner_id = $1::uuid AND proposal_ref = $2 AND proposal_version = $3 AND status = 'active'
  AND expires_at > now()
ORDER BY created_at DESC
LIMIT 1
"""
# AA-974 (ADR 0005a decision 3): VND is a B2B quote currency (not yet a B2C selling currency, so the engine's
# SELLING_CURRENCIES stays as it is). A VND line is rounded up to 1,000 VND (proposed default, to confirm with
# Ms. Thu); every other currency to the cent. The rule is hashed, so a USD quote's hash is unchanged.
QUOTE_CURRENCIES: frozenset[str] = engine.SELLING_CURRENCIES | {"VND"}
LINE_INCREMENTS: dict[str, Decimal] = {"VND": Decimal("1000")}
UNIT = "per_line"  # b2b_price is the whole line (quantity included)
FX_PLACES = Decimal("0.00000001")
USD_SOURCE = "base"


@dataclass(frozen=True)
class AskLine:
    """One request line (``QuoteLineRequest``), already validated by the router model."""

    ask: LineAsk
    rooms: list[dict[str, Any]]
    departure_id: str | None


@dataclass(frozen=True)
class FxLock:
    currency: str
    rate_per_usd: Decimal  # plain rate (1 for USD)
    buffer_pct: Decimal
    as_of: date
    source: str

    @property
    def selling_rate(self) -> Decimal:
        return (self.rate_per_usd * (engine.ONE + self.buffer_pct)).quantize(FX_PLACES, rounding=ROUND_HALF_UP)


def ceil_cents(value: Decimal) -> Decimal:
    return value.quantize(engine.CENT, rounding=ROUND_CEILING)


def rounding_rule(currency: str) -> str:
    """The line rounding of a quote currency, as stored and hashed (``line_ceil_0.01``, ``line_ceil_1000``)."""
    increment = LINE_INCREMENTS.get(currency)
    return ROUNDING if increment is None else f"line_ceil_{increment}"


def round_line(value: Decimal, currency: str) -> Decimal:
    """A line's ``b2b_price``: up to the cent, or up to the currency's line increment (VND 1,000)."""
    increment = LINE_INCREMENTS.get(currency)
    if increment is None:
        return ceil_cents(value)
    return ((value / increment).to_integral_value(rounding=ROUND_CEILING) * increment).quantize(engine.CENT)


# ISO 4217 exponent 0: amounts carry no decimals (contract Money: "VND amounts have no decimals"), rounded up.
ZERO_DECIMAL_CURRENCIES = frozenset({"VND", "JPY", "KRW"})


def money(amount: Decimal, currency: str) -> dict[str, str]:
    if currency in ZERO_DECIMAL_CURRENCIES:
        return {"amount": format(amount.quantize(engine.ONE, rounding=ROUND_CEILING), "f"), "currency": currency}
    return {"amount": format(amount.quantize(engine.CENT), "f"), "currency": currency}


def _line_plan(component_id: str) -> str | None:
    """The trip plan id of a ``tp:`` line (a plan rate card applies to it), else None."""
    try:
        prefix, ident = parse_component(component_id)
    except ValueError:
        return None
    return ident if prefix == PREFIX_PLAN else None


async def _policy(conn: asyncpg.Connection, on: date) -> policy_values.Policy:
    """The pricing policy in force on the quote day (AA-1091, bk-050): quote validity (AA-1356: no party size is
    quoted on request any more). A parameter with no approved value is AA-side data missing: 503 ``unavailable``."""
    try:
        policy = await policy_values.load(conn, on)
        policy.quote_validity_days, policy.quote_validity_festive_days  # noqa: B018
        policy.child_price_pct_by_service_type  # noqa: B018 — AA-1145 (bk-060): the B4 child % of an sv: line
        policy.hotel_default_board  # noqa: B018 — AA-1153 (bk-069 T9): the board of a hotel night that names none
    except policy_values.PolicyUnavailable as exc:
        log.warning("b2b_policy_unavailable error=%s", exc)
        raise B2BError("unavailable", "pricing policy is not available") from None
    return policy


def season_availability(availability: str, component_id: str, day: seasons.SeasonDay | None) -> str:
    """AA-1091 (root ADR 0005b d4): a tour line on a stop-sale date of its plan's calendar is quoted on request (no
    sale from an allotment); a sold-out line stays sold out."""
    if availability == departures.AVAILABLE and _line_plan(component_id) is not None and day is not None:
        return departures.ON_REQUEST if day.stop_sale else availability
    return availability


def _child_age_max(policy: policy_values.Policy) -> int | None:
    """The policy's child age for the age note of a child priced as an adult (B4); None when it has no value (the note
    then says less, the price is the same)."""
    try:
        return policy.age_bands[0]
    except policy_values.PolicyUnavailable:
        return None


async def check_addon_rules(conn: asyncpg.Connection, asks: list[LineAsk], now: datetime) -> dict[str, int]:
    """AA-1151 (bk-068, T7): an ``sv:`` line whose service has a published add-on offer follows the offer's sale rules
    (running weekday, cut-off), else 422 ``invalid`` naming the line. One query when the quote has an ``sv:`` line,
    none otherwise. Returns ``{line_ref: offer minimum}`` of the lines below their offer's minimum party (AA-1355: a
    note, never a refusal)."""
    services: dict[str, str] = {}
    for ask in asks:
        try:
            prefix, ident = parse_component(ask.component_id)
        except ValueError:
            continue  # price_lines answers an unknown component id
        if prefix == PREFIX_SERVICE:
            services[ask.line_ref] = ident
    rules = await addon_rules.sale_rules(conn, services.values())
    for ask in asks:
        rule = rules.get(services.get(ask.line_ref, ""))
        problem = addon_rules.line_problem(rule, ask.service_date, ask.party, now) if rule else None
        if problem:
            raise B2BError("invalid", f"line {ask.line_ref}: {problem[1]} ({problem[0]})")
    found = {a.line_ref: addon_rules.below_min(rules.get(services.get(a.line_ref, "")), a.party) for a in asks}
    return {ref: m for ref, m in found.items() if m}


async def _pricing_data(
    conn: asyncpg.Connection, currencies: set[str], on: date, *, require_all: bool = True
) -> tuple[repository.DatedRule, dict[str, repository.DatedFxRate]]:
    try:
        rule = await repository.rule_in_force(conn, engine.Channel.B2B, on)
        rates = await repository.fx_rates_in_force(conn, currencies, on)
    except Exception as exc:  # noqa: BLE001 — a DB error or an invalid stored row both mean "cannot price now"
        log.warning("b2b_pricing_data_unavailable error=%s", type(exc).__name__)
        raise B2BError("unavailable", "pricing data is not available") from None
    if rule is None:
        raise B2BError("unavailable", "no B2B pricing rule in force")
    # require_all=False (the agency tariff): the caller checks the quote currency; a cost currency without a rate
    # leaves only the lines that need it unpriced (engine.MissingFxRate in price_line).
    missing = sorted(c for c in currencies if require_all and c != engine.BASE_CURRENCY and c not in rates)
    if missing:
        raise B2BError("unavailable", f"no approved FX rate for {', '.join(missing)}")
    return rule, rates


def _lock(currency: str, rates: dict[str, repository.DatedFxRate], on: date) -> FxLock:
    if currency == engine.BASE_CURRENCY:
        return FxLock(currency, engine.ONE, engine.ZERO, on, USD_SOURCE)
    dated = rates[currency]
    return FxLock(currency, dated.rate.rate_per_usd, dated.rate.buffer_pct, dated.as_of, dated.source[:64])


@dataclass(frozen=True)
class PriceBasis:
    """What a partner's B2B lines are priced with on one day in one quote currency: the ``b2b`` rule in force, the
    approved FX rates, the quote currency's FX lock and the partner's agency terms (AA-1030). One basis, one formula
    (:func:`price_line`) for ``POST /quotes`` and the agency tariff (``app.b2b.tariff``, AA-1030 G3)."""

    on: date
    currency: str
    rule: repository.DatedRule
    rates: dict[str, engine.FxRate]
    fx: FxLock
    terms: agency_pricing.AgencyTerms

    @property
    def margin(self) -> Decimal:
        return self.rule.rule.margin(peak=False)


@dataclass(frozen=True)
class LinePrice:
    """One priced line: the net behind it (USD, never serialised), the agency discount and card, the ``b2b_price``."""

    net_usd: Decimal
    discount: Decimal
    rate_card_id: str | None
    b2b_price: Decimal
    note: dict[str, Any] | None = None  # AA-1073 (bk-17): what the departure adjustment / early booking did


async def price_basis(
    conn: asyncpg.Connection,
    *,
    partner_id: str,
    currency: str,
    cost_currencies: set[str],
    on: date,
    require_all: bool = True,
) -> PriceBasis:
    """The basis of a partner's prices on ``on``; B2BError ``unavailable`` without a rule or a needed FX rate (with
    ``require_all=False`` only the quote currency's rate is needed)."""
    rule, rates = await _pricing_data(conn, {currency, *cost_currencies}, on, require_all=require_all)
    if currency != engine.BASE_CURRENCY and currency not in rates:
        raise B2BError("unavailable", f"no approved FX rate for {currency}")
    return PriceBasis(
        on=on,
        currency=currency,
        rule=rule,
        rates={code: dated.rate for code, dated in rates.items()},
        fx=_lock(currency, rates, on),
        terms=await agency_pricing.terms_for(conn, partner_id, on),
    )


def pax_sell_usd(
    sell_usd: Decimal, rule: repository.DatedRule, margin: Decimal, pax: tuple[int, int, int] | None
) -> tuple[Decimal, Decimal]:
    """AA-1075 (bk-15): a trip plan line's sell price (USD) and extra net (USD) for its travellers by age band. The
    components price every adult and child alike (rooms and services for the party); with the rule's ``child_pct`` a
    child pays that fraction of the adult price (sell x (adults + children x pct) / (adults + children)); with
    ``infant_flat_usd`` each infant adds that net, priced by the same rule. Without either (or without ``pax``) the
    line prices as before."""
    if pax is None:
        return sell_usd, engine.ZERO
    adults, children, infants = pax
    if children and rule.child_pct is not None and adults + children > 0:
        sell_usd = sell_usd * (adults + children * rule.child_pct) / (adults + children)
    extra_net = engine.ZERO
    if infants and rule.infant_flat_usd:
        extra_net = rule.infant_flat_usd * infants
        sell_usd += engine.sell_price_usd(extra_net, margin, rule.rule.card_fee_pct)
    return sell_usd, extra_net


def early_applies(basis: PriceBasis, start: date | None) -> bool:
    """AA-1073 (bk-17): the b2b rule's early-booking discount applies to a departure starting ``start`` when the quote
    day is on or before ``start - early_days``."""
    rule = basis.rule
    if start is None or rule.early_days is None or not rule.early_discount_pts:
        return False
    return basis.on <= start - timedelta(days=int(rule.early_days))


def adjustment_in(adj: price_adjustments.Adjustment, basis: PriceBasis, price: Decimal, travellers: int) -> Decimal:
    """The change an adjustment makes to a line price in the quote currency: its fraction of the price, or its amount
    per traveller converted at the plain rate (no buffer) when its currency is not the quote's."""
    if adj.pct is not None:
        return price * adj.pct
    amount = (adj.amount or engine.ZERO) * travellers
    if adj.currency == basis.currency:
        return amount
    usd = engine.to_usd(amount, adj.currency or engine.BASE_CURRENCY, basis.rates)
    return engine.from_usd(usd, basis.rates.get(basis.currency), buffer=False)


def price_line(
    basis: PriceBasis,
    cost: LineCost,
    plan_id: str | None,
    *,
    pax: tuple[int, int, int] | None = None,
    start: date | None = None,
    adjustment: price_adjustments.Adjustment | None = None,
    season: seasons.SeasonDay | None = None,
    hand: hand_price.HandRow | None = None,
    singles: int = 0,
) -> LinePrice:
    """The ``b2b_price`` of one line: its nets to USD, the rule's price (``net / (1 - margin - card fee)``) in the quote
    currency, less the partner's discount for the line's plan, rounded up (:func:`round_line`). A trip plan line with
    ``pax`` (adults, children, infants) takes the rule's child and infant prices (:func:`pax_sell_usd`). AA-1073
    (bk-17): a trip plan line on a departure starting ``start`` takes the early-booking discount (margin points) when
    the quote is early enough, then the departure's ``adjustment`` after the agency discount; ``note`` says what
    applied. AA-1091 (bk-055): a trip plan line whose service date is a peak or festive date of its plan's calendar
    (``season``) takes the rule's peak uplift (``note.season``). Raises ``engine.PricingError`` (a missing FX rate,
    a bad rule). AA-1189 D3: a tour line priced from a published version (``hand``, :mod:`app.b2b.hand_price`) takes
    the version row's price for its travellers and ``singles`` (no peak uplift, no early booking), then the same
    discount, adjustment and rounding."""
    note: dict[str, Any] = {}
    if hand is not None:
        sell = hand_price.sell(basis, hand, pax or (1, 0, 0), singles)
        net_usd = hand_price.net_usd(basis, hand, pax or (1, 0, 0))
    else:
        sell, net_usd = _rule_sell(basis, cost, plan_id, note, pax=pax, start=start, season=season)
    discount, card_id = basis.terms.discount_for(plan_id)
    price = agency_pricing.apply_discount(sell, discount)
    if plan_id and adjustment is not None:
        travellers = (pax[0] + pax[1]) if pax else 1
        price = max(price + adjustment_in(adjustment, basis, price, travellers), engine.ZERO)
        note["adjustment"] = adjustment.note()
    return LinePrice(
        net_usd=net_usd,
        discount=discount,
        rate_card_id=card_id,
        b2b_price=round_line(price, basis.currency),
        note=note or None,
    )


def _rule_sell(
    basis: PriceBasis,
    cost: LineCost,
    plan_id: str | None,
    note: dict[str, Any],
    *,
    pax: tuple[int, int, int] | None,
    start: date | None,
    season: seasons.SeasonDay | None,
) -> tuple[Decimal, Decimal]:
    """:func:`price_line` from the components: ``(sell in the quote currency, net USD)``; fills ``note``."""
    margin = basis.margin
    if plan_id and season is not None and season.peak:
        margin = basis.rule.rule.margin(peak=True)
        note["season"] = {"code": season.code}
    if plan_id and early_applies(basis, start):
        pts = basis.rule.early_discount_pts or engine.ZERO
        margin = max(margin - pts, engine.ZERO)
        note["early_booking"] = {"days": int(basis.rule.early_days or 0), "pts": decimal_text(pts)}
    if plan_id and cost.package is not None:  # AA-1360: the DMC's nets per traveller, never the rule's child % on top
        sell_usd, net_usd = package_quote.sell_usd(cost.package, pax, margin, basis.rule, basis.rates)
        return engine.from_usd(sell_usd, basis.rates.get(basis.currency)), net_usd
    net_usd = sum((engine.to_usd(amount, cur, basis.rates) for amount, cur in cost.costs), start=engine.ZERO)
    sell_usd = engine.sell_price_usd(net_usd, margin, basis.rule.rule.card_fee_pct)
    sell_usd, extra_net = pax_sell_usd(sell_usd, basis.rule, margin, pax if plan_id else None)
    return engine.from_usd(sell_usd, basis.rates.get(basis.currency)), net_usd + extra_net


def floor_price(
    basis: PriceBasis,
    cost: LineCost,
    plan_id: str | None,
    *,
    pax: tuple[int, int, int] | None,
    hand: hand_price.HandRow | None = None,
    singles: int = 0,
) -> Decimal:
    """AA-1075 (bk-11): the line at the rule's floor margin (no agency discount, rounded up like a line): the lowest
    price staff may enter for an agency without a second approver. AA-1189 D3: a line priced from a version has no
    margin to floor: its floor is the version's price itself (no agency discount)."""
    if hand is not None:
        return round_line(hand_price.sell(basis, hand, pax or (1, 0, 0), singles), basis.currency)
    floor = basis.rule.rule.floor_margin
    if plan_id and cost.package is not None:  # AA-1360
        sell_usd, _ = package_quote.sell_usd(cost.package, pax, floor, basis.rule, basis.rates)
        return round_line(engine.from_usd(sell_usd, basis.rates.get(basis.currency)), basis.currency)
    net_usd = sum((engine.to_usd(amount, cur, basis.rates) for amount, cur in cost.costs), start=engine.ZERO)
    sell_usd = engine.sell_price_usd(net_usd, floor, basis.rule.rule.card_fee_pct)
    sell_usd, _ = pax_sell_usd(sell_usd, basis.rule, floor, pax if plan_id else None)
    return round_line(engine.from_usd(sell_usd, basis.rates.get(basis.currency)), basis.currency)


def scale_prices(prices: list[Decimal], target: Decimal, currency: str) -> list[Decimal]:
    """AA-1075 (bk-11): line prices scaled to a staff override total, each rounded down to the currency unit and the
    rest on the last line, so the lines sum to ``target`` exactly. All zero lines: the rest on the last line."""
    unit = LINE_INCREMENTS.get(currency) or (engine.ONE if currency in ZERO_DECIMAL_CURRENCIES else engine.CENT)
    total = sum(prices, start=engine.ZERO)
    if not prices:
        return []
    out: list[Decimal] = []
    for price in prices[:-1]:
        share = price * target / total if total > 0 else engine.ZERO
        out.append(((share / unit).to_integral_value(rounding=ROUND_FLOOR) * unit).quantize(engine.CENT))
    out.append((target - sum(out, start=engine.ZERO)).quantize(engine.CENT))
    return out


async def create_quote(
    pool: asyncpg.Pool,
    *,
    partner_id: str,
    client_id: str,
    proposal_ref: str,
    proposal_version: int,
    currency: str,
    lines: list[AskLine],
    now: datetime | None = None,
) -> dict[str, Any]:
    """Price, hash and store one quote; returns the contract ``Quote`` body. Raises B2BError."""
    async with pool.acquire() as conn:
        stored = await quote_in(
            conn,
            partner_id=partner_id,
            client_id=client_id,
            proposal_ref=proposal_ref,
            proposal_version=proposal_version,
            currency=currency,
            lines=lines,
            now=now,
        )
    return stored.body


async def preview_line(conn: asyncpg.Connection, *, partner_id: str, currency: str, line: AskLine, on: date) -> Decimal:
    """AA-1466: the price one line would be quoted at on ``on``, stored nowhere (the remaining price options of a
    line whose option AA withdrew): the engine of :func:`quote_in` (costs, rule, FX, discount, season) without the
    supply and seat verdicts, a departure's adjustment or a sale exception. B2BError when it cannot be priced."""
    policy = await _policy(conn, on)
    hand = await _hand_rows(conn, [line], currency, on)
    (cost,) = await _line_costs(conn, [line], hand, policy)
    plan = _line_plan(line.ask.component_id)
    basis = await price_basis(
        conn,
        partner_id=partner_id,
        currency=currency,
        cost_currencies={cur for _, cur in cost.costs} | {row.currency for row in hand.values()},
        on=on,
    )
    calendars = await seasons.for_plans(conn, {plan} if plan else set())
    row = hand.get(line.ask.line_ref)
    try:
        price = price_line(
            basis,
            cost,
            plan,
            pax=(line.ask.adult, line.ask.child, line.ask.infant),
            season=calendars[plan].season_on(line.ask.service_date) if plan in calendars else None,
            hand=row,
            singles=hand_price.singles(line.ask) if row is not None else 0,
        )
    except engine.PricingError as exc:
        raise B2BError("unavailable", f"line {line.ask.line_ref}: {exc}") from None
    return price.b2b_price


@dataclass(frozen=True)
class StoredQuote:
    """What :func:`quote_in` stored: the contract ``Quote`` body, the total at the rule (``quoted_total``, before an
    override), the total at the floor margin and the stored total (AA-1075 staff desk)."""

    body: dict[str, Any]
    quote_id: str
    quoted_total: Decimal
    floor_total: Decimal
    total: Decimal


async def _hand_rows(
    conn: asyncpg.Connection, lines: list[AskLine], currency: str, on: date
) -> dict[str, hand_price.HandRow]:
    """AA-1189 D3: ``{line_ref: version row}`` of the tour lines of plans priced from their published versions."""
    plans = {line.ask.line_ref: p for line in lines if (p := _line_plan(line.ask.component_id))}
    hand_plans = await hand_price.hand_plans(conn, plans.values())
    asks = [(x.ask, plans[x.ask.line_ref]) for x in lines if plans.get(x.ask.line_ref) in hand_plans]
    hand_price.require_sellable(asks, hand_plans)  # not for sale: the component plan's 422, never another path
    return await hand_price.resolve(conn, asks, currency, on)


async def _line_costs(
    conn: asyncpg.Connection, lines: list[AskLine], hand: dict[str, hand_price.HandRow], policy: policy_values.Policy
) -> list[LineCost]:
    """The components' costs of every line (same order); a line priced from a version has none (no supply asks)."""
    live = [line.ask for line in lines if line.ask.line_ref not in hand]
    costs = iter(
        await package_quote.price_lines(
            conn,
            live,
            child_pct_by_type=policy.child_price_pct_by_service_type,
            child_age_max=_child_age_max(policy),
            default_board=policy.hotel_default_board,
        )
        if live
        else []
    )
    return [hand_price.line_cost(hand[x.ask.line_ref], x.ask) if x.ask.line_ref in hand else next(costs) for x in lines]


@dataclass(frozen=True)
class _Ctx:
    """What every line of one quote is priced with (:func:`_price_one`)."""

    basis: PriceBasis
    calendars: dict[str, seasons.Calendar]
    supply_by_line: list[list[Any]]
    adjust_by_dep: dict[str, price_adjustments.Adjustment]
    hand: dict[str, hand_price.HandRow]
    partner_id: str


def _price_one(
    ctx: _Ctx, no: int, line: AskLine, lc: LineCost, seat: tuple[str, str | None, Any]
) -> tuple[dict[str, Any], Decimal, bool]:
    """One stored line (without its sale exception), its floor price and whether its date is festive."""
    ask, (availability, departure_id, _) = line.ask, seat
    plan = _line_plan(ask.component_id)
    season = ctx.calendars[plan].season_on(ask.service_date) if plan in ctx.calendars else None
    days = [a.on for a in lc.supply]
    availability, supply_note = supply.line_availability(
        availability, ask.component_id, ctx.supply_by_line[no - 1], days
    )
    availability = season_availability(availability, ask.component_id, season)
    hand = ctx.hand.get(ask.line_ref)
    if hand is not None and hand.provisional and availability == departures.AVAILABLE:
        availability = departures.ON_REQUEST  # contract 1.9: a provisional price is confirmed by hand
    pax = (ask.adult, ask.child, ask.infant)
    on_departure = plan is not None and departure_id is not None
    singles = hand_price.singles(ask) if hand is not None else 0
    try:
        price = price_line(
            ctx.basis,
            lc,
            plan,
            pax=pax,
            start=ask.service_date if on_departure else None,
            adjustment=ctx.adjust_by_dep.get(departure_id) if on_departure and departure_id else None,
            season=season,
            hand=hand,
            singles=singles,
        )
        floor = floor_price(ctx.basis, lc, plan, pax=pax, hand=hand, singles=singles)
    except engine.PricingError as exc:
        raise B2BError("unavailable", f"line {ask.line_ref}: {exc}") from None
    note = dict(price.note or {})
    if note and price.b2b_price < floor:
        # Still sold at the adjusted price; the note and the log tell pricing staff (AA-1073, bk-17).
        note["below_floor"] = True
        log.warning(
            "b2b_quote_line_below_floor partner=%s line=%s departure=%s", ctx.partner_id, ask.line_ref, departure_id
        )
    note.update(lc.notes(supply_note))
    row = {
        "line_no": no,
        "line_ref": ask.line_ref,
        "component_id": ask.component_id,
        "component_kind": lc.kind,
        "service_date": ask.service_date,
        "nights": ask.nights,
        "pax_adult": ask.adult,
        "pax_child": ask.child,
        "pax_infant": ask.infant,
        "rooms": line.rooms,
        "unit": UNIT,
        "availability": availability,
        "departure_id": departure_id,
        "b2b_price": price.b2b_price,
        "net_cost_usd": price.net_usd.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP),
        "supplier_rate_ids": lc.rate_ids,
        "agency_discount_pct": price.discount,
        "rate_card_id": price.rate_card_id,
        "price_note": note or None,
        "meal_plan": ask.meal_plan,
        "child_ages": list(ask.child_ages),
        "price_version_id": hand.version_id if hand is not None else None,
        "provisional": bool(hand and hand.provisional),
    }
    return row, floor, season is not None and season.festive


async def quote_in(
    conn: asyncpg.Connection,
    *,
    partner_id: str,
    client_id: str,
    proposal_ref: str,
    proposal_version: int,
    currency: str,
    lines: list[AskLine],
    now: datetime | None = None,
    override_total: Decimal | None = None,
) -> StoredQuote:
    """:func:`create_quote` on one connection. ``override_total`` (AA-1075, staff only, never the agency API): the
    lines are scaled to that total (:func:`scale_prices`) before they are hashed and stored, so the hold and the
    booking carry the staff price; ``quoted_total`` / ``floor_total`` say what the rule would charge."""
    if currency not in QUOTE_CURRENCIES:
        allowed = ", ".join(sorted(QUOTE_CURRENCIES))
        raise B2BError("invalid", f"{currency} is not a quote currency (one of {allowed})")
    refs = [line.ask.line_ref for line in lines]
    if len(set(refs)) != len(refs):
        raise B2BError("invalid", "line_ref must be unique within a quote")
    now = now or datetime.now(UTC)
    on = now.date()
    pricing_policy = await _policy(conn, on)

    # AA-986 L5: a tp: line whose tour left the catalog is 409 tour_not_served, before any rate is read.
    await served.require_served(conn, [(line.ask.line_ref, line.ask.component_id) for line in lines])
    # AA-1189 D3: a tour without components but with a published version is priced from that version (409
    # price_not_published when no published row holds a line's date and party: app.b2b.hand_price).
    hand = await _hand_rows(conn, lines, currency, on)
    # AA-1149 (B13): a tailor-made tp: line of a tour that cannot be operated is refused (422 invalid, the findings);
    # a line priced from a version has no component to check (AA confirms it by hand: D3), so it and a fixed-departure
    # line get the operating DMC check alone (AA-1455: a pending / inactive operating DMC blocks every sale).
    covered_by = await operability.require_for_quote(
        conn,
        [(x.ask.line_ref, _line_plan(x.ask.component_id), x.departure_id, x.ask.service_date) for x in lines],
        on=on,
        now=now,
        hand=frozenset(hand),
    )
    addon_min = await check_addon_rules(conn, [line.ask for line in lines], now)
    costs = await _line_costs(conn, lines, hand, pricing_policy)
    for x, lc in zip(lines, costs, strict=True):  # AA-1355 (S308): a supplier's minimum party is a note, not a rule
        lc.party = party_note.add(lc.party, addon_min.get(x.ask.line_ref), party_note.ADDON_OFFER)
    own_hold = await conn.fetchval(OWN_HOLD_SQL, partner_id, proposal_ref, proposal_version)
    # AA-1145 (bk-060): the availability engine for every night and component of every line, in one round trip;
    # AA-1153 B8: per DMC; an allotment counts rooms held by others and by earlier lines (app.supply.availability).
    # S291: one group per line (a line answered on request takes no allotment from the lines after it).
    groups = [n for n, lc in enumerate(costs) for _ in lc.supply]
    asks = [a for lc in costs for a in lc.supply]
    verdicts = iter(await supply.many(conn, asks, today=on, exclude_hold=own_hold, groups=groups))
    supply_by_line = [[next(verdicts) for _ in lc.supply] for lc in costs]
    seats = await departures.availability(
        conn,
        [
            departures.SeatAsk(
                line_ref=line.ask.line_ref,
                component_id=line.ask.component_id,
                service_date=line.ask.service_date,
                departure_id=line.departure_id,
                seats=departures.seats(line.ask.adult, line.ask.child),
            )
            for line in lines
        ],
        today=on,
        exclude_hold=own_hold,
        partner_id=partner_id,
    )
    # AA-1073 (bk-17): the price adjustment in force on each departure of a tp: line (its currency needs a rate).
    adjust_by_dep = await price_adjustments.in_force(conn, sorted({d for _, d, _ in seats if d is not None}))
    basis = await price_basis(
        conn,
        partner_id=partner_id,
        currency=currency,
        cost_currencies={cur for lc in costs for _, cur in lc.costs}
        | {a.currency for a in adjust_by_dep.values() if a.currency}
        | {row.currency for row in hand.values()},
        on=on,
    )
    fx, rule, margin, terms = basis.fx, basis.rule, basis.margin, basis.terms
    # AA-1091 (bk-055): the season of each tp: line's service date in its plan's calendar (one season function).
    calendars = await seasons.for_plans(conn, {p for line in lines if (p := _line_plan(line.ask.component_id))})

    ctx = _Ctx(basis, calendars, supply_by_line, adjust_by_dep, hand, partner_id)
    priced: list[dict[str, Any]] = []
    floor_total = engine.ZERO
    festive = False
    # AA-1466 (bk-107): each tp: line keeps the DMC that operates it as quoted (the picked package's, else the tour's).
    dmcs = await sale_dmc.for_lines(conn, [x.ask.component_id for x in lines], costs)
    for no, (line, lc, seat) in enumerate(zip(lines, costs, seats, strict=True), start=1):
        row, floor, on_festive = _price_one(ctx, no, line, lc, seat)
        priced.append({**row, "operable_override_id": covered_by[no - 1], "operating_supplier_id": dmcs[no - 1]})
        floor_total += floor
        festive = festive or on_festive
    quoted_total = sum((p["b2b_price"] for p in priced), start=engine.ZERO)
    if override_total is not None:
        for p, scaled in zip(
            priced, scale_prices([p["b2b_price"] for p in priced], override_total, currency), strict=True
        ):
            p["b2b_price"] = scaled
    total = sum((p["b2b_price"] for p in priced), start=engine.ZERO)
    rounding = rounding_rule(currency)
    digest = price_hash(
        currency=currency, fx=fx, rule=rule, margin=margin, lines=priced, total=total, rounding=rounding
    )
    validity = pricing_policy.quote_validity_festive_days if festive else pricing_policy.quote_validity_days
    valid_until = now + timedelta(days=validity)
    policy = await cancellation.policy_for_lines(conn, priced, on, partner_id=partner_id)

    async with conn.transaction():
        quote_id = await conn.fetchval(
            """
            INSERT INTO booking.b2b_quotes
                (partner_id, m2m_client_id, proposal_ref, proposal_version, currency, fx_rate_per_usd,
                 fx_buffer_pct, fx_as_of, fx_source, pricing_rule_valid_from, margin_applied, card_fee_pct,
                 rounding, priced_on, total_b2b_price, price_hash, valid_until, created_at, partner_tier_code,
                 tier_discount_pct)
            VALUES ($1::uuid, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15, $16, $17, $18, $19,
                    $20)
            RETURNING id::text
            """,
            partner_id,
            client_id,
            proposal_ref,
            proposal_version,
            currency,
            fx.rate_per_usd,
            fx.buffer_pct,
            fx.as_of,
            fx.source,
            rule.valid_from,
            margin,
            rule.rule.card_fee_pct,
            rounding,
            on,
            total,
            digest,
            valid_until,
            now,
            terms.tier_code,
            terms.tier_discount,
        )
        await quote_store.store_lines(conn, quote_id, priced)
        # AA-1149 (T15, bk-065): the components of each tp: line as priced, the sold snapshot of a confirmed hold.
        await quote_parts.store(conn, quote_id, [p["line_no"] for p in priced], costs)
    log.info("b2b_quote_created quote=%s partner=%s lines=%s", quote_id, partner_id, len(priced))
    body = {
        "quote_id": quote_id,
        "currency": currency,
        "fx": {
            "base_currency": engine.BASE_CURRENCY,
            "quote_currency": currency,
            "rate_per_usd": format(fx.selling_rate, "f"),
            "rate_date": fx.as_of.isoformat(),
            "source": fx.source,
        },
        "valid_until": valid_until.isoformat(),
        "price_hash": digest,
        "lines": [
            {
                "line_ref": p["line_ref"],
                "b2b_price": money(p["b2b_price"], currency),
                "unit": p["unit"],
                "availability": p["availability"],
                "departure_id": p["departure_id"],
                "price_version_id": p["price_version_id"],  # 1.9 (AA-1189 D3): null when priced from components
                "provisional": p["provisional"],
                "warnings": includes.line_warnings(p["price_note"]),  # 1.16 (AA-1369): double_dinner (never the price)
            }
            for p in priced
        ],
        "total_b2b_price": money(total, currency),
        "cancellation_policy": cancellation.policy_out(policy, basis=cancellation.BASIS_TODAY),
    }
    return StoredQuote(body=body, quote_id=quote_id, quoted_total=quoted_total, floor_total=floor_total, total=total)
