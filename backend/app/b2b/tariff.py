"""The agency tariff: one partner's own price per tour, season and pax band (AA-1030 G3; root research note
``docs/research/2026-11-05-asian-trails-b2b-benchmark``, AA's answer to a "Cloud Tariff").

- **Grid = the price matrix, cut where a rate changes.** The ``b2b`` rows of ``booking.trip_plan_prices`` (bk-032 /
  bk-039) still valid on the day (``valid_to`` >= today) give the season label, the pax band and the window, from
  today at the earliest. Each window is then split at every date where a supplier rate of one of the plan's
  components starts or ends (:func:`app.catalog.cost_sheet.rate_cuts`, the cost sheet's own cuts), because only the
  cost sheet's computed rows are cut there, and only as of their last recompute: a hand row (not ``computed``) or a
  row staff ``overridden`` keeps whatever window staff gave it, and may span a rate change. So every departure date
  of a tariff row's ``valid_from`` .. ``valid_to`` uses the same rates and a quote of any of them answers the row's
  price; neighbouring pieces of one window that price the same are joined back. Only sellable trip plans whose tour
  is served (in ``catalog.v_tour``, not retired or paused: ``app.catalog.liveness``), the same set ``GET /products``
  offers. A window and band held in several currencies is listed once (the USD row first).
- **Price = what ``POST /quotes`` charges.** Each row is priced by the quote engine itself (``app.b2b.components.
  price_lines`` for the plan's ``tp:`` line, then ``app.b2b.quotes.price_line`` with the partner's
  :class:`~app.b2b.quotes.PriceBasis`): the plan's components at the supplier rates in force on the tariff row's
  first day (``priced_for_date`` = ``valid_from``; any day of the row prices the same, see above), for the band's
  smallest party (all adults, sharing twin rooms: see **Twin share**), at the ``b2b`` rule, less the
  partner's discount in force today (its plan
  rate card, else its catalogue card, else its tier: ``app.b2b.agency_pricing``), rounded up like a quote line.
  ``price`` is that line's ``b2b_price`` for the party (a quote of an even party on that day answers the same amount;
  an odd party's quote adds one single supplement, see **Twin share**);
  ``price_per_person`` is it divided by the party, rounded up the same way. No second formula: a tariff row and a
  quote line can only differ when an input changes between the two reads (a rate, a rule, an FX rate, a discount).
- **Not the matrix amount.** The matrix's b2b ``amount`` is the plan's public price list (rounded up to 5 USD per
  person, the peak uplift applied); the RRP is built on it. B2B quotes never read it (they price the components), so
  the tariff does not either. The row's RRP (``rrp_amount``, the public suggested retail price, ADR 0019 b15) is
  shown in the row's currency: as it is on an even band and on a row staff priced by hand (a hand or ``overridden``
  row is taken as the twin share it is entered as), and on the twin share basis on an odd band of a computed row
  (see **Twin share**).
- **Hand-priced tours** (AA-1189 D3, contract 1.9; :mod:`app.b2b.hand_price`): a tour without components that has a
  published price list version is listed from its version rows (the matrix rows with ``version_id``, the asked
  currency first, then USD), priced like ``POST /quotes`` prices its line from the same row (agency discount, rounded
  up; no rate cut, no peak uplift); each row names ``price_version_id`` and ``provisional`` (a provisional row is
  ``on_request``). The RRP is the row's as entered (a hand row is a twin share).
- **Rows that cannot be quoted** (a plan without bookable components, a component without a rate in force, a cost
  currency without an approved FX rate) are left out of the agency's tariff; the staff read lists them with the
  reason (``unpriced``).
- **The asked currency must price today** (S270): a quote currency without an approved FX rate in force is refused
  as ``invalid`` (422, :func:`check_currency`, listing the currencies that do price), before any row is read; only
  the tariff does this, ``POST /quotes`` keeps its 503 ``unavailable``.
- **Child, infant and single prices** (1.7, AA-1075 bk-15), each asked of the quote engine the same way, so a CRM
  can show them before it asks for a quote: ``child_price_per_person`` = the engine's price of one child of the band's
  smallest party (the rule's ``child_pct`` of the adult price; the adult price when the rule has none), so a quote of
  a adults and c children charges a x ``price_per_person`` + c x ``child_price_per_person``, within the line's
  rounding;
  ``infant_price`` = what one infant adds to that party's line (the rule's ``infant_flat_usd`` sold at the rule; 0
  when it has none); ``single_supplement_per_person`` = the party's line with every traveller in a single room,
  per person, less ``price_per_person`` (the twin share since 1.12, so a party of one sees the twin share plus its
  supplement too; 0 for a tour without hotel rooms; ``null`` when a single room has no rate in force: ask a quote).
  The age bands that make a child or an infant are on the product (``GET /products`` ``age_bands``). Sell side only,
  never a net.
- **Twin share** (1.12, AA-1188, root decision D5 of the S295 pricing audit): ``price_per_person`` is the price per
  person **sharing a twin room**, and ``single_supplement_per_person`` is what one traveller in a room of their own
  pays on top. An even party is priced as before (``party / 2`` doubles: the quote's default mix). An odd party is
  priced with every traveller sharing: the plan's ``tp:`` line with ``(party + 1) / 2`` doubles, less half of one
  double room night per hotel night (each room part's net over its rooms, halved), so 3 travellers never cost more
  per person than 2 because one of them sleeps alone (the S295 "3 pax dearer than 2" finding). A quote of an odd
  party in the default mix (doubles plus one single) therefore charges ``party`` x ``price_per_person`` plus one
  ``single_supplement_per_person``, within the line's rounding. A hotel night whose rates are in more than one
  currency cannot be halved: that row is ``unpriced`` (ask a quote). ``price`` = ``price_per_person`` x party
  (the line of the party sharing). The cost sheet prices an odd band's matrix row (and so its RRP) in the default
  mix, so ``rrp_per_person`` of a computed odd row is put on the same basis (:func:`twin_rrp`): the matrix RRP times
  the twin share over the default mix per person (``price_per_person`` over ``price_per_person`` plus one
  supplement shared by the party), rounded up to the RRP's increment (pricing policy), never above the matrix RRP;
  ``null`` when the supplement is unknown (no single rate in force) or the RRP's currency has no increment.
- **Availability per row** (1.12; AA-1356, contract 1.14): ``available`` (the price stands and AA confirms the date as
  on a quote), or ``on_request`` for a provisional hand price. The size of the band never makes a row on request
  (Jira PR-33 rule R1: AA tours are private, FIT; the retired policy ``group_on_request_min_pax`` did for 9+), and the
  answer's ``group_on_request_min_pax`` is always null (kept for 1.12 readers).
- **Season label** (1.12): the season code of the row's first day in the plan's season calendar (``low``, ``high``,
  ``peak``, ``festive``; :mod:`app.pricing.seasons`, the quote's own season function) once the calendar is configured,
  else the price matrix row's label. Rows are cut where the calendar changes season and never joined across a season.
- **Departures can change the price** (1.12): ``departure_adjusted`` is true on a row when an upcoming departure of
  the tour inside the row's dates has an approved price adjustment in force (a quote on that departure differs from
  the row; AA-1356: only while fixed departures are offered to agencies, :func:`app.b2b.departures.offered`), and
  ``early_booking_days`` (top level) names how many days before a departure a quote takes the b2b rule's
  early-booking discount (null when the rule has none). The quote is always the final price.
- **Coverage** (1.12): ``tours_priced`` counts the tours with at least one priced row, ``catalog_tours`` the tours AA
  serves in its catalog (``catalog.v_tour``, null for a one-tour read), so a CRM can say "Priced tours N of M".
- **What the price includes** (1.16, AA-1369; the business owner's answer of 2026-12-02: an AA tour price includes its
  hotels and meals): each row's ``includes`` (:func:`app.b2b.includes.attach`): the hotel nights per
  board and the meal services the components price ("4 nights BB, 2 dinners"; the board of a night without one is the
  policy's default board the quote asks), and the CIS inclusions and exclusions lines, read live from
  ``catalog.v_tour``. A hand-priced tour carries the CIS lines only (``source`` ``none``, ``summary`` null). The CSV has
  the same as ``includes``, ``cis_inclusions`` and ``cis_exclusions`` (lines joined with " | "), the last columns.
- **Never** a net cost, a supplier rate or a margin (the agency's own discount and the public RRP only).
- **One plan never fails the tariff** (AA-1477): building one plan's rows (its cells, their price, the join of its
  pieces) runs inside a guard (:class:`Skipped`). A plan that raises is left out, logged with its plan id and the
  reason, counted in ``skipped`` (staff also get ``skipped_plans``) and reported to Sentry once per build; the other
  plans still answer. A lost database connection still fails the whole read (:data:`INFRA_ERRORS`).
- **No end date** (AA-1477, 1.26): a row without an end date is held as ``9999-12-31`` (:data:`app.dates.FOREVER`).
  The agency's JSON (:func:`agency_view`) says ``valid_to: null`` and its CSV (:func:`to_csv`) "no end date"; the
  staff JSON keeps the stored date.

Read by staff (``GET /booking/pricing/partner-tariffs/{partner_id}``, ``pricing.read``, ``app.routers.
agency_pricing``) and by the agency (``GET /booking/b2b/v1/tariff``, contract ``booking.b2b.v1`` 1.4, scope ``read``),
as JSON or CSV (:func:`to_csv`, the same columns for both, so staff can send the agency the file it would download).
"""

