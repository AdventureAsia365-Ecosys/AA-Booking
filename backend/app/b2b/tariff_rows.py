"""The agency tariff's matrix read and its rate cuts (:mod:`app.b2b.tariff`), kept in their own module since S307 (the
cuts since AA-1447) so tariff.py stays within the code-health file size."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any

import asyncpg

from app.b2b.components import PLAN_COMPONENTS_SQL
from app.catalog import cost_sheet, package_rates

# S307 (AA-1209, C4.3 W50 finding 7): one keyed served-tour lookup per sellable plan with a b2b row in force
# (``tours``), not one per b2b price row and never one for a plan without a price in force; the component count is read
# for the page's rows only. ``catalog.v_tour`` is a security-barrier view over a CTE (CIS 359): PostgreSQL never pulls
# it up, so only a restriction on its own columns reaches its index (the LATERAL ``t.source_id = k.source_id``); a join
# or IN against it reads the whole view. Same rows, same order: a plan still needs its tour in ``catalog.v_tour`` before
# the LIMIT (the inner join), and DISTINCT ON / ORDER BY / LIMIT are unchanged.
ROWS_SQL = """
WITH plans AS MATERIALIZED (
    SELECT p.id, p.source_id FROM booking.trip_plans p
     WHERE p.sellable AND p.source_system = 'cis' AND ($2::text IS NULL OR p.source_id = $2)
       AND EXISTS (SELECT 1 FROM booking.trip_plan_prices pr
                    WHERE pr.trip_plan_id = p.id AND pr.channel = 'b2b' AND pr.valid_to >= $1)
), tours AS MATERIALIZED (
    SELECT k.id, k.source_id, t.title, t.country, t.duration_days
      FROM plans k
     CROSS JOIN LATERAL (SELECT t.title, t.country, t.duration_days FROM catalog.v_tour t
                          WHERE t.source_system = 'cis' AND t.source_id = k.source_id LIMIT 1) t
), page AS MATERIALIZED (
    SELECT DISTINCT ON (t.source_id, pr.valid_from, pr.valid_to, pr.pax_min, pr.pax_max)
           t.id, t.source_id, t.title, t.country, t.duration_days, pr.season, pr.peak, pr.valid_from, pr.valid_to,
           pr.pax_min, pr.pax_max, pr.rrp_amount, pr.currency, pr.computed, pr.overridden
      FROM tours t
      JOIN booking.trip_plan_prices pr ON pr.trip_plan_id = t.id AND pr.channel = 'b2b' AND pr.valid_to >= $1
     ORDER BY t.source_id, pr.valid_from, pr.valid_to, pr.pax_min, pr.pax_max, (pr.currency = 'USD') DESC,
              pr.currency
     LIMIT $3
)
SELECT r.id::text AS plan_id, r.source_id, r.title, r.country, r.duration_days,
       (SELECT count(*) FROM booking.trip_plan_components c WHERE c.trip_plan_id = r.id) AS components,
       r.season, r.peak, r.valid_from, r.valid_to, r.pax_min, r.pax_max,
       r.rrp_amount, r.currency::text AS rrp_currency, r.computed, r.overridden
FROM page r
ORDER BY r.source_id, r.valid_from, r.valid_to, r.pax_min, r.pax_max
"""


async def rate_cuts(
    conn: asyncpg.Connection, plan_ids: Sequence[str], extra: Mapping[str, Sequence[Any]] | None = None
) -> dict[str, set[date]]:
    """``{plan id: the start dates where a rate of its components starts or ends}`` in two queries (the plans'
    components, then the validity spans of every published rate of their items: the cost sheet's own query).
    AA-1447: ``extra`` = ``{plan id: price options}`` the tariff prices the plan by: the package services of its DMCs
    and (AA-1448) the room types of its AA hotel nights."""
    if not plan_ids:
        return {}
    parts: dict[str, list[cost_sheet.Part]] = {}
    for r in await conn.fetch(PLAN_COMPONENTS_SQL, sorted(set(plan_ids))):
        part = cost_sheet.Part(int(r["day_no"]), r["room_type_id"], r["service_id"])
        parts.setdefault(r["trip_plan_id"], []).append(part)
    for plan, options in (extra or {}).items():
        mine = parts.setdefault(plan, [])
        mine.extend(cost_sheet.Part(package_rates.PACKAGE_DAY, None, o.service_id) for o in options if o.service_id)
        mine.extend(cost_sheet.Part(night, room, None) for o in options for night, room in o.hotel_swaps)
    rooms = sorted({p.room_type_id for ps in parts.values() for p in ps if p.room_type_id})
    services = sorted({p.service_id for ps in parts.values() for p in ps if p.service_id})
    if not rooms and not services:
        return {}
    spans = [
        cost_sheet.Span(r["room_type_id"] or r["service_id"], r["start"], r["stop"])
        for r in await conn.fetch(cost_sheet.SPANS_SQL, rooms, services)
    ]
    return {plan: cost_sheet.rate_cuts(ps, spans) for plan, ps in parts.items()}
