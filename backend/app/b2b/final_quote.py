"""The final quote from the suppliers' confirmed nets (AA-1359, bk-083; Jira PR-33 rule R3, pipeline step 3 to 4).

The first B2B quote is **provisional**: it is priced from AA's stored contract rates before any supplier answered
(AA-1357 asks them). Once every supplier line of a held quote has confirmed (the confirm gate of AA-1358 would pass)
and at least one supplier confirmed **at a new net** (``supplier_requests.status = 'confirmed_new_net'``), Booking
prices the quote again: the **final quote**, a new ``booking.b2b_quotes`` row with its own ``price_hash``.

- **Same margin** (business owner question 4, default A): each line keeps the ratio of its price to its net, so the
  final line price is ``price x new net / old net`` (rounded up like a quote line, :func:`app.b2b.quotes.round_line`).
  The agency discount, the season uplift and the child share already in the line price stay in it. A line priced
  with a zero net (never asked in practice) takes the quote's margin and card fee on the net change instead.
- **A tour priced by hand with no supplier cost on file** (AA-1383): its request item has no net, so the DMC's answer
  is its first net for the tour, not a change to it. Its hand sell price already covers the DMC's cost: a request
  holding such an item never re-prices the agency (:func:`repriceable`). The DMC's net stays on the request
  (``supplier_requests.new_net_amount``) for supplier billing; a request mixing it with priced items of the same DMC
  is left out whole (its one new net cannot be split between the tour and the rest).
- **The new net** of a request is the supplier's total for every item it was asked (the B2B desk records it as one
  amount and a currency). The change (new net - the items' nets as priced, both in USD at the approved rates in force
  on the quote's pricing day, else today's) is shared over the lines of the request by their share of its priced net
  (by item count when the request was priced at zero). The quote's parts and request items are copied onto the final
  quote, their nets scaled by the request's ratio, so the supplier bookings made after the confirm carry the new nets.
- **Every final price applies at once, lower or higher** (business owner meeting of 04/12/2026, decision D4b = option
  C: "when the DMC changes its price, apply it at once and report it to the agency, both when it rises and when it
  falls"). The hold is re-pointed at the final quote (``b2b_holds.quote_id``); its answer (``GET /holds/{id}``) then
  carries the final ``price_hash`` and line prices, and ``final_quote`` reports the change (direction, both totals,
  each line's final and provisional price). There is no acceptance step: in the EU / UK package travel sense the
  agency is the organiser and informs its traveller; AA reports every change to the agency.
- **No free-cancel right** (tech lead decision S305, 05/12/2026, superseding the "legal guard" of the same day): the
  agency is told of every change, up or down, with the price it held at and the new one, and decides what to do on
  clear information. A cancellation after a change follows the booking's normal cancellation policy and fees
  (:mod:`app.b2b.cancellation`); there is no threshold and no zero-fee path. Each row still says whether it was made
  as the agency placed its hold (``stage`` at_hold: the price it holds at) or while the hold was live (after_hold),
  the total the agency held at (``held_total``) and the change over it (``increase_pct``): information only. The
  bk-083 columns ``free_cancel`` / ``free_cancel_above_pct`` are unused (always false / NULL) and the Pricing > Policy
  value ``final_quote_free_cancel_increase_pct`` is retired (:data:`app.pricing.policy_params.RETIRED`).
- **The confirm books at the final price**: a confirm presenting the hash of a provisional quote a final quote of the
  hold replaced is taken as the hold's current quote (:func:`replaced_hashes`), so the agency is never sent back for
  a price it does not decide.
- **When**: after a supplier answer (:func:`settle_for_request`, the B2B desk's answer transaction) for every live
  hold whose quote carries the request, when the agency places a hold on a quote whose suppliers already answered
  (:func:`settle_hold`, ``app.b2b.holds``), after staff withdraw a request, and just before an agency confirm (the
  backstop). Each emits ``hold.final_quote`` (``quote_id`` = the final quote, ``final_status`` applied) to the agency's
  feed, which the CRM shows next to the AA line and rings its bell for. A staff desk booking (AA-1075) books its keyed
  quote and is not re-priced.
- **The hold is kept at the new price** (root ADR 0024 decisions 7c and 12, AA-1355, bk-089;
  :mod:`app.terms.price_hold`): every final quote moves the hold's ``expires_at`` to at least
  ``b2b_hold_after_price_change_hours`` (Pricing > Policy, 48) from now, never later than the earliest lapse of the
  price holds the DMCs behind its new nets stated on their contract (each counted from that DMC's answer), and stores
  the time (``hold_kept_until``) with the values it came from (``terms_basis``). A DMC price hold that already lapsed
  is never passed on: no final quote, and the supplier gate blocks the confirm until staff ask the DMC again
  (:func:`ready`). The extension fields are never touched, and an extension never passes the DMC lapse the final quote
  was kept on (none before a price was passed on); releasing the hold stays free. The agency reads the time in
  ``final_quote.hold_kept_until`` and the hold's ``expires_at``; staff see it on "Waiting for suppliers".
- **A rise is never confirmed unseen** (ADR 0024 decision 7d, contract 1.20): a confirm presenting the hash of a quote
  a final quote replaced books at the final quote only when the final total is not higher than the total of the quote
  that hash names (:func:`stale_rise`); after a rise it is 409 ``final_quote_changed`` with the final quote in the body,
  so the agency re-reads the hold and confirms with the new hash. Totals are compared, not lines: a total that fell
  while one line rose still books with the old hash (the CRM shows every line's change). An expired or released hold
  is 410 ``hold_expired`` before the unseen-rise check (a hash that names no quote of the hold is still 409
  ``price_changed`` first, as before).
- **Never to the agency**: a net, a margin or a supplier. The final quote answer carries prices and the hash only.
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal
from typing import Any

import asyncpg

from app import audit
from app.b2b import agency_pricing, confirm_gate, quotes
from app.b2b.errors import B2BError
from app.pricing import engine, policy_values, repository
from app.terms import price_hold

log = logging.getLogger(__name__)

EVENT = "hold.final_quote"
APPLIED = "applied"  # D4b = C: every final price applies at once (the only status)
STATUSES = (APPLIED,)
LOWER, HIGHER, UNCHANGED = "lower", "higher", "unchanged"
HASH_VERSION = "booking.b2b.v1/final/1"
NET_PLACES = Decimal("0.0001")
PCT_PLACES = Decimal("0.0001")  # technical-constant: precision of a stored percentage (NUMERIC(9, 4))
AT_HOLD, AFTER_HOLD = "at_hold", "after_hold"  # made as the agency placed the hold, or while the hold was live

HOLD_SQL = """
SELECT fh.id::text AS id, fh.partner_id::text AS partner_id, fh.quote_id::text AS quote_id, fh.proposal_ref,
       fh.status, fh.expires_at,
       CASE WHEN fh.status = 'active' AND fh.expires_at <= now() THEN 'expired' ELSE fh.status END AS live_status