from __future__ import annotations

import csv
import io
import logging
import re
from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import asyncpg
import sentry_sdk

from app import simulated
from app.b2b import assortment, departures, dmc_choice, hand_price, includes, quotes
from app.b2b.components import (
    MAX_RATE_LOOKUPS,
    PREFIX_PLAN,
    LineAsk,
    LineCost,
    RoomAsk,
    component_id,
    default_board_b2b,
)
from app.b2b.errors import B2BError
from app.b2b.package_quote import price_lines
from app.b2b.tariff_rows import ROWS_SQL, rate_cuts
from app.catalog import liveness
from app.catalog.destinations import CATALOG_ERRORS
from app.dates import day_after, follows, is_open_ended
from app.pricing import engine, repository, seasons
from app.pricing import service as pricing_service

log = logging.getLogger(__name__)

SOURCE_SYSTEM = "cis"
CHANNEL = engine.Channel.B2B.value
BASIS = "per_person_band_min_twin_share"
MAX_ROWS = 3000  # matrix rows per tariff (the read stops there and says so: ``truncated``)
MAX_CELLS = 6000  # tariff rows once the windows are cut at rate changes (``truncated`` too)
# Rate lookups a tp: line of the plan needs for the band's party: one per service, up to two room mixes per room.
LOOKUPS_PER_COMPONENT = 2

# 1.12 (AA-1188): the served catalog's size, for "Priced tours N of M".
CATALOG_TOURS_SQL = "SELECT count(DISTINCT t.source_id) FROM catalog.v_tour t WHERE t.source_system = 'cis'"
# 1.12 (AA-1188): the upcoming departures of the listed plans that carry an approved price adjustment in force.
ADJUSTED_SQL = """
SELECT DISTINCT d.trip_plan_id::text AS plan_id, d.start_date
FROM booking.departures d
JOIN booking.departure_price_adjustments a ON a.departure_id = d.id
WHERE d.trip_plan_id = ANY($1::uuid[]) AND d.status <> 'cancelled' AND d.start_date >= $2
  AND a.approved_at IS NOT NULL AND a.ended_at IS NULL
"""
NO_DMC_OFFERED = "no DMC price is offered to this agency for the tour"  # AA-1447 (staff read only)
AVAILABLE = "available"
ON_REQUEST = "on_request"

