"""Record checks of the Dev-only E2E pricing maker on a SYNTHETIC tour's DMC and hotel choices (A10e-12, AA-1457 S318,
root ADR 0006a A10e-12), beside :mod:`app.auth.e2e_staff` (the allow-list and body checks) and
:mod:`app.auth.e2e_staff_supply` (which dispatches here from its ``check_record``).

The live checks of several DMCs per tour (``app.b2b.dmc_choice``) and hotels like DMCs (``app.catalog.tour_hotels``)
run as the A10e-2 maker instead of an unfenced administrator. A tour is **SYNTHETIC** (:data:`TOUR_SYNTHETIC_SQL`, one
query) when its trip plan, found by the tour key exactly as the routes find it (the key must be a UUID in its
canonical lower-case form, anything else is refused without a query):

- has no agency that CIS does not mark synthetic on it (a quote, hold, allotment or departure fee: the A10e-2 plan
  rule, :data:`app.auth.e2e_staff.PLAN_SYNTHETIC_EXPR`);
- is priced, and only by the maker's marked synthetic supply: at least one price component or DMC package; every
  component a room type of a synthetic hotel all of whose DMCs are synthetic, or a service of a synthetic supplier;
  every DMC package of the tour key (case ignored) a synthetic supplier's;
- has no chosen DMC, or a synthetic one.

So a catalogue tour that a real supplier prices, or that nothing prices yet, stays out of reach. The writes:

- ``PUT /booking/pricing/tour-dmcs/{source_id}``: the path's tour; the body's ``supplier_id``, when set, is the
  maker's synthetic DMC (:data:`app.auth.e2e_staff.SUPPLIER_SYNTHETIC_SQL`).
- ``PUT /booking/pricing/tour-hotels/{source_id}``: the path's tour.
- ``PUT /booking/pricing/tour-hotels/{source_id}/nights/{night_no}``: the path's tour; the body's hotel is a
  synthetic hotel all of whose DMCs are synthetic and its room type is one of that hotel's (:data:`NIGHT_HOTEL_SQL`).
- ``PUT /booking/pricing/partner-dmc-display`` / ``partner-hotel-display``: the body's agency is synthetic in CIS
  (:data:`PARTNER_SYNTHETIC_SQL`), its tour (one tour: the body check refuses "every tour") is synthetic and, for a
  DMC override, its ``supplier_id``, when set, is the maker's synthetic DMC.

The removals the staff tour page offers (AA-1455 S318) check the stored row the same way:

- ``DELETE /booking/pricing/tour-hotels/{source_id}/nights/{night_no}``: the path's tour, and the night's stored AA
  hotel is a synthetic hotel all of whose DMCs are synthetic, with its own room type (:data:`NIGHT_ROW_SQL`).
- ``DELETE /booking/pricing/partner-dmc-display/{override_id}`` / ``partner-hotel-display/{override_id}``: the stored
  override (:data:`DMC_OVERRIDE_SQL`, :data:`HOTEL_OVERRIDE_SQL`) is for one tour, its agency is synthetic, its tour
  is synthetic and, for a DMC override, its ``supplier_id``, when set, is the maker's synthetic DMC.

Fail closed: a malformed id, an unknown record, a night with no AA hotel, an override for every tour, a missing view
column or a database error answer False (403 ``e2e_synthetic_only``). TEMPORARY: removed with the A10 family at go-live
(AA-1054), with :mod:`app.auth.e2e_staff`.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping
from types import MappingProxyType
from typing import Any

import asyncpg

from app.auth.e2e_staff import (
    E2E_PRICING_MAKER_EMAIL,
    PARTNER_DMC_DISPLAY,
    PARTNER_DMC_REMOVE,
    PARTNER_HOTEL_DISPLAY,
    PARTNER_HOTEL_REMOVE,
    PLAN_SYNTHETIC_EXPR,
    SUPPLIER_SYNTHETIC_SQL,
    TOUR_DMCS,
    TOUR_HOTELS,
    TOUR_NIGHT_HOTEL,
    _uuid,
)
from app.auth.e2e_staff_supply import _MAKERS, _ROOM_HOTEL_OK, _fetch

log = logging.getLogger(__name__)

# The maker's address is $2 in every statement here (the supply fragments bind it as $3).
_MAKER = _MAKERS.replace("$3", "$2")
_HOTEL_OK = _ROOM_HOTEL_OK.replace("$3", "$2")
_SUPPLIER_JOIN = " LEFT JOIN booking.staff_users su ON su.cis_user_id = s.created_by"
_PACKAGE_OF_TOUR = "ps.service_type = 'package' AND upper(ps.source_id) = upper(tp.source_id)"
# The plan's chosen DMC is none or the maker's synthetic one.
_CHOSEN_OK = (
    "(tp.supplier_id IS NULL OR EXISTS (SELECT 1 FROM booking.suppliers s"  # noqa: S608 — constant fragments
    + _SUPPLIER_JOIN
    + " WHERE s.id = tp.supplier_id AND "
    + _MAKER.format(u="su", a="s")
    + "))"
)
# The plan has a price source: a component or a DMC package of its tour key.
_PRICED = (
    "(EXISTS (SELECT 1 FROM booking.trip_plan_components c WHERE c.trip_plan_id = tp.id)"  # noqa: S608 — constant fragments
    " OR EXISTS (SELECT 1 FROM booking.services ps WHERE " + _PACKAGE_OF_TOUR + "))"
)
# Every component is a room type of a synthetic hotel all of whose DMCs are synthetic, or a synthetic supplier's
# service.
_COMPONENTS_OK = (
    "NOT EXISTS (SELECT 1 FROM booking.trip_plan_components c"  # noqa: S608 — constant fragments
    " LEFT JOIN booking.hotel_room_types rt ON rt.id = c.hotel_room_type_id"
    " LEFT JOIN booking.hotels r ON r.id = rt.hotel_id"
    " LEFT JOIN booking.services sv ON sv.id = c.service_id"
    " LEFT JOIN booking.suppliers s ON s.id = coalesce(r.supplier_id, sv.supplier_id)"
    + _SUPPLIER_JOIN
    + " WHERE c.trip_plan_id = tp.id AND NOT ("
    + _HOTEL_OK
    + "))"
)
# Every DMC package of the tour key (case ignored) is a synthetic supplier's.
_PACKAGES_OK = (
    "NOT EXISTS (SELECT 1 FROM booking.services ps JOIN booking.suppliers s ON s.id = ps.supplier_id"  # noqa: S608 — constant fragments
    + _SUPPLIER_JOIN
    + " WHERE "
    + _PACKAGE_OF_TOUR
    + " AND NOT "
    + _MAKER.format(u="su", a="s")
    + ")"
)
_TOUR_OK = " AND ".join((PLAN_SYNTHETIC_EXPR.format(plan="tp.id"), _CHOSEN_OK, _PRICED, _COMPONENTS_OK, _PACKAGES_OK))
# $1 the tour key (canonical UUID text, matched exactly as the routes match it), $2 the maker's address. No row for an
# unknown key.
TOUR_SYNTHETIC_SQL = (
    "SELECT " + _TOUR_OK + " AS tour_synthetic FROM booking.trip_plans tp"  # noqa: S608 — constant fragments
    " WHERE tp.source_system = 'cis' AND tp.source_id = $1"
)
# $1 the agency (b2b_partners.id): CIS marks it synthetic (False for an unknown agency or a missing view row).
PARTNER_SYNTHETIC_SQL = (
    "SELECT coalesce((SELECT t.is_synthetic IS TRUE FROM booking.b2b_partners p"
    " JOIN catalog.v_tenant_account_v1 t ON t.tenant_id = p.tenant_id WHERE p.id = $1::uuid), false)"
    " AS partner_synthetic"
)
# $1 the room type, $2 the maker's address, $3 the hotel: the room type is the hotel's, the hotel is the maker's
# synthetic supply and every DMC linked to it is too. No row for an unknown pair.
NIGHT_HOTEL_SQL = (
    "SELECT " + _HOTEL_OK + " AS night_hotel_synthetic FROM booking.hotel_room_types rt"  # noqa: S608 — constant fragments
    " JOIN booking.hotels r ON r.id = rt.hotel_id JOIN booking.suppliers s ON s.id = r.supplier_id"
    + _SUPPLIER_JOIN
    + " WHERE rt.id = $1::uuid AND r.id = $3::uuid"
)
# AA-1455: $1 the tour key (canonical UUID text), $2 the maker's address, $3 the night: the night's stored AA hotel is
# the maker's synthetic hotel (every DMC linked to it too) and its room type is that hotel's. No row for a night with
# no AA hotel or an unknown tour.
NIGHT_ROW_SQL = (
    "SELECT " + _HOTEL_OK + " AS night_row_synthetic FROM booking.trip_plan_hotel_assignments a"  # noqa: S608 — constant fragments
    " JOIN booking.trip_plans tp ON tp.id = a.trip_plan_id"
    " JOIN booking.hotel_room_types rt ON rt.id = a.room_type_id AND rt.hotel_id = a.hotel_id"
    " JOIN booking.hotels r ON r.id = a.hotel_id JOIN booking.suppliers s ON s.id = r.supplier_id"
    + _SUPPLIER_JOIN
    + " WHERE tp.source_system = 'cis' AND tp.source_id = $1 AND a.night_no = $3::int"
)
# AA-1455: $1 the override id. The stored override's agency, its tour key and (DMC) its DMC; no row for an unknown id
# or an override for every tour (no trip plan).
_OVERRIDE_SQL = (
    "SELECT o.partner_id::text AS partner_id, tp.source_id AS source_id{extra} FROM booking.{table} o"
    " JOIN booking.trip_plans tp ON tp.id = o.trip_plan_id WHERE o.id = $1::uuid AND tp.source_system = 'cis'"
)
DMC_OVERRIDE_SQL = _OVERRIDE_SQL.format(extra=", o.supplier_id::text AS supplier_id", table="partner_dmc_display")
HOTEL_OVERRIDE_SQL = _OVERRIDE_SQL.format(extra="", table="partner_hotel_display")
OVERRIDE_ROW_SQL: Mapping[str, str] = MappingProxyType(
    {PARTNER_DMC_REMOVE[1]: DMC_OVERRIDE_SQL, PARTNER_HOTEL_REMOVE[1]: HOTEL_OVERRIDE_SQL}
)
# The paths a removal may name (the night hotel path is also its PUT's).
REMOVAL_ROUTES = frozenset({TOUR_NIGHT_HOTEL[1], *OVERRIDE_ROW_SQL})
_NIGHT = re.compile(r"[0-9]{1,4}")
TOUR_PATH_ROUTES = frozenset({TOUR_DMCS[1], TOUR_HOTELS[1], TOUR_NIGHT_HOTEL[1]})
OVERRIDE_ROUTES = frozenset({PARTNER_DMC_DISPLAY[1], PARTNER_HOTEL_DISPLAY[1]})
DMC_ROUTES = frozenset({TOUR_DMCS[1], PARTNER_DMC_DISPLAY[1], PARTNER_DMC_REMOVE[1]})


async def tour_synthetic(conn: asyncpg.Connection | asyncpg.Pool, route: str, raw: Any) -> bool:
    """The tour key is a canonical lower-case UUID and its plan is a SYNTHETIC tour (:data:`TOUR_SYNTHETIC_SQL`)."""
    if not isinstance(raw, str) or raw != _uuid(raw):
        return False
    return await _fetch(conn, route, TOUR_SYNTHETIC_SQL, raw, E2E_PRICING_MAKER_EMAIL)


async def _dmc_ok(conn: asyncpg.Connection | asyncpg.Pool, route: str, raw: Any) -> bool:
    """No DMC named, or the maker's synthetic DMC (by UUID)."""
    if raw is None:
        return True
    key = _uuid(raw) if isinstance(raw, str) else None
    return key is not None and await _fetch(conn, route, SUPPLIER_SYNTHETIC_SQL, key, E2E_PRICING_MAKER_EMAIL)


