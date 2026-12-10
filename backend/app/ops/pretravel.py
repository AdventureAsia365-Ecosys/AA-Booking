"""Pre-travel hard gates of a sold trip case (AA-1363, bk-094; B2B booking pipeline slice 7, PR-33 steps 8 and 9, S302
gap analysis 2.3).

**What still blocks a trip** (``booking.v_trip_case_supply_blockers``, bk-094), one row per:

- ``desk_open``: an agency line of the confirmed hold still ``on_request`` (AA has not answered the agency);
- ``tour_no_parts``: a confirmed tour line (no departure) with no components and no confirmed supplier booking of its
  itinerary item (the whole-tour booking of a hand-priced tour, or one staff add for a tour sold before the split:
  :func:`create_for_tour_line`);
- ``booking_waiting``: a supplier booking still pending or requested;
- ``item_not_booked`` / ``part_not_booked``: an approved room / service item or a sold tour component with no live
  booking.

The supply state (``v_trip_case_supply_state``) is ``confirming`` while a ``desk_open`` or ``tour_no_parts`` row exists,
so the ``pre_departure`` gate (the lifecycle job and the database guard) and the ``on_trip`` gate both refuse and name
the rows (:mod:`app.ops.travel_gates`).

**Reconfirmation** (PR-33 step 9, "T-7"): staff record on the case's Suppliers tab that the supplier reconfirmed a
confirmed booking (:func:`reconfirm`, ``reconfirmed_at`` / ``reconfirmed_by``, one audit row; a re-request clears it,
the bk-094 trigger). The ``on_trip`` gate needs every confirmed supplier booking of the travel window (service date
from the start to the end date, or no date) confirmed or reconfirmed on or after ``start_date -
supplier_reconfirm_days`` (Pricing > Policy, seeded 7; ops time zone) (:data:`UNRECONFIRMED_SQL`). A booking the
supplier confirmed within the window counts: the confirmation is as fresh as a reconfirmation.

**Readiness** (:func:`readiness`, ``GET /booking/trip-cases/{ref}/readiness``): the blockers, the bookings still to
reconfirm and from which day the reconfirmation counts, for the case page. The daily alert of open lines near travel
is :mod:`app.ops.open_lines_alert`. Writes run in the caller's transaction after the case lock (``ops.write``).
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import asyncpg

from app import audit
from app.auth.staff import Staff
from app.errors import Conflict, Invalid
from app.ops import item_bookings, lifecycle
from app.ops import supplier_bookings as bookings
from app.ops.travel_gates import RECONFIRM_DAYS, UNRECONFIRMED_ARRAY, blocker_text
from app.pricing import policy_values

LINE_KINDS = ("desk_open", "tour_no_parts")  # the kinds the supply state counts on top of its own items
BLOCKERS_SQL = """
SELECT kind, ref, label, service_date FROM booking.v_trip_case_supply_blockers
 WHERE trip_case_id = $1::uuid ORDER BY kind, ref
"""
UNRECONFIRMED_SQL = f"""
SELECT {UNRECONFIRMED_ARRAY} AS codes FROM booking.trip_cases tc WHERE tc.id = $1::uuid
"""  # noqa: S608 — constant fragment
# AA-1363: the itinerary item of a confirmed tour line of the case's confirmed hold that has no components (no
# departure): booking it is what makes the line ready (tour_no_parts).
TOUR_ITEMS_SQL = """
SELECT i.id::text AS id, l.line_ref, ql.service_date, i.title
  FROM booking.b2b_holds h
  JOIN booking.b2b_hold_lines l ON l.hold_id = h.id AND l.status = 'confirmed'
  JOIN booking.b2b_quote_lines ql ON ql.quote_id = h.quote_id AND ql.line_no = l.line_no
                                 AND ql.component_kind = 'trip_plan' AND ql.departure_id IS NULL
  JOIN booking.trip_case_versions v ON v.trip_case_id = h.trip_case_id AND v.is_approved AND v.deleted_at IS NULL
  JOIN booking.trip_case_version_itinerary i ON i.trip_case_version_id = v.id AND i.position = l.line_no
 WHERE h.trip_case_id = $1::uuid AND h.status = 'confirmed'
   AND NOT EXISTS (SELECT 1 FROM booking.b2b_quote_line_parts qp
                    WHERE qp.quote_id = ql.quote_id AND qp.line_no = ql.line_no)
 ORDER BY l.line_no
"""
RECONFIRM_SQL = """
UPDATE booking.supplier_bookings SET reconfirmed_at = now(), reconfirmed_by = $2, updated_by = $2
 WHERE id = $1::uuid
