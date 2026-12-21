"""Hotels like DMCs (AA-1448, bk-104; business owner 18/12/2026): AA assigns an independent hotel to a night of a
tour, and chooses whether agencies see the DMC's hotel, AA's hotel or both.

**Hotel sources of a night.** The tour's own price names a hotel per night through its components (a hotel room type
on ``trip_plan_components.day_no`` = N is the night after day N; its rates come from the DMCs linked to that hotel):
the **DMC hotel**. AA may assign one **independent hotel** per night (``booking.trip_plan_hotel_assignments``: the
hotel and the room type that prices it), which replaces the DMC hotel in the **AA hotels** price of the tour.

**Fit** (:func:`write_refusal`, checked on every assignment, 422 with the reason):

- ``night_not_in_itinerary``: the night is in the CIS itinerary while ``1 <= night_no < catalog.v_tour.duration_days``;
- ``invalid``: the room type is not an active room type of that active hotel;
- ``hotel_part_not_separate``: the swap takes the DMC hotel part out of the tour's price, so it needs that part
  listed separately: a hotel component on that night among the components that price the tour. A tour priced by a
  DMC package (one price for the whole tour, AA-1360) or by a hand price version (no components) has none, and a
  night without a hotel component has none: refused, never a guessed hotel share;
- ``night_destination_unknown`` / ``hotel_not_at_night_destination``: the hotel's destination must be the night's
  overnight destination (``catalog.v_tour_day_route.overnight_destination_id``, the place the CIS route sleeps);
- ``hotel_class_unknown`` / ``hotel_class_mismatch``: the hotel's star rating must equal the star rating of the DMC
  hotel it replaces (the tour's hotel class on that night; no tolerance, so no threshold);
- ``same_hotel``: the DMC hotel itself is no independent hotel.

The agency offer (:mod:`app.b2b.hotel_choice`) checks the parts that change without a catalog read again (the
separate part, the class, the hotel and room type still active): a night that no longer fits is left out of the AA
price, and the staff view shows why. **Itinerary:** the trip plan sync (:func:`sync_itinerary`, run by
``bk_trip_plan_sync``) drops an assignment whose night left the itinerary (past the last night, or the night now
sleeps at another destination), audited ``trip_plan.hotel_assignment_dropped``; the root tour sync check
``booking_hotel_assignment_off_itinerary`` counts what is left.

**Choice** (``trip_plans.hotel_display``; an agency override ``booking.partner_hotel_display`` for one tour or every
tour, a tour row first): ``dmc`` (default: the DMC hotels, as before), ``aa`` (the AA hotels), ``both`` (the two as
price options, the DMC hotels first). Every change is audited before / after (``trip_plan.hotel_assigned`` /
``.hotel_unassigned`` / ``.hotel_display_set``, ``partner_hotel_display.set`` / ``.removed``); no maker-checker (it
changes which hotel source is offered; rates, rules and discounts keep their own approvals). Staff routes:
``app.routers.tour_hotels`` (``pricing.read`` / ``pricing.write``).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

import asyncpg

from app import audit
from app.auth.staff import Staff
from app.catalog import liveness, package_rates
from app.catalog.destinations import CATALOG_ERRORS
from app.errors import Invalid, NotFound, Unavailable

DMC = "dmc"
AA = "aa"
BOTH = "both"
MODES = (DMC, AA, BOTH)
NOTE_MAX = 500  # technical-constant: the *_note_chk bounds (bk-104)
NIGHT_MAX = 365  # technical-constant: the trip_plan_hotel_assignments_night_chk bound (bk-104)
ACTOR = "system:bk_trip_plan_sync"

NOT_IN_ITINERARY = "night_not_in_itinerary"
NOT_SEPARATE = "hotel_part_not_separate"
DESTINATION_UNKNOWN = "night_destination_unknown"
OTHER_DESTINATION = "hotel_not_at_night_destination"
CLASS_UNKNOWN = "hotel_class_unknown"
CLASS_MISMATCH = "hotel_class_mismatch"
SAME_HOTEL = "same_hotel"
INACTIVE = "inactive"
REASONS = {
    NOT_IN_ITINERARY: "this night is not in the tour's itinerary",
    NOT_SEPARATE: "the DMC price does not list this night's hotel separately, so it cannot be taken out",
    DESTINATION_UNKNOWN: "the tour's itinerary names no overnight destination for this night",
    OTHER_DESTINATION: "the hotel is not at this night's destination",
    CLASS_UNKNOWN: "the star rating of this hotel or of the DMC hotel it replaces is not set",
    CLASS_MISMATCH: "the hotel's star rating is not the one of the DMC hotel it replaces",
    SAME_HOTEL: "this is the DMC's own hotel for the night",
    INACTIVE: "the hotel or its room type is not active",
}

ROUTE_VIEW = liveness.View("catalog", "v_tour_day_route", ("tour_id", "day_index", "overnight_destination_id"))
PLAN_SQL = """
SELECT id::text AS id, source_id, hotel_display FROM booking.trip_plans WHERE source_system = 'cis' AND source_id = $1
"""
TOUR_SQL = """
SELECT tour_id::text AS tour_id, duration_days FROM catalog.v_tour
WHERE source_system = 'cis' AND source_id = $1 LIMIT 1
"""
NIGHT_DESTINATION_SQL = """
SELECT overnight_destination_id::text FROM catalog.v_tour_day_route
WHERE tour_id = $1::uuid AND day_index = $2 LIMIT 1
"""
HOTEL_SQL = """
SELECT h.id::text AS hotel_id, h.code, h.name, h.star_rating, h.destination_id::text AS destination_id,
       h.status AS hotel_status, rt.status AS room_status, rt.hotel_id::text AS room_hotel_id, rt.name AS room_type
