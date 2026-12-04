"""The final quote from the suppliers' confirmed nets (AA-1359, bk-083; Jira PR-33 rule R3, pipeline step 3 to 4).

The first B2B quote is **provisional**: it is priced from AA's stored contract rates before any supplier answered
(AA-1357 asks them). Once every supplier line of a held quote has confirmed (the confirm gate of AA-1358 would pass)
and at least one supplier confirmed **at a new net** (``supplier_requests.status = 'confirmed_new_net'``), Booking
prices the quote again: the **final quote**, a new ``booking.b2b_quotes`` row with its own ``price_hash``.

- **Same margin** (business owner question 4, default A): each line keeps the ratio of its price to its net, so the
  final line price is ``price x new net / old net`` (rounded up like a quote line, :func:`app.b2b.quotes.round_line`).
  The agency discount, the season uplift and the child share already in the line price stay in it. A line priced
  with a zero net (never asked in practice) takes the quote's margin and card fee on the net change instead.
- **The new net** of a request is the supplier's total for every item it was asked (the B2B desk records it as one
  amount and a currency). The change (new net - the items' nets as priced, both in USD at the approved rates in force
  on the quote's pricing day, else today's) is shared over the lines of the request by their share of its priced net
  (by item count when the request was priced at zero). The quote's parts and request items are copied onto the final
  quote, their nets scaled by the request's ratio, so the supplier bookings made after the confirm carry the new nets.
- **Lower or equal applies at once**: the hold is re-pointed at the final quote (``b2b_holds.quote_id``); its answer
  (``GET /holds/{id}``) then carries the final ``price_hash`` and line prices, and a confirm presenting the
  provisional hash is 409 ``price_changed`` (with the final hash).
- **Higher needs the agency again**: above ``final_quote_accept_increase_pct`` of the provisional total (Pricing >
  Policy, seeded 0: any increase) the final quote is ``awaiting_acceptance``. The confirm is 409
  ``final_quote_not_accepted`` until the agency accepts it (``POST /holds/{id}/final-quote/accept`` with its hash:
  the hold is re-pointed at it) or declines it (``POST /holds/{id}/final-quote/decline``: the hold is released at no
  charge, the live supplier requests of the agency request are cancelled ``agency_declined`` and staff are told to
  thank the suppliers). Nothing was booked yet, so a decline costs the agency nothing.
- **When**: after a supplier answer (:func:`settle_for_request`, the B2B desk's answer transaction) for every live
  hold whose quote carries the request, and when the agency places a hold on a quote whose suppliers already answered
  (:func:`settle_hold`, ``app.b2b.holds``). Each emits ``hold.final_quote`` (``quote_id`` = the final quote,
  ``final_status``) to the agency's feed. A staff desk booking (AA-1075) books its keyed quote and is not re-priced.
- **Never to the agency**: a net, a margin or a supplier. The final quote answer carries prices and the hash only.
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

import asyncpg

from app import audit
from app.b2b import agency_pricing, confirm_gate, quotes
from app.b2b.errors import B2BError
from app.notifications import service as notifications
from app.pricing import engine, policy_values, repository

log = logging.getLogger(__name__)

ACCEPT_INCREASE_PCT = "final_quote_accept_increase_pct"
EVENT = "hold.final_quote"
APPLIED, AWAITING, ACCEPTED, DECLINED = "applied", "awaiting_acceptance", "accepted", "declined"
STATUSES = (APPLIED, AWAITING, ACCEPTED, DECLINED)
LOWER, HIGHER = "lower", "higher"
HASH_VERSION = "booking.b2b.v1/final/1"
NOT_ACCEPTED = "final_quote_not_accepted"
NOT_PENDING = "final_quote_not_pending"
DECLINED_TYPE = "final_quote.declined"
NET_PLACES = Decimal("0.0001")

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
       r.new_net_amount, r.new_net_currency::text AS new_net_currency
FROM booking.supplier_request_items i
JOIN booking.supplier_requests r ON r.id = i.supplier_request_id
WHERE i.quote_id = $1::uuid AND r.status = 'confirmed_new_net'
ORDER BY i.line_no, r.id, i.item_no
"""
FINAL_SQL = """
SELECT ff.id::text AS id, ff.hold_id::text AS hold_id, ff.provisional_quote_id::text AS provisional_quote_id,
       ff.final_quote_id::text AS final_quote_id, ff.currency::text AS currency, ff.provisional_total, ff.final_total,
       ff.direction, ff.status, ff.accept_increase_pct, ff.decided_at, ff.created_at,
       fq.price_hash::text AS final_hash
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
     rate_card_id, price_note, operable_override_id, price_version_id, provisional)
SELECT $2::uuid, l.line_no, l.line_ref, l.component_id, l.component_kind, l.service_date, l.nights, l.pax_adult,
       l.pax_child, l.pax_infant, l.rooms, l.unit, l.availability, n.price, n.net, l.supplier_rate_ids, l.departure_id,
       l.agency_discount_pct, l.rate_card_id, l.price_note, l.operable_override_id, l.price_version_id, l.provisional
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
# The request items of the final quote (its v_supplier_request_lines then reads as the provisional one did).
INSERT_ITEMS_SQL = """
INSERT INTO booking.supplier_request_items
    (supplier_request_id, quote_id, line_no, line_ref, item_no, part_nos, hotel_room_type_id, service_id,
     service_date, nights, quantity, pax, rooms, net_amount, net_currency, description)
