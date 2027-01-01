"""Read routes of booking.b2b.v1 (AA-972): products, approved FX rates, the public "from" price for parity.

- **Products**: sellable ``booking.trip_plans`` rows whose tour is in ``catalog.v_tour`` now (live, O7: a tour that
  leaves the catalog drops out), with their bookable components (``app.b2b.components``). No prices, no content:
  content comes from ``catalog.http.v1``. Keyset pages ordered by ``source_id``; ``updated_since`` filters on the
  latest of the plan's ``updated_at``, its newest component and the ``updated_at`` of the hotels, room types and
  services behind its components, and also lists plans that stopped being sellable (``sellable = false``, no
  components). Since AA-986 L5 (root ADR 0015 decision 5) a delta (``updated_since``) also lists the plans whose tour
  was **retired** (``catalog.v_tour_retired``, CIS 274) as ``withdrawn: true`` with ``withdrawn_reason`` and
  ``updated_at`` = the retirement time; a paused tour is a temporary absence and is not listed. A tour that comes
  back is listed again (its catalog ``updated_at`` moves). Without CIS 274 the feed degrades to the AA-972 behaviour
  (a removal shows only in a periodic full resync).
  Since 1.7 (AA-1075, bk-15) a live product carries ``age_bands``: the oldest age at the child price and at the
  infant price (the plan's ``child_age_max`` / ``infant_age_max``, else the settings ``b2b_child_age_max`` /
  ``b2b_infant_age_max``), so the CRM splits its travellers into adults, children and infants the way AA prices
  them; a withdrawn row has none.
  Since 1.13 (AA-1189 D2, bk-079) the list is the calling agency's **assortment** (:mod:`app.b2b.assortment`): a live
  tour the agency is not offered is left out (a page may then hold fewer than ``limit`` items; ``next_cursor`` still
  follows the unfiltered keyset), and with ``updated_since`` it is listed as ``withdrawn: true`` with
  ``withdrawn_reason: not_offered`` so a delta sync drops it (the assortment changes no plan ``updated_at``: a CRM that
  caches products resyncs in full after the ``GET /assortment`` answer changes).
  Since AA-1356 (bk-080, Jira PR-33 rule R1: AA tours are private, FIT) ``has_fixed_departures`` is false on every
  product while the pricing policy switch ``b2b_fixed_departures_offered`` is off (:func:`app.b2b.departures.offered`).
  Since 1.23 (AA-1446) a sellable plan priced from its own price versions whose last published price has ended, with
  no later version pricing it yet, stays listed with ``awaiting_prices: true`` (the agency sees the tour waiting for
  new prices, not gone); ``updated_at`` moves to the day after that price ended, so a delta sync sees it.
  Since 1.24 (AA-1447) a tour priced by a DMC package lists ``price_options``: only the DMC prices this agency is
  offered (the tour's chosen DMC, or every DMC of the tour, per the tour's and the agency's choice,
  :mod:`app.b2b.dmc_choice`), each an opaque ``price_option_ref`` (never the DMC's identity); null on a tour with
  no DMC choice. A change of the choice moves no ``updated_at``.
- **FX rates**: the approved ``booking.fx_rates`` row in force on the asked date for every currency (plain rate, no
  buffer): the R17 "Booking's approved rates" source.
- **Price parity** (ADR 0005a decision 1, warn never block): the plan's public "from" price per person. Since AA-1029
  (bk-039, ADR 0019 b15) it is read from the price matrix: the suggested retail price of booking.v_from_prices (the
  cheapest b2b RRP for 2 travellers still valid, ``app.catalog.trip_plan_prices.FROM_PRICE_SQL``); a plan with no
  such row falls back to the bk-009 price hint when its basis is ``per_person``. Converted to the asked currency
  (source currency → USD at the plain rate → asked currency x rate x (1 + buffer)), rounded up to the cent. ``null``
  when there is neither or no approved rate. Booking never compares or refuses anything: the CRM warns when its sell
  price is below.
"""

from __future__ import annotations

import base64
import binascii
import logging
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import asyncpg