FROM booking.b2b_holds fh WHERE fh.id = $1::uuid
"""
HELD_SQL = """
SELECT line_no, line_ref, held_as, departure_id::text AS departure_id
FROM booking.b2b_hold_lines WHERE hold_id = $1::uuid ORDER BY line_no
"""
# Live holds whose quote carries the request (the desk answered it): each may now have its final quote.
REQUEST_HOLDS_SQL = """
SELECT h.id::text AS id FROM booking.b2b_holds h
WHERE h.status = 'active' AND h.expires_at > now()
  AND h.quote_id IN (SELECT i.quote_id FROM booking.supplier_request_items i WHERE i.supplier_request_id = $1::uuid)
ORDER BY h.id
FOR UPDATE OF h
"""
QUOTE_SQL = """
SELECT id::text AS id, partner_id::text AS partner_id, currency::text AS currency, fx_rate_per_usd, fx_buffer_pct,
       margin_applied, card_fee_pct, priced_on, total_b2b_price, price_hash::text AS price_hash, valid_until
FROM booking.b2b_quotes WHERE id = $1::uuid
"""
LINES_SQL = """
SELECT line_no, line_ref, b2b_price, net_cost_usd, agency_discount_pct
FROM booking.b2b_quote_lines WHERE quote_id = $1::uuid ORDER BY line_no
"""
# The items of the quote whose request the supplier confirmed at a new net.
ITEMS_SQL = """
SELECT i.line_no, i.item_no, i.net_amount, i.net_currency::text AS net_currency, r.id::text AS request_id,
       r.new_net_amount, r.new_net_currency::text AS new_net_currency, r.answered_at,
       i.trip_plan_id::text AS trip_plan_id
FROM booking.supplier_request_items i
JOIN booking.supplier_requests r ON r.id = i.supplier_request_id
WHERE i.quote_id = $1::uuid AND r.status = 'confirmed_new_net'
ORDER BY i.line_no, r.id, i.item_no
"""
# When the hold's quote is itself a final quote: when it was made (its supplier answers are already in its prices).
MADE_AT_SQL = "SELECT created_at FROM booking.b2b_final_quotes WHERE final_quote_id = $1::uuid"
FINAL_SQL = """
SELECT ff.id::text AS id, ff.hold_id::text AS hold_id, ff.provisional_quote_id::text AS provisional_quote_id,
       ff.final_quote_id::text AS final_quote_id, ff.currency::text AS currency, ff.provisional_total, ff.final_total,
       ff.direction, ff.status, ff.created_at, ff.stage, ff.held_total, ff.increase_pct, ff.hold_kept_until,
       ff.terms_basis, fq.price_hash::text AS final_hash
