"""Supplier bookings and the supply track of a sold trip case (bk-026; AA-682 slice S1, S252 design §3.1, §4, §5).

A **supplier booking** books one supplier for one item of the case's approved version (a room type or a service), or
an extra item staff add by hand. Its life: ``pending`` (generated / added) → ``requested`` (asked the supplier) →
``confirmed`` (with the supplier's confirmation ref, optionally a voucher) or ``declined`` (one of the four desk
codes); ``pending`` / ``requested`` / ``confirmed`` → ``cancelled`` (with a reason); ``confirmed`` → ``requested`` (a
change, "re-request"). Edges live in ``booking.ops_transitions`` (the database refuses any other move, 409
``illegal_transition``). **Live** = pending, requested or confirmed: at most one live booking per version item (a
declined one can be replaced by a booking with another supplier, critic B3).

**Supply state** (``booking.v_trip_case_supply_state``): ``none``, ``confirming``, ``booked`` (badge D1; not a status).

**Case auto-advance** (design D2, :func:`advance_case` = :func:`app.ops.track.advance_case`): the first supplier
booking requested moves a ``confirmed`` case to ``supplier_confirming``; a ``supplier_confirming`` case with no live
booking left goes back to ``confirmed``; a B2C case with a sent invoice follows its invoice instead (bk-028). System
moves (empty actor, a status note naming the cause), checked again by the bk-026 / bk-028 guard. Staff never pick these
statuses (``app.trip_cases.service.change_status``: 409 ``status_system_managed``).

**B2B tie-in, one action both ways** (design D13, memo seams 4, 8, 10). Generating for a B2B case links each item held
``on_request`` to its hold line. Confirming such a booking accepts the line and declining declines it, through
``app.b2b.desk.answer_line`` in the same transaction (its UPDATE fires the bk-022 trigger: ``line.confirmed`` /
``line.declined`` in ``booking.outbox`` for the agency's ``/events``); both need ``b2b_desk.write`` as well. The desk
refuses to answer a line that has a live supplier booking (409 ``answer_from_suppliers_tab``). A line is answered once,
so a linked booking whose line is confirmed cannot be cancelled or re-requested by staff (409 ``b2b_line_answered``;
only the agency's cancel moves it), and a declined line is final (no replacement). One exception (B2B desk UX,
:mod:`app.b2b.auto_accept`): a line the system accepted on the supplier request's yes (no staff member on it) is not
answered by a person yet, so a pending / requested booking of it may still be cancelled (the line stays confirmed,
nothing new reaches the agency) and the booking's decline still declines it (the agency then gets ``line.declined``
after ``line.confirmed``). B2B cases take no uploaded voucher or
document (DM-6.8, ``app.ops.files``); their agency vouchers are generated (AA-1075, ``app.b2b.vouchers``).

**Case cancel cascade** (critic B2, B9, AA-1075 bk-14, :func:`on_case_cancelled`): when a case is cancelled (staff,
or the agency's ``POST /bookings/{id}/cancel``), its pending and requested bookings are cancelled in the same
transaction (a request not yet confirmed is withdrawn); confirmed ones stay (cancelling with a supplier is a
real-world act with fees) and one staff notification asks to cancel them with the supplier and record its fee
(:func:`record_cancel_fee`, ``supplier_cancel_fee``: the cost until the supplier's bill is approved). Reopening a
case is refused while it has a live booking (bk-026 guard; 409 ``live_supplier_bookings``).

Lock order (no deadlock with the B2B cancel, which locks the hold, then the case): hold, case, booking. Every write
runs in the caller's transaction with one audit row. Only an active supplier is requested (409 ``supplier_inactive``).
Permissions: ``ops.read`` / ``ops.write`` (admin, sales, contracting); net amounts only with ``pricing.read``.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import asyncpg

from app import audit
from app.auth.staff import Staff
from app.b2b import auto_accept, desk
from app.errors import Conflict, Forbidden, Invalid, NotFound
from app.notifications import service as notifications
from app.ops import component_bookings, item_bookings, request_answers, track
from app.ops import files as ops_files
from app.ops.item_bookings import from_item as _from_item
from app.ops.item_bookings import item_skip_reason as _item_skip_reason
from app.pricing import fx, policy_values

log = logging.getLogger(__name__)

STATUSES = ("pending", "requested", "confirmed", "declined", "cancelled")
LIVE = ("pending", "requested", "confirmed")
DECLINE_CODES = desk.DECLINE_CODES
# Cases whose supply may be booked: sold and not finished (pre-sale cases have no approved version to book from).
OPEN_CASE_STATUSES = frozenset(
    {"confirmed", "supplier_confirming", "invoice_sent", "payment_pending", "paid", "pre_departure", "on_trip"}
)
FACT_FIELDS = (
    "supplier_id",
    "hotel_room_type_id",
    "service_id",
    "item_description",
    "service_date",
    "nights",
    "pax",
    "net_amount",
    "net_currency",
)
# AA-1075 (bk-12): what an agency voucher prints; editable while the booking is live (the pick-up time often comes
# with the supplier's confirmation). Never traveller names (field help).
VOUCHER_FIELDS = ("service_time", "pickup_point", "dropoff_point", "voucher_note")
# AA-1153 (T11, bk-069): the hotel's own confirmation number the DMC passes on; editable like the voucher details.
LIVE_TEXT_FIELDS = (*VOUCHER_FIELDS, "hotel_confirmation_ref")
MAX_PAGE = 100
NOTIFY_CANCEL_TYPE = "supplier_booking.cancel_with_supplier"

BOOKING_COLUMNS = """
    sb.id::text AS id, sb.code, sb.trip_case_id::text AS trip_case_id, tc.code AS trip_case_code,
    tc.channel, tc.status AS trip_case_status, sb.version_item_id::text AS version_item_id, i.position AS item_position,
    sb.supplier_id::text AS supplier_id, s.code AS supplier_code, s.company_name AS supplier_name,
    sb.hotel_room_type_id::text AS hotel_room_type_id, sb.service_id::text AS service_id, sb.item_description,
    sb.service_date, sb.nights, sb.pax, sb.net_amount, sb.net_currency, sb.status, sb.reconfirmed_at,
    sb.requested_at, sb.requested_by, rq.name AS requested_by_name, sb.confirmed_at, sb.confirmed_by,
    cf.name AS confirmed_by_name, sb.confirmation_ref, sb.declined_at, sb.decline_code, sb.cancelled_at,
    sb.cancel_reason, sb.voucher_file_id::text AS voucher_file_id, sb.b2b_hold_id::text AS b2b_hold_id,
    sb.b2b_line_ref, l.status AS b2b_line_status, sb.notes, sb.created_by, sb.created_at, sb.updated_at,
    sb.departure_id::text AS departure_id, dp.start_date AS departure_start_date, sb.reconfirmed_by,
    sb.supplier_order_id::text AS supplier_order_id, so.code AS supplier_order_code, so.status AS supplier_order_status,
    sb.fx_rate_per_usd, sb.fx_as_of, sb.service_time, sb.pickup_point, sb.dropoff_point, sb.voucher_note,
    sb.supplier_cancel_fee, sb.supplier_cancel_fee_currency, sb.quote_part_id::text AS quote_part_id, sb.quantity,
    qp.day_no AS tour_day, s.status AS supplier_status, sb.hotel_confirmation_ref