FROM booking.hotels h, booking.hotel_room_types rt WHERE h.id = $1::uuid AND rt.id = $2::uuid
"""
# The DMC hotel of one night: the first hotel component of that day among the components (never a package).
DMC_NIGHT = """
SELECT c.hotel_room_type_id::text AS room_type_id, dh.id::text AS hotel_id, dh.code, dh.name, dh.star_rating
FROM booking.trip_plan_components c
JOIN booking.hotel_room_types drt ON drt.id = c.hotel_room_type_id
JOIN booking.hotels dh ON dh.id = drt.hotel_id
WHERE c.trip_plan_id = {plan} AND c.day_no = {night}
ORDER BY c.created_at, c.id LIMIT 1
"""
DMC_NIGHT_SQL = DMC_NIGHT.format(plan="$1::uuid", night="$2")
# Every assignment of the plans, with the DMC hotel it replaces today (none = no separate part).
NIGHTS_SQL = f"""
SELECT a.id::text AS id, a.trip_plan_id::text AS plan_id, p.hotel_display, a.night_no,
       a.hotel_id::text AS hotel_id, h.code AS hotel_code, h.name AS hotel_name, h.star_rating,
       a.room_type_id::text AS room_type_id, rt.name AS room_type,
       (h.status = 'active' AND rt.status = 'active' AND rt.hotel_id = h.id) AS active,
       d.room_type_id AS dmc_room_type_id, d.hotel_id AS dmc_hotel_id, d.code AS dmc_hotel_code,
       d.name AS dmc_hotel_name, d.star_rating AS dmc_star_rating, a.note, a.assigned_by, a.updated_at
FROM booking.trip_plan_hotel_assignments a
JOIN booking.trip_plans p ON p.id = a.trip_plan_id
JOIN booking.hotels h ON h.id = a.hotel_id
JOIN booking.hotel_room_types rt ON rt.id = a.room_type_id
LEFT JOIN LATERAL ({DMC_NIGHT.format(plan="a.trip_plan_id", night="a.night_no")}) d ON true
WHERE a.trip_plan_id = ANY($1::uuid[])
ORDER BY a.trip_plan_id, a.night_no
"""  # noqa: S608 — DMC_NIGHT is a constant
ONE_SQL = """
SELECT id::text AS id, hotel_id::text AS hotel_id, room_type_id::text AS room_type_id, note
FROM booking.trip_plan_hotel_assignments WHERE trip_plan_id = $1::uuid AND night_no = $2 FOR UPDATE
"""
UPSERT_SQL = """
INSERT INTO booking.trip_plan_hotel_assignments (trip_plan_id, night_no, hotel_id, room_type_id, note, assigned_by)
VALUES ($1::uuid, $2, $3::uuid, $4::uuid, $5, $6)
ON CONFLICT (trip_plan_id, night_no) DO UPDATE
   SET hotel_id = EXCLUDED.hotel_id, room_type_id = EXCLUDED.room_type_id, note = EXCLUDED.note,
       assigned_by = EXCLUDED.assigned_by, updated_at = now()
