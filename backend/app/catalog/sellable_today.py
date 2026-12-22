"""How many live tours an agency can buy today, per country, and what each other tour still misses (AA-1465).

``GET /booking/catalog/sellable-today`` (``pricing.read``, contract :data:`CONTRACT`) and the root session snapshot
(``tools/session/snapshot.py``, section ``sellable``) read :func:`build`; nothing outside Booking holds a sell rule.

- **Live tour** = a row of ``catalog.v_tour`` (``source_system = 'cis'``), counted once per ``source_id``. This is the
  one live-tour number for the snapshot, the pilot milestone and the weekly report. Plans of tours that left the
  catalog are in ``plans`` only, never in ``live_tours`` or in ``countries``.
- **Sellable today** = :func:`app.catalog.price_workbench.sale_missing` is empty: the workbench's next step is ``done``
  and the quote's can-operate gate (:mod:`app.catalog.operability`) lets a tailor-made sale through. The price
  workbench shows the same number (``summary.sellable_today``).
- **Missing**, per plan: ``live_tour``, ``components`` (no component, DMC package or hand price version, or an
  inactive item), ``hotel_nights``, ``price`` (no price in force), ``supplier`` (a component's supplier is not active),
  ``operating_dmc`` (the operating DMC is not active), ``sell_switch``. Each count under ``missing`` is over live tours;
  one tour can miss several pieces.
- **A plan without an operating DMC** is not blocked by the rules (N3 checks the DMC that is set), so it never misses
  ``operating_dmc``; its item says ``operating_dmc: null`` and ``operating_dmc_not_set`` counts them.
- **Degraded**: with ``catalog.v_tour`` unreadable the served state is unknown, so every count is null, never 0;
  photos unreadable: ``photos`` null.

Reads only, no net and no margin (``price`` is the b2b from price, the public RRP for 2). Bounded: the workbench's set
queries plus three.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import date
from typing import Any

import asyncpg

from app.catalog import operability, price_readiness, price_workbench
from app.catalog.destinations import CATALOG_ERRORS

CONTRACT = "sellable_today.v1"
CATALOG = "catalog"
PHOTOS = "photos"

LIVE_SQL = "SELECT DISTINCT t.source_id, t.country FROM catalog.v_tour t WHERE t.source_system = 'cis'"
PHOTOS_SQL = "SELECT t.source_id, t.photo_count FROM catalog.v_tour t WHERE t.source_system = 'cis'"
OPERATORS_SQL = """
SELECT p.id::text AS plan_id, s.code, s.company_name AS name, s.status
FROM booking.trip_plans p
JOIN booking.suppliers s ON s.id = p.supplier_id
WHERE p.source_system = 'cis'
"""


# ── Pure part ────────────────────────────────────────────────────────────────


def _tally(items: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """The sellable count and the count per missing piece of the given (live) items."""
    missing = dict.fromkeys((p for p in price_workbench.SALE_PIECES if p != price_workbench.LIVE_TOUR), 0)
    sellable = 0
    for item in items:
        sellable += int(item["sellable_today"])
        for piece in item["missing"]:
            if piece in missing:
                missing[piece] += 1
    return {"sellable_today": sellable, "missing": missing}


def by_country(live: Mapping[str, str | None], items: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Per country of the live tours: how many are live, how many sell today, what the others miss."""
    tours: dict[str, int] = {}
    for country in live.values():
        name = country or price_readiness.NO_COUNTRY
        tours[name] = tours.get(name, 0) + 1
    grouped: dict[str, list[Mapping[str, Any]]] = {name: [] for name in tours}
    for item in items:
        grouped.setdefault(item["country"] or price_readiness.NO_COUNTRY, []).append(item)
    return [
        {"country": name, "live_tours": tours.get(name, 0), **_tally(rows)} for name, rows in sorted(grouped.items())
    ]


def item_of(
    row: Mapping[str, Any],
    verdict: operability.Verdict | None,
    *,
    operator: Mapping[str, Any] | None,
    photos: int | None,
) -> dict[str, Any]:
    missing = price_workbench.sale_missing(row, verdict)
    return {
        "tour_key": row["tour_key"],
        "title": row["title"],
        "country": row["country"],
        "duration_days": row["duration_days"],
        "photos": photos,
        "price": row["from_price"],
        "price_kind": row["checks"]["price"]["kind"],
        "operating_dmc": dict(operator) if operator is not None else None,
        "sellable_today": not missing,
        "missing": missing,
    }


# ── Database part ────────────────────────────────────────────────────────────


async def _catalog(conn: asyncpg.Connection, sql: str) -> list[Any] | None:
    """A catalog read in its own savepoint; None when the view cannot be read."""
    try:
        async with conn.transaction():
            return await conn.fetch(sql)
    except CATALOG_ERRORS:
        return None


async def build(conn: asyncpg.Connection, *, on: date) -> dict[str, Any]:
    """The whole report (see the module doc). ``items``: every plan, sellable ones first, then the fewest pieces
    missing, then the country and the tour key."""
    rows, facts = await price_workbench.rows(conn, on)
    found = await price_readiness.operable_verdicts(conn, facts)
    operators = {
        r["plan_id"]: {"code": r["code"], "name": r["name"], "status": r["status"]}
        for r in await conn.fetch(OPERATORS_SQL)
    }
    live_rows = None if facts.degraded else await _catalog(conn, LIVE_SQL)
    photo_rows = None if live_rows is None else await _catalog(conn, PHOTOS_SQL)
    photos = {r["source_id"]: int(r["photo_count"] or 0) for r in photo_rows or ()}
    items = [
        item_of(row, found.get(p.plan_id), operator=operators.get(p.plan_id), photos=photos.get(p.source_id))
        for p, row in zip(facts.plans, rows, strict=True)
    ]
    out: dict[str, Any] = {"contract": CONTRACT, "today": on, "plans": len(items)}
    if live_rows is None:  # the served state is unknown: no number and no per-plan answer is honest
        unknown = {"live_tours": None, "sellable_today": None, "missing": None, "operating_dmc_not_set": None}
        return {**out, **unknown, "countries": [], "items": [], "degraded": [CATALOG]}
    live = {r["source_id"]: r["country"] for r in live_rows}
    served = [i for i in items if i["tour_key"] in live]
    items.sort(key=lambda i: (not i["sellable_today"], len(i["missing"]), i["country"] or "", i["tour_key"]))
    return {
        **out,
        "live_tours": len(live),
        **_tally(served),
        "operating_dmc_not_set": sum(i["operating_dmc"] is None for i in served),
        "countries": by_country(live, served),
        "items": items,
        "degraded": [PHOTOS] if photo_rows is None else [],
    }
