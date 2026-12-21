"""Synthetic-supply checks of the Dev-only E2E writers, beside :mod:`app.auth.e2e_staff` (A10e-4 / A10e-5, S289).

:mod:`app.auth.e2e_staff` holds the writer identities, their route allow-list and the synthetic-path SQL; this module
holds the checks kept out of that file so it stays within the code-health size cap. Same logger, same refusal codes:

- A10e-4 (AA-1151): the per-row check of the activity catalogue import
  (:data:`app.auth.e2e_staff.ACTIVITY_SHEET_IMPORT`).
- A10e-5 (AA-1153): the record checks of the writes in :data:`app.auth.e2e_staff.RECORD_CHECKED` (:func:`check_record`):
  a hotel to DMC link needs the hotel (path) and the DMC (body) both synthetic supply of the E2E pricing maker; a desk
  entry needs the agency synthetic in CIS (``catalog.v_tenant_account_v1.is_synthetic``) and every room type of its
  lines on a synthetic hotel whose every DMC link (any status) is to a synthetic supplier, so no real DMC's rate prices
  it and no real DMC is booked. Fail closed: an unknown or malformed id, a missing row or a database error answer False.
- A10e-7 (S305): a supplier's answer to a booking request (:data:`app.auth.e2e_staff.SUPPLIER_REQUEST_ANSWER`) needs
  the request's supplier to be the E2E pricing maker's synthetic supply AND its agency synthetic in CIS
  (:data:`SUPPLIER_REQUEST_SYNTHETIC_SQL`), so a real DMC's answer is never invented and no real agency's price moves.
  A10e-8 (AA-1383, S306): the staff identity's withdraw of a request
  (:data:`app.auth.e2e_staff.SUPPLIER_REQUEST_WITHDRAW`) takes the same check.
- A10e-9 (AA-1381, S307): the pricing maker's one-tour DMC package price (:data:`app.auth.e2e_staff.PACKAGE_PRICE`,
  ``?dry_run=true`` included) needs the path's DMC to be its synthetic supply (the A10e-3 rule: created by the maker,
  name still marked; a Quick add DMC of the maker is one) AND the body's tour key to be a synthetic trip plan
  (:func:`app.auth.e2e_staff.plans_synthetic`, the A10e-2 rule: no real agency has a quote, hold, allotment or fee on
  it), so its draft never prices a tour a real agency uses once the checker publishes it. The tour key must be the
  plan's UUID in its canonical form (a CIS SKU or any other spelling is not resolved here: refused, fail closed). And
  the plan must have no component other than a package of the maker's synthetic supply
  (:data:`PACKAGE_PLAN_OPEN_SQL`): the publish relinks the tour's package (``package_rates._link`` deletes the old
  package component and reprices the tour), so a tour a real DMC's package or a real supplier's component prices is
  refused. The checker's publish of the maker's draft (:data:`app.auth.e2e_staff.CONTRACT_STATUS`, status
  ``published``) checks the same two rules again for every tour the contract has a package rate for
  (:data:`CONTRACT_TOURS_OPEN_SQL`): that covers a real link made after the save and the package grid of a rate sheet
  import (A10e-3, supplier-only check). An expire (the cleanup) keeps the A10e-3 supplier rule only.
- A10e-10 (AA-1400): the review sheet's batch approve and the submit of one import file are checked in
  :mod:`app.auth.e2e_staff_pricing` (dispatched from :func:`check_record`); A10e-12 (AA-1457) a SYNTHETIC tour's DMC
  and hotel choices in :mod:`app.auth.e2e_staff_tours` (dispatched the same way).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

import asyncpg
from fastapi import HTTPException

from app.auth import e2e_staff_bodies as bodies
from app.auth import e2e_staff_pricing
from app.auth.e2e_staff import (
    CONTRACT_STATUS,
    CONTRACT_SYNTHETIC_SQL,
    DESK_ENTRY,
    E2E_PRICING_MAKER_EMAIL,
    E2E_READ_ONLY,
    HOTEL_SUPPLIER_LINK,
    HOTEL_SYNTHETIC_SQL,
    PACKAGE_PRICE,
    PLAN_SYNTHETIC_EXPR,
    SUPPLIER_REQUEST_ANSWER,
    SUPPLIER_REQUEST_WITHDRAW,
    SUPPLIER_SYNTHETIC_SQL,
    SYNTHETIC_SUPPLY_MARK,
    TOUR_CHOICES,
    _lookup,
    _uuid,
    log,
    plans_synthetic,
)

# Each imported row queues a paid CIS draft job, so an E2E session imports at most this many.
ACTIVITY_SHEET_MAX_ROWS = 5  # technical-constant: the Dev-only E2E guard (root ADR 0006a A10e-4), not a policy


def check_activity_sheet(writer_name: str, sheet: Any) -> None:
    """A10e-4: the activity import route's check for an E2E session, before any preview or write (the path's supplier
    is synthetic). 403 ``e2e_read_only`` past :data:`ACTIVITY_SHEET_MAX_ROWS` rows or unless every row's title starts
    with :data:`~app.auth.e2e_staff.SYNTHETIC_SUPPLY_MARK` and has no inclusions.
    ``sheet`` = ``activity_import.parse(upload)``."""
    for i, row in enumerate(getattr(sheet, "rows", None) or ()):
        title = getattr(row, "title", None)
        in_cap = i < ACTIVITY_SHEET_MAX_ROWS
        marked = in_cap and isinstance(title, str) and title.strip().startswith(SYNTHETIC_SUPPLY_MARK)
        if not marked or (getattr(row, "service", None) or {}).get("inclusions"):
            log.info("booking_e2e_writer_refused identity=%s reason=activity_row", writer_name)
            raise HTTPException(status_code=403, detail=E2E_READ_ONLY)


# A10e-5: a supplier (alias ``{a}``, its creator's staff row ``{u}``) is the E2E pricing maker's ($3) synthetic one.
_MAKERS = "coalesce(lower({u}.email) = $3 AND {a}.company_name LIKE '" + SYNTHETIC_SUPPLY_MARK + "%', false)"
_ROOM_HOTEL_OK = (
    _MAKERS.format(u="su", a="s") + " AND NOT EXISTS (SELECT 1 FROM booking.hotel_supplier_links l"  # noqa: S608 — constant fragments
    " JOIN booking.suppliers ls ON ls.id = l.supplier_id"
    " LEFT JOIN booking.staff_users lu ON lu.cis_user_id = ls.created_by"
    " WHERE l.hotel_id = r.id AND NOT " + _MAKERS.format(u="lu", a="ls") + ")"
)
# $1 the agency (b2b_partners.id), $2 the distinct room type ids, $3 the maker's address, $4 how many ids: True only
# when the agency is synthetic, every id is a known room type and each one's hotel passes _ROOM_HOTEL_OK.
DESK_ENTRY_SYNTHETIC_SQL = (
    "SELECT coalesce((SELECT t.is_synthetic IS TRUE FROM booking.b2b_partners p"  # noqa: S608 — constant fragments
    " JOIN catalog.v_tenant_account_v1 t ON t.tenant_id = p.tenant_id WHERE p.id = $1::uuid), false)"
    " AND (SELECT count(*) = $4::int AND coalesce(bool_and(coalesce(" + _ROOM_HOTEL_OK + ", false)), false)"
    " FROM booking.hotel_room_types rt JOIN booking.hotels r ON r.id = rt.hotel_id"
    " JOIN booking.suppliers s ON s.id = r.supplier_id"
    " LEFT JOIN booking.staff_users su ON su.cis_user_id = s.created_by"
    " WHERE rt.id = ANY($2::uuid[])) AS is_synthetic"
)


# A10e-7: $1 the request (id), $2 the maker's address: its supplier is the maker's synthetic one and its agency is
# synthetic in CIS (no row for an unknown request; a partner or view row missing answers False).
_REQUEST_MAKER = _MAKERS.format(u="su", a="s").replace("$3", "$2")
SUPPLIER_REQUEST_SYNTHETIC_SQL = (
    "SELECT " + _REQUEST_MAKER + " AND coalesce(t.is_synthetic IS TRUE, false) AS is_synthetic"  # noqa: S608 — constant fragments
    " FROM booking.supplier_requests r JOIN booking.suppliers s ON s.id = r.supplier_id"
    " LEFT JOIN booking.staff_users su ON su.cis_user_id = s.created_by"
    " LEFT JOIN booking.b2b_partners p ON p.id = r.partner_id"
    " LEFT JOIN catalog.v_tenant_account_v1 t ON t.tenant_id = p.tenant_id"
    " WHERE r.id = $1::uuid"
)
SUPPLIER_REQUEST_BY_CODE_SQL = SUPPLIER_REQUEST_SYNTHETIC_SQL.replace("WHERE r.id = $1::uuid", "WHERE r.code = $1")
REQUEST_CODE = re.compile(r"SR-[0-9]{6,12}")

# A10e-9: the plan ``tp`` has a component other than a package service of the maker's ($2) synthetic supply. A hotel
# room line, a non-package service or another DMC's package all count (the LEFT JOINs leave the supplier NULL, which
# _MAKERS answers false). A package publish relinks the tour (``package_rates._link`` deletes the old package component
# and reprices the tour), so such a plan stays out of the E2E reach.
_PLAN_PRICED_ELSEWHERE = (
    "EXISTS (SELECT 1 FROM booking.trip_plan_components c"  # noqa: S608 — constant fragments
    " LEFT JOIN booking.services sv ON sv.id = c.service_id AND sv.service_type = 'package'"
    " LEFT JOIN booking.suppliers cs ON cs.id = sv.supplier_id"
    " LEFT JOIN booking.staff_users cu ON cu.cis_user_id = cs.created_by"
    " WHERE c.trip_plan_id = tp.id AND NOT " + _MAKERS.format(u="cu", a="cs").replace("$3", "$2") + ")"
)
# $1 the tour key (canonical UUID text), $2 the maker's address: True when no trip plan of that key (case ignored, as
# the package price route matches it) is priced elsewhere. A key with no plan answers True here; plans_synthetic
# refuses it.
PACKAGE_PLAN_OPEN_SQL = (
    "SELECT NOT EXISTS (SELECT 1 FROM booking.trip_plans tp"  # noqa: S608 — constant fragments
    " WHERE tp.source_system = 'cis' AND upper(tp.source_id) = upper($1)"
    " AND " + _PLAN_PRICED_ELSEWHERE + ") AS plan_open"
)
# $1 the contract (id), $2 the maker's address: True when no tour the contract has a package rate for is a trip plan
# that a real agency used (A10e-2 rule) or that is priced elsewhere. The plans as ``package_rates.LINKED_PLANS_SQL``
# finds them (exact tour key). Covers the package grid of a rate sheet import (A10e-3) as well as the A10e-9 form.
CONTRACT_TOURS_OPEN_SQL = (
    "SELECT NOT EXISTS (SELECT 1 FROM booking.supplier_rates sr"  # noqa: S608 — constant fragments
    " JOIN booking.services ps ON ps.id = sr.service_id AND ps.service_type = 'package'"
    " JOIN booking.trip_plans tp ON tp.source_system = 'cis' AND tp.source_id = ps.source_id"
    " WHERE sr.supplier_contract_id = $1::uuid"
    " AND (NOT (" + PLAN_SYNTHETIC_EXPR.format(plan="tp.id") + ") OR " + _PLAN_PRICED_ELSEWHERE + ")) AS tours_open"
)


async def _fetch(conn: asyncpg.Connection | asyncpg.Pool, route: str, sql: str, *args: Any) -> bool:
    try:
        return (await conn.fetchval(sql, *args)) is True
    except (asyncpg.PostgresError, OSError) as exc:
        log.warning("booking_e2e_synthetic_unknown route=%s error_class=%s", route, type(exc).__name__)
        return False


async def _link_synthetic(conn: asyncpg.Connection | asyncpg.Pool, params: Mapping[str, Any], body: Any) -> bool:
    """The hotel of the path and the DMC of the body are both the E2E pricing maker's synthetic supply."""
    hotel = _lookup("hotel_ref", HOTEL_SYNTHETIC_SQL, params.get("hotel_ref"))
    dmc = _lookup("supplier_id", SUPPLIER_SYNTHETIC_SQL, body.get("supplier_id") if isinstance(body, dict) else None)
    if hotel is None or dmc is None:
        return False
    route = HOTEL_SUPPLIER_LINK[1]
    return await _fetch(conn, route, *hotel, E2E_PRICING_MAKER_EMAIL) and await _fetch(
        conn, route, *dmc, E2E_PRICING_MAKER_EMAIL
    )