FROM booking.b2b_final_quotes ff JOIN booking.b2b_quotes fq ON fq.id = ff.final_quote_id
"""
INSERT_QUOTE_SQL = """
INSERT INTO booking.b2b_quotes
    (partner_id, m2m_client_id, proposal_ref, proposal_version, currency, fx_rate_per_usd, fx_buffer_pct, fx_as_of,
     fx_source, pricing_rule_valid_from, margin_applied, card_fee_pct, rounding, priced_on, total_b2b_price,
     price_hash, valid_until, created_at, partner_tier_code, tier_discount_pct)
SELECT partner_id, m2m_client_id, proposal_ref, proposal_version, currency, fx_rate_per_usd, fx_buffer_pct, fx_as_of,
       fx_source, pricing_rule_valid_from, margin_applied, card_fee_pct, rounding, priced_on, $2, $3,
       greatest(valid_until, $4), $5, partner_tier_code, tier_discount_pct
FROM booking.b2b_quotes WHERE id = $1::uuid
RETURNING id::text
"""
INSERT_LINES_SQL = """
INSERT INTO booking.b2b_quote_lines
    (quote_id, line_no, line_ref, component_id, component_kind, service_date, nights, pax_adult, pax_child, pax_infant,
     rooms, unit, availability, b2b_price, net_cost_usd, supplier_rate_ids, departure_id, agency_discount_pct,
     rate_card_id, price_note, operable_override_id, price_version_id, provisional, operating_supplier_id)
SELECT $2::uuid, l.line_no, l.line_ref, l.component_id, l.component_kind, l.service_date, l.nights, l.pax_adult,
       l.pax_child, l.pax_infant, l.rooms, l.unit, l.availability, n.price, n.net, l.supplier_rate_ids, l.departure_id,
       l.agency_discount_pct, l.rate_card_id, l.price_note, l.operable_override_id, l.price_version_id, l.provisional,
       l.operating_supplier_id
FROM booking.b2b_quote_lines l
JOIN unnest($3::smallint[], $4::numeric[], $5::numeric[]) AS n(line_no, price, net) ON n.line_no = l.line_no
WHERE l.quote_id = $1::uuid
"""
# The parts (AA-1149) of the final quote: the provisional parts, the nets of a request's parts scaled by its ratio.
INSERT_PARTS_SQL = """
INSERT INTO booking.b2b_quote_line_parts
    (quote_id, line_no, part_no, day_no, service_date, hotel_room_type_id, service_id, supplier_id, quantity, nights,
     pax, rooms, net_amount, net_currency, supplier_rate_ids)
SELECT $2::uuid, p.line_no, p.part_no, p.day_no, p.service_date, p.hotel_room_type_id, p.service_id, p.supplier_id,
       p.quantity, p.nights, p.pax, p.rooms,
       CASE WHEN p.net_amount IS NULL THEN NULL
            ELSE round(p.net_amount * coalesce(s.ratio, 1), 2) END,
       p.net_currency, p.supplier_rate_ids
FROM booking.b2b_quote_line_parts p
LEFT JOIN unnest($3::smallint[], $4::smallint[], $5::numeric[]) AS s(line_no, part_no, ratio)
       ON s.line_no = p.line_no AND s.part_no = p.part_no
WHERE p.quote_id = $1::uuid
"""
# The request items of the final quote (its v_supplier_request_lines then reads as the provisional one did); AA-1383:
# a hand-priced tour item keeps its trip_plan_id.
INSERT_ITEMS_SQL = """
INSERT INTO booking.supplier_request_items
    (supplier_request_id, quote_id, line_no, line_ref, item_no, part_nos, hotel_room_type_id, service_id,
     service_date, nights, quantity, pax, rooms, net_amount, net_currency, description, trip_plan_id)
SELECT i.supplier_request_id, $2::uuid, i.line_no, i.line_ref, i.item_no, i.part_nos, i.hotel_room_type_id,
       i.service_id, i.service_date, i.nights, i.quantity, i.pax, i.rooms,
       CASE WHEN i.net_amount IS NULL THEN NULL
            ELSE round(i.net_amount * coalesce(s.ratio, 1), 2) END,
       i.net_currency, i.description, i.trip_plan_id
FROM booking.supplier_request_items i
LEFT JOIN unnest($3::uuid[], $4::numeric[]) AS s(request_id, ratio) ON s.request_id = i.supplier_request_id
WHERE i.quote_id = $1::uuid
"""
# S305: free_cancel / free_cancel_above_pct (bk-083) are unused: left to their defaults (false / NULL), never written.
INSERT_FINAL_SQL = """
INSERT INTO booking.b2b_final_quotes
    (hold_id, partner_id, provisional_quote_id, final_quote_id, currency, provisional_total, final_total, direction,
     status, created_by, stage, held_total, increase_pct, hold_kept_until, terms_basis)