RETURNING id::text AS id
"""
# Every assignment with what the itinerary says of its night today (catalog views; NULL = not known).
ITINERARY_SQL = """
SELECT a.id::text AS id, a.trip_plan_id::text AS plan_id, p.source_id, a.night_no, a.hotel_id::text AS hotel_id,
       h.destination_id::text AS hotel_destination_id, t.duration_days,
       {route} AS night_destination_id
FROM booking.trip_plan_hotel_assignments a
JOIN booking.trip_plans p ON p.id = a.trip_plan_id
JOIN booking.hotels h ON h.id = a.hotel_id
LEFT JOIN LATERAL (SELECT v.tour_id, v.duration_days FROM catalog.v_tour v
                   WHERE v.source_system = p.source_system AND v.source_id = p.source_id LIMIT 1) t ON true
ORDER BY a.trip_plan_id, a.night_no
"""
# AA-1455: the same read for one plan, so the staff view flags a night the next tour sync will drop.
PLAN_ITINERARY_SQL = ITINERARY_SQL.replace("ORDER BY", "WHERE a.trip_plan_id = $1::uuid\nORDER BY")
ROUTE_COLUMN = """(SELECT r.overnight_destination_id::text FROM catalog.v_tour_day_route r
        WHERE r.tour_id = t.tour_id AND r.day_index = a.night_no LIMIT 1)"""
OVERRIDES_SQL = """
SELECT o.id::text AS id, o.partner_id::text AS partner_id, o.trip_plan_id::text AS trip_plan_id, p.source_id,
       o.hotel_display, o.note, o.updated_by, o.updated_at
FROM booking.partner_hotel_display o
LEFT JOIN booking.trip_plans p ON p.id = o.trip_plan_id
WHERE ($1::uuid IS NULL OR o.partner_id = $1::uuid) AND ($2::uuid IS NULL OR o.trip_plan_id = $2::uuid)
ORDER BY o.partner_id, p.source_id NULLS FIRST
"""
OVERRIDE_UPSERT_SQL = """
INSERT INTO booking.partner_hotel_display (partner_id, trip_plan_id, hotel_display, note, updated_by)
VALUES ($1::uuid, $2::uuid, $3, $4, $5)
ON CONFLICT (partner_id, trip_plan_id) DO UPDATE
   SET hotel_display = EXCLUDED.hotel_display, note = EXCLUDED.note, updated_by = EXCLUDED.updated_by,
       updated_at = now()