SELECT i.supplier_request_id, $2::uuid, i.line_no, i.line_ref, i.item_no, i.part_nos, i.hotel_room_type_id,
       i.service_id, i.service_date, i.nights, i.quantity, i.pax, i.rooms,
       CASE WHEN i.net_amount IS NULL THEN NULL
            ELSE round(i.net_amount * coalesce(s.ratio, 1), 2) END,
       i.net_currency, i.description
FROM booking.supplier_request_items i
LEFT JOIN unnest($3::uuid[], $4::numeric[]) AS s(request_id, ratio) ON s.request_id = i.supplier_request_id
WHERE i.quote_id = $1::uuid
"""
INSERT_FINAL_SQL = """
INSERT INTO booking.b2b_final_quotes
    (hold_id, partner_id, provisional_quote_id, final_quote_id, currency, provisional_total, final_total, direction,
     accept_increase_pct, status, created_by)
VALUES ($1::uuid, $2::uuid, $3::uuid, $4::uuid, $5, $6, $7, $8, $9, $10, $11)
RETURNING id::text
"""
EVENT_SQL = """
INSERT INTO booking.outbox (stream, event_type, partner_id, hold_id, quote_id, final_status)
VALUES ('b2b', 'hold.final_quote', $1::uuid, $2::uuid, $3::uuid, $4)
"""
REPOINT_SQL = "UPDATE booking.b2b_holds SET quote_id = $2::uuid WHERE id = $1::uuid"
DECLINE_REQUESTS_SQL = """
UPDATE booking.supplier_requests
SET status = 'cancelled', cancelled_at = now(), cancelled_by = $3, cancel_reason = 'agency_declined',
    next_reminder_at = NULL
WHERE partner_id = $1::uuid AND proposal_ref = $2 AND status IN ('open', 'confirmed', 'confirmed_new_net')
  AND id IN (SELECT i.supplier_request_id FROM booking.supplier_request_items i WHERE i.quote_id = ANY($4::uuid[]))
RETURNING id::text, code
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


def judge(provisional: Decimal, final: Decimal, accept_increase_pct: Decimal) -> tuple[str, str]:
    """``(direction, status)``: lower or equal applies; higher applies only within ``accept_increase_pct`` % of the
    provisional total (0 = any increase waits for the agency)."""
    if final <= provisional:
        return LOWER, APPLIED
    if provisional > 0 and (final - provisional) * 100 <= provisional * accept_increase_pct:
        return HIGHER, APPLIED
    return HIGHER, AWAITING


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