async def _desk_entry_synthetic(conn: asyncpg.Connection | asyncpg.Pool, body: Any) -> bool:
    """A synthetic agency, and room lines on synthetic hotels only (:data:`DESK_ENTRY_SYNTHETIC_SQL`, one query).
    The agency and the room types by UUID only."""
    partner = _uuid(body.get("partner_id")) if isinstance(body, dict) else None
    rooms = [_uuid(r) for r in bodies.desk_room_ids(body)]
    if partner is None or not rooms or any(r is None for r in rooms):
        return False
    ids = sorted({r for r in rooms if r is not None})
    args = (partner, ids, E2E_PRICING_MAKER_EMAIL, len(ids))
    return await _fetch(conn, DESK_ENTRY[1], DESK_ENTRY_SYNTHETIC_SQL, *args)


async def _answer_synthetic(
    conn: asyncpg.Connection | asyncpg.Pool, params: Mapping[str, Any], route: str = SUPPLIER_REQUEST_ANSWER[1]
) -> bool:
    """A10e-7 / A10e-8: the request of the path (id or ``SR-`` code) has a synthetic supplier and a synthetic agency."""
    raw = params.get("ref")
    key = _uuid(raw)
    sql = SUPPLIER_REQUEST_SYNTHETIC_SQL
    if key is None:
        code = raw.strip().upper() if isinstance(raw, str) else ""
        if not REQUEST_CODE.fullmatch(code):
            return False
        key, sql = code, SUPPLIER_REQUEST_BY_CODE_SQL
    return await _fetch(conn, route, sql, key, E2E_PRICING_MAKER_EMAIL)