RETURNING id::text AS id
"""
OVERRIDE_ONE_SQL = """
SELECT id::text AS id, partner_id::text AS partner_id, trip_plan_id::text AS trip_plan_id, hotel_display, note
FROM booking.partner_hotel_display WHERE partner_id = $1::uuid AND trip_plan_id IS NOT DISTINCT FROM $2::uuid
FOR UPDATE
"""
OVERRIDE_BY_ID_SQL = """
SELECT id::text AS id, partner_id::text AS partner_id, trip_plan_id::text AS trip_plan_id, hotel_display, note
FROM booking.partner_hotel_display WHERE id = $1::uuid FOR UPDATE
"""
PARTNER_SQL = "SELECT agency_name FROM booking.b2b_partners WHERE id = $1::uuid"


# ── Pure part ────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Candidate:
    """What one assignment is checked with (:func:`write_refusal`)."""

    night_no: int
    duration_days: int | None
    priced_by_package: bool
    dmc: Mapping[str, Any] | None  # the DMC hotel of the night (DMC_NIGHT_SQL row), None = no separate part
    hotel: Mapping[str, Any]  # HOTEL_SQL row
    room_type_id: str
    night_destination_id: str | None


def in_itinerary(night_no: int, duration_days: int | None) -> bool:
    """A night is in the itinerary while there is a next day: ``1 <= night_no < duration_days``."""
    return duration_days is not None and 1 <= night_no < duration_days


def class_refusal(star: Any, dmc_star: Any) -> str | None:
    if star is None or dmc_star is None:
        return CLASS_UNKNOWN
    return None if int(star) == int(dmc_star) else CLASS_MISMATCH


def write_refusal(c: Candidate) -> str | None:
    """Why one assignment does not fit (see the module doc), in that order; None = it fits."""
    if not in_itinerary(c.night_no, c.duration_days):
        return NOT_IN_ITINERARY
    h = c.hotel
    if h["hotel_status"] != "active" or h["room_status"] != "active" or h["room_hotel_id"] != h["hotel_id"]:
        return INACTIVE
    if c.priced_by_package or c.dmc is None:
        return NOT_SEPARATE
    if c.night_destination_id is None:
        return DESTINATION_UNKNOWN
    if h["destination_id"] != c.night_destination_id:
        return OTHER_DESTINATION
    return class_refusal(h["star_rating"], c.dmc["star_rating"]) or (
        SAME_HOTEL if c.dmc["hotel_id"] == h["hotel_id"] else None
    )


def live_refusal(row: Mapping[str, Any], priced_by_package: bool) -> str | None:
    """Why a stored assignment (:data:`NIGHTS_SQL` row) does not price today, without a catalog read."""
    if not row["active"]:
        return INACTIVE
    if priced_by_package or row["dmc_room_type_id"] is None:
        return NOT_SEPARATE
    return class_refusal(row["star_rating"], row["dmc_star_rating"]) or (
        SAME_HOTEL if row["dmc_hotel_id"] == row["hotel_id"] else None
    )


def off_itinerary(row: Mapping[str, Any]) -> str | None:
    """Why the tour sync drops one assignment (:data:`ITINERARY_SQL` row); None = keep it. Only on positive evidence:
    a tour the catalog does not answer for, or a night whose destination is not known, is kept."""
    if row["duration_days"] is not None and not in_itinerary(int(row["night_no"]), row["duration_days"]):
        return "night_after_the_last_day"
    night = row["night_destination_id"]
    if night is not None and row["hotel_destination_id"] != night:
        return "night_destination_changed"
    return None


def refuse(reason: str) -> Invalid:
    return Invalid(reason, REASONS[reason])


def _night_out(row: Mapping[str, Any], priced_by_package: bool, off: Mapping[int, str] | None = None) -> dict[str, Any]:
    reason = live_refusal(row, priced_by_package)
    dmc = None
    if row["dmc_room_type_id"] is not None:
        dmc = {
            "hotel_id": row["dmc_hotel_id"],
            "hotel_code": row["dmc_hotel_code"],
            "hotel_name": row["dmc_hotel_name"],
            "star_rating": row["dmc_star_rating"],
            "room_type_id": row["dmc_room_type_id"],
        }
    return {
        "night_no": row["night_no"],
        "hotel_id": row["hotel_id"],
        "hotel_code": row["hotel_code"],
        "hotel_name": row["hotel_name"],
        "star_rating": row["star_rating"],
        "room_type_id": row["room_type_id"],
        "room_type": row["room_type"],
        "replaces": dmc,
        "prices": reason is None,
        "reason": reason,
        # AA-1455: why the next tour sync drops this night (it left the itinerary); None = it is in the itinerary
        # (or the catalog could not say: ``itinerary_checked`` false).
        "off_itinerary": (off or {}).get(int(row["night_no"])),
        "note": row["note"],
        "assigned_by": row["assigned_by"],
        "updated_at": row["updated_at"],
    }


# ── Reads ────────────────────────────────────────────────────────────────────


async def nights(conn: asyncpg.Connection, plan_ids: Sequence[str]) -> dict[str, list[Mapping[str, Any]]]:
    """``{plan id: its assignments (NIGHTS_SQL rows)}`` of the plans that have one (one query)."""
    out: dict[str, list[Mapping[str, Any]]] = {}
    for r in await conn.fetch(NIGHTS_SQL, sorted(set(plan_ids))) if plan_ids else []:
        out.setdefault(r["plan_id"], []).append(r)
    return out


async def _plan(conn: asyncpg.Connection, source_id: str, *, lock: bool = False) -> Mapping[str, Any]:
    plan = await conn.fetchrow(PLAN_SQL + (" FOR UPDATE" if lock else ""), source_id)
    if plan is None:
        raise NotFound("trip_plan_not_found", "no trip plan for this tour key")
    return plan


async def view(conn: asyncpg.Connection, source_id: str, on: date) -> dict[str, Any]:
    """Staff read of one tour: its choice, every AA hotel night (the hotel, the DMC hotel it replaces, whether it
    prices today and why not) and the agency overrides for it."""
    plan = await _plan(conn, source_id)
    packaged = plan["id"] in await package_rates.priced_by_package(conn, [plan["id"]], on)
    rows = (await nights(conn, [plan["id"]])).get(plan["id"], [])
    off = await _off_itinerary(conn, plan["id"]) if rows else {}
    return {
        "source_id": plan["source_id"],
        "trip_plan_id": plan["id"],
        "hotel_display": plan["hotel_display"],
        "priced_by_package": packaged,
        "itinerary_checked": off is not None,
        "nights": [_night_out(r, packaged, off) for r in rows],
        "overrides": [dict(r) for r in await conn.fetch(OVERRIDES_SQL, None, plan["id"])],
    }


async def _off_itinerary(conn: asyncpg.Connection, plan_id: str) -> dict[int, str] | None:
    """AA-1455: each assigned night of one plan that left the itinerary, with why (:func:`off_itinerary`, the rule
    the tour sync drops it by); None when the catalog cannot be read now (nothing is flagged then). The read runs in
    a savepoint, so a catalog error never aborts the caller's write transaction."""
    try:
        async with conn.transaction():
            route = ROUTE_COLUMN if await liveness.view_ready(conn, ROUTE_VIEW) else "NULL::text"
            rows = await conn.fetch(PLAN_ITINERARY_SQL.format(route=route), plan_id)
    except CATALOG_ERRORS:
        return None
    return {int(r["night_no"]): why for r in rows if (why := off_itinerary(r)) is not None}