async def ready(conn: asyncpg.Connection, hold: Any) -> bool:
    """Every supplier line of the hold's quote has said yes (the AA-1358 confirm gate would pass)."""
    found = await confirm_gate.verdicts(conn, hold["quote_id"], await conn.fetch(HELD_SQL, hold["id"]))
    return not confirm_gate.open_lines(found)


async def settle_for_request(conn: asyncpg.Connection, request_id: str, actor: str) -> int:
    """After a supplier answer: the final quote of every live hold whose quote carries the request. Returns how many
    final quotes were made."""
    made = 0
    for row in await conn.fetch(REQUEST_HOLDS_SQL, request_id):
        if await settle_hold(conn, row["id"], actor) is not None:
            made += 1
    return made


async def settle_hold(conn: asyncpg.Connection, hold_id: str, actor: str, now: datetime | None = None) -> str | None:
    """Make the hold's final quote when its suppliers all said yes and one gave a new net that changes a price.
    Returns the final quote's status, or None when there is nothing to do (not ready, no new net, the price stays,
    or the hold's quote already has its final quote)."""
    hold = await conn.fetchrow(HOLD_SQL, hold_id)
    if hold is None or hold["live_status"] != "active":
        return None
    done = await conn.fetchval(
        "SELECT 1 FROM booking.b2b_final_quotes WHERE hold_id = $1::uuid AND provisional_quote_id = $2::uuid",
        hold["id"],
        hold["quote_id"],
    )
    if done or not await ready(conn, hold):
        return None
    rows = await conn.fetch(ITEMS_SQL, hold["quote_id"])
    if not rows:
        return None
    quote = await conn.fetchrow(QUOTE_SQL, hold["quote_id"])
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
    lines = await conn.fetch(LINES_SQL, hold["quote_id"])
    priced = [
        (line, *final_line_price(Decimal(line["b2b_price"]), Decimal(line["net_cost_usd"]),
                                 deltas.get(line["line_no"], engine.ZERO), Decimal(line["agency_discount_pct"]), basis))
        for line in lines
    ]  # fmt: skip
    if all(price == Decimal(line["b2b_price"]) for line, price, _ in priced):
        log.info("b2b_final_quote_unchanged hold=%s quote=%s", hold["id"], hold["quote_id"])
        return None
    return await _store(conn, hold, quote, priced, request_ratios(items, new_net), actor, now or datetime.now(UTC))


async def _store(
    conn: asyncpg.Connection,
    hold: Any,
    quote: Any,
    priced: list[tuple[Any, Decimal, Decimal]],
    ratios: dict[str, Decimal],
    actor: str,
    now: datetime,
) -> str:
    provisional = Decimal(quote["total_b2b_price"])
    total = sum((price for _, price, _ in priced), start=engine.ZERO)
    digest = final_hash(quote["price_hash"], quote["currency"], [(line["line_ref"], p) for line, p, _ in priced], total)
    try:
        policy = await policy_values.require(conn, now.date(), ACCEPT_INCREASE_PCT)
        accept_pct = policy.decimal(ACCEPT_INCREASE_PCT)
    except policy_values.PolicyUnavailable as exc:  # no default in code (S279): AA-side data missing
        log.warning("b2b_final_quote_policy_unavailable error=%s", exc)
        raise B2BError("unavailable", f"{ACCEPT_INCREASE_PCT} is not set (Pricing > Policy)") from None
    direction, status = judge(provisional, total, accept_pct)
    final_id = await conn.fetchval(INSERT_QUOTE_SQL, quote["id"], total, digest, hold["expires_at"], now)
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
    row_id = await conn.fetchval(
        INSERT_FINAL_SQL,
        hold["id"],
        hold["partner_id"],
        quote["id"],
        final_id,
        quote["currency"],
        provisional,
        total,
        direction,
        accept_pct,
        status,
        actor[:128],
    )
    if status == APPLIED:
        await conn.execute(REPOINT_SQL, hold["id"], final_id)
    await conn.execute(EVENT_SQL, hold["partner_id"], hold["id"], final_id, status)
    await audit.record(
        conn,
        actor_type="system",
        actor_ref=actor[:128],
        action=f"b2b_hold.final_quote_{status}",
        entity_type="b2b_hold",
        entity_id=hold["id"],
        before={"quote_id": quote["id"], "total": str(provisional)},
        after={"quote_id": final_id, "total": str(total), "direction": direction, "final_quote": row_id,
               "accept_increase_pct": str(accept_pct)},
        entity_label=f"hold {hold['id'][:8]}",
        summary=f"Final quote from the suppliers' confirmed nets: {provisional} -> {total} {quote['currency']}"
        f" ({status.replace('_', ' ')})",
    )  # fmt: skip
    log.info("b2b_final_quote hold=%s final=%s direction=%s status=%s", hold["id"], final_id, direction, status)
    return status