async def _package_price_synthetic(
    conn: asyncpg.Connection | asyncpg.Pool, params: Mapping[str, Any], body: Any
) -> bool:
    """A10e-9: the DMC of the path (UUID or ``SUP-`` code) is the maker's synthetic supply, the body's tour key is a
    synthetic trip plan (by canonical UUID, case ignored) and no real supplier prices that plan today
    (:data:`PACKAGE_PLAN_OPEN_SQL`)."""
    dmc = _lookup("supplier_ref", SUPPLIER_SYNTHETIC_SQL, params.get("supplier_ref"))
    raw = body.get(bodies.PACKAGE_TOUR_KEY) if isinstance(body, dict) else None
    tour = raw.lower() if isinstance(raw, str) else None  # no blanks, braces, urn: or bare hex: fail closed
    if dmc is None or tour is None or tour != _uuid(tour):
        return False
    route = PACKAGE_PRICE[1]
    return (
        await _fetch(conn, route, *dmc, E2E_PRICING_MAKER_EMAIL)
        and await plans_synthetic(conn, [tour])
        and await _fetch(conn, route, PACKAGE_PLAN_OPEN_SQL, tour, E2E_PRICING_MAKER_EMAIL)
    )


async def _contract_synthetic(conn: asyncpg.Connection | asyncpg.Pool, params: Mapping[str, Any], body: Any) -> bool:
    """A10e-3 / A10e-9: the contract of the path (UUID only) is the maker's synthetic supply's; a publish also needs
    every tour it has a package rate for to stay in reach (:data:`CONTRACT_TOURS_OPEN_SQL`), checked at publish time
    so a real link made after the draft was saved is not replaced either. An expire (cleanup) needs only the contract.
    """
    contract = _uuid(params.get("contract_id"))
    route = CONTRACT_STATUS[1]
    if contract is None or not await _fetch(conn, route, CONTRACT_SYNTHETIC_SQL, contract, E2E_PRICING_MAKER_EMAIL):
        return False
    if not (isinstance(body, dict) and body.get("status") == "published"):
        return True
    return await _fetch(conn, route, CONTRACT_TOURS_OPEN_SQL, contract, E2E_PRICING_MAKER_EMAIL)