VALUES ($1::uuid, $2::uuid, $3::uuid, $4::uuid, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15::jsonb)
RETURNING id::text
"""
# The total the agency held at: carried by the hold's newest final quote row (none yet: the hold's own quote total).
HELD_TOTAL_SQL = """
SELECT held_total FROM booking.b2b_final_quotes WHERE hold_id = $1::uuid ORDER BY created_at DESC, id DESC LIMIT 1
"""
EVENT_SQL = """
INSERT INTO booking.outbox (stream, event_type, partner_id, hold_id, quote_id, final_status)
VALUES ('b2b', 'hold.final_quote', $1::uuid, $2::uuid, $3::uuid, $4)
"""
# D4b = C: the hold holds the final quote at once; ADR 0024 7c / 12: and runs until the kept time (never the extension
# fields, b2b_holds_extend_chk).
REPOINT_SQL = "UPDATE booking.b2b_holds SET quote_id = $2::uuid, expires_at = $3 WHERE id = $1::uuid"
# The line prices of a quote (the final one, and the provisional one the agency saw before), by line_ref.
QUOTE_PRICES_SQL = """
SELECT line_ref, b2b_price FROM booking.b2b_quote_lines WHERE quote_id = $1::uuid ORDER BY line_no
"""


# ── Pricing (pure) ───────────────────────────────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Item:
    """One item of the quote asked of a supplier that confirmed at a new net, its net as priced in USD."""

    line_no: int
    request_id: str
    net_usd: Decimal


def line_deltas(items: list[Item], new_net_usd: dict[str, Decimal]) -> dict[int, Decimal]:
    """The USD net change of each line: per request, (its new net - its items' nets) shared over its lines by their
    share of the priced net (by item count when the request was priced at zero)."""
    by_request: dict[str, list[Item]] = defaultdict(list)
    for item in items:
        by_request[item.request_id].append(item)
    out: dict[int, Decimal] = defaultdict(lambda: engine.ZERO)
    for request_id, group in by_request.items():
        old = sum((i.net_usd for i in group), start=engine.ZERO)
        delta = new_net_usd[request_id] - old
        for item in group:
            share = item.net_usd / old if old > 0 else Decimal(1) / len(group)
            out[item.line_no] += delta * share
    return dict(out)


def answered_since(rows: list[Any], made_at: datetime | None) -> list[Any]:
    """The new-net rows a final quote does not hold yet: all of them for a provisional quote (``made_at`` None), else
    only the requests answered after the final quote was made. A final quote's request items are copies whose nets
    were scaled and rounded per item, so pricing it again from the answers it already holds would add their rounding
    residue (or, for a request priced at zero, the whole new net) a second time."""
    if made_at is None:
        return list(rows)
    return [r for r in rows if r["answered_at"] is not None and r["answered_at"] > made_at]


def unpriced_tour_requests(rows: list[Any]) -> set[str]:
    """AA-1383: the requests holding a tour priced by hand with no supplier cost on file (a ``trip_plan_id`` item
    with no net). The DMC's new net there is the tour's first net, already inside the hand sell price."""
    return {r["request_id"] for r in rows if r["trip_plan_id"] is not None and r["net_amount"] is None}


def repriceable(rows: list[Any]) -> list[Any]:
    """The new-net rows that may re-price the quote: every request but those of :func:`unpriced_tour_requests`
    (taken whole: one new net for the request cannot be split between the unpriced tour and its other items)."""
    skip = unpriced_tour_requests(rows)
    return [r for r in rows if r["request_id"] not in skip]


def request_ratios(items: list[Item], new_net_usd: dict[str, Decimal]) -> dict[str, Decimal]:
    """{request id: new net / priced net} for the requests priced above zero (their parts and items scale by it)."""
    old: dict[str, Decimal] = defaultdict(lambda: engine.ZERO)
    for item in items:
        old[item.request_id] += item.net_usd
    return {rid: new_net_usd[rid] / total for rid, total in old.items() if total > 0}


@dataclass(frozen=True)
class QuoteBasis:
    """What a stored quote was priced with (the same margin for its final quote)."""

    currency: str
    rate: engine.FxRate | None  # the quote currency's selling rate (None = USD)
    margin: Decimal
    card_fee_pct: Decimal


def final_line_price(
    price: Decimal, net_usd: Decimal, delta_usd: Decimal, discount: Decimal, basis: QuoteBasis
) -> tuple[Decimal, Decimal]:
    """``(final price, final net USD)`` of one line: the line keeps its price-to-net ratio (its own margin, discount
    and child share), rounded up like a quote line; a line with a zero net takes the quote's margin on the change."""
    new_net = max(net_usd + delta_usd, engine.ZERO)
    if delta_usd == 0:
        return price, net_usd
    if net_usd > 0:
        raw = price * new_net / net_usd
    else:
        change = engine.from_usd(engine.sell_price_usd(delta_usd, basis.margin, basis.card_fee_pct), basis.rate)
        raw = price + agency_pricing.apply_discount(change, discount)
    return quotes.round_line(max(raw, engine.ZERO), basis.currency), new_net.quantize(NET_PLACES, ROUND_HALF_UP)


def direction(provisional: Decimal, final: Decimal) -> str:
    """Which way the total moved (bk-083 CHECKs the same rule). Every direction applies at once (D4b = C)."""
    if final > provisional:
        return HIGHER
    if final < provisional:
        return LOWER
    return UNCHANGED


@dataclass(frozen=True)
class Guard:
    """Where a final quote stands against the agency's hold (bk-083 CHECKs the same rules): information for the
    agency, never a right or a threshold (S305)."""

    stage: str
    held_total: Decimal
    increase_pct: Decimal | None  # after_hold: the change over held_total in %, rounded up (None: held at 0)


def increase_pct(held: Decimal, final: Decimal) -> Decimal | None:
    """``(final - held) / held x 100`` rounded up to 4 places (negative for a drop); None when the agency held at
    0."""
    if held <= 0:
        return None
    return ((final - held) * 100 / held).quantize(PCT_PLACES, ROUND_CEILING)


def hold_stage(stage: str, held: Decimal, final: Decimal) -> Guard:
    """The stage of a final quote of ``final``: at_hold holds at the final total; after the hold, the change over
    ``held``."""
    if stage == AT_HOLD:
        return Guard(AT_HOLD, final, None)
    return Guard(AFTER_HOLD, held, increase_pct(held, final))


def final_hash(provisional_hash: str, currency: str, lines: list[tuple[str, Decimal]], total: Decimal) -> str:
    """SHA-256 of a canonical JSON of the provisional hash, the currency, each line's final price and the total: the
    same final quote gives the same hash, any other price another one."""
    payload = {
        "v": HASH_VERSION,
        "of": provisional_hash,
        "currency": currency,
        "lines": [{"line_ref": ref, "b2b_price": format(price, "f")} for ref, price in lines],
        "total": format(total, "f"),
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("ascii")).hexdigest()


# ── Settle ───────────────────────────────────────────────────────────────────────────────────────────────────────


async def _rates(conn: asyncpg.Connection, currencies: set[str], on: date) -> dict[str, engine.FxRate]:
    """Approved plain rates in force on the quote's pricing day, else today (a currency AA had no rate for then).
    A currency with neither is 503 ``unavailable`` (AA-side data missing)."""
    dated = await repository.fx_rates_in_force(conn, currencies, on)
    missing = {c for c in currencies if c != engine.BASE_CURRENCY and c not in dated}
    if missing:
        dated = {**await repository.fx_rates_in_force(conn, missing, datetime.now(UTC).date()), **dated}
    still = sorted(c for c in currencies if c != engine.BASE_CURRENCY and c not in dated)
    if still:
        raise B2BError("unavailable", f"no approved FX rate for {', '.join(still)}: the final quote cannot be priced")
    return {code: d.rate for code, d in dated.items()}


async def ready(conn: asyncpg.Connection, hold: Any, now: datetime | None = None) -> bool:
    """Every supplier line of the hold's quote has said yes (the AA-1358 confirm gate would pass), and no DMC's price
    hold for a new net has lapsed (AA-1355, ADR 0024 decision 12: that price is not passed on; the DMC is asked
    again)."""
    found = await confirm_gate.verdicts(conn, hold["quote_id"], await conn.fetch(HELD_SQL, hold["id"]))
    found = await confirm_gate.mark_lapsed(conn, hold["quote_id"], found, now)
    return not confirm_gate.open_lines(found)


async def price_quote(
    conn: asyncpg.Connection, quote_id: str, rows: list[Any]
) -> tuple[Any, list[tuple[Any, Decimal, Decimal]], list[Item], dict[str, Decimal]]:
    """Price a stored quote again from new-net rows (rows of :data:`ITEMS_SQL` already filtered by
    :func:`answered_since` and :func:`repriceable`): ``(quote row, [(line, final price, final net USD)], items, new
    net USD per request)``. Writes nothing: :func:`settle_hold` stores the result, and the B2B desk's answer preview
    (:mod:`app.b2b.answer_preview`) shows it before staff save the supplier's answer, so both read one rule."""
    quote = await conn.fetchrow(QUOTE_SQL, quote_id)
    rates = await _rates(
        conn,
        {r["net_currency"] for r in rows if r["net_currency"]} | {r["new_net_currency"] for r in rows},
        quote["priced_on"],
    )
    items = [
        Item(r["line_no"], r["request_id"],
             engine.to_usd(Decimal(r["net_amount"]), r["net_currency"], rates) if r["net_amount"] is not None
             else engine.ZERO)
        for r in rows
    ]  # fmt: skip
    new_net = {r["request_id"]: engine.to_usd(Decimal(r["new_net_amount"]), r["new_net_currency"], rates) for r in rows}
    deltas = line_deltas(items, new_net)
    basis = QuoteBasis(
        currency=quote["currency"],
        rate=None
        if quote["currency"] == engine.BASE_CURRENCY
        else engine.FxRate(quote["currency"], Decimal(quote["fx_rate_per_usd"]), Decimal(quote["fx_buffer_pct"])),
        margin=Decimal(quote["margin_applied"]),
        card_fee_pct=Decimal(quote["card_fee_pct"]),
    )
    lines = await conn.fetch(LINES_SQL, quote_id)
    priced = [
        (line, *final_line_price(Decimal(line["b2b_price"]), Decimal(line["net_cost_usd"]),
                                 deltas.get(line["line_no"], engine.ZERO), Decimal(line["agency_discount_pct"]), basis))
        for line in lines
    ]  # fmt: skip
    return quote, priced, items, new_net


async def settle_for_request(conn: asyncpg.Connection, request_id: str, actor: str) -> int:
    """After a supplier answer: the final quote of every live hold whose quote carries the request. Returns how many
    final quotes were made."""
    made = 0
    for row in await conn.fetch(REQUEST_HOLDS_SQL, request_id):
        if await settle_hold(conn, row["id"], actor) is not None:
            made += 1
    return made


async def settle_hold(
    conn: asyncpg.Connection,
    hold_id: str,
    actor: str,
    now: datetime | None = None,
    *,
    at_placement: bool = False,
) -> str | None:
    """Make the hold's final quote when its suppliers all said yes and one gave a new net that changes a price.
    Returns the final quote's status, or None when there is nothing to do (not ready, no new net, the price stays,
    or the hold's quote already has its final quote). A hold that already holds a final quote is priced again only
    from a supplier answer given after that final quote was made (:func:`answered_since`): the backstop before every
    confirm, a confirm retried after a 409 and a later withdraw find nothing new and leave the price as reported.
    ``at_placement``: the agency is placing the hold in this transaction (stage at_hold: the price it holds at);
    every other caller prices a live hold (after_hold)."""
    now = now or datetime.now(UTC)
    hold = await conn.fetchrow(HOLD_SQL, hold_id)
    if hold is None or hold["live_status"] != "active":
        return None
    done = await conn.fetchval(
        "SELECT 1 FROM booking.b2b_final_quotes WHERE hold_id = $1::uuid AND provisional_quote_id = $2::uuid",
        hold["id"],
        hold["quote_id"],
    )
    if done or not await ready(conn, hold, now):
        return None
    made_at = await conn.fetchval(MADE_AT_SQL, hold["quote_id"])
    answered = answered_since(await conn.fetch(ITEMS_SQL, hold["quote_id"]), made_at)
    rows = repriceable(answered)
    if len(rows) < len(answered):
        log.info(
            "b2b_final_quote_unpriced_tour_kept hold=%s quote=%s requests=%s",
            hold["id"],
            hold["quote_id"],
            len(unpriced_tour_requests(answered)),
        )
    if not rows:
        return None
    quote, priced, items, new_net = await price_quote(conn, hold["quote_id"], rows)
    if all(price == Decimal(line["b2b_price"]) for line, price, _ in priced):
        log.info("b2b_final_quote_unchanged hold=%s quote=%s", hold["id"], hold["quote_id"])
        return None
    stage = AT_HOLD if at_placement else AFTER_HOLD
    try:
        return await _store(conn, hold, quote, priced, request_ratios(items, new_net), actor, now, stage)
    except price_hold.PriceHoldLapsed as exc:  # ready() saw it first; kept as the last word before any write
        # Raised before any write; ready() and _store() share ``now``, so this is defensive only. Staff still see it
        # in the audit log when only this path fires (the price was not passed on).
        log.warning("b2b_final_quote_price_hold_lapsed hold=%s request=%s", hold["id"], exc.hold.request_id)
        await audit.record(
            conn,
            actor_type="system",
            actor_ref=actor[:128],
            action="b2b_hold.final_quote_price_hold_lapsed",
            entity_type="b2b_hold",
            entity_id=hold["id"],
            after={"quote_id": hold["quote_id"], "request_id": exc.hold.request_id,
                   "lapsed_at": _iso(exc.hold.until(now))},
            entity_label=f"hold {hold['id'][:8]}",
            summary="Final quote not made: a supplier's price hold for its new net lapsed; ask the supplier again",
        )  # fmt: skip
        return None


async def _guard(conn: asyncpg.Connection, hold: Any, stage: str, provisional: Decimal, total: Decimal) -> Guard:
    """The stage, the total the agency held at and the change over it (no policy value is read: S305)."""
    if stage == AT_HOLD:
        return hold_stage(AT_HOLD, total, total)
    carried = await conn.fetchval(HELD_TOTAL_SQL, hold["id"])
    return hold_stage(AFTER_HOLD, Decimal(carried) if carried is not None else provisional, total)


async def copy_priced(
    conn: asyncpg.Connection,
    quote: Any,
    priced: list[tuple[Any, Decimal, Decimal]],
    ratios: dict[str, Decimal],
    *,
    total: Decimal,
    digest: str,
    until: datetime,
    now: datetime,
) -> str:
    """Store the priced copy of ``quote`` (its lines at the final prices, its parts and request items with the new
    nets scaled by each request's ratio) and return its id. AA-1365: an amendment's final quote uses it too."""
    final_id = await conn.fetchval(INSERT_QUOTE_SQL, quote["id"], total, digest, until, now)
    await conn.execute(
        INSERT_LINES_SQL,
        quote["id"],
        final_id,
        [line["line_no"] for line, _, _ in priced],
        [price for _, price, _ in priced],
        [net for _, _, net in priced],
    )
    part_keys = await conn.fetch(
        "SELECT i.line_no, unnest(i.part_nos) AS part_no, i.supplier_request_id::text AS request_id"
        " FROM booking.supplier_request_items i WHERE i.quote_id = $1::uuid",
        quote["id"],
    )
    scaled = [(p["line_no"], p["part_no"], ratios[p["request_id"]]) for p in part_keys if p["request_id"] in ratios]
    await conn.execute(
        INSERT_PARTS_SQL, quote["id"], final_id, [s[0] for s in scaled], [s[1] for s in scaled], [s[2] for s in scaled]
    )
    await conn.execute(INSERT_ITEMS_SQL, quote["id"], final_id, list(ratios), list(ratios.values()))
    return final_id


async def _store(
    conn: asyncpg.Connection,
    hold: Any,
    quote: Any,
    priced: list[tuple[Any, Decimal, Decimal]],
    ratios: dict[str, Decimal],
    actor: str,
    now: datetime,
    stage: str,
) -> str:
    provisional = Decimal(quote["total_b2b_price"])
    total = sum((price for _, price, _ in priced), start=engine.ZERO)
    guard = await _guard(conn, hold, stage, provisional, total)
    digest = final_hash(quote["price_hash"], quote["currency"], [(line["line_ref"], p) for line, p, _ in priced], total)
    moved = direction(provisional, total)
    try:
        kept = await price_hold.for_final_quote(conn, hold["id"], quote["id"], hold["expires_at"], now)
    except policy_values.PolicyUnavailable as exc:  # AA-side data missing: like a missing FX rate (503)
        raise B2BError("unavailable", f"the hold after a price change cannot be set: {exc}") from None
    final_id = await copy_priced(conn, quote, priced, ratios, total=total, digest=digest, until=kept.until, now=now)
    row_id = await conn.fetchval(
        INSERT_FINAL_SQL,
        hold["id"],
        hold["partner_id"],
        quote["id"],
        final_id,
        quote["currency"],
        provisional,
        total,
        moved,
        APPLIED,
        actor[:128],
        guard.stage,
        guard.held_total,
        guard.increase_pct,
        kept.until,
        json.dumps(kept.basis, sort_keys=True),
    )
    await conn.execute(REPOINT_SQL, hold["id"], final_id, kept.until)  # D4b = C: it applies at once, up or down
    await conn.execute(EVENT_SQL, hold["partner_id"], hold["id"], final_id, APPLIED)
    await audit.record(
        conn,
        actor_type="system",
        actor_ref=actor[:128],
        action=f"b2b_hold.final_quote_{APPLIED}",
        entity_type="b2b_hold",
        entity_id=hold["id"],
        before={"quote_id": quote["id"], "total": str(provisional), "expires_at": hold["expires_at"].isoformat()},
        after={"quote_id": final_id, "total": str(total), "direction": moved, "final_quote": row_id,
               "stage": guard.stage, "held_total": str(guard.held_total), "expires_at": kept.until.isoformat(),
               "hold_kept_by": kept.basis["limited_by"]},
        entity_label=f"hold {hold['id'][:8]}",
        summary=f"Final quote from the suppliers' confirmed nets applied: {provisional} -> {total} {quote['currency']}"
        f" ({moved}; the agency is told; hold kept until {kept.until.isoformat(timespec='minutes')})",
    )  # fmt: skip
    log.info(
        "b2b_final_quote hold=%s final=%s direction=%s stage=%s",
        hold["id"], final_id, moved, guard.stage,
    )  # fmt: skip
    return APPLIED


# ── Read ─────────────────────────────────────────────────────────────────────────────────────────────────────────


async def latest(conn: asyncpg.Connection, hold_id: str) -> Any:
    """The hold's newest final quote row, or None."""
    return await conn.fetchrow(
        FINAL_SQL + " WHERE ff.hold_id = $1::uuid ORDER BY ff.created_at DESC, ff.id LIMIT 1", hold_id
    )


def _pct(value: Any) -> str | None:
    return None if value is None else format(Decimal(value).normalize(), "f")


async def hold_part(conn: asyncpg.Connection, hold_id: str) -> dict[str, Any] | None:
    """The contract ``FinalQuote`` of a hold answer (1.19): null when Booking never priced the hold again."""
    row = await latest(conn, hold_id)
    if row is None:
        return None
    currency = row["currency"]
    prices = await conn.fetch(QUOTE_PRICES_SQL, row["final_quote_id"])
    before = {p["line_ref"]: p["b2b_price"] for p in await conn.fetch(QUOTE_PRICES_SQL, row["provisional_quote_id"])}
    return {
        "status": row["status"],
        "direction": row["direction"],
        "provisional_quote_id": row["provisional_quote_id"],
        "quote_id": row["final_quote_id"],
        "price_hash": row["final_hash"],
        "provisional_total": quotes.money(Decimal(row["provisional_total"]), currency),
        "total_b2b_price": quotes.money(Decimal(row["final_total"]), currency),
        "lines": [_line_out(p["line_ref"], p["b2b_price"], before.get(p["line_ref"]), currency) for p in prices],
        # Information for the agency's decision (S305: no free-cancel right, contract 1.19): the total it held at and
        # the change over it after the hold.
        "stage": row["stage"],
        "held_total": quotes.money(Decimal(row["held_total"]), currency),
        "increase_pct": _pct(row["increase_pct"]) if row["stage"] == AFTER_HOLD else None,
        # 1.20 (ADR 0024 7c / 12, bk-089): the time the agency's hold at this price runs until (null before bk-089).
        "hold_kept_until": _iso(row["hold_kept_until"]),
    }


def _iso(value: datetime | None) -> str | None:
    """UTC with a ``Z``, as the routers serialise a datetime (the 409 body is built here, not by a response model)."""
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z") if value is not None else None


def _line_out(ref: str, price: Any, provisional: Any, currency: str) -> dict[str, Any]:
    out: dict[str, Any] = {"line_ref": ref, "b2b_price": quotes.money(Decimal(price), currency)}
    if provisional is not None:
        out["provisional_b2b_price"] = quotes.money(Decimal(provisional), currency)
    return out


def staff_part(row: Any) -> dict[str, Any] | None:
    """The staff view of a hold's final quote (the "Waiting for suppliers" tab)."""
    if row is None:
        return None
    return {
        "status": row["status"],
        "direction": row["direction"],
        "currency": row["currency"],
        "provisional_total": format(Decimal(row["provisional_total"]), "f"),
        "final_total": format(Decimal(row["final_total"]), "f"),
        # AA-1355 (bk-089): the hold kept at this price, and which rule set it (agency / hold / dmc / departure).
        "hold_kept_until": _iso(row["hold_kept_until"]),
        "hold_kept_by": _basis(row["terms_basis"]).get("limited_by"),
        "dmc_not_stated": _basis(row["terms_basis"]).get("dmc_not_stated"),
    }


def _basis(value: Any) -> dict[str, Any]:
    stored = json.loads(value) if isinstance(value, str) else value
    return stored if isinstance(stored, dict) else {}


async def provisional_of(conn: asyncpg.Connection, hold_id: str) -> set[str]:
    """Every provisional quote a hold was priced again from (a replay of ``POST /holds`` may still name it)."""
    rows = await conn.fetch(
        "SELECT provisional_quote_id::text AS id FROM booking.b2b_final_quotes WHERE hold_id = $1::uuid", hold_id
    )
    return {r["id"] for r in rows}


async def replaced_hashes(conn: asyncpg.Connection, hold_id: str) -> set[str]:
    """The hashes of every provisional quote a final quote of the hold replaced: a confirm presenting one books at the
    hold's final quote (D4b = C: the change applied at once, the agency was told; it never has to accept it)."""
    rows = await conn.fetch(
        "SELECT q.price_hash::text AS price_hash FROM booking.b2b_final_quotes ff"
        " JOIN booking.b2b_quotes q ON q.id = ff.provisional_quote_id WHERE ff.hold_id = $1::uuid",
        hold_id,
    )
    return {r["price_hash"] for r in rows}


STALE_SQL = """
SELECT q.total_b2b_price FROM booking.b2b_final_quotes ff JOIN booking.b2b_quotes q ON q.id = ff.provisional_quote_id
WHERE ff.hold_id = $1::uuid AND q.price_hash = $2
ORDER BY ff.created_at DESC LIMIT 1
"""


async def refuse_unseen_rise(conn: asyncpg.Connection, hold_id: str, price_hash: str, quote: Any) -> None:
    """409 ``final_quote_changed`` (ADR 0024 7d, contract 1.20) when :func:`stale_rise`: the body carries the hold's
    current ``price_hash`` and its ``final_quote`` (as ``Hold.final_quote``), so the agency re-reads and confirms."""
    if await stale_rise(conn, hold_id, price_hash, quote["total_b2b_price"]):
        raise B2BError(
            "final_quote_changed",
            "AA's final price for this hold is higher than the price this hash names; read the hold and confirm with"
            " its current price_hash",
            price_hash=quote["price_hash"],
            final_quote=await hold_part(conn, hold_id),
        )


async def stale_rise(conn: asyncpg.Connection, hold_id: str, price_hash: str, current_total: Any) -> bool:
    """ADR 0024 decision 7d: the confirm presents the hash of a quote a final quote of the hold replaced, and the hold's
    current total is higher than that quote's: a rise the agency has not seen (409 ``final_quote_changed``). After a
    fall (or no change) the old hash still books at the final quote."""
    seen = await conn.fetchval(STALE_SQL, hold_id, price_hash)
    return seen is not None and Decimal(current_total) > Decimal(seen)