# ── Read ─────────────────────────────────────────────────────────────────────────────────────────────────────────


async def latest(conn: asyncpg.Connection, hold_id: str) -> Any:
    """The hold's newest final quote row, or None."""
    return await conn.fetchrow(
        FINAL_SQL + " WHERE ff.hold_id = $1::uuid ORDER BY ff.created_at DESC, ff.id LIMIT 1", hold_id
    )


async def awaiting(conn: asyncpg.Connection, hold_id: str, *, lock: bool = False) -> Any:
    """The hold's final quote waiting for the agency, or None."""
    sql = FINAL_SQL + " WHERE ff.hold_id = $1::uuid AND ff.status = 'awaiting_acceptance'"
    return await conn.fetchrow(sql + (" FOR UPDATE OF ff" if lock else ""), hold_id)


async def hold_part(conn: asyncpg.Connection, hold_id: str) -> dict[str, Any] | None:
    """The contract ``FinalQuote`` of a hold answer (1.18): null when Booking never priced the hold again."""
    row = await latest(conn, hold_id)
    if row is None:
        return None
    currency = row["currency"]
    prices = await conn.fetch(
        "SELECT line_ref, b2b_price FROM booking.b2b_quote_lines WHERE quote_id = $1::uuid ORDER BY line_no",
        row["final_quote_id"],
    )
    return {
        "status": row["status"],
        "direction": row["direction"],
        "provisional_quote_id": row["provisional_quote_id"],
        "quote_id": row["final_quote_id"],
        "price_hash": row["final_hash"],
        "provisional_total": quotes.money(Decimal(row["provisional_total"]), currency),
        "total_b2b_price": quotes.money(Decimal(row["final_total"]), currency),
        "lines": [
            {"line_ref": p["line_ref"], "b2b_price": quotes.money(Decimal(p["b2b_price"]), currency)} for p in prices
        ],  # fmt: skip
        "decided_at": row["decided_at"].isoformat() if row["decided_at"] else None,
    }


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
    }


async def provisional_of(conn: asyncpg.Connection, hold_id: str) -> set[str]:
    """Every provisional quote a hold was priced again from (a replay of ``POST /holds`` may still name it)."""
    rows = await conn.fetch(
        "SELECT provisional_quote_id::text AS id FROM booking.b2b_final_quotes WHERE hold_id = $1::uuid", hold_id
    )
    return {r["id"] for r in rows}


def refusal(row: Any) -> B2BError:
    """409 ``final_quote_not_accepted``: the confirm waits for the agency to accept the higher final price."""
    return B2BError(
        NOT_ACCEPTED,
        f"AA's final price is {row['final_total']} {row['currency']} (the provisional price was"
        f" {row['provisional_total']}); accept it (POST /holds/{{hold_id}}/final-quote/accept) or decline it before"
        " confirming",
        price_hash=row["final_hash"],
    )


# ── The agency decides ───────────────────────────────────────────────────────────────────────────────────────────