async def check_record(
    conn: asyncpg.Connection | asyncpg.Pool,
    route: str,
    params: Mapping[str, Any],
    body: Any,
    *,
    method: str | None = None,
) -> bool:
    """A10e-5: True only when the write of :data:`app.auth.e2e_staff.RECORD_CHECKED` touches synthetic records only.
    ``method`` (the request's) reaches the A10e-12 tour checks only: a removal shares the night hotel path with its PUT;
    None is never a removal."""
    if route == HOTEL_SUPPLIER_LINK[1]:
        return await _link_synthetic(conn, params, body)
    if route == DESK_ENTRY[1]:
        return await _desk_entry_synthetic(conn, body)
    if route in (SUPPLIER_REQUEST_ANSWER[1], SUPPLIER_REQUEST_WITHDRAW[1]):
        return await _answer_synthetic(conn, params, route)
    if route == PACKAGE_PRICE[1]:
        return await _package_price_synthetic(conn, params, body)
    if route == CONTRACT_STATUS[1]:
        return await _contract_synthetic(conn, params, body)
    if route in {r for _, r in TOUR_CHOICES}:  # A10e-12 (AA-1457); that module imports this one, so it is imported here
        from app.auth import e2e_staff_tours

        return await e2e_staff_tours.check_record(conn, route, params, body, method=method)
    return await e2e_staff_pricing.check_record(conn, route, params, body)  # A10e-10 (AA-1400): the review sheet