async def _night_hotel_ok(conn: asyncpg.Connection | asyncpg.Pool, route: str, body: Mapping[str, Any]) -> bool:
    room, hotel = (_uuid(v) if isinstance(v, str) else None for v in (body.get("room_type_id"), body.get("hotel_id")))
    if room is None or hotel is None:
        return False
    return await _fetch(conn, route, NIGHT_HOTEL_SQL, room, E2E_PRICING_MAKER_EMAIL, hotel)


async def _night_row_ok(conn: asyncpg.Connection | asyncpg.Pool, route: str, params: Mapping[str, Any]) -> bool:
    """AA-1455: the night to clear holds an AA hotel that is the maker's synthetic hotel with its own room type."""
    raw = params.get("night_no")
    if not isinstance(raw, str) or not _NIGHT.fullmatch(raw):
        return False
    return await _fetch(conn, route, NIGHT_ROW_SQL, params.get("source_id"), E2E_PRICING_MAKER_EMAIL, int(raw))


async def _override_row(conn: asyncpg.Connection | asyncpg.Pool, route: str, raw: Any) -> Mapping[str, Any] | None:
    """AA-1455: the stored override a removal names, or None (a malformed id, an unknown row, an override for every
    tour, a database error)."""
    key = _uuid(raw) if isinstance(raw, str) else None
    if key is None:
        return None
    try:
        return await conn.fetchrow(OVERRIDE_ROW_SQL[route], key)
    except (asyncpg.PostgresError, OSError) as exc:
        log.warning("booking_e2e_synthetic_unknown route=%s error_class=%s", route, type(exc).__name__)
        return None