async def _candidate(
    conn: asyncpg.Connection, plan: Mapping[str, Any], night_no: int, hotel_id: str, room_type_id: str, on: date
) -> Candidate:
    hotel = await conn.fetchrow(HOTEL_SQL, hotel_id, room_type_id)
    if hotel is None:
        raise Invalid("invalid", "unknown hotel or room type")
    try:
        tour = await conn.fetchrow(TOUR_SQL, plan["source_id"])
        night_destination = None
        if tour is not None and await liveness.view_ready(conn, ROUTE_VIEW):
            night_destination = await conn.fetchval(NIGHT_DESTINATION_SQL, tour["tour_id"], night_no)
    except CATALOG_ERRORS:
        raise Unavailable("catalog_unavailable", "the catalog is not readable right now") from None
    return Candidate(
        night_no=night_no,
        duration_days=tour["duration_days"] if tour is not None else None,
        priced_by_package=plan["id"] in await package_rates.priced_by_package(conn, [plan["id"]], on),
        dmc=await conn.fetchrow(DMC_NIGHT_SQL, plan["id"], night_no),
        hotel=hotel,
        room_type_id=room_type_id,
        night_destination_id=night_destination,
    )


def _state(row: Mapping[str, Any] | None) -> dict[str, Any] | None:
    return None if row is None else {k: row[k] for k in ("hotel_id", "room_type_id", "note")}


# ── Staff writes ─────────────────────────────────────────────────────────────