async def accept(pool: asyncpg.Pool, caller: Any, hold_id: str, *, price_hash: str) -> str:
    """The agency accepts the higher final price: the hold books at the final quote. A repeat of an accepted one is
    answered again. Returns the hold id (the router answers the hold)."""
    async with pool.acquire() as conn, conn.transaction():
        hold = await _own_hold(conn, caller, hold_id)
        row = await awaiting(conn, hold["id"], lock=True)
        if row is None:
            done = await latest(conn, hold["id"])
            if done is not None and done["status"] == ACCEPTED and done["final_hash"] == price_hash:
                return hold["id"]
            raise B2BError(NOT_PENDING, "the hold has no final quote waiting for the agency")
        _live(hold)
        if row["final_hash"] != price_hash:
            raise B2BError("price_changed", "price_hash is not the final quote's", price_hash=row["final_hash"])
        await _decide(conn, caller, hold, row, ACCEPTED)
        await conn.execute(REPOINT_SQL, hold["id"], row["final_quote_id"])
    return hold["id"]


async def decline(pool: asyncpg.Pool, caller: Any, hold_id: str) -> str:
    """The agency declines the higher final price: the hold is released at no charge (nothing was booked), the live
    supplier requests of the agency request are cancelled ``agency_declined`` and staff are told. A repeat of a
    declined one is answered again."""
    async with pool.acquire() as conn, conn.transaction():
        hold = await _own_hold(conn, caller, hold_id)
        row = await awaiting(conn, hold["id"], lock=True)
        if row is None:
            done = await latest(conn, hold["id"])
            if done is not None and done["status"] == DECLINED:
                return hold["id"]
            raise B2BError(NOT_PENDING, "the hold has no final quote waiting for the agency")
        _live(hold)
        await _decide(conn, caller, hold, row, DECLINED)
        await conn.execute(
            "UPDATE booking.b2b_holds SET status = 'released', released_at = now() WHERE id = $1::uuid", hold["id"]
        )
        cancelled = await conn.fetch(
            DECLINE_REQUESTS_SQL,
            hold["partner_id"],
            hold["proposal_ref"],
            caller.actor[:128],
            [row["provisional_quote_id"], row["final_quote_id"]],
        )
        if cancelled:
            codes = ", ".join(r["code"] for r in cancelled)
            await notifications.notify_staff(
                conn,
                type=DECLINED_TYPE,
                title=f"The agency declined AA's final price: tell {len(cancelled)} supplier(s)",
                message=f"Thank the suppliers of {codes}: their confirmation is no longer needed.",
                entity_type="b2b_hold",
                entity_id=hold["id"],
                data={"codes": [r["code"] for r in cancelled]},
            )
    return hold["id"]


async def _own_hold(conn: asyncpg.Connection, caller: Any, hold_id: str) -> Any:
    try:
        hold = await conn.fetchrow(HOLD_SQL + " AND fh.partner_id = $2::uuid FOR UPDATE", hold_id, caller.partner_id)
    except asyncpg.DataError:
        hold = None
    if hold is None:
        raise B2BError("not_found", "hold not found")
    return hold


def _live(hold: Any) -> None:
    if hold["status"] == "confirmed":
        raise B2BError("invalid", "the hold is confirmed")
    if hold["live_status"] != "active":
        raise B2BError("hold_expired", f"the hold is {hold['live_status']}; place a new hold")


async def _decide(conn: asyncpg.Connection, caller: Any, hold: Any, row: Any, status: str) -> None:
    await conn.execute(
        "UPDATE booking.b2b_final_quotes SET status = $2, decided_at = now(), decided_by = $3 WHERE id = $1::uuid",
        row["id"],
        status,
        caller.actor[:128],
    )
    await conn.execute(EVENT_SQL, hold["partner_id"], hold["id"], row["final_quote_id"], status)
    await audit.record(
        conn,
        actor_type=caller.actor_type,
        actor_ref=caller.actor,
        action=f"b2b_hold.final_quote_{status}",
        entity_type="b2b_hold",
        entity_id=hold["id"],
        before={"status": AWAITING},
        after={"status": status, "quote_id": row["final_quote_id"], "total": str(row["final_total"])},
        entity_label=f"hold {hold['id'][:8]}",
        summary=f"The agency {status} AA's final price {row['final_total']} {row['currency']}",
    )
    log.info("b2b_final_quote_%s hold=%s final=%s", status, hold["id"], row["final_quote_id"])