from app import simulated
from app.b2b import assortment, departures, dmc_choice, hand_price
from app.b2b.components import components_by_plan, plan_component
from app.b2b.errors import B2BError
from app.b2b.quotes import ceil_cents, money
from app.catalog import liveness, trip_plan_prices
from app.catalog.destinations import CATALOG_ERRORS
from app.pricing import engine, policy_values, repository

log = logging.getLogger(__name__)

SOURCE_SYSTEM = "cis"
PAGE = 100
PARITY_BASIS = "per_person_2pax_low_season"

# has_fixed_departures (AA-973) = a departure that is not cancelled and starts after today (UTC); departure edits touch
# the plan row, so they show in updated_at too.
# updated_at = the latest change that can alter what a product offers: the plan row (sellable, price hint; touched by
# every component replace and departure edit), any component row, the hotel / room type / service behind a component
# (status) and, since AA-986 L5, the catalog row of the tour (catalog.v_tour.updated_at follows the Master row, CIS
# 273), so a tour that comes back into the catalog (restored) is listed again by a delta sync, and (AA-1189 D3) the
# plan's price versions being published, withdrawn or superseded (a plan without components is offered whole while
# a published version prices it) and (AA-1446) the day after the plan's last version price ended, once it has (the
# product turns awaiting_prices that day with no row changing; $4 = today, UTC). With updated_since,
# plans that stopped being sellable are listed too (sellable = false, no components), so a delta sync sees them go.
# The catalog lookups ask for the constant 'cis', never p.source_system (AA-1496): with the plan's column in the
# condition PostgreSQL keeps the cover-photo join of catalog.v_tour (CIS 574) although no cover is read, and ranks the
# photos of every tour once per plan. Both mean the same: the WHERE and a CHECK of booking.trip_plans allow only 'cis'.
LIVE_PRODUCTS_SQL = """
SELECT p.id::text AS trip_plan_id, p.source_system, p.source_id, p.sellable,
       EXISTS (SELECT 1 FROM booking.departures d WHERE d.trip_plan_id = p.id AND d.status <> 'cancelled'
               AND d.start_date > (now() AT TIME ZONE 'UTC')::date) AS has_fixed_departures,
       greatest(p.updated_at, t.updated_at, (
           SELECT greatest(max(c.created_at), max(rt.updated_at), max(h.updated_at), max(s.updated_at))
           FROM booking.trip_plan_components c
           LEFT JOIN booking.hotel_room_types rt ON rt.id = c.hotel_room_type_id
           LEFT JOIN booking.hotels h ON h.id = rt.hotel_id
           LEFT JOIN booking.services s ON s.id = c.service_id
           WHERE c.trip_plan_id = p.id), (
           SELECT greatest(max(v.approved_at), max(v.withdrawn_at), max(v.superseded_at))
           FROM booking.price_list_versions v WHERE v.trip_plan_id = p.id), (
           SELECT (max(r.valid_to) + 1)::timestamp AT TIME ZONE 'UTC'
           FROM booking.trip_plan_prices r WHERE r.trip_plan_id = p.id AND r.channel = 'b2b'
             AND r.version_id IS NOT NULL
           HAVING max(r.valid_to) < $4::date)) AS updated_at,
       false AS withdrawn, NULL::text AS withdrawn_reason, p.child_age_max, p.infant_age_max
FROM booking.trip_plans p
JOIN LATERAL (SELECT t.updated_at FROM catalog.v_tour t
              WHERE t.source_system = 'cis' AND t.source_id = p.source_id LIMIT 1) t ON true
WHERE (p.sellable OR $2::timestamptz IS NOT NULL) AND p.source_system = 'cis'
  AND ($1::text IS NULL OR p.source_id > $1)
"""
# AA-986 L5 (root ADR 0015 decision 5): with updated_since and CIS 274, plans whose tour was RETIRED (not paused: a
# paused tour is a temporary absence and is never listed as withdrawn) are listed as withdrawn products, updated_at =
# the retirement time. A key that is back in catalog.v_tour is never listed twice (the live row wins; keyset paging on
# source_id needs one row per plan). Only plans that were offered to agencies are listed: sellable, or with components
# (built for sale); a plan never offered is not told to partners, so its key and existence stay internal.
WITHDRAWN_PRODUCTS_SQL = """
SELECT p.id::text AS trip_plan_id, p.source_system, p.source_id, false AS sellable, false AS has_fixed_departures,
       r.changed_at AS updated_at, true AS withdrawn, r.reason AS withdrawn_reason,
       NULL::smallint AS child_age_max, NULL::smallint AS infant_age_max
FROM booking.trip_plans p
JOIN LATERAL (SELECT r.state, r.reason, r.changed_at FROM catalog.v_tour_retired r
              WHERE r.source_system = 'cis' AND r.source_id = p.source_id
              ORDER BY r.changed_at DESC NULLS LAST LIMIT 1) r ON r.state = 'retired'
WHERE $2::timestamptz IS NOT NULL AND p.source_system = 'cis'
  AND ($1::text IS NULL OR p.source_id > $1)
  AND (p.sellable OR EXISTS (SELECT 1 FROM booking.trip_plan_components c WHERE c.trip_plan_id = p.id))
  AND NOT EXISTS (SELECT 1 FROM catalog.v_tour t WHERE t.source_system = 'cis' AND t.source_id = p.source_id)
"""