"""
# S309 UAT (root ADR 0025 "one WHERE"): the open-case rows the summary tile counts and its list (open_case) shows.
OPEN_CASE_SQL = "tc.status NOT IN ('cancelled', 'completed') AND tc.deleted_at IS NULL"

BOOKING_FROM = """
FROM booking.supplier_bookings sb
LEFT JOIN booking.trip_cases tc ON tc.id = sb.trip_case_id
LEFT JOIN booking.departures dp ON dp.id = sb.departure_id
LEFT JOIN booking.supplier_orders so ON so.id = sb.supplier_order_id
JOIN booking.suppliers s ON s.id = sb.supplier_id
LEFT JOIN booking.trip_case_version_itinerary i ON i.id = sb.version_item_id
LEFT JOIN booking.b2b_quote_line_parts qp ON qp.id = sb.quote_part_id
LEFT JOIN booking.b2b_hold_lines l ON l.hold_id = sb.b2b_hold_id AND l.line_ref = sb.b2b_line_ref
LEFT JOIN booking.staff_users rq ON rq.cis_user_id = sb.requested_by
LEFT JOIN booking.staff_users cf ON cf.cis_user_id = sb.confirmed_by
"""
SUPPLY_SQL = """
SELECT items_to_book, items_booked, live, confirmed, waiting, declined, state
FROM booking.v_trip_case_supply_state WHERE trip_case_id = $1::uuid
"""
# Supply items of the approved version: what a booking would copy, with the supplier, the cost rows and, for a B2B
# case, the hold line of the same position.
ITEMS_SQL = f"""
SELECT i.id::text AS id, i.position, i.title, i.day_from, i.day_to,
       i.hotel_room_type_id::text AS hotel_room_type_id, i.service_id::text AS service_id,
       {item_bookings.RATE_SUPPLIER_SQL} AS supplier_id,
       CASE WHEN rt.id IS NOT NULL THEN h.name || ' · ' || rt.name ELSE sv.title END AS supply_label,
       (SELECT array_agg(c.net_amount ORDER BY c.created_at, c.id) FROM booking.version_item_costs c
         WHERE c.version_item_id = i.id) AS net_amounts,
       (SELECT array_agg(DISTINCT c.net_currency) FROM booking.version_item_costs c
         WHERE c.version_item_id = i.id) AS net_currencies,
       hl.hold_id::text AS b2b_hold_id, hl.line_ref AS b2b_line_ref, hl.held_as AS b2b_held_as,
       hl.status AS b2b_line_status,
       (SELECT b.code FROM booking.supplier_bookings b WHERE b.version_item_id = i.id
         AND b.status IN ('pending', 'requested', 'confirmed')) AS live_booking,
       EXISTS (SELECT 1 FROM booking.supplier_bookings b WHERE b.version_item_id = i.id
         AND b.status = 'declined' AND b.b2b_hold_id IS NOT NULL) AS b2b_declined
FROM booking.trip_case_versions v
JOIN booking.trip_case_version_itinerary i ON i.trip_case_version_id = v.id
LEFT JOIN booking.hotel_room_types rt ON rt.id = i.hotel_room_type_id
LEFT JOIN booking.hotels h ON h.id = rt.hotel_id
LEFT JOIN booking.services sv ON sv.id = i.service_id
LEFT JOIN booking.b2b_holds bh ON bh.trip_case_id = v.trip_case_id
LEFT JOIN booking.b2b_hold_lines hl ON hl.hold_id = bh.id AND hl.line_no = i.position
WHERE v.trip_case_id = $1::uuid AND v.is_approved AND v.deleted_at IS NULL
  AND (i.hotel_room_type_id IS NOT NULL OR i.service_id IS NOT NULL)