RETURNING reconfirmed_at
"""


async def blockers(conn: asyncpg.Connection, case_id: str) -> list[dict[str, Any]]:
    """What keeps the case from being ready, by kind then ref."""
    return [
        {**dict(r), "text": blocker_text(r["kind"], r["ref"]), "line": r["kind"] in LINE_KINDS}
        for r in await conn.fetch(BLOCKERS_SQL, case_id)
    ]


async def reconfirm_days(conn: asyncpg.Connection | asyncpg.Pool, on: date, *, staff: bool = False) -> int:
    """``supplier_reconfirm_days`` in force on ``on`` (a missing value: the job fails, a staff route answers 503)."""
    reader = policy_values.require_staff if staff else policy_values.require
    return (await reader(conn, on, RECONFIRM_DAYS)).integer(RECONFIRM_DAYS)


async def readiness(conn: asyncpg.Connection, ref: str) -> dict[str, Any]:
    """The case page's pre-travel block: the blockers, and the bookings still to reconfirm before ``on_trip``."""
    case = await conn.fetchrow(
        "SELECT tc.id::text AS id, tc.code, tc.status, tc.channel, tc.start_date, tc.end_date"
        " FROM booking.trip_cases tc WHERE tc.deleted_at IS NULL AND (tc.id::text = $1 OR tc.code = $1)",
        ref,
    )
    if case is None:
        return {}
    tz = await lifecycle.ops_timezone(conn)
    today = await lifecycle.ops_today(conn, tz)
    days = await reconfirm_days(conn, await policy_values.today_utc(conn), staff=True)
    found = await blockers(conn, case["id"])
    codes = list(await conn.fetchval(UNRECONFIRMED_SQL, case["id"], days, tz) or [])
    missing = [
        dict(r)
        for r in await conn.fetch(
            "SELECT id::text AS id, code FROM booking.supplier_bookings WHERE code = ANY($1::text[]) ORDER BY code",
            codes,
        )
    ]
    start = case["start_date"]
    return {
        "trip_case": {"id": case["id"], "code": case["code"], "status": case["status"]},
        "ready": not found,
        "blockers": found,
        "reconfirm": {
            "days": days,
            "from_date": start - timedelta(days=days) if start else None,
            "open": bool(start) and today >= start - timedelta(days=days),
            "missing": missing,
        },
        "today": today,
    }


async def reconfirm(conn: asyncpg.Connection, staff: Staff, booking_id: str) -> dict[str, Any]:
    """Record that the supplier reconfirmed a confirmed booking (``ops.write``); again later moves the time."""
    case, row = await bookings._lock_for_write(conn, booking_id)  # noqa: SLF001 — the module's own lock order
    bookings._ensure_open_or_departure(case)  # noqa: SLF001
    if row["status"] != "confirmed":
        raise Conflict(
            "not_confirmed",
            f"{row['code']} is {row['status']}: only a booking the supplier confirmed is reconfirmed",
            status=row["status"],
        )
    try:
        at = await conn.fetchval(RECONFIRM_SQL, row["id"], staff.cis_user_id)
    except asyncpg.CheckViolationError as exc:  # the bk-094 trigger is the last word
        raise Conflict("not_confirmed", str(exc).split("\n")[0]) from exc
    await audit.record(
        conn,
        actor_type="staff",
        actor_ref=staff.cis_user_id,
        action="supplier_booking.reconfirmed",
        entity_type="supplier_booking",
        entity_id=row["id"],
        before={"reconfirmed_at": row.get("reconfirmed_at")},
        after={"reconfirmed_at": at},
        entity_label=f"{row['trip_case_code']} {row['code']}" if row["trip_case_code"] else row["code"],
        summary=f"{row['supplier_name']} reconfirmed {row['code']}",
    )
    return await bookings.get_booking(conn, staff, row["id"])


async def tour_line_item(conn: asyncpg.Connection, case_id: str, item_id: str) -> Any:
    """The part-less tour line whose itinerary item is ``item_id`` (None when the item is not one)."""
    return next((r for r in await conn.fetch(TOUR_ITEMS_SQL, case_id) if r["id"] == str(item_id)), None)


async def create_for_tour_line(
    conn: asyncpg.Connection, staff: Staff, ref: str, data: dict[str, Any]
) -> dict[str, Any] | None:
    """Book a part-less tour line by hand: the booking names the line's itinerary item (``version_item_id``), so its
    confirmation makes the line ready. None when ``version_item_id`` is not such an item (the caller books it as a
    room / service item). One live booking per item (the database's partial unique index)."""
    case = await bookings.lock_case(conn, ref)
    line = await tour_line_item(conn, case["id"], str(data["version_item_id"]))
    if line is None:
        return None
    bookings._ensure_open(case)  # noqa: SLF001
    room, service = data.get("hotel_room_type_id"), data.get("service_id")
    if room and service:
        raise Invalid("one_supply_record", "a booking books a room type or a service, not both")
    await item_bookings.check_supply(conn, str(data["supplier_id"]), room, service)
    row = {k: data.get(k) for k in bookings.FACT_FIELDS}
    if (row["net_amount"] is None) != (row["net_currency"] is None):
        raise Invalid("net_pair", "net amount and currency go together")
    title = " ".join(str(line["title"] or "Tour").split())
    row.update(
        supplier_id=str(data["supplier_id"]),
        version_item_id=line["id"],
        item_description=((data.get("item_description") or "").strip() or f"{title} · whole tour")[:500],
        service_date=data.get("service_date") or line["service_date"],
        notes=(data.get("notes") or "").strip() or None,
    )
    try:
        new_id = await bookings._insert(conn, staff, case["id"], row)  # noqa: SLF001
    except asyncpg.CheckViolationError as exc:
        raise Conflict("invalid_supplier_booking", str(exc).split("\n")[0]) from exc
    if new_id is None:
        raise Conflict("booking_exists", "this tour line already has a live supplier booking")
    created = await bookings.get_booking(conn, staff, new_id)
    await audit.record(
        conn,
        actor_type="staff",
        actor_ref=staff.cis_user_id,
        action="supplier_booking.created",
        entity_type="supplier_booking",
        entity_id=new_id,
        after={"supplier_id": row["supplier_id"], "version_item_id": line["id"], "status": "pending"},
        entity_label=f"{case['code']} {created['code']}",
        summary=f"Added supplier booking {created['code']} ({created['supplier']['name']}) for tour line"
        f" {line['line_ref']}",
    )
    return created