def products_sql(with_withdrawn: bool) -> str:
    """One keyset page ordered by ``source_id``: the live products, plus the withdrawn ones when CIS 274 is there."""
    inner = LIVE_PRODUCTS_SQL + ("UNION ALL" + WITHDRAWN_PRODUCTS_SQL if with_withdrawn else "")
    return f"""
SELECT * FROM ({inner}) x
WHERE ($2::timestamptz IS NULL OR x.updated_at >= $2)
ORDER BY x.source_id
LIMIT $3
"""  # noqa: S608 — constant fragments


FX_ALL_SQL = """
SELECT DISTINCT ON (f.currency) f.currency::text AS currency, f.rate_per_usd, f.as_of, f.source
FROM booking.fx_rates f
JOIN booking.policy_approvals a ON a.fx_rate_id = f.id
WHERE f.as_of <= $1
ORDER BY f.currency, f.as_of DESC, a.approved_at DESC, f.id DESC
"""

PLAN_HINT_SQL = f"""
SELECT p.price_hint_amount, p.price_hint_currency::text AS price_hint_currency, p.price_hint_basis,
       fp.amount AS from_amount, fp.currency AS from_currency
FROM booking.trip_plans p
LEFT JOIN LATERAL ({trip_plan_prices.FROM_PRICE_SQL.format(plan="p.id")}) fp ON true
WHERE p.source_system = $1 AND p.source_id = $2 AND p.sellable
  AND EXISTS (SELECT 1 FROM catalog.v_tour t WHERE t.source_system = p.source_system AND t.source_id = p.source_id)
"""  # noqa: S608 — constant fragments


# AA-1075 (bk-15): the default age bands. S279 L3 (bk-056): pricing policy parameters ``b2b_child_age_max`` and
# ``b2b_infant_age_max`` (Pricing > Policy; the page keeps the infant age below the child age), no fallback in code.
AGE_KEYS = ("b2b_child_age_max", "b2b_infant_age_max")


async def default_age_bands(conn: asyncpg.Connection) -> tuple[int, int]:
    """``(child age max, infant age max)`` in force today; 503 ``unavailable`` when one has no approved value."""
    try:
        policy = await policy_values.require(conn, await policy_values.today_utc(conn), *AGE_KEYS)
    except policy_values.PolicyUnavailable as exc:
        log.warning("b2b_age_policy_unavailable error=%s", exc)
        raise B2BError("unavailable", "age band policy is not available") from None
    return policy.age_bands


def age_bands(child_age_max: int | None, infant_age_max: int | None, defaults: tuple[int, int]) -> dict[str, int]:
    """The contract ``AgeBands`` of one plan: its own ages, else the defaults; the infant band always ends below the
    child band (a plan that sets only one of them can meet a default on the other side)."""
    child = child_age_max if child_age_max is not None else defaults[0]
    infant = infant_age_max if infant_age_max is not None else defaults[1]
    return {"child_age_max": child, "infant_age_max": max(0, min(infant, child - 1))}


async def offered(conn: asyncpg.Connection, partner_id: str | None, source_id: str) -> bool:
    """AA-1189 D2: the partner's assortment offers this tour (a one-tour read of a tour it is not offered is 404)."""
    if partner_id is None:
        return True
    offer = await assortment.for_partner(conn, partner_id)
    return source_id in await assortment.offered_keys(conn, offer, [source_id])