CSV_COLUMNS: tuple[str, ...] = (
    "tour_key",
    "title",
    "country",
    "duration_days",
    "season",
    "valid_from",
    "valid_to",
    "pax_min",
    "pax_max",
    "priced_for_pax",
    "currency",
    "price_per_person",
    "price_for_party",
    "agency_discount_pct",
    "rrp_per_person",
    "rrp_currency",
    "child_price_per_person",
    "infant_price",
    "single_supplement_per_person",
    "availability",  # 1.12 (AA-1188): available | on_request
    "departure_adjusted",  # 1.12: true when a departure inside the row's dates has a price adjustment
    "includes",  # 1.16 (AA-1369): what the price includes ("4 nights BB, 2 dinners"; empty without components)
    "cis_inclusions",  # 1.16: the CIS inclusions lines, joined with " | "
    "cis_exclusions",  # 1.16: the CIS exclusions lines, joined with " | "
    "price_option_ref",  # 1.24 (AA-1447): the DMC price option of a tour priced by DMC packages (empty otherwise)
    "simulated_label",  # 1.25 (AA-1471): "simulated - rehearsal" on a simulated price (empty otherwise)
)
NO_END_DATE = "no end date"  # AA-1477: the agency CSV's valid_to of a row without an end date
# AA-1477: a lost connection fails the whole read (as before); any other error of one plan leaves that plan out only.
INFRA_ERRORS: tuple[type[BaseException], ...] = (OSError, TimeoutError, asyncpg.InterfaceError)
# Spreadsheet formula injection (OWASP CSV injection): a text cell starting with one of these is prefixed with "'".
FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