ORDER BY i.position
"""  # noqa: S608 — constants only


# ── Helpers ──────────────────────────────────────────────────────────────────


def _now() -> datetime:
    return datetime.now(UTC)


def _uuid(value: Any) -> str | None:
    try:
        return str(uuid.UUID(str(value)))
    except ValueError:
        return None


def _case_filter(ref: str) -> tuple[str, str]:
    ident = _uuid(ref)
    if ident:
        return "tc.id = $1::uuid", ident
    return "tc.code = $1", ref.strip().upper()


async def lock_case(conn: asyncpg.Connection, ref: str) -> Any:
    """The trip case row, locked (every supplier-booking write of a case runs one after the other)."""
    where, arg = _case_filter(ref)
    row = await conn.fetchrow(
        "SELECT tc.id::text AS id, tc.code, tc.status, tc.channel, tc.start_date, tc.pax FROM booking.trip_cases tc"  # noqa: S608
        f" WHERE {where} AND tc.deleted_at IS NULL FOR UPDATE",
        arg,
    )
    if row is None:
        raise NotFound("trip_case_not_found", f"trip case {ref} not found")
    return row


async def _read_case(conn: asyncpg.Connection, ref: str) -> Any:
    where, arg = _case_filter(ref)
    row = await conn.fetchrow(
        f"SELECT tc.id::text AS id, tc.code, tc.status, tc.channel FROM booking.trip_cases tc WHERE {where}"  # noqa: S608
        " AND tc.deleted_at IS NULL",
        arg,
    )
    if row is None:
        raise NotFound("trip_case_not_found", f"trip case {ref} not found")
    return row


def booking_out(
    row: Any, staff: Staff, files: list[dict] | None = None, answer: dict[str, Any] | None = None
) -> dict[str, Any]:
    out = dict(row)
    # AA-1403: a live booking not confirmed yet with no net is left out of "Create orders" (no PO line) and of the
    # supplier bill check: the Suppliers tab flags it (a tour whose DMC confirmed one net for several items, or none).
    out["net_missing"] = out["status"] in ("pending", "requested") and out["net_amount"] is None
    # AA-1403: the supplier request answer behind the booking (ref to prefill on confirm, where the net came from).
    out["request_answer"] = dict(answer) if answer else None
    if not staff.can("pricing.read"):
        if out["request_answer"]:
            out["request_answer"]["net_amount"] = None
            out["request_answer"]["net_currency"] = None
        out["net_amount"] = None
        out["net_currency"] = None
        out["fx_rate_per_usd"] = None
        out["fx_as_of"] = None
        out["supplier_cancel_fee"] = None
        out["supplier_cancel_fee_currency"] = None
    if out.get("service_time") is not None:
        out["service_time"] = out["service_time"].strftime("%H:%M")
    case_id, case_code, case_status = out.pop("trip_case_id"), out.pop("trip_case_code"), out.pop("trip_case_status")
    out["trip_case"] = {"id": case_id, "code": case_code, "status": case_status} if case_id else None
    departure_id, departure_start = out.pop("departure_id", None), out.pop("departure_start_date", None)
    # AA-1074 (bk-045): a departure-level booking orders a shared cost of the whole departure (no trip case).
    out["departure"] = {"id": departure_id, "start_date": departure_start} if departure_id else None
    order_id, order_code, order_status = (
        out.pop("supplier_order_id", None),
        out.pop("supplier_order_code", None),
        out.pop("supplier_order_status", None),
    )
    out["supplier_order"] = {"id": order_id, "code": order_code, "status": order_status} if order_id else None
    out["supplier"] = {"id": out.pop("supplier_id"), "code": out.pop("supplier_code"), "name": out.pop("supplier_name")}
    out["requested_by"] = (
        {"id": out["requested_by"], "name": out.pop("requested_by_name")}
        if out["requested_by"]
        else out.pop("requested_by_name")
    )
    out["confirmed_by"] = (
        {"id": out["confirmed_by"], "name": out.pop("confirmed_by_name")}
        if out["confirmed_by"]
        else out.pop("confirmed_by_name")
    )
    hold, line_ref, line_status = out.pop("b2b_hold_id"), out.pop("b2b_line_ref"), out.pop("b2b_line_status")
    out["b2b_line"] = {"hold_id": hold, "line_ref": line_ref, "status": line_status} if hold else None
    out["live"] = out["status"] in LIVE
    out["files"] = files or []
    return out


async def _get(conn: asyncpg.Connection, booking_id: str, *, lock: bool = False) -> Any:
    ident = _uuid(booking_id)
    if ident is None:
        raise NotFound("supplier_booking_not_found", f"supplier booking {booking_id} not found")
    row = await conn.fetchrow(
        f"SELECT {BOOKING_COLUMNS} {BOOKING_FROM} WHERE sb.id = $1::uuid"  # noqa: S608 — constants only
        + (" FOR UPDATE OF sb" if lock else ""),
        ident,
    )
    if row is None:
        raise NotFound("supplier_booking_not_found", f"supplier booking {booking_id} not found")
    return row


async def _one_out(conn: asyncpg.Connection, staff: Staff, booking_id: str) -> dict[str, Any]:
    row = await _get(conn, booking_id)
    attached = await ops_files.files_of(conn, "supplier_booking", [row["id"]])
    answers = await request_answers.for_bookings(conn, [row["id"]])
    return booking_out(row, staff, attached.get(row["id"]), answers.get(row["id"]))


async def supply_state(conn: asyncpg.Connection, case_id: str) -> dict[str, Any]:
    row = await conn.fetchrow(SUPPLY_SQL, case_id)
    if row is None:
        return {
            "state": "none",
            "items_to_book": 0,
            "items_booked": 0,
            "live": 0,
            "confirmed": 0,
            "waiting": 0,
            "declined": 0,
        }
    return dict(row)


def _label(case_code: str | None, code: str) -> str:
    return f"{case_code} {code}" if case_code else f"Departure {code}"


async def _audit(
    conn: asyncpg.Connection,
    staff: Staff,
    action: str,
    row: Any,
    summary: str,
    *,
    before: Any = None,
    after: Any = None,
) -> None:
    await audit.record(
        conn,
        actor_type="staff",
        actor_ref=staff.cis_user_id,
        action=action,
        entity_type="supplier_booking",
        entity_id=row["id"],
        before=before,
        after=after,
        entity_label=_label(row["trip_case_code"], row["code"]),
        summary=summary,
    )


def _ensure_open(case: Any) -> None:
    if case["status"] not in OPEN_CASE_STATUSES:
        raise Conflict(
            "case_not_bookable",
            f"trip case {case['code']} is {case['status']}: supplier bookings are made for a confirmed trip only",
        )


# ── Case auto-advance (design D2) ────────────────────────────────────────────


async def advance_case(conn: asyncpg.Connection, case: Any, *, cause: str) -> str | None:
    """Move a locked case along the supply track (and, bk-028, the money track) when the facts say so; returns the new
    status or None. One function for both tracks: :func:`app.ops.track.advance_case`."""
    return await track.advance_case(conn, case, cause=cause)


# ── Reads ────────────────────────────────────────────────────────────────────


async def list_for_case(conn: asyncpg.Connection, staff: Staff, ref: str) -> dict[str, Any]:
    """The case's supplier bookings (live first), its supply state and the supply items still without a live booking."""
    case = await _read_case(conn, ref)
    rows = await conn.fetch(
        f"SELECT {BOOKING_COLUMNS} {BOOKING_FROM} WHERE sb.trip_case_id = $1::uuid"  # noqa: S608 — constants only
        " ORDER BY (sb.status IN ('pending', 'requested', 'confirmed')) DESC, i.position NULLS LAST, sb.created_at",
        case["id"],
    )
    attached = await ops_files.files_of(conn, "supplier_booking", [r["id"] for r in rows])
    answers = await request_answers.for_bookings(conn, [r["id"] for r in rows])
    items = await conn.fetch(ITEMS_SQL, case["id"])
    to_book = [
        {
            "version_item_id": i["id"],
            "position": i["position"],
            "title": i["title"],
            "supply_label": i["supply_label"],
            "b2b_line_status": i["b2b_line_status"],
            "bookable": _item_skip_reason(case, i) is None,
            "skip_reason": _item_skip_reason(case, i),
        }
        for i in items
        if i["live_booking"] is None
    ]
    return {
        "trip_case": {"id": case["id"], "code": case["code"], "status": case["status"], "channel": case["channel"]},
        "supply": await supply_state(conn, case["id"]),
        "items": [booking_out(r, staff, attached.get(r["id"]), answers.get(r["id"])) for r in rows],
        "unbooked_items": to_book + await component_bookings.unbooked(conn, case),
        "documents_allowed": case["channel"] != "b2b",
    }