def _encode_cursor(source_id: str) -> str:
    return base64.urlsafe_b64encode(source_id.encode("utf-8")).decode("ascii").rstrip("=")


def _decode_cursor(cursor: str | None) -> str | None:
    if not cursor:
        return None
    try:
        return base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError, ValueError):
        raise B2BError("invalid", "invalid cursor") from None


NOT_OFFERED = "not_offered"  # 1.13 (AA-1189 D2): withdrawn_reason of a product outside the agency's assortment


async def list_products(
    pool: asyncpg.Pool,
    *,
    cursor: str | None,
    updated_since: datetime | None,
    limit: int = PAGE,
    partner_id: str | None = None,
) -> dict[str, Any]:
    after = _decode_cursor(cursor)
    day = today()
    if updated_since is not None and updated_since.tzinfo is None:
        updated_since = updated_since.replace(tzinfo=UTC)
    async with pool.acquire() as conn:
        try:
            withdrawn = updated_since is not None and await liveness.view_ready(conn, liveness.RETIRED_VIEW)
            rows = await conn.fetch(products_sql(withdrawn), after, updated_since, limit, day)
        except CATALOG_ERRORS:
            raise B2BError("unavailable", "the catalog is not readable right now", retry_after_s=60) from None
        next_cursor = _encode_cursor(rows[-1]["source_id"]) if len(rows) == limit else None
        rows = await _assorted(conn, rows, partner_id, delta=updated_since is not None)
        parts = await components_by_plan(conn, [r["trip_plan_id"] for r in rows if r["sellable"]])
        hand = await _add_hand_priced(conn, parts)
        awaiting = await hand_price.awaiting_prices(conn, hand, day)
        defaults = await default_age_bands(conn)
        departures_offered = await departures.offered(conn, datetime.now(UTC).date()) if rows else False
        dmcs = await _price_options(conn, partner_id, [r["trip_plan_id"] for r in rows if r["sellable"]], day)
        labels = await simulated.plan_labels(conn, [r["trip_plan_id"] for r in rows if r["sellable"]])
    items = [
        {
            "tour": {"source_system": r["source_system"], "source_id": r["source_id"]},
            "trip_plan_id": r["trip_plan_id"],
            "sellable": bool(r["sellable"]),
            "has_fixed_departures": departures_offered and bool(r["has_fixed_departures"]) and bool(r["sellable"]),
            "components": parts.get(r["trip_plan_id"], []),
            "updated_at": r["updated_at"].isoformat(),
            "withdrawn": bool(r.get("withdrawn")),
            "withdrawn_reason": r.get("withdrawn_reason"),
            "age_bands": None
            if r.get("withdrawn")
            else age_bands(r.get("child_age_max"), r.get("infant_age_max"), defaults),
            "awaiting_prices": r["trip_plan_id"] in awaiting and bool(r["sellable"]),
            "price_options": dmcs.get(r["trip_plan_id"]),  # 1.24 (AA-1447): null = the tour has no DMC choice
            "simulated_label": labels.get(r["trip_plan_id"]),  # 1.25 (AA-1471): null = a real price
        }
        for r in rows
    ]
    return {"items": items, "next_cursor": next_cursor}


async def _price_options(
    conn: asyncpg.Connection, partner_id: str | None, plan_ids: list[str], day: date
) -> dict[str, list[dict[str, Any]]]:
    """AA-1447 (1.24): ``{plan id: the agency's DMC options}`` of the tours priced by a DMC package; only the DMCs
    this agency is offered (:mod:`app.b2b.dmc_choice`), opaque refs only."""
    if partner_id is None or not plan_ids:
        return {}
    offered = await dmc_choice.for_partner(conn, partner_id, plan_ids, day)
    if not offered:
        return {}
    return {plan: [dmc_choice.option_out(o) for o in opts] for plan, opts in offered.items()}