async def assign(
    conn: asyncpg.Connection, staff: Staff, source_id: str, night_no: int, data: Mapping[str, Any], on: date
) -> dict[str, Any]:
    """Assign (or replace) the independent hotel of one night after the fit check (422 with the reason). Audited
    before / after. Call inside a transaction."""
    note = (data.get("note") or "").strip() or None
    if note is not None and len(note) > NOTE_MAX:
        raise Invalid("invalid", f"note is at most {NOTE_MAX} characters")
    plan = await _plan(conn, source_id, lock=True)
    c = await _candidate(conn, plan, night_no, str(data["hotel_id"]), str(data["room_type_id"]), on)
    if (reason := write_refusal(c)) is not None:
        raise refuse(reason)
    before = await conn.fetchrow(ONE_SQL, plan["id"], night_no)
    after = {"hotel_id": c.hotel["hotel_id"], "room_type_id": c.room_type_id, "note": note}
    await conn.execute(UPSERT_SQL, plan["id"], night_no, after["hotel_id"], c.room_type_id, note, staff.cis_user_id)
    await audit.record(
        conn,
        actor_type="staff",
        actor_ref=staff.cis_user_id,
        action="trip_plan.hotel_assigned",
        entity_type="trip_plan",
        entity_id=plan["id"],
        before=_state(before),
        after={"night_no": night_no, **after, "replaces_hotel_id": c.dmc["hotel_id"] if c.dmc else None},
        entity_label=plan["source_id"][:80],
        summary=f"AA hotel for night {night_no}: {str(c.hotel['name'])[:120]}",
    )
    return await view(conn, source_id, on)


async def unassign(conn: asyncpg.Connection, staff: Staff, source_id: str, night_no: int, on: date) -> dict[str, Any]:
    """Remove the AA hotel of one night (the DMC hotel prices it again). Audited. Call inside a transaction."""
    plan = await _plan(conn, source_id, lock=True)
    before = await conn.fetchrow(ONE_SQL, plan["id"], night_no)
    if before is None:
        raise NotFound("assignment_not_found", "this night has no AA hotel")
    await conn.execute("DELETE FROM booking.trip_plan_hotel_assignments WHERE id = $1::uuid", before["id"])
    await audit.record(
        conn,
        actor_type="staff",
        actor_ref=staff.cis_user_id,
        action="trip_plan.hotel_unassigned",
        entity_type="trip_plan",
        entity_id=plan["id"],
        before={"night_no": night_no, **(_state(before) or {})},
        after=None,
        entity_label=plan["source_id"][:80],
        summary=f"AA hotel removed from night {night_no}",
    )
    return await view(conn, source_id, on)


def _mode(value: Any) -> str:
    if value not in MODES:
        raise Invalid("invalid", "hotel_display is dmc, aa or both")
    return str(value)


async def set_display(conn: asyncpg.Connection, staff: Staff, source_id: str, mode: Any, on: date) -> dict[str, Any]:
    """Set one tour's ``hotel_display``. Audited before / after. Call inside a transaction."""
    mode = _mode(mode)
    plan = await _plan(conn, source_id, lock=True)
    if mode != plan["hotel_display"]:
        await conn.execute("UPDATE booking.trip_plans SET hotel_display = $2 WHERE id = $1::uuid", plan["id"], mode)
        await audit.record(
            conn,
            actor_type="staff",
            actor_ref=staff.cis_user_id,
            action="trip_plan.hotel_display_set",
            entity_type="trip_plan",
            entity_id=plan["id"],
            before={"hotel_display": plan["hotel_display"]},
            after={"hotel_display": mode},
            entity_label=plan["source_id"][:80],
            summary=f"Hotels shown to agencies: {mode}",
        )
    return await view(conn, source_id, on)


async def _partner(conn: asyncpg.Connection, partner_id: str) -> Mapping[str, Any]:
    partner = await conn.fetchrow(PARTNER_SQL, partner_id)
    if partner is None:
        raise NotFound("partner_not_found", "no B2B partner with this id")
    return partner


async def list_overrides(conn: asyncpg.Connection, partner_id: str) -> list[dict[str, Any]]:
    """One agency's overrides (404 ``partner_not_found`` for an id that is no B2B partner, never an empty list)."""
    await _partner(conn, partner_id)
    return [dict(r) for r in await conn.fetch(OVERRIDES_SQL, partner_id, None)]