async def get_booking(conn: asyncpg.Connection, staff: Staff, booking_id: str) -> dict[str, Any]:
    return await _one_out(conn, staff, booking_id)


async def list_bookings(
    conn: asyncpg.Connection,
    staff: Staff,
    *,
    supplier_id: str | None = None,
    status: str | None = None,
    start: date | None = None,
    end: date | None = None,
    open_case: bool = False,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """Bookings across cases: the supplier Bookings tab (``supplier_id``), the ops queue (``status``); ``open_case``:
    the summary's rows only (:data:`OPEN_CASE_SQL`)."""
    if status is not None and status not in (*STATUSES, "live"):
        raise Invalid("unknown_status", f"status must be one of {', '.join((*STATUSES, 'live'))}")
    if not 1 <= limit <= MAX_PAGE or offset < 0:
        raise Invalid("invalid_page", f"limit is 1..{MAX_PAGE} and offset >= 0")
    supplier = None
    if supplier_id:
        supplier = await conn.fetchval(
            "SELECT id::text FROM booking.suppliers WHERE id::text = $1 OR code = upper($1)", supplier_id.strip()
        )
        if supplier is None:
            raise NotFound("supplier_not_found", f"supplier {supplier_id} not found")
    where = (
        "($1::uuid IS NULL OR sb.supplier_id = $1::uuid)"
        " AND ($2::text IS NULL OR sb.status = $2"
        " OR ($2 = 'live' AND sb.status IN ('pending', 'requested', 'confirmed')))"
        " AND ($3::date IS NULL OR sb.service_date >= $3) AND ($4::date IS NULL OR sb.service_date <= $4)"
    ) + (f" AND {OPEN_CASE_SQL}" if open_case else "")
    total = await conn.fetchval(f"SELECT count(*) {BOOKING_FROM} WHERE {where}", supplier, status, start, end)  # noqa: S608
    rows = await conn.fetch(
        f"SELECT {BOOKING_COLUMNS} {BOOKING_FROM} WHERE {where}"  # noqa: S608 — constants only
        " ORDER BY sb.service_date NULLS LAST, sb.created_at, sb.id LIMIT $5 OFFSET $6",
        supplier,
        status,
        start,
        end,
        limit,
        offset,
    )
    answers = await request_answers.for_bookings(conn, [r["id"] for r in rows])
    return {
        "items": [booking_out(r, staff, answer=answers.get(r["id"])) for r in rows],
        "total": int(total or 0),
        "limit": limit,
        "offset": offset,
    }


async def summary(conn: asyncpg.Connection) -> dict[str, Any]:
    """Dashboard tile "Supplier answers pending": requested bookings, those waiting longer than
    ``supplier_answer_days``, and pending ones not yet requested, of open cases (``list_bookings(open_case=True)``)."""
    on = await policy_values.today_utc(conn)
    days = (await policy_values.require_staff(conn, on, "supplier_answer_days")).integer("supplier_answer_days")
    row = await conn.fetchrow(
        "SELECT count(*) FILTER (WHERE sb.status = 'requested')::int AS requested,"  # noqa: S608 — constants only
        " count(*) FILTER (WHERE sb.status = 'requested' AND sb.requested_at < now() - make_interval(days => $1))::int"
        " AS overdue, count(*) FILTER (WHERE sb.status = 'pending')::int AS pending"
        " FROM booking.supplier_bookings sb JOIN booking.trip_cases tc ON tc.id = sb.trip_case_id"
        f" WHERE {OPEN_CASE_SQL}",
        days,
    )
    return {**dict(row), "answer_days": days}


# ── Generate and add ─────────────────────────────────────────────────────────


INSERT_SQL = """
INSERT INTO booking.supplier_bookings (trip_case_id, version_item_id, supplier_id, hotel_room_type_id, service_id,
    item_description, service_date, nights, pax, net_amount, net_currency, b2b_hold_id, b2b_line_ref, notes,
    created_by, updated_by)
VALUES ($1::uuid, $2::uuid, $3::uuid, $4::uuid, $5::uuid, $6, $7, $8, $9, $10, $11, $12::uuid, $13, $14, $15, $15)
ON CONFLICT (version_item_id) WHERE status IN ('pending', 'requested', 'confirmed') AND version_item_id IS NOT NULL
DO NOTHING
RETURNING id::text
"""


async def _insert(conn: asyncpg.Connection, staff: Staff, case_id: str, data: dict[str, Any]) -> str | None:
    return await conn.fetchval(
        INSERT_SQL,
        case_id,
        data.get("version_item_id"),
        data["supplier_id"],
        data.get("hotel_room_type_id"),
        data.get("service_id"),
        data["item_description"],
        data.get("service_date"),
        data.get("nights"),
        data.get("pax"),
        data.get("net_amount"),
        data.get("net_currency"),
        data.get("b2b_hold_id"),
        data.get("b2b_line_ref"),
        data.get("notes"),
        staff.cis_user_id,
    )


async def generate(conn: asyncpg.Connection, staff: Staff, ref: str) -> dict[str, Any]:
    """One pending booking per supply item of the approved version that has no live booking (idempotent: a second
    call creates nothing; two concurrent calls are serialised by the case lock and the live-per-item index)."""
    case = await lock_case(conn, ref)
    _ensure_open(case)
    if not await conn.fetchval(
        "SELECT 1 FROM booking.trip_case_versions WHERE trip_case_id = $1::uuid AND is_approved AND deleted_at IS NULL",
        case["id"],
    ):
        raise Conflict("no_approved_version", f"trip case {case['code']} has no approved version")
    items = await conn.fetch(ITEMS_SQL, case["id"])
    planned = [_from_item(case, i) for i in items if _item_skip_reason(case, i) is None]
    created = [new_id for data in planned if (new_id := await _insert(conn, staff, case["id"], data))]
    created += await component_bookings.generate(conn, staff, case["id"])  # AA-1149: one per sold tour component
    if created:
        await audit.record(
            conn,
            actor_type="staff",
            actor_ref=staff.cis_user_id,
            action="supplier_booking.generated",
            entity_type="trip_case",
            entity_id=case["id"],
            after={"created": len(created), "supplier_booking_ids": created},
            entity_label=case["code"],
            summary=f"Generated {len(created)} supplier booking(s) from the approved version",
        )
    out = await list_for_case(conn, staff, case["id"])
    return {**out, "created": len(created)}


async def create(conn: asyncpg.Connection, staff: Staff, ref: str, data: dict[str, Any]) -> dict[str, Any]:
    """Add a booking by hand: an extra item (no ``version_item_id``) or the replacement of a declined one."""
    case = await lock_case(conn, ref)
    _ensure_open(case)
    supplier = _uuid(data.get("supplier_id"))
    if supplier is None:
        raise Invalid("supplier_required", "choose the supplier")
    room, service = data.get("hotel_room_type_id"), data.get("service_id")
    if room and service:
        raise Invalid("one_supply_record", "a booking books a room type or a service, not both")
    await item_bookings.check_supply(conn, supplier, room, service)
    row: dict[str, Any] = {k: data.get(k) for k in FACT_FIELDS}
    row["supplier_id"] = supplier
    row["notes"] = (data.get("notes") or "").strip() or None
    if (row["net_amount"] is None) != (row["net_currency"] is None):
        raise Invalid("net_pair", "net amount and currency go together")
    item_id = data.get("version_item_id")
    if item_id:
        item = next((i for i in await conn.fetch(ITEMS_SQL, case["id"]) if i["id"] == str(item_id)), None)
        if item is None:
            raise Invalid("item_not_bookable", "the item is not a room or service of the approved version")
        if item["live_booking"] is not None:
            raise Conflict("booking_exists", f"item {item['position']} already has {item['live_booking']}")
        if case["channel"] == "b2b" and (item["b2b_line_status"] in ("declined", "cancelled") or item["b2b_declined"]):
            raise Conflict("b2b_line_answered", "the agency was told this line is declined or cancelled; it is final")
        base = _from_item(case, item) if item["supplier_id"] else {}
        row = {**base, **{k: v for k, v in row.items() if v is not None}, "supplier_id": supplier}
        row["version_item_id"] = item["id"]
        if case["channel"] == "b2b" and item["b2b_held_as"] == "on_request":
            row["b2b_hold_id"], row["b2b_line_ref"] = item["b2b_hold_id"], item["b2b_line_ref"]
    description = (row.get("item_description") or "").strip()
    if not description:
        raise Invalid("description_required", "say what is booked")
    row["item_description"] = description[:500]
    try:
        new_id = await _insert(conn, staff, case["id"], row)
    except asyncpg.CheckViolationError as exc:
        raise Conflict("invalid_supplier_booking", str(exc).split("\n")[0]) from exc
    if new_id is None:  # a concurrent booking of the same item won
        raise Conflict("booking_exists", "this item already has a live supplier booking")
    created = await _get(conn, new_id)
    await _audit(
        conn,
        staff,
        "supplier_booking.created",
        created,
        f"Added supplier booking {created['code']} ({created['supplier_name']})",
        after={"supplier_id": supplier, "version_item_id": row.get("version_item_id"), "status": "pending"},
    )
    return await _one_out(conn, staff, new_id)


async def create_part(conn: asyncpg.Connection, staff: Staff, ref: str, data: dict[str, Any]) -> dict[str, Any]:
    """AA-1149: book a sold tour component by hand (``quote_part_id``; a replacement or another supplier)."""
    case = await lock_case(conn, ref)
    _ensure_open(case)
    new_id = await component_bookings.create_for_part(conn, staff, case, data, check_supply=item_bookings.check_supply)
    created = await _get(conn, new_id)
    summary = f"Added supplier booking {created['code']} ({created['supplier_name']}) for a tour component"
    after = {"supplier_id": created["supplier_id"], "quote_part_id": data["quote_part_id"], "status": "pending"}
    await _audit(conn, staff, "supplier_booking.created", created, summary, after=after)
    return await _one_out(conn, staff, new_id)


async def waive_part(conn: asyncpg.Connection, staff: Staff, ref: str, part_id: str, reason: str) -> dict[str, Any]:
    """AA-1149: close a sold tour component that needs no supplier booking (reason 20..500 characters)."""
    case = await lock_case(conn, ref)
    _ensure_open(case)
    await component_bookings.waive(conn, staff, case, part_id, reason=reason)
    return await list_for_case(conn, staff, case["id"])


# ── Transitions ──────────────────────────────────────────────────────────────


async def _lock_for_write(conn: asyncpg.Connection, booking_id: str) -> tuple[Any, Any]:
    """Lock order: the B2B hold (if linked), the case, the booking. Returns (case, booking). A departure-level booking
    (AA-1074, bk-045) has no case: its departure row is locked instead and the case is None."""
    first = await _get(conn, booking_id)
    if first["b2b_hold_id"]:
        await conn.execute("SELECT 1 FROM booking.b2b_holds WHERE id = $1::uuid FOR UPDATE", first["b2b_hold_id"])
    if first["trip_case_id"] is None:
        await conn.execute("SELECT 1 FROM booking.departures WHERE id = $1::uuid FOR UPDATE", first["departure_id"])
        case = None
    else:
        case = await lock_case(conn, first["trip_case_id"])
    row = await _get(conn, first["id"], lock=True)
    return case, row


def _ensure_open_or_departure(case: Any) -> None:
    if case is not None:
        _ensure_open(case)


async def _advance(conn: asyncpg.Connection, case: Any, *, cause: str) -> None:
    """The case auto-advance; a departure-level booking moves no case."""
    if case is not None:
        await advance_case(conn, case, cause=cause)


async def _set_status(conn: asyncpg.Connection, staff: Staff, row: Any, target: str, extra: dict[str, Any]) -> None:
    sets = ["status = $2", "updated_by = $3"] + [f"{col} = ${i + 4}" for i, col in enumerate(extra)]
    try:
        await conn.execute(
            f"UPDATE booking.supplier_bookings SET {', '.join(sets)} WHERE id = $1::uuid",  # noqa: S608 — fixed names
            row["id"],
            target,
            staff.cis_user_id,
            *extra.values(),
        )
    except asyncpg.CheckViolationError as exc:  # the edge table / guard is the last word
        raise Conflict("illegal_transition", str(exc).split("\n")[0], status=row["status"]) from exc


def _need(staff: Staff, permission: str) -> None:
    if not staff.can(permission):
        raise Forbidden("forbidden", f"this action needs {permission}")


def _b2b_linked(row: Any) -> bool:
    return bool(row["b2b_hold_id"])


async def update(conn: asyncpg.Connection, staff: Staff, booking_id: str, changes: dict[str, Any]) -> dict[str, Any]:
    """Edit the facts while pending / requested (supplier, room type or service, description, date, nights, pax, net),
    and the notes at any time."""
    case, row = await _lock_for_write(conn, booking_id)
    facts = {k: v for k, v in changes.items() if k in FACT_FIELDS}
    if "notes" in changes:
        facts["notes"] = (changes["notes"] or "").strip() or None
    for key in LIVE_TEXT_FIELDS:
        if key in changes:
            value = changes[key]
            facts[key] = (value or "").strip() or None if key != "service_time" else value
    changed = {
        k: v
        for k, v in facts.items()
        if (str(row[k]) if row[k] is not None else None) != (str(v) if v is not None else None)
    }
    if any(k in FACT_FIELDS for k in changed) and row["status"] not in ("pending", "requested"):
        raise Conflict("supplier_booking_locked", f"{row['code']} is {row['status']}: only its notes change")
    if any(k in LIVE_TEXT_FIELDS for k in changed) and row["status"] not in LIVE:
        raise Conflict("supplier_booking_locked", f"{row['code']} is {row['status']}: its voucher details are final")
    if "item_description" in changed and not (changed["item_description"] or "").strip():
        raise Invalid("description_required", "say what is booked")
    if not changed:
        return {**await _one_out(conn, staff, row["id"]), "changed": []}
    supplier = str(changed.get("supplier_id", row["supplier_id"]))
    room = changed.get("hotel_room_type_id", row["hotel_room_type_id"])
    service = changed.get("service_id", row["service_id"])
    if room and service:
        raise Invalid("one_supply_record", "a booking books a room type or a service, not both")
    if {"supplier_id", "hotel_room_type_id", "service_id"} & set(changed):
        await item_bookings.check_supply(conn, supplier, str(room) if room else None, str(service) if service else None)
    net = changed.get("net_amount", row["net_amount"])
    currency = changed.get("net_currency", row["net_currency"])
    if (net is None) != (currency is None):
        raise Invalid("net_pair", "net amount and currency go together")
    casts = {"supplier_id": "::uuid", "hotel_room_type_id": "::uuid", "service_id": "::uuid"}
    sets = ", ".join(f"{col} = ${i + 3}{casts.get(col, '')}" for i, col in enumerate(changed))
    try:
        await conn.execute(
            f"UPDATE booking.supplier_bookings SET {sets}, updated_by = $2 WHERE id = $1::uuid",  # noqa: S608
            row["id"],
            staff.cis_user_id,
            *[str(v) if k in casts and v is not None else v for k, v in changed.items()],
        )
    except asyncpg.CheckViolationError as exc:
        raise Conflict("invalid_supplier_booking", str(exc).split("\n")[0]) from exc
    await _audit(
        conn,
        staff,
        "supplier_booking.updated",
        row,
        f"Edited {row['code']}: {', '.join(sorted(changed))}",
        before={k: row[k] for k in changed},
        after=changed,
    )
    return {**await _one_out(conn, staff, row["id"]), "changed": sorted(changed)}


async def request(conn: asyncpg.Connection, staff: Staff, booking_id: str) -> dict[str, Any]:
    """pending → requested (staff asked the supplier). The first request moves the case to supplier_confirming."""
    case, row = await _lock_for_write(conn, booking_id)
    if row["status"] == "requested":
        return await _one_out(conn, staff, row["id"])  # the same request again
    _ensure_open_or_departure(case)
    item_bookings.require_active_supplier(row)
    await _set_status(conn, staff, row, "requested", {"requested_at": _now(), "requested_by": staff.cis_user_id})
    await _audit(
        conn,
        staff,
        "supplier_booking.requested",
        row,
        f"Requested {row['code']} from {row['supplier_name']}",
        before={"status": row["status"]},
        after={"status": "requested"},
    )
    await _advance(conn, case, cause=f"supplier booking {row['code']} requested")
    return await _one_out(conn, staff, row["id"])


async def confirm(
    conn: asyncpg.Connection,
    staff: Staff,
    booking_id: str,
    *,
    confirmation_ref: str,
    voucher_file_id: str | None = None,
    hotel_confirmation_ref: str | None = None,
) -> dict[str, Any]:
    """requested → confirmed with the supplier's ref (and a voucher of this booking, B2C only). A booking of an
    on-request B2B line accepts the line in the same transaction (``line.confirmed``). AA-1403: the Suppliers tab
    prefills the ref from the supplier request's answer (:mod:`app.ops.request_answers`); the audit row says whether
    the ref was kept (``ref_source = supplier_request``) or typed, and names the request. Always a person's click:
    never confirmed from the request's answer, on PO send or by the system."""
    ref = (confirmation_ref or "").strip()
    if not ref or len(ref) > 100:
        raise Invalid("confirmation_ref_required", "enter the supplier's confirmation ref (1-100 characters)")
    case, row = await _lock_for_write(conn, booking_id)
    if (
        row["status"] == "confirmed"
        and row["confirmation_ref"] == ref
        and voucher_file_id in (None, row["voucher_file_id"])
    ):
        return await _one_out(conn, staff, row["id"])  # the same answer again
    if _b2b_linked(row):
        _need(staff, "b2b_desk.write")
    if voucher_file_id is not None:
        if case is None or case["channel"] == "b2b":
            raise Invalid("document_not_allowed_b2b", "a B2B trip keeps the confirmation ref only, no voucher")
        if _uuid(voucher_file_id) is None:
            raise Invalid("invalid_voucher", "voucher_file_id is not a file id")
    if row["status"] != "requested":
        raise Conflict(
            "illegal_transition",
            f"{row['code']} is {row['status']}; only a requested booking is confirmed",
            status=row["status"],
        )
    now = _now()
    extra: dict[str, Any] = {"confirmation_ref": ref, "confirmed_at": now, "confirmed_by": staff.cis_user_id}
    extra.update(item_bookings.hotel_ref(row, hotel_confirmation_ref))  # AA-1153 (T11)
    # AA-1074 (bk-045, bk-10): the plain approved FX rate of the net currency on the confirm day (None without one).
    extra.update(await fx.snapshot(conn, row["net_currency"], now.date()))
    if voucher_file_id is not None:
        extra["voucher_file_id"] = voucher_file_id
    answer = (await request_answers.for_bookings(conn, [row["id"]])).get(row["id"])
    await _set_status(conn, staff, row, "confirmed", extra)
    if _b2b_linked(row):
        await desk.answer_line(
            conn, staff, row["b2b_hold_id"], row["b2b_line_ref"], accept=True, via_supplier_booking=True
        )
    await _audit(
        conn,
        staff,
        "supplier_booking.confirmed",
        row,
        f"{row['supplier_name']} confirmed {row['code']} (ref {ref})"
        + (" · B2B line accepted" if _b2b_linked(row) else ""),
        before={"status": row["status"]},
        after={
            "status": "confirmed",
            "confirmation_ref": ref,
            "voucher_file_id": voucher_file_id,
            "ref_source": request_answers.ref_source(ref, answer),
            "supplier_request_code": answer["code"] if answer else None,
        },
    )
    await _advance(conn, case, cause=f"supplier booking {row['code']} confirmed")
    return await _one_out(conn, staff, row["id"])


async def decline(conn: asyncpg.Connection, staff: Staff, booking_id: str, *, decline_code: str) -> dict[str, Any]:
    """requested → declined with a desk code. A booking of an on-request B2B line declines the line in the same
    transaction (``line.declined``; final: no replacement on a B2B case)."""
    if decline_code not in desk.NEW_DECLINE_CODES:  # AA-1355: never minimum_not_met (any party runs)
        raise Invalid("invalid_decline_code", f"decline_code must be one of {', '.join(desk.NEW_DECLINE_CODES)}")
    case, row = await _lock_for_write(conn, booking_id)
    if row["status"] == "declined" and row["decline_code"] == decline_code:
        return await _one_out(conn, staff, row["id"])
    if _b2b_linked(row):
        _need(staff, "b2b_desk.write")
    if row["status"] != "requested":
        raise Conflict(
            "illegal_transition",
            f"{row['code']} is {row['status']}; only a requested booking is declined",
            status=row["status"],
        )
    await _set_status(conn, staff, row, "declined", {"decline_code": decline_code, "declined_at": _now()})
    if _b2b_linked(row):
        await desk.answer_line(
            conn,
            staff,
            row["b2b_hold_id"],
            row["b2b_line_ref"],
            accept=False,
            decline_code=decline_code,
            via_supplier_booking=True,
        )
    await _audit(
        conn,
        staff,
        "supplier_booking.declined",
        row,
        f"{row['supplier_name']} declined {row['code']} ({decline_code})"
        + (" · B2B line declined" if _b2b_linked(row) else ""),
        before={"status": row["status"]},
        after={"status": "declined", "decline_code": decline_code},
    )
    await _advance(conn, case, cause=f"supplier booking {row['code']} declined")
    return await _one_out(conn, staff, row["id"])


def _check_fee(fee: Decimal | None, currency: str | None) -> None:
    if (fee is None) != (currency is None):
        raise Invalid("fee_pair", "the supplier's cancellation fee and its currency go together")
    if fee is not None and fee < 0:
        raise Invalid("invalid_fee", "the cancellation fee cannot be negative")


async def record_cancel_fee(
    conn: asyncpg.Connection, staff: Staff, booking_id: str, *, fee: Decimal | None, currency: str | None
) -> dict[str, Any]:
    """AA-1075 (bk-14): the supplier answered a cancel with its fee (or none: clear it). Only on a cancelled booking;
    the profit views count it as the booking's cost until a bill of it is approved. Needs ``pricing.read`` too (a
    net amount)."""
    _need(staff, "pricing.read")
    _check_fee(fee, currency)
    _case, row = await _lock_for_write(conn, booking_id)
    if row["status"] != "cancelled":
        raise Conflict(
            "not_cancelled", f"{row['code']} is {row['status']}; a cancellation fee needs a cancelled booking"
        )
    await conn.execute(
        "UPDATE booking.supplier_bookings SET supplier_cancel_fee = $2, supplier_cancel_fee_currency = $3,"
        " updated_by = $4 WHERE id = $1::uuid",
        row["id"],
        fee,
        currency,
        staff.cis_user_id,
    )
    await _audit(
        conn,
        staff,
        "supplier_booking.cancel_fee_recorded",
        row,
        f"{row['supplier_name']} charges {fee} {currency} for cancelling {row['code']}"
        if fee is not None
        else f"No cancellation fee on {row['code']}",
        before={"supplier_cancel_fee": row["supplier_cancel_fee"], "currency": row["supplier_cancel_fee_currency"]},
        after={"supplier_cancel_fee": fee, "currency": currency},
    )
    return await _one_out(conn, staff, row["id"])


async def cancel(
    conn: asyncpg.Connection,
    staff: Staff,
    booking_id: str,
    *,
    reason: str,
    supplier_cancel_fee: Decimal | None = None,
    supplier_cancel_fee_currency: str | None = None,
) -> dict[str, Any]:
    """pending / requested / confirmed → cancelled with a reason (AA-1075: and the supplier's cancellation fee when it
    is known; ``pricing.read``). Refused on a B2B line the agency was told is confirmed (only the agency's cancel
    moves it), except a pending / requested booking of a system-accepted line (``auto_accept.withdrawable``)."""
    reason = (reason or "").strip()
    if not reason:
        raise Invalid("reason_required", "say why the booking is cancelled")
    _check_fee(supplier_cancel_fee, supplier_cancel_fee_currency)
    if supplier_cancel_fee is not None:
        _need(staff, "pricing.read")
    case, row = await _lock_for_write(conn, booking_id)
    if row["status"] == "cancelled":
        return await _one_out(conn, staff, row["id"])
    if _b2b_linked(row) and row["b2b_line_status"] == "confirmed" and not await auto_accept.withdrawable(conn, row):
        raise Conflict("b2b_line_answered", "the agency was told this line is confirmed; only its cancel moves it")
    if row["status"] not in LIVE:
        raise Conflict("illegal_transition", f"{row['code']} is {row['status']}", status=row["status"])
    extra: dict[str, Any] = {"cancel_reason": reason[:500], "cancelled_at": _now()}
    if supplier_cancel_fee is not None:
        extra |= {
            "supplier_cancel_fee": supplier_cancel_fee,
            "supplier_cancel_fee_currency": supplier_cancel_fee_currency,
        }
    await _set_status(conn, staff, row, "cancelled", extra)
    await _audit(
        conn,
        staff,
        "supplier_booking.cancelled",
        row,
        f"Cancelled {row['code']}: {reason[:200]}",
        before={"status": row["status"]},
        after={"status": "cancelled", "reason": reason[:500]}
        | ({"supplier_cancel_fee": supplier_cancel_fee} if supplier_cancel_fee is not None else {}),
    )
    await _advance(conn, case, cause=f"supplier booking {row['code']} cancelled")
    return await _one_out(conn, staff, row["id"])


async def rerequest(conn: asyncpg.Connection, staff: Staff, booking_id: str, *, reason: str) -> dict[str, Any]:
    """confirmed → requested (a change with the supplier); the old confirmation ref stays in the audit row. Never for
    a B2B line (answered once)."""
    reason = (reason or "").strip()
    if not reason:
        raise Invalid("reason_required", "say what changes")
    case, row = await _lock_for_write(conn, booking_id)
    if _b2b_linked(row):
        raise Conflict("b2b_line_answered", "a B2B line is answered once; it cannot be re-requested")
    _ensure_open_or_departure(case)
    if row["status"] != "confirmed":
        raise Conflict(
            "illegal_transition",
            f"{row['code']} is {row['status']}; only a confirmed booking is re-requested",
            status=row["status"],
        )
    await _set_status(
        conn,
        staff,
        row,
        "requested",
        {
            "requested_at": _now(),
            "requested_by": staff.cis_user_id,
            "confirmation_ref": None,
            "confirmed_at": None,
            "confirmed_by": None,
            # AA-1074: the FX snapshot is taken again at the next confirm.
            "fx_rate_per_usd": None,
            "fx_as_of": None,
        },
    )
    await _audit(
        conn,
        staff,
        "supplier_booking.rerequested",
        row,
        f"Re-requested {row['code']}: {reason[:200]}",
        before={"status": "confirmed", "confirmation_ref": row["confirmation_ref"]},
        after={"status": "requested", "reason": reason[:500]},
    )
    return await _one_out(conn, staff, row["id"])


# ── Case cancel cascade (critic B2, B9) ──────────────────────────────────────


async def on_case_cancelled(conn: asyncpg.Connection, *, case_id: str, case_code: str, cause: str) -> dict[str, int]:
    """Called in the transaction that cancels a case (case row locked by the caller): pending and requested bookings
    are cancelled (AA-1075 bk-14: a request not yet confirmed is withdrawn; staff tell the supplier), confirmed ones
    stay and raise one staff notification to cancel them with the supplier and record its fee."""
    cancelled = await conn.fetch(
        "UPDATE booking.supplier_bookings SET status = 'cancelled', cancel_reason = $2, cancelled_at = now()"
        " WHERE trip_case_id = $1::uuid AND status IN ('pending', 'requested') RETURNING code, requested_at",
        case_id,
        f"Trip case cancelled: {cause}"[:500],
    )
    withdrawn = [r["code"] for r in cancelled if r.get("requested_at") is not None]
    open_rows = await conn.fetch(
        "SELECT code, status FROM booking.supplier_bookings WHERE trip_case_id = $1::uuid"
        " AND status = 'confirmed' ORDER BY code",
        case_id,
    )
    if open_rows or withdrawn:
        codes = [r["code"] for r in open_rows]
        parts = []
        if codes:
            parts.append(
                f"Confirmed: {', '.join(codes)}. Cancel each with its supplier, then mark it cancelled with the"
                " supplier's fee."
            )
        if withdrawn:
            parts.append(f"Requested, now withdrawn: {', '.join(withdrawn)}. Tell the supplier.")
        await notifications.notify_staff(
            conn,
            type=NOTIFY_CANCEL_TYPE,
            title=f"{case_code} cancelled: {len(codes) + len(withdrawn)} supplier booking(s) to tell the supplier",
            message=" ".join(parts),
            entity_type="trip_case",
            entity_id=case_id,
            data={"code": case_code, "supplier_bookings": codes, "withdrawn": withdrawn},
        )
    if cancelled or open_rows:
        await audit.record(
            conn,
            actor_type="system",
            actor_ref="aa682:case_cancel_cascade",
            action="supplier_booking.case_cancelled",
            entity_type="trip_case",
            entity_id=case_id,
            after={
                "cancelled": [r["code"] for r in cancelled],
                "to_cancel_with_supplier": [r["code"] for r in open_rows],
                "withdrawn": withdrawn,
            },
            entity_label=case_code,
            summary=f"Case cancelled: {len(cancelled)} pending supplier booking(s) cancelled,"
            f" {len(open_rows)} to cancel with the supplier",
        )
    return {"cancelled": len(cancelled), "to_cancel_with_supplier": len(open_rows)}


async def live_count(conn: asyncpg.Connection, case_id: str) -> int:
    return int(
        await conn.fetchval(
            "SELECT count(*) FROM booking.supplier_bookings WHERE trip_case_id = $1::uuid"
            " AND status IN ('pending', 'requested', 'confirmed')",
            case_id,
        )
        or 0
    )