@dataclass(frozen=True)
class Cell:
    """One piece of a matrix row to price (``on`` .. ``end``, inside one rate span of every component): the plan's
    ``tp:`` line for the band's smallest party on its first day. ``row_no`` = the matrix row it comes from."""

    no: int
    row: Any
    party: int
    on: date
    end: date
    row_no: int = 0
    singles: bool = False  # AA-1075: every traveller in a single room (the single supplement's line)
    dmc: dmc_choice.Option | None = None  # AA-1447 (1.24): the DMC price of a tour priced by DMC packages

    @property
    def ask(self) -> LineAsk:
        return LineAsk(
            line_ref=f"row{self.no}",
            component_id=component_id(PREFIX_PLAN, self.row["plan_id"]),
            service_date=self.on,
            nights=None,
            adult=self.party,
            child=0,
            infant=0,
            rooms=self.rooms,
            dmc_supplier_id=self.dmc.supplier_id or None if self.dmc is not None else None,
            hotel_swaps=self.dmc.hotel_swaps if self.dmc is not None else (),
        )

    @property
    def rooms(self) -> tuple[RoomAsk, ...]:
        """All singles (the supplement's line); for an odd party every traveller sharing (``(party + 1) / 2``
        doubles, the half-empty one halved by :func:`twin_share`); an even party the quote's default mix."""
        if self.singles:
            return (RoomAsk("single", self.party),)
        if self.party % 2:
            return (RoomAsk("double", (self.party + 1) // 2),)
        return ()

    @property
    def lookups(self) -> int:
        return max(1, int(self.row["components"]) * LOOKUPS_PER_COMPONENT)


def pieces(start: date, end: date, cuts: Iterable[date]) -> list[tuple[date, date]]:
    """``start`` .. ``end`` split at every cut inside it (a cut is the first day of a new piece)."""
    inner = sorted({cut for cut in cuts if start < cut <= end})
    bounds = [start, *inner]
    ends = [cut - timedelta(days=1) for cut in inner] + [end]
    return list(zip(bounds, ends, strict=True))


async def check_currency(conn: asyncpg.Connection, currency: str, on: date) -> None:
    """Refuse a tariff currency AA does not price in on ``on`` as ``invalid`` (422, the caller's choice): not a quote
    currency, or a quote currency without an approved FX rate in force (S270, AA-1029 / AA-1030 follow-up: an agency
    asking AUD before AUD has a rate is told to pick another currency, not that AA is down). The message lists the
    currencies that do price today (USD always). Only the tariff does this: ``POST /quotes`` and
    :func:`app.b2b.quotes.price_basis` still answer ``unavailable`` (503) for a quote currency without a rate, and a
    supplier cost currency without a rate stays AA's data problem (the tariff leaves those rows unpriced, a quote
    answers 503). A DB error while reading the rates is ``unavailable`` too."""
    if currency not in quotes.QUOTE_CURRENCIES:
        allowed = ", ".join(sorted(quotes.QUOTE_CURRENCIES))
        raise B2BError("invalid", f"{currency} is not a quote currency (one of {allowed})")
    if currency == engine.BASE_CURRENCY:
        return
    try:
        rates = await repository.fx_rates_in_force(conn, quotes.QUOTE_CURRENCIES, on)
    except Exception as exc:  # noqa: BLE001 — a DB error or an invalid stored row both mean "cannot price now"
        log.warning("b2b_tariff_fx_unavailable error=%s", type(exc).__name__)
        raise B2BError("unavailable", "pricing data is not available") from None
    if currency not in rates:
        priced = ", ".join([engine.BASE_CURRENCY, *sorted(rates)])
        raise B2BError("invalid", f"no approved FX rate for {currency} today; AA prices this tariff in {priced}")


def per_person(price: Decimal, party: int, currency: str) -> Decimal:
    """The line price shared over the party, rounded up like a quote line (cent, VND 1,000)."""
    return quotes.round_line(price / party, currency)


MIXED_ROOM_CURRENCY = (
    "a hotel night's rates are in more than one currency, so the twin share cannot be split: ask a quote"
)


def twin_share(cost: LineCost, party: int) -> LineCost | str:
    """1.12 (AA-1188, D5): the cost of the party sharing twin rooms. An even party's line already is (its default mix
    is all doubles). An odd party's line was asked with ``(party + 1) / 2`` doubles (:attr:`Cell.rooms`), so the
    traveller alone in a double pays a whole room: half of one double room night is taken off per hotel night (each
    room part's net over its rooms). A room part without one net currency cannot be halved: the reason, and the row
    is left unpriced."""
    if party % 2 == 0:
        return cost
    half: list[tuple[Decimal, str]] = []
    for part in cost.parts:
        if part.room_type_id is None:
            continue
        if part.net is None or part.currency is None:
            return MIXED_ROOM_CURRENCY
        half.append((-(part.net / part.quantity) / 2, part.currency))
    return replace(cost, costs=[*cost.costs, *half]) if half else cost


async def departures_offered(conn: asyncpg.Connection, on: date) -> bool:
    """AA-1356 (bk-080): whether agencies are offered fixed departures (no approved value: ``unavailable``, as a quote
    would answer)."""
    try:
        return await departures.offered(conn, on)
    except B2BError:
        log.warning("b2b_tariff_policy_unavailable key=%s", departures.OFFERED_PARAM)
        raise


async def rrp_rounding(conn: asyncpg.Connection, on: date) -> engine.Increments:
    """The rounding increments in force on ``on`` (pricing policy), for :func:`twin_rrp`. None in force: empty (an
    odd computed row then shows no RRP rather than an unrounded one)."""
    try:
        return await pricing_service.rounding_increments(conn, on)
    except pricing_service.PricingDataUnavailable:
        log.warning("b2b_tariff_rounding_unavailable on=%s", on)
        return {}


def twin_rrp(
    row: Any, party: int, adult_pp: Decimal, supplement_pp: Decimal | None, increments: engine.Increments
) -> Decimal | None:
    """1.12 (AA-1188, D5): the row's RRP on the twin share basis of ``price_per_person``. The cost sheet prices an
    odd band in the default room mix (doubles plus one single, :func:`app.catalog.cost_sheet.room_mix`), so the
    matrix RRP of a computed odd row carries a share of that single room. It is scaled by the twin share over the
    default mix per person (``adult_pp`` over ``adult_pp + supplement_pp / party``: the default mix charges one
    supplement more, see **Twin share**), rounded up like every customer-facing price, never above the matrix RRP.
    An even band, a hand row and an ``overridden`` row keep the matrix RRP (staff enter the twin share); an unknown
    supplement or a currency without a rounding increment gives ``None`` (no RRP rather than a wrong one)."""
    rrp = row["rrp_amount"]
    if rrp is None or party % 2 == 0 or not row["computed"] or row["overridden"]:
        return rrp
    if supplement_pp is None:
        return None
    default_pp = adult_pp + supplement_pp / party
    if supplement_pp == 0 or default_pp <= 0:
        return rrp
    currency = (row["rrp_currency"] or "").strip()
    try:
        scaled = engine.round_price(Decimal(rrp) * adult_pp / default_pp, currency, increments)
    except engine.PricingError:
        return None
    return min(scaled, Decimal(rrp))


async def catalog_tours(conn: asyncpg.Connection) -> int:
    """The tours AA serves in its catalog (``catalog.v_tour``), the M of "Priced tours N of M"."""
    return int(await conn.fetchval(CATALOG_TOURS_SQL) or 0)


async def adjusted_departures(conn: asyncpg.Connection, plan_ids: Sequence[str], on: date) -> dict[str, list[date]]:
    """``{plan id: start dates}`` of the upcoming departures with an approved price adjustment in force."""
    if not plan_ids:
        return {}
    out: dict[str, list[date]] = {}
    for r in await conn.fetch(ADJUSTED_SQL, sorted(set(plan_ids)), on):
        out.setdefault(r["plan_id"], []).append(r["start_date"])
    return out


def _reason(exc: B2BError, ref: str) -> str:
    """The quote's refusal text without the internal line ref ("line row3: no rate in force …")."""
    return re.sub(rf"^line {re.escape(ref)}: ", "", exc.message)


def chunks(cells: Sequence[Cell]) -> list[list[Cell]]:
    """Cells grouped so one ``price_lines`` call stays within a quote's rate lookup budget."""
    out: list[list[Cell]] = []
    used = 0
    for cell in cells:
        if out and used + cell.lookups <= MAX_RATE_LOOKUPS:
            out[-1].append(cell)
            used += cell.lookups
        else:
            out.append([cell])
            used = cell.lookups
    return out


async def _costs(
    conn: asyncpg.Connection, cells: Sequence[Cell], board: str, skipped: Skipped | None = None
) -> dict[int, LineCost | str]:
    """``{cell no: LineCost or the refusal reason}``: whole chunks first, one cell at a time where a chunk fails.
    ``board``: the policy's default board on the tariff day (bk-069 T9, read once). AA-1477: a cell whose costing
    raises anything but a refusal leaves its plan out (``skipped``); an infrastructure error still raises."""
    out: dict[int, LineCost | str] = {}
    for group in chunks(cells):
        try:
            costs = await price_lines(conn, [c.ask for c in group], default_board=board)
        except INFRA_ERRORS:
            raise
        except Exception as exc:  # noqa: BLE001 — a refusal lists the row; any other error leaves its plan out
            if len(group) > 1:
                for cell in group:
                    out.update(await _costs(conn, [cell], board, skipped))
            elif isinstance(exc, B2BError):
                out[group[0].no] = _reason(exc, group[0].ask.line_ref)
            elif skipped is None:
                raise
            else:
                skipped.add(group[0].row["plan_id"], exc)
                out[group[0].no] = skipped.reasons[group[0].row["plan_id"]]
            continue
        out.update({c.no: lc for c, lc in zip(group, costs, strict=True)})
    return out


def _money(amount: Decimal | None, currency: str) -> dict[str, str] | None:
    return None if amount is None else quotes.money(amount, currency)


def _decimal(value: Decimal) -> str:
    return format(value.quantize(engine.RATIO), "f")


class Skipped:
    """AA-1477: the plans one build left out because building their rows raised, with the first reason of each."""

    def __init__(self) -> None:
        self.reasons: dict[str, str] = {}

    def __contains__(self, plan_id: object) -> bool:
        return plan_id in self.reasons

    def __len__(self) -> int:
        return len(self.reasons)

    @contextmanager
    def guard(self, plan_id: str) -> Iterator[None]:
        """Run one plan's step: an error leaves the plan out (logged with its id), an infrastructure error raises."""
        try:
            yield
        except INFRA_ERRORS:
            raise
        except Exception as exc:  # noqa: BLE001 — any error of one plan's rows must not fail the other plans
            self.add(plan_id, exc)

    def add(self, plan_id: str, exc: Exception) -> None:
        if plan_id in self.reasons:
            return
        self.reasons[plan_id] = f"{type(exc).__name__}: {exc}"[:300]
        log.warning("tariff: plan %s left out: %s", plan_id, self.reasons[plan_id], exc_info=exc)

    def report(self, partner_id: str, on: date) -> None:
        """One Sentry event for the build (never one per plan); no-op when nothing was left out or Sentry is off."""
        if not self.reasons:
            return
        with sentry_sdk.new_scope() as scope:
            scope.set_tag("partner_id", partner_id)
            scope.set_tag("tariff_skipped", len(self.reasons))
            scope.set_extra("skipped_plans", dict(self.reasons))
            scope.set_extra("priced_on", on.isoformat())
            sentry_sdk.capture_message(f"agency tariff: {len(self.reasons)} plan(s) left out", level="warning")

    def view(self) -> list[dict[str, str]]:
        return [{"plan_id": plan, "reason": reason} for plan, reason in sorted(self.reasons.items())]


async def build(
    conn: asyncpg.Connection,
    *,
    partner_id: str,
    currency: str,
    on: date,
    source_id: str | None = None,
    limit: int = MAX_ROWS,
) -> dict[str, Any]:
    """The tariff of one partner in one quote currency on ``on``. Raises B2BError: ``invalid`` when ``currency`` is
    not a quote currency or has no approved FX rate in force on ``on`` (:func:`check_currency`, the caller's choice);
    ``unavailable`` without a b2b rule, without readable pricing data or without a readable catalog (AA's side).
    A plan whose rows raise is left out (:class:`Skipped`, AA-1477)."""
    await check_currency(conn, currency, on)
    offered = await departures_offered(conn, on)
    increments = await rrp_rounding(conn, on)
    try:
        rows = await conn.fetch(ROWS_SQL, on, source_id, limit + 1)
        served = await liveness.states(conn, [r["source_id"] for r in rows], strict=True)
    except CATALOG_ERRORS:
        raise B2BError("unavailable", "the catalog is not readable right now", retry_after_s=60) from None
    truncated = len(rows) > limit
    rows = [r for r in rows[:limit] if (state := served.get(r["source_id"])) is not None and state.served]
    offer = await assortment.for_partner(conn, partner_id)  # AA-1189 D2 (1.13): only the tours the agency is offered
    rows = await assortment.keep_offered(conn, offer, rows)
    # AA-1447 (1.24): a tour priced by DMC packages is priced by the agency's DMC options only, one row set each.
    dmc_offer = await dmc_choice.offer(conn, partner_id, [r["plan_id"] for r in rows if r["components"]], on)
    extra = {plan: options for plan, (_, options) in dmc_offer.items()}
    cuts = await rate_cuts(conn, [r["plan_id"] for r in rows if r["components"]], extra)
    # AA-1091 (bk-055): a row is also cut where its plan's season calendar changes season; each piece is priced with
    # the season of its first day, the same season function as POST /quotes.
    calendars = await seasons.for_plans(conn, [r["plan_id"] for r in rows])
    adjusted = await adjusted_departures(conn, [r["plan_id"] for r in rows], on) if offered else {}

    hand = await hand_price.hand_plans(conn, [r["plan_id"] for r in rows if not r["components"]])
    hand_plans = {plan for plan, sellable in hand.items() if sellable}  # ROWS_SQL lists sellable plans only too
    versions = await hand_price.rows_for(conn, hand_plans, on)
    cells: list[Cell] = []
    hand_cells: list[Cell] = []
    listed: list[tuple[int, dict[str, Any]]] = []  # (row no, unpriced row) of the matrix rows without a price
    skipped = Skipped()  # AA-1477: each plan's rows are built inside a guard
    plan_of = {row_no: row["plan_id"] for row_no, row in enumerate(rows, start=1)}
    for row_no, row in enumerate(rows, start=1):
        with skipped.guard(row["plan_id"]):
            truncated = _matrix_row(row, row_no, on, cuts, calendars, dmc_offer, hand_plans, cells, hand_cells,
                                    listed) or truncated  # fmt: skip
    # A plan left out takes all its cells with it; the cells are numbered again (a cell's number keys its cost).
    cells = [replace(c, no=n) for n, c in enumerate((c for c in cells if c.row["plan_id"] not in skipped), start=1)]
    hand_cells = [c for c in hand_cells if c.row["plan_id"] not in skipped]
    # AA-1075: the same cells with every traveller in a single room (a refusal there only empties the supplement).
    singles = [replace(cell, no=cell.no + len(cells), singles=True) for cell in cells]
    board = await default_board_b2b(conn, on) if cells else None
    costs = await _costs(conn, [*cells, *singles], board, skipped) if board else {}
    # AA-1369 (1.16): what each tour's price includes, read once per plan (the components' nights and meals, CIS text).
    tours = await includes.for_plans(conn, {r["plan_id"]: r["source_id"] for r in rows}, board)
    basis = await quotes.price_basis(
        conn,
        partner_id=partner_id,
        currency=currency,
        cost_currencies=_cost_currencies(costs, versions),
        on=on,
        require_all=False,
    )

    items: list[tuple[int, dict[str, Any]]] = []
    refused: list[tuple[int, dict[str, Any]]] = []
    for cell in cells:
        if cell.row["plan_id"] in skipped:
            continue
        with skipped.guard(cell.row["plan_id"]):
            calendar = calendars.get(cell.row["plan_id"], seasons.EMPTY)
            found = _price_cell(basis, cell, costs[cell.no], costs[cell.no + len(cells)], calendar, increments)
            if isinstance(found, str):
                refused.append((cell.row_no, _unpriced(cell.row, cell.on, cell.end, found)))
                continue
            if cell.dmc is not None:
                _with_dmc(found, cell.dmc, dmc_offer[cell.row["plan_id"]][0].chosen)
            found["availability"] = AVAILABLE  # AA-1356: never on request because of the band's size
            found["departure_adjusted"] = any(cell.on <= d <= cell.end for d in adjusted.get(cell.row["plan_id"], ()))
            items.append((cell.row_no, found))
    _add_hand(basis, hand_cells, versions, calendars, adjusted, items, refused, skipped)
    unpriced = [{**entry, "_plan": plan_of[row_no]} for row_no, entry in listed]
    unpriced.extend(_guarded_join(refused, ("reason",), plan_of, skipped))
    priced = _guarded_join(items, SAME_PRICE, plan_of, skipped)
    unpriced = [u for u in unpriced if u["_plan"] not in skipped]  # a plan left out while joining goes entirely
    priced = [i for i in priced if i["_plan"] not in skipped]
    for entry in (*unpriced, *priced):
        del entry["_plan"]
    joined = includes.attach(priced, rows, tours)
    await simulated.label_tours(conn, joined, lambda item: item["tour"]["source_id"])  # 1.25 (AA-1471)
    early = basis.rule.early_days if basis.rule.early_days and basis.rule.early_discount_pts else None
    skipped.report(partner_id, on)
    return {
        "currency": currency,
        "priced_on": on,
        "basis": BASIS,
        "tier_code": basis.terms.tier_code,
        "fx": {
            "base_currency": engine.BASE_CURRENCY,
            "quote_currency": currency,
            "rate_per_usd": format(basis.fx.selling_rate, "f"),
            "rate_date": basis.fx.as_of.isoformat(),
            "source": basis.fx.source,
        },
        "items": joined,
        "unpriced": unpriced,
        "truncated": truncated,
        # 1.12 (AA-1188): what the CRM says around the rows. AA-1356 (1.14): no party size is quoted on request.
        "group_on_request_min_pax": None,
        "early_booking_days": early,
        "tours_priced": len({i["tour"]["source_id"] for i in joined}),
        "catalog_tours": await assortment.count_or(conn, offer, catalog_tours) if source_id is None else None,
        "skipped": len(skipped),  # AA-1477 (1.26): plans left out because building their rows raised
        "skipped_plans": skipped.view(),  # staff only (never in agency_view): plan id + reason
    }


def _matrix_row(
    row: Any,
    row_no: int,
    on: date,
    cuts: dict[str, Any],
    calendars: dict[str, seasons.Calendar],
    dmc_offer: dict[str, Any],
    hand_plans: set[str],
    cells: list[Cell],
    hand_cells: list[Cell],
    listed: list[tuple[int, dict[str, Any]]],
) -> bool:
    """One matrix row into ``cells`` / ``hand_cells``, or ``listed`` unpriced. True when :data:`MAX_CELLS` stopped it.
    Runs inside the plan's guard (AA-1477): what it raises leaves only this plan out."""
    start = max(row["valid_from"], on)
    if not row["components"]:  # AA-1189 D3: a hand-priced plan is priced from its version rows, else unpriced
        _no_components(row, row_no, start, hand_plans, hand_cells, listed)
        return False
    cal = calendars.get(row["plan_id"], seasons.EMPTY)
    row_cuts = {*cuts.get(row["plan_id"], ()), *cal.cuts(start, day_after(row["valid_to"]))}
    options = list(dmc_offer[row["plan_id"]][1]) if row["plan_id"] in dmc_offer else [None]
    if not options:  # the DMC AA chose for this agency has no ready package: no price, never another DMC's
        listed.append((row_no, _unpriced(row, start, row["valid_to"], NO_DMC_OFFERED)))
        return False
    return _row_cells(row, row_no, pieces(start, row["valid_to"], row_cuts), options, cells)


def _guarded_join(
    pieces_of: Sequence[tuple[int, dict[str, Any]]], same: Sequence[str], plan_of: dict[int, str], skipped: Skipped
) -> list[dict[str, Any]]:
    """:func:`_joined` one matrix row at a time inside its plan's guard (AA-1477); each entry tagged ``_plan``."""
    out: list[dict[str, Any]] = []
    run: list[tuple[int, dict[str, Any]]] = []
    for index, entry in enumerate(pieces_of):
        run.append(entry)
        if index + 1 < len(pieces_of) and pieces_of[index + 1][0] == entry[0]:
            continue
        plan = plan_of[entry[0]]
        if plan not in skipped:
            with skipped.guard(plan):
                out.extend({**joined, "_plan": plan} for joined in _joined(run, same))
        run = []
    return out


def _row_cells(
    row: Any,
    row_no: int,
    spans: list[tuple[date, date]],
    options: Sequence[dmc_choice.Option | None],
    cells: list[Cell],
) -> bool:
    """One components row's cells: one set per DMC price option (AA-1447; ``[None]`` = no DMC choice). True when
    :data:`MAX_CELLS` stopped it (the tariff is truncated)."""
    for option in options:
        for first, last in spans:
            if len(cells) == MAX_CELLS:
                return True
            cells.append(Cell(no=len(cells) + 1, row=row, party=int(row["pax_min"]), on=first, end=last, row_no=row_no,
                              dmc=option))  # fmt: skip
    return False


def _with_dmc(item: dict[str, Any], option: dmc_choice.Option, chosen: str) -> None:
    """AA-1447 (1.24): the row's price option; the matrix RRP is the chosen DMC's, so another DMC's row shows none."""
    item["price_option_ref"] = option.ref
    if option.supplier_id != chosen or option.hotel_swaps:  # AA-1448: the matrix RRP is the DMC hotels' too
        item["rrp_per_person"] = None


def _price_cell(
    basis: quotes.PriceBasis,
    cell: Cell,
    cost: LineCost | str,
    singles: LineCost | str,
    calendar: seasons.Calendar,
    increments: engine.Increments,
) -> dict[str, Any] | str:
    """One tariff row piece priced by the quote engine (twin share, 1.12), with its age and room prices, its RRP on
    the same basis (:func:`twin_rrp`) and its season label; or the reason it cannot be priced."""
    if isinstance(cost, str):
        return cost
    twin = twin_share(cost, cell.party)
    if isinstance(twin, str):
        return twin
    currency = basis.currency
    try:
        season = calendar.season_on(cell.on)
        price = quotes.price_line(basis, twin, cell.row["plan_id"], season=season)
        extras = _by_age_and_room(basis, cell, twin, singles, price, currency, season)
    except engine.PricingError as exc:
        return str(exc)
    supplement = extras["single_supplement_per_person"]
    rrp = twin_rrp(
        cell.row,
        cell.party,
        per_person(price.b2b_price, cell.party, currency),
        None if supplement is None else Decimal(supplement["amount"]),
        increments,
    )
    item = _item(cell, price, currency, rrp)
    if calendar.configured:  # 1.12: the calendar's season of the row's first day, else the matrix label
        item["season"] = season.code
    return {**item, **extras}


def _no_components(
    row: Any,
    row_no: int,
    start: date,
    hand_plans: set[str],
    hand_cells: list[Cell],
    listed: list[tuple[int, dict[str, Any]]],
) -> None:
    """AA-1189 D3: a row of a plan without components is priced from its published version rows when it has some,
    else listed unpriced."""
    if row["plan_id"] in hand_plans:
        hand_cells.append(Cell(len(hand_cells) + 1, row, int(row["pax_min"]), start, row["valid_to"], row_no))
    else:
        listed.append((row_no, _unpriced(row, start, row["valid_to"], "the trip plan has no bookable components")))


def _cost_currencies(costs: dict[int, LineCost | str], versions: Sequence[hand_price.HandRow]) -> set[str]:
    """The currencies the rows need a rate for: the components' costs and the hand-priced version rows."""
    found = {cur for lc in costs.values() if isinstance(lc, LineCost) for _, cur in lc.costs}
    return found | {v.currency for v in versions}


def _add_hand(
    basis: quotes.PriceBasis,
    cells: Sequence[Cell],
    versions: Sequence[hand_price.HandRow],
    calendars: dict[str, seasons.Calendar],
    adjusted: dict[str, list[date]],
    items: list[tuple[int, dict[str, Any]]],
    refused: list[tuple[int, dict[str, Any]]],
    skipped: Skipped,
) -> None:
    """AA-1189 D3: the hand-priced rows into ``items`` (or ``refused``), then every item back in matrix order.
    ``adjusted`` = the adjusted departures of each plan (empty while fixed departures are not offered). Each row is
    priced inside its plan's guard (AA-1477)."""
    for cell in cells:
        plan = cell.row["plan_id"]
        if plan in skipped:
            continue
        with skipped.guard(plan):
            found = _hand_item(basis, cell, versions, calendars.get(plan, seasons.EMPTY))
            if isinstance(found, str):
                refused.append((cell.row_no, _unpriced(cell.row, cell.on, cell.end, found)))
                continue
            found["departure_adjusted"] = any(cell.on <= d <= cell.end for d in adjusted.get(plan, ()))
            items.append((cell.row_no, found))
    items.sort(key=lambda entry: entry[0])
    refused.sort(key=lambda entry: entry[0])


def _hand_item(
    basis: quotes.PriceBasis, cell: Cell, versions: Sequence[hand_price.HandRow], calendar: seasons.Calendar
) -> dict[str, Any] | str:
    """AA-1189 D3: one row of a hand-priced tour, from the version row of the same dates and band (the asked currency
    first), priced by :func:`app.b2b.quotes.price_line` like the tour's quote line; or the reason it is not."""
    row, party, currency = cell.row, cell.party, basis.currency
    same = [
        v
        for v in versions
        if v.plan_id == row["plan_id"] and (v.valid_from, v.valid_to) == (row["valid_from"], row["valid_to"])
    ]
    version = hand_price.pick(same, cell.on, party, currency)
    if version is None:
        return "no published price version for these dates"
    lc, plan = LineCost(kind="trip_plan"), row["plan_id"]
    try:
        price = quotes.price_line(basis, lc, plan, pax=(party, 0, 0), hand=version)
        children = quotes.price_line(basis, lc, plan, pax=(0, party, 0), hand=version).b2b_price
        with_infant = quotes.price_line(basis, lc, plan, pax=(party, 0, 1), hand=version).b2b_price
        alone = quotes.price_line(basis, lc, plan, pax=(party, 0, 0), hand=version, singles=party).b2b_price
    except engine.PricingError as exc:
        return str(exc)
    adult_pp = per_person(price.b2b_price, party, currency)
    supplement = None
    if version.single_supplement_amount is not None:
        supplement = max(per_person(alone, party, currency) - adult_pp, engine.ZERO)
    item = _item(cell, price, currency, row["rrp_amount"])
    if calendar.configured:
        item["season"] = calendar.season_on(cell.on).code
    return {
        **item,
        "child_price_per_person": quotes.money(per_person(children, party, currency), currency),
        "infant_price": quotes.money(max(with_infant - price.b2b_price, engine.ZERO), currency),
        "single_supplement_per_person": _money(supplement, currency),
        "availability": ON_REQUEST if version.provisional else AVAILABLE,
        "price_version_id": version.version_id,
        "provisional": version.provisional,
    }


def _by_age_and_room(
    basis: quotes.PriceBasis,
    cell: Cell,
    cost: LineCost,
    singles: LineCost | str,
    price: quotes.LinePrice,
    currency: str,
    season: seasons.SeasonDay | None = None,
) -> dict[str, Any]:
    """AA-1075 (bk-15): the child price per person, the infant price and the single supplement per person of one
    tariff row, each priced by the quote engine (see the module doc). Raises ``engine.PricingError`` like the row."""
    plan, party = cell.row["plan_id"], cell.party
    adult_pp = per_person(price.b2b_price, party, currency)
    children = quotes.price_line(basis, cost, plan, pax=(0, party, 0), season=season).b2b_price
    with_infant = quotes.price_line(basis, cost, plan, pax=(party, 0, 1), season=season).b2b_price
    supplement: Decimal | None = None
    if isinstance(singles, LineCost):
        try:
            single_pp = per_person(quotes.price_line(basis, singles, plan, season=season).b2b_price, party, currency)
        except engine.PricingError:  # a single room's cost currency without a rate: the row stands, no supplement
            single_pp = None
        supplement = None if single_pp is None else max(single_pp - adult_pp, engine.ZERO)
    return {
        "child_price_per_person": quotes.money(per_person(children, party, currency), currency),
        "infant_price": quotes.money(max(with_infant - price.b2b_price, engine.ZERO), currency),
        "single_supplement_per_person": _money(supplement, currency),
    }


# Two neighbouring pieces of one matrix row with these equal are one tariff row (the later one's valid_to kept).
SAME_PRICE = (
    "price",
    "price_per_person",
    "agency_discount_pct",
    "rate_card_id",
    "child_price_per_person",
    "infant_price",
    "single_supplement_per_person",
    "season",  # 1.12: a calendar season change is its own row even at the same price
    "availability",
    "departure_adjusted",
    "price_option_ref",  # 1.24 (AA-1447): one row set per DMC price option, never joined across options
)


def _joined(pieces_of: Sequence[tuple[int, dict[str, Any]]], same: Sequence[str]) -> list[dict[str, Any]]:
    """Join the neighbouring pieces of one matrix row that answer the same (``same`` keys), in order."""
    out: list[dict[str, Any]] = []
    last_row = None
    for row_no, entry in pieces_of:
        prev = out[-1] if out and last_row == row_no else None
        adjacent = prev is not None and follows(prev["valid_to"], entry["valid_from"])
        if prev is not None and adjacent and all(prev.get(k) == entry.get(k) for k in same):
            prev["valid_to"] = entry["valid_to"]
        else:
            out.append(dict(entry))
        last_row = row_no
    return out


def _tour(row: Any, start: date, end: date) -> dict[str, Any]:
    return {
        "tour": {"source_system": SOURCE_SYSTEM, "source_id": row["source_id"]},
        "title": row["title"],
        "country": row["country"],
        "duration_days": row["duration_days"],
        "season": row["season"],
        "valid_from": start,
        "valid_to": end,
        "pax_min": row["pax_min"],
        "pax_max": row["pax_max"],
    }


def _unpriced(row: Any, start: date, end: date, reason: str) -> dict[str, Any]:
    return {**_tour(row, start, end), "reason": reason[:300]}


def _item(cell: Cell, price: quotes.LinePrice, currency: str, rrp: Decimal | None) -> dict[str, Any]:
    row = cell.row
    rrp_currency = (row["rrp_currency"] or "").strip()
    return {
        **_tour(row, cell.on, cell.end),
        "priced_for_pax": cell.party,
        "priced_for_date": cell.on,
        "price": quotes.money(price.b2b_price, currency),
        "price_per_person": quotes.money(per_person(price.b2b_price, cell.party, currency), currency),
        "agency_discount_pct": _decimal(price.discount),
        "rate_card_id": price.rate_card_id,
        "rrp_per_person": _money(rrp, rrp_currency),
        "price_version_id": None,  # 1.9 (AA-1189 D3): set on a row of a hand-priced tour (_hand_item)
        "provisional": False,
        "price_option_ref": None,  # 1.24 (AA-1447): set on a row of a tour priced by DMC packages (_with_dmc)
    }


def agency_view(tariff: dict[str, Any]) -> dict[str, Any]:
    """The contract body (``booking.b2b.v1`` ``Tariff``): no unpriced rows, no rate card ids."""
    return {
        **{k: tariff[k] for k in ("currency", "priced_on", "basis", "tier_code", "fx", "truncated")},
        # 1.12 (AA-1188)
        **{k: tariff.get(k) for k in ("group_on_request_min_pax", "early_booking_days", "catalog_tours")},
        "tours_priced": tariff.get("tours_priced", 0),
        "skipped": tariff.get("skipped", 0),  # 1.26 (AA-1477): the count only, never a plan id or a reason
        "items": [_agency_item(item) for item in tariff["items"]],
    }


def _agency_item(item: dict[str, Any]) -> dict[str, Any]:
    """One agency row: no rate card id; 1.26 (AA-1477): ``valid_to`` null for a row without an end date."""
    out = {k: v for k, v in item.items() if k != "rate_card_id"}
    if is_open_ended(out.get("valid_to")):
        out["valid_to"] = None
    return out


def _cell(value: Any) -> str:
    text = "" if value is None else str(value)
    return f"'{text}" if text.startswith(FORMULA_START) else text


def to_csv(tariff: dict[str, Any]) -> str:
    """One line per tariff row, columns :data:`CSV_COLUMNS` (an open pax band has an empty ``pax_max``)."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(CSV_COLUMNS)
    for item in tariff["items"]:
        rrp = item["rrp_per_person"]
        writer.writerow(
            _cell(v)
            for v in (
                item["tour"]["source_id"],
                item["title"],
                item["country"],
                item["duration_days"],
                item["season"],
                item["valid_from"],
                NO_END_DATE if is_open_ended(item["valid_to"]) else item["valid_to"],  # AA-1477
                item["pax_min"],
                item["pax_max"],
                item["priced_for_pax"],
                item["price"]["currency"],
                item["price_per_person"]["amount"],
                item["price"]["amount"],
                item["agency_discount_pct"],
                rrp["amount"] if rrp else None,
                rrp["currency"] if rrp else None,
                (item.get("child_price_per_person") or {}).get("amount"),
                (item.get("infant_price") or {}).get("amount"),
                (item.get("single_supplement_per_person") or {}).get("amount"),
                item.get("availability"),
                "true" if item.get("departure_adjusted") else "false",
                *includes.csv_cells(item.get("includes")),
                *(item.get(k) for k in ("price_option_ref", "simulated_label")),  # 1.24 (AA-1447), 1.25 (AA-1471)
            )
        )
    return out.getvalue()


def filename(agency_name: str, currency: str, on: date) -> str:
    """``aa-tariff-<agency slug>-<currency>-<date>.csv`` (ASCII only, for a Content-Disposition header)."""
    slug = re.sub(r"[^a-z0-9]+", "-", agency_name.lower()).strip("-")[:40] or "agency"
    return f"aa-tariff-{slug}-{currency.lower()}-{on.isoformat()}.csv"