async def check_record(
    conn: asyncpg.Connection | asyncpg.Pool,
    route: str,
    params: Mapping[str, Any],
    body: Any,
    *,
    method: str | None = None,
) -> bool:
    """A10e-12: True only when the write touches a SYNTHETIC tour and, where named, a synthetic agency and the maker's
    synthetic DMC or hotel. A removal (``method`` DELETE) checks the stored row it removes the same way (AA-1455)."""
    data: Mapping[str, Any] = body if isinstance(body, dict) else {}
    removal = isinstance(method, str) and method.upper() == "DELETE"
    if removal and route not in REMOVAL_ROUTES:
        return False
    if route in OVERRIDE_ROW_SQL:
        row = await _override_row(conn, route, params.get("override_id")) if removal else None
        if not row:
            return False
        data = {"partner_id": row["partner_id"], "source_id": row["source_id"], "supplier_id": row.get("supplier_id")}
    if route in TOUR_PATH_ROUTES:
        tour = params.get("source_id")
    elif route in OVERRIDE_ROUTES or route in OVERRIDE_ROW_SQL:
        partner = _uuid(data.get("partner_id")) if isinstance(data.get("partner_id"), str) else None
        if partner is None or not await _fetch(conn, route, PARTNER_SYNTHETIC_SQL, partner):
            return False
        tour = data.get("source_id")
    else:
        return False
    if not await tour_synthetic(conn, route, tour):
        return False
    if route in DMC_ROUTES:
        return await _dmc_ok(conn, route, data.get("supplier_id"))
    if route == TOUR_NIGHT_HOTEL[1]:
        return await (_night_row_ok(conn, route, params) if removal else _night_hotel_ok(conn, route, data))
    return True
