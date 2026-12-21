"""The label of a simulated price (AA-1471, root ADR 0006a A10e-13).

Every price the Dev-only E2E pricing maker writes is simulated: the reads that show a tour's price say so with
``simulated_label`` = :data:`LABEL` (null on a real price), in the staff admin and on the agency API (``booking.b2b.v1``
1.25), which still never names the DMC.

The label is **derived from who wrote the price**, never stored or typed: a price version the maker created
(:data:`VERSION_LABEL_SQL`), and a tour that a published version of the maker, a component of its synthetic supply or
an active package of its synthetic DMC prices (:data:`PLAN_SIMULATED_EXPR`). So no simulated price can miss it, and
taking a tour out of the pilot rehearsal set does not remove it; removing the prices does
(``backend/scripts/aa1471_remove_simulated_prices.py``). A tour with a real price source is never mixed with a simulated
one (the maker's reach, :mod:`app.auth.e2e_staff_sql`), so one label per tour is enough.

TEMPORARY: removed with the A10 family at go-live (AA-1054).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

import asyncpg

from app.auth.e2e_staff_sql import MAKER as MAKER_OF
from app.auth.e2e_staff_sql import MAKER_LITERAL, PACKAGE_OF_TOUR, SUPPLIER_JOIN, literal

# A constant, not a setting: it is the tech lead's wording of the exception (S318), which screens, the agency contract
# and the removal list match on; an editable text could hide that a price is simulated.
LABEL = "simulated - rehearsal"

# The staff key ``{key}`` is the E2E pricing maker's.
BY_MAKER = (
    "EXISTS (SELECT 1 FROM booking.staff_users mk WHERE mk.cis_user_id = {key} AND lower(mk.email) = "  # noqa: S608 — constant fragments
    + MAKER_LITERAL
    + ")"
)
# The label column of a price version ``v``.
VERSION_LABEL_SQL = "CASE WHEN " + BY_MAKER.format(key="v.created_by") + f" THEN '{LABEL}' END AS simulated_label"
_MINE = literal(MAKER_OF.format(u="su", a="s"))
# The trip plan ``tp`` has a price the maker's records make.
PLAN_SIMULATED_EXPR = (
    "(EXISTS (SELECT 1 FROM booking.price_list_versions v WHERE v.trip_plan_id = tp.id AND v.status = 'published'"  # noqa: S608 — constant fragments
    " AND " + BY_MAKER.format(key="v.created_by") + ")"
    " OR EXISTS (SELECT 1 FROM booking.trip_plan_components c"
    " LEFT JOIN booking.hotel_room_types rt ON rt.id = c.hotel_room_type_id"
    " LEFT JOIN booking.hotels r ON r.id = rt.hotel_id LEFT JOIN booking.services sv ON sv.id = c.service_id"
    " JOIN booking.suppliers s ON s.id = coalesce(r.supplier_id, sv.supplier_id)"
    + SUPPLIER_JOIN
    + " WHERE c.trip_plan_id = tp.id AND "
    + _MINE
    + ") OR EXISTS (SELECT 1 FROM booking.services ps JOIN booking.suppliers s ON s.id = ps.supplier_id"
    + SUPPLIER_JOIN
    + " WHERE "
    + PACKAGE_OF_TOUR
    + " AND ps.status = 'active' AND "
    + _MINE
    + "))"
)
_PLANS_SQL = (
    "SELECT tp.id::text AS plan_id, tp.source_id FROM booking.trip_plans tp WHERE tp.source_system = 'cis' AND "  # noqa: S608 — constant fragments
    + "{key} AND "
    + PLAN_SIMULATED_EXPR
)
BY_PLAN_SQL = _PLANS_SQL.replace("{key}", "tp.id = ANY($1::uuid[])")
BY_TOUR_SQL = _PLANS_SQL.replace("{key}", "tp.source_id = ANY($1::text[])")


async def plan_labels(conn: asyncpg.Connection, plan_ids: Iterable[str]) -> dict[str, str]:
    """``{trip plan id: LABEL}`` of the plans with a simulated price (one query; a real price is absent)."""
    ids = sorted({str(p) for p in plan_ids})
    return {r["plan_id"]: LABEL for r in await conn.fetch(BY_PLAN_SQL, ids) or ()} if ids else {}


async def tour_labels(conn: asyncpg.Connection, tour_keys: Iterable[str]) -> dict[str, str]:
    """``{tour key: LABEL}`` of the tours with a simulated price (one query)."""
    keys = sorted(set(tour_keys))
    return {r["source_id"]: LABEL for r in await conn.fetch(BY_TOUR_SQL, keys) or ()} if keys else {}


async def label_tours(conn: asyncpg.Connection, rows: list[dict[str, Any]], key: Callable[[Any], str]) -> None:
    """Set ``simulated_label`` on every row; ``key`` reads its tour key."""
    found = await tour_labels(conn, map(key, rows))
    for row in rows:
        row["simulated_label"] = found.get(key(row))