async def _add_hand_priced(conn: asyncpg.Connection, parts: dict[str, list[dict[str, Any]]]) -> dict[str, bool]:
    """AA-1189 D3 (S300 live proof): a sellable plan without components that is priced from a published price version
    (:func:`app.b2b.hand_price.hand_plans`) is quoted as a whole (``tp:<plan>``), so it lists that one component.
    Without it the product had no component and no agency client could ask for its quote. AA-1446: it stays listed
    after its last version ended (``awaiting_prices``). Returns the hand-priced plans (``{plan id: sellable}``)."""
    empty = [pid for pid, found in parts.items() if not found]
    hand = await hand_price.hand_plans(conn, empty)
    for pid, sellable in hand.items():
        if sellable:
            parts[pid] = [plan_component(pid)]
    return hand


def today() -> date:
    """Today in UTC (the products feed's day; a test moves it)."""
    return datetime.now(UTC).date()


async def _assorted(
    conn: asyncpg.Connection, rows: list[Any], partner_id: str | None, *, delta: bool
) -> list[dict[str, Any]]:
    """AA-1189 D2: the page under the partner's assortment. A live row the partner is not offered is dropped, or on a
    delta (``updated_since``) turned into a withdrawn row (``not_offered``) so the CRM's cache lets it go."""
    out = [dict(r) for r in rows]
    if partner_id is None:
        return out
    offer = await assortment.for_partner(conn, partner_id)
    if not offer.restricted:
        return out
    live = [r["source_id"] for r in out if not r.get("withdrawn")]
    offered = await assortment.offered_keys(conn, offer, live)
    kept: list[dict[str, Any]] = []
    for r in out:
        if r.get("withdrawn") or r["source_id"] in offered:
            kept.append(r)
        elif delta:
            withdrawn = {"sellable": False, "has_fixed_departures": False, "withdrawn": True}
            kept.append({**r, **withdrawn, "withdrawn_reason": NOT_OFFERED})
    return kept


async def fx_rates(pool: asyncpg.Pool, on: date) -> dict[str, Any]:
    async with pool.acquire() as conn:
        rows = await conn.fetch(FX_ALL_SQL, on)
    return {
        "date": on.isoformat(),
        "base_currency": engine.BASE_CURRENCY,
        "rates": [
            {
                "currency": r["currency"].strip(),
                "rate_per_usd": format(r["rate_per_usd"].quantize(Decimal("0.00000001")), "f"),
                "as_of": r["as_of"].isoformat(),
                "source": (r["source"] or "")[:64],
            }
            for r in rows
        ],
    }


async def price_parity(
    pool: asyncpg.Pool, *, source_id: str, currency: str, on: date, partner_id: str | None = None
) -> dict[str, Any]:
    async with pool.acquire() as conn:
        try:
            plan = await conn.fetchrow(PLAN_HINT_SQL, SOURCE_SYSTEM, source_id)
        except CATALOG_ERRORS:
            raise B2BError("unavailable", "the catalog is not readable right now", retry_after_s=60) from None
        if plan is None or not await offered(conn, partner_id, source_id):
            raise B2BError("not_found", "no sellable trip plan with this key")
        from_price = None
        source: tuple[Decimal, str] | None = None
        if plan.get("from_amount") is not None:
            source = (Decimal(str(plan["from_amount"])), str(plan["from_currency"]).strip())
        elif plan["price_hint_basis"] == "per_person" and plan["price_hint_amount"] is not None:
            source = (plan["price_hint_amount"], plan["price_hint_currency"].strip())
        if source is not None:
            amount, hint_currency = source
            if hint_currency != currency:
                dated = await repository.fx_rates_in_force(conn, {hint_currency, currency}, on)
                rates = {code: d.rate for code, d in dated.items()}
                try:
                    usd = engine.to_usd(amount, hint_currency, rates)
                    sell_rate = None if currency == engine.BASE_CURRENCY else rates.get(currency)
                    if currency != engine.BASE_CURRENCY and sell_rate is None:
                        raise engine.MissingFxRate(currency)
                    amount = ceil_cents(engine.from_usd(usd, sell_rate))
                except engine.PricingError:
                    amount = None
            if amount is not None:
                from_price = money(amount, currency)
    return {
        "tour": {"source_system": SOURCE_SYSTEM, "source_id": source_id},
        "currency": currency,
        "from_price": from_price,
        "basis": PARITY_BASIS,
    }