def _override_state(row: Mapping[str, Any] | None) -> dict[str, Any] | None:
    return None if row is None else {k: row[k] for k in ("trip_plan_id", "hotel_display", "note")}


async def set_override(conn: asyncpg.Connection, staff: Staff, data: Mapping[str, Any]) -> dict[str, Any]:
    """Create or replace one agency's override for one tour (``source_id``) or every tour (none). Audited."""
    partner = await _partner(conn, data["partner_id"])
    mode = _mode(data.get("hotel_display"))
    note = (data.get("note") or "").strip() or None
    if note is not None and len(note) > NOTE_MAX:
        raise Invalid("invalid", f"note is at most {NOTE_MAX} characters")
    source_id = (data.get("source_id") or "").strip() or None
    plan_id = (await _plan(conn, source_id))["id"] if source_id else None
    before = await conn.fetchrow(OVERRIDE_ONE_SQL, data["partner_id"], plan_id)
    row_id = await conn.fetchval(OVERRIDE_UPSERT_SQL, data["partner_id"], plan_id, mode, note, staff.cis_user_id)
    after = {"trip_plan_id": plan_id, "hotel_display": mode, "note": note}
    await audit.record(
        conn,
        actor_type="staff",
        actor_ref=staff.cis_user_id,
        action="partner_hotel_display.set",
        entity_type="b2b_partner",
        entity_id=data["partner_id"],
        before=_override_state(before),
        after=after,
        entity_label=str(partner["agency_name"])[:200],
        summary=f"Hotels shown to the agency for {source_id or 'every tour'}: {mode}",
    )
    return {"id": row_id, "partner_id": data["partner_id"], "source_id": source_id, **after}


async def remove_override(conn: asyncpg.Connection, staff: Staff, override_id: str) -> dict[str, Any]:
    """Remove one override (the tour's or the agency's every-tour choice applies again). Audited."""
    row = await conn.fetchrow(OVERRIDE_BY_ID_SQL, override_id)
    if row is None:
        raise NotFound("override_not_found", "no such hotel override")
    partner = await _partner(conn, row["partner_id"])
    await conn.execute("DELETE FROM booking.partner_hotel_display WHERE id = $1::uuid", override_id)
    await audit.record(
        conn,
        actor_type="staff",
        actor_ref=staff.cis_user_id,
        action="partner_hotel_display.removed",
        entity_type="b2b_partner",
        entity_id=row["partner_id"],
        before=_override_state(row),
        after=None,
        entity_label=str(partner["agency_name"])[:200],
        summary="Hotel override removed",
    )
    return {"id": override_id, "removed": True}


# ── The tour sync ────────────────────────────────────────────────────────────


async def sync_itinerary(conn: asyncpg.Connection) -> dict[str, Any]:
    """Drop every assignment whose night left the itinerary (:func:`off_itinerary`), one audit row each. Call inside
    a transaction; a catalog read error is the caller's (the sync reports the step skipped)."""
    route = ROUTE_COLUMN if await liveness.view_ready(conn, ROUTE_VIEW) else "NULL::text"
    rows = await conn.fetch(ITINERARY_SQL.format(route=route))
    dropped = [(r, why) for r in rows if (why := off_itinerary(r)) is not None]
    for row, why in dropped:
        await conn.execute("DELETE FROM booking.trip_plan_hotel_assignments WHERE id = $1::uuid", row["id"])
        await audit.record(
            conn,
            actor_type="system",
            actor_ref=ACTOR,
            action="trip_plan.hotel_assignment_dropped",
            entity_type="trip_plan",
            entity_id=row["plan_id"],
            before={"night_no": row["night_no"], "hotel_id": row["hotel_id"]},
            after={"reason": why},
            entity_label=str(row["source_id"])[:80],
            summary=f"AA hotel of night {row['night_no']} dropped: {why.replace('_', ' ')}",
        )
    return {"checked": len(rows), "dropped": len(dropped), "route": route != "NULL::text"}
