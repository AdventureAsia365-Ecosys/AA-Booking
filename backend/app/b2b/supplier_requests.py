"""Supplier requests before the agency quotes (AA-1357, bk-081; Jira PR-33 pipeline steps 1 to 3).

When the CRM sends an AA line request (``POST /booking/b2b/v1/quotes`` with ``request_suppliers: true``), Booking asks
every supplier of the quote's on-request items whether it can serve them, before any hold is confirmed:

- **What is asked**: the on-request lines that are not on a fixed departure. A tour line asks its stored parts
  (``booking.b2b_quote_line_parts``), a hotel room or service line asks itself (supplier = the hotel's or the
  service's supplier). A line answered ``available`` (allotment, free sale) or ``sold_out`` asks nobody. AA-1383
  (owner meeting of 04/12/2026, D4a = A + C): a tour line priced by hand from a price version (no parts) asks its
  operating DMC (``booking.trip_plans.supplier_id``) for the whole tour, in the same one request per supplier as
  everything else that DMC is asked (never a second request); such a tour **without** a DMC tells the staff
  (``supplier_request.no_supplier``, once per quote line) instead of asking nobody in silence.
  :mod:`app.b2b.supplier_request_plan` joins
  consecutive hotel nights into one stay and makes one request per supplier (``booking.supplier_requests``, code
  ``SR-000123``), with its items (``booking.supplier_request_items``).
- **Due time**: the supplier's answer hours after it is sent: its contract's own time, else
  ``supplier_request_answer_hours`` (Pricing > Policy, maker-checker; root ADR 0024, :mod:`app.terms.dmc`). The DMC
  rules resolved then are stored on the request (``terms_basis``) and never re-read from the contract; the first
  reminder ``supplier_request_first_reminder_hours`` after it is sent (none when that is not before the due time),
  the second at ``supplier_request_second_reminder_hours`` (AA-1383), then the overdue alert at the due time. The
  e-mail goes out on the job worker (``bk_supplier_request_mail``) and the reminders and the overdue notice too
  (``bk_supplier_request_tick``, :mod:`app.b2b.supplier_request_mail`).
- **Requote**: a request is keyed by (agency, proposal ref, supplier, fingerprint of what it asks).
  A new quote of the same proposal that asks a supplier the same thing reuses its live request (open or answered:
  new items point the new quote at it); a live request the new quote no longer asks is cancelled (``superseded``),
  and staff are told when that request already held a supplier confirmation.
- **Answers** (staff, B2B desk, ``b2b_desk.write``; or the DMC itself through the link of its e-mail, AA-1411,
  :mod:`app.b2b.supplier_request_links`, audit actor ``supplier:link``): confirm with the supplier's reference, confirm
  at a new net (reference, amount, currency; the DMC's price hold when its contract states none) or decline
  (``sold_out``, ``supplier_unavailable``, ``other``), each with an optional short note; staff can also withdraw an open
  or confirmed request or remind now. **The latest answer wins** (AA-1411, bk-096): an answered request may be answered
  again, by the desk or the link, while no confirmed booking holds a quote of it
  (:mod:`app.b2b.supplier_answer_change`); a new net already passed on to the agency (a final quote carries the request)
  never goes back to "as asked" (the supplier gives the price again instead). Every answer is one audit row with the
  answer it replaced (``before``), so the history keeps both. A yes that completes the suppliers of an on-request line
  of a confirmed booking accepts that line (:mod:`app.b2b.auto_accept`). The desk list, its counts and "Remind selected"
  live in :mod:`app.b2b.supplier_request_desk`. Each answer pushes ``line.supplier_status`` to the agency feed
  (``booking.outbox``) for the lines of the newest quote that carries the request.
- **Final quote** (AA-1359): a confirmed answer that completes the suppliers of a live hold prices its quote again
  from the confirmed nets (:mod:`app.b2b.final_quote`); the answer says how many final quotes it made.
- **Per-line state** (:func:`line_states`, view ``booking.v_supplier_request_lines``): ``waiting`` (with the due time),
  ``confirmed``, ``price_changed``, ``declined`` or ``not_requested``; the quote answer carries it per line
  (``supplier_request``), and the confirm gate of AA-1358 reads the same view.
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import asyncpg

from app import audit
from app.b2b import supplier_answer_change as change
from app.b2b import supplier_request_plan as plan
from app.b2b.errors import B2BError
from app.catalog.destinations import CATALOG_ERRORS
from app.errors import Conflict, Invalid, NotFound, Unavailable
from app.jobs import queue
from app.notifications import service as notifications
from app.pricing import policy_params_supplier_requests as params
from app.pricing import policy_values
from app.terms import dmc, registry
from app.terms.resolve import basis_value

log = logging.getLogger("booking.b2b.supplier_requests")

MAIL_KIND = "bk_supplier_request_mail"
TICK_KIND = "bk_supplier_request_tick"
ENTITY = "supplier_request"
LIVE = ("open", "confirmed", "confirmed_new_net")
OUTCOMES = change.ANSWERED
LINK_ACTOR = "supplier:link"  # AA-1411: who answered through the e-mailed link (answered_by, audit actor_ref)
DECLINE_CODES = ("sold_out", "supplier_unavailable", "other")
STATES = ("waiting", "confirmed", "price_changed", "declined", "not_requested")
SUPERSEDED_TYPE = "supplier_request.superseded"

# The parts of the quote's on-request tour lines (never a line on a fixed departure); $2: lines a hold holds on request
# although the quote answered them available (AA-1358, :func:`quote_items`).
PART_ITEMS_SQL = """
SELECT p.line_no, l.line_ref, p.part_no, p.hotel_room_type_id::text AS room_type_id, p.service_id::text AS service_id,
       p.supplier_id::text AS supplier_id, p.service_date, p.nights, p.quantity, p.pax, p.rooms, p.net_amount,
       p.net_currency::text AS net_currency,
       coalesce(h.name || ' - ' || rt.name, s.title) AS label
FROM booking.b2b_quote_line_parts p
JOIN booking.b2b_quote_lines l ON l.quote_id = p.quote_id AND l.line_no = p.line_no
LEFT JOIN booking.hotel_room_types rt ON rt.id = p.hotel_room_type_id
LEFT JOIN booking.hotels h ON h.id = rt.hotel_id
LEFT JOIN booking.services s ON s.id = p.service_id
WHERE p.quote_id = $1::uuid AND (l.availability = 'on_request' OR l.line_no = ANY ($2::smallint[]))
  AND l.departure_id IS NULL
ORDER BY p.line_no, p.part_no
"""
# A hotel room or service line asks itself; its supplier is the hotel's or the service's.
LINE_ITEMS_SQL = """
WITH l AS (
    SELECT line_no, line_ref, service_date, coalesce(nights, 1) AS nights, pax_adult + pax_child AS pax, rooms,
           net_cost_usd,
           CASE WHEN component_id LIKE 'rt:%' THEN split_part(component_id, ':', 2)::uuid END AS room_type_id,
           CASE WHEN component_id LIKE 'sv:%' THEN split_part(component_id, ':', 2)::uuid END AS service_id
    FROM booking.b2b_quote_lines
    WHERE quote_id = $1::uuid AND component_kind <> 'trip_plan'
      AND (availability = 'on_request' OR line_no = ANY ($2::smallint[])) AND departure_id IS NULL
)
SELECT l.line_no, l.line_ref, rt.id::text AS room_type_id, s.id::text AS service_id,
       coalesce(h.supplier_id, s.supplier_id)::text AS supplier_id, l.service_date, l.nights, l.pax, l.rooms,
       l.net_cost_usd, coalesce(h.name || ' - ' || rt.name, s.title) AS label
FROM l
LEFT JOIN booking.hotel_room_types rt ON rt.id = l.room_type_id
LEFT JOIN booking.hotels h ON h.id = rt.hotel_id
LEFT JOIN booking.services s ON s.id = l.service_id
WHERE coalesce(h.supplier_id, s.supplier_id) IS NOT NULL
ORDER BY l.line_no
"""
# AA-1383: the on-request tour lines priced by hand from a price version (no stored parts), with the plan's operating
# DMC (null: nobody to ask, the staff are told). Never a line on a fixed departure. $2 as in PART_ITEMS_SQL.
# AA-1466 (bk-107): the DMC the line was quoted with; the tour's only for a line quoted before bk-107.
HAND_ITEMS_SQL = """
SELECT q.line_no, q.line_ref, q.service_date, q.pax_adult, q.pax_child, q.pax_infant, q.rooms, q.net_cost_usd,
       tp.id::text AS plan_id, tp.source_id, coalesce(q.operating_supplier_id, tp.supplier_id)::text AS supplier_id
FROM booking.trip_plans tp
JOIN booking.b2b_quote_lines q
  ON q.component_kind = 'trip_plan' AND tp.id = split_part(q.component_id, ':', 2)::uuid
WHERE q.quote_id = $1::uuid AND q.price_version_id IS NOT NULL
  AND (q.availability = 'on_request' OR q.line_no = ANY ($2::smallint[])) AND q.departure_id IS NULL
  AND NOT EXISTS (SELECT 1 FROM booking.b2b_quote_line_parts x
                  WHERE x.quote_id = q.quote_id AND x.line_no = q.line_no)
ORDER BY q.line_no
"""
TOUR_TITLES_SQL = "SELECT source_id, title::text AS title FROM catalog.v_tour WHERE source_id = ANY($1::text[])"
NO_SUPPLIER_TYPE = "supplier_request.no_supplier"
INSERT_REQUEST_SQL = """
INSERT INTO booking.supplier_requests
    (partner_id, proposal_ref, supplier_id, fingerprint, first_quote_id, sent_at, due_at, answer_hours,
     next_reminder_at, created_by, terms_basis)
VALUES ($1::uuid, $2, $3::uuid, $4, $5::uuid, $6, $7, $8, $9, $10, $11::jsonb)
ON CONFLICT (partner_id, proposal_ref, supplier_id, fingerprint)
    WHERE status IN ('open', 'confirmed', 'confirmed_new_net') DO NOTHING
RETURNING id::text, code
"""
LIVE_SQL = """
SELECT id::text, code FROM booking.supplier_requests
WHERE partner_id = $1::uuid AND proposal_ref = $2 AND supplier_id = $3::uuid AND fingerprint = $4
  AND status IN ('open', 'confirmed', 'confirmed_new_net')
FOR UPDATE
"""
INSERT_ITEM_SQL = """
INSERT INTO booking.supplier_request_items
    (supplier_request_id, quote_id, line_no, line_ref, item_no, part_nos, hotel_room_type_id, service_id,
     service_date, nights, quantity, pax, rooms, net_amount, net_currency, description, trip_plan_id)
VALUES ($1::uuid, $2::uuid, $3, $4, $5, $6::smallint[], $7::uuid, $8::uuid, $9, $10, $11, $12, $13::jsonb, $14, $15,
        $16, $17::uuid)
"""
SUPERSEDE_SQL = """
UPDATE booking.supplier_requests
SET status = 'cancelled', cancelled_at = $4, cancelled_by = $5, cancel_reason = 'superseded', next_reminder_at = NULL
WHERE partner_id = $1::uuid AND proposal_ref = $2 AND status IN ('open', 'confirmed', 'confirmed_new_net')
  AND NOT (id = ANY ($3::uuid[]))
RETURNING id::text, code, (supplier_ref IS NOT NULL) AS was_confirmed
"""
STATES_SQL = """
SELECT line_ref, supplier_state, due_at FROM booking.v_supplier_request_lines WHERE quote_id = $1::uuid
"""
# The newest quote that carries the request, and the state of each of its lines the request asks.
EMIT_SQL = """
WITH latest AS (
    SELECT i.quote_id FROM booking.supplier_request_items i
    JOIN booking.b2b_quotes q ON q.id = i.quote_id
    WHERE i.supplier_request_id = $1::uuid
    ORDER BY q.created_at DESC, i.quote_id
    LIMIT 1
)
INSERT INTO booking.outbox (stream, event_type, partner_id, line_ref, supplier_state, supplier_due_at, quote_id)
SELECT 'b2b', 'line.supplier_status', q.partner_id, v.line_ref, v.supplier_state,
       CASE WHEN v.supplier_state = 'waiting' THEN v.due_at END, v.quote_id
FROM booking.v_supplier_request_lines v
JOIN latest ON latest.quote_id = v.quote_id
JOIN booking.b2b_quotes q ON q.id = v.quote_id
WHERE v.line_ref IN (SELECT i.line_ref FROM booking.supplier_request_items i
                     WHERE i.supplier_request_id = $1::uuid AND i.quote_id = latest.quote_id)
RETURNING line_ref
"""
# AA-1411: a ref equal to the request code is the link's stand-in for "no reference typed": it reads as none.
FIND_SQL = """
SELECT r.id::text AS id, r.code, r.partner_id::text AS partner_id, p.agency_name, r.proposal_ref,
       r.supplier_id::text AS supplier_id, s.company_name AS supplier_name, r.status, r.sent_at, r.due_at,
       r.answer_hours, r.next_reminder_at, r.reminder_count, r.last_reminded_at, r.overdue_notified_at,
       r.mail_status, r.redirected, r.mail_error, r.answered_at, r.answered_by,
       NULLIF(r.supplier_ref, r.code) AS supplier_ref, r.new_net_amount,
       r.new_net_currency::text AS new_net_currency, r.decline_code, r.cancelled_at, r.cancelled_by,
       r.cancel_reason, r.created_by, r.created_at, r.first_quote_id::text AS first_quote_id,
       r.answer_price_hold_hours, r.answer_note
FROM booking.supplier_requests r
JOIN booking.suppliers s ON s.id = r.supplier_id
LEFT JOIN booking.b2b_partners p ON p.id = r.partner_id
"""
ITEMS_SQL = """
SELECT DISTINCT ON (i.item_no) i.quote_id::text AS quote_id, i.line_ref, i.item_no, i.service_date, i.nights,
       i.quantity, i.pax, i.net_amount, i.net_currency::text AS net_currency, i.description
FROM booking.supplier_request_items i
JOIN booking.b2b_quotes q ON q.id = i.quote_id
WHERE i.supplier_request_id = $1::uuid
ORDER BY i.item_no, q.created_at DESC
"""


def _rooms(raw: Any) -> tuple[dict[str, Any], ...] | None:
    value = json.loads(raw) if isinstance(raw, str) else raw
    if not value:
        return None
    return tuple(dict(r) for r in value)


def _room_count(rooms: tuple[dict[str, Any], ...] | None) -> int:
    return sum(int(r.get("count") or 1) for r in rooms) if rooms else 1


def item_from_part(row: Any) -> plan.Item:
    return plan.Item(
        supplier_id=row["supplier_id"],
        line_no=row["line_no"],
        line_ref=row["line_ref"],
        part_nos=(row["part_no"],),
        room_type_id=row["room_type_id"],
        service_id=row["service_id"],
        service_date=row["service_date"],
        nights=row["nights"],
        quantity=row["quantity"],
        pax=max(1, min(120, row["pax"])),
        rooms=_rooms(row["rooms"]),
        net=row["net_amount"],
        currency=row["net_currency"],
        label=row["label"] or "Service",
    )


def item_from_line(row: Any) -> plan.Item:
    rooms = _rooms(row["rooms"]) if row["room_type_id"] else None
    return plan.Item(
        supplier_id=row["supplier_id"],
        line_no=row["line_no"],
        line_ref=row["line_ref"],
        part_nos=(),
        room_type_id=row["room_type_id"],
        service_id=row["service_id"],
        service_date=row["service_date"],
        nights=row["nights"] if row["room_type_id"] else 1,
        quantity=min(999, _room_count(rooms)) if row["room_type_id"] else 1,
        pax=max(1, min(120, row["pax"])),
        rooms=rooms,
        net=Decimal(row["net_cost_usd"]).quantize(Decimal("0.01")) if row["net_cost_usd"] is not None else None,
        currency="USD" if row["net_cost_usd"] is not None else None,
        label=row["label"] or "Service",
    )


def item_from_tour(row: Any, titles: dict[str, str]) -> plan.Item:
    """AA-1383: a tour line priced by hand, asked of its operating DMC as one item (the tour on its start date, the
    whole party: adults, children, infants; the room set-up when the agency gave one). The net is the hand price row's
    when it had one (0 = no supplier cost on file: no net asked)."""
    party = (row["pax_adult"], row["pax_child"], row["pax_infant"])
    net = row["net_cost_usd"]
    return plan.Item(
        supplier_id=row["supplier_id"],
        line_no=row["line_no"],
        line_ref=row["line_ref"],
        part_nos=(),
        room_type_id=None,
        service_id=None,
        service_date=row["service_date"],
        nights=1,
        quantity=1,
        pax=max(1, min(120, sum(party))),
        rooms=_rooms(row["rooms"]),
        net=Decimal(net).quantize(Decimal("0.01")) if net else None,
        currency="USD" if net else None,
        label=titles.get(row["source_id"]) or "Tour",
        trip_plan_id=row["plan_id"],
        party=party,
    )


async def _tour_titles(conn: asyncpg.Connection, source_ids: list[str]) -> dict[str, str]:
    """CIS catalog titles of the tours (a savepoint: an unreadable catalog leaves the label "Tour", never fails the
    request)."""
    if not source_ids:
        return {}
    try:
        async with conn.transaction():
            return {r["source_id"]: r["title"] for r in await conn.fetch(TOUR_TITLES_SQL, sorted(set(source_ids)))}
    except CATALOG_ERRORS as exc:
        log.warning("supplier_request_tour_titles_unavailable error=%s", type(exc).__name__)
        return {}


async def _plan(conn: asyncpg.Connection, quote_id: str, held: list[int] | None) -> tuple[list[plan.Item], list[Any]]:
    """The quote's on-request items (consecutive hotel nights merged) and the hand-priced tour lines that have no
    operating DMC to ask (AA-1383)."""
    also = sorted(set(held or ()))
    parts = [item_from_part(r) for r in await conn.fetch(PART_ITEMS_SQL, quote_id, also)]
    lines = [item_from_line(r) for r in await conn.fetch(LINE_ITEMS_SQL, quote_id, also)]
    hand = await conn.fetch(HAND_ITEMS_SQL, quote_id, also)
    asked = [r for r in hand if r["supplier_id"]]
    titles = await _tour_titles(conn, [r["source_id"] for r in asked])
    tours = [item_from_tour(r, titles) for r in asked]
    return plan.merge_nights([*parts, *lines, *tours]), [r for r in hand if not r["supplier_id"]]


async def quote_items(conn: asyncpg.Connection, quote_id: str, held: list[int] | None = None) -> list[plan.Item]:
    """Every on-request item of the stored quote, consecutive hotel nights merged. ``held`` (AA-1358): line numbers a
    hold holds ``on_request`` although the quote answered them ``available`` (a room whose allotment or free sale no
    longer covered it at the hold, :mod:`app.b2b.room_hold`): they are asked too. AA-1383: a hand-priced tour line
    with an operating DMC is an item too (asked of that DMC)."""
    items, _ = await _plan(conn, quote_id, held)
    return items


def _item_args(request_id: str, quote_id: str, items: list[plan.Item]) -> list[tuple[Any, ...]]:
    return [
        (
            request_id,
            quote_id,
            x.line_no,
            x.line_ref,
            no,
            list(x.part_nos),
            x.room_type_id,
            x.service_id,
            x.service_date,
            x.nights,
            x.quantity,
            x.pax,
            json.dumps(list(x.rooms)) if x.rooms else None,
            x.net,
            x.currency,
            plan.describe(x),
            x.trip_plan_id,
        )
        for no, x in enumerate(items, start=1)
    ]


def state_out(row: Any) -> dict[str, Any]:
    state = row["supplier_state"]
    return {"state": state, "due_at": row["due_at"] if state == "waiting" else None}


async def line_states(conn: asyncpg.Connection, quote_id: str) -> dict[str, dict[str, Any]]:
    """The supplier state of each line of the quote that asked a supplier (a line absent here asked nobody)."""
    return {r["line_ref"]: state_out(r) for r in await conn.fetch(STATES_SQL, quote_id)}


async def _ensure(
    conn: asyncpg.Connection,
    key: tuple[str, str, str, str],
    quote_id: str,
    now: datetime,
    policy: Any,
    actor: str,
    first_day: date,
) -> tuple[str, str, bool, int | None]:
    """The live request of ``key`` (agency, proposal ref, supplier, fingerprint), made when there is none, and the
    answer hours of a new one (None for a live one reused). A new request takes the DMC rules of the supplier's
    contract in force on ``first_day`` (the first service date asked), else the AA defaults (root ADR 0024), and keeps
    them (``terms_basis``)."""
    partner_id, proposal_ref, supplier_id, digest = key
    row = await conn.fetchrow(LIVE_SQL, partner_id, proposal_ref, supplier_id, digest)
    if row is not None:
        return row["id"], row["code"], False, None
    rules = await dmc.basis_for_supplier(conn, supplier_id, first_day, policy)
    hours = int(basis_value(rules, "request_answer_hours"))
    first = policy.integer(params.FIRST_REMINDER_HOURS)
    # AA-1383 (D4a = C): every automatic reminder falls before the due time; after it only the overdue alert comes.
    first_at = now + timedelta(hours=first) if first < hours else None
    row = await conn.fetchrow(
        INSERT_REQUEST_SQL,
        partner_id,
        proposal_ref,
        supplier_id,
        digest,
        quote_id,
        now,
        now + timedelta(hours=hours),
        hours,
        first_at,
        actor,
        json.dumps(rules),
    )
    if row is None:  # a concurrent quote of the same proposal made it first
        row = await conn.fetchrow(LIVE_SQL, partner_id, proposal_ref, supplier_id, digest)
        return row["id"], row["code"], False, None
    return row["id"], row["code"], True, hours


async def open_for_quote(
    conn: asyncpg.Connection,
    *,
    partner_id: str,
    proposal_ref: str,
    quote_id: str,
    actor: str,
    now: datetime | None = None,
    held: list[int] | None = None,
) -> dict[str, dict[str, Any]]:
    """Ask the suppliers of the stored quote (one transaction) and return :func:`line_states`. ``held``: see
    :func:`quote_items` (a hold's lines held on request). Raises :class:`~app.pricing.policy_values.PolicyUnavailable`
    when a timing has no approved value (no default in code)."""
    now = now or datetime.now(UTC)
    policy = await policy_values.require(conn, now.date(), params.FIRST_REMINDER_HOURS, *registry.DEFAULT_KEYS)
    items, unasked = await _plan(conn, quote_id, held)
    groups = plan.by_supplier(items)
    async with conn.transaction():
        kept: list[str] = []
        for supplier_id, items in groups.items():
            key = (partner_id, proposal_ref, supplier_id, plan.fingerprint(items))
            first_day = min(item.service_date for item in items)
            request_id, code, created, hours = await _ensure(conn, key, quote_id, now, policy, actor, first_day)
            kept.append(request_id)
            await conn.executemany(INSERT_ITEM_SQL, _item_args(request_id, quote_id, items))
            if created:
                await queue.enqueue(
                    conn,
                    MAIL_KIND,
                    {"request_id": request_id, "reminder": 0},
                    idempotency_key=f"{MAIL_KIND}:{request_id}:0",
                    created_by=actor,
                )
                await audit.record(
                    conn,
                    actor_type="system",
                    actor_ref=actor,
                    action="supplier_request.sent",
                    entity_type=ENTITY,
                    entity_id=request_id,
                    after={"quote_id": quote_id, "items": len(items), "due_hours": hours},
                    entity_label=code,
                    summary=f"Asked the supplier for {len(items)} item(s) of {proposal_ref}",
                )
        await _supersede(conn, partner_id, proposal_ref, kept, now, actor)
        await _tell_no_supplier(conn, quote_id, unasked)
        states = await line_states(conn, quote_id)
    log.info("supplier_requests_opened quote=%s suppliers=%s", quote_id, len(groups))
    return states


async def _tell_no_supplier(conn: asyncpg.Connection, quote_id: str, rows: list[Any]) -> None:
    """AA-1383: a hand-priced tour line whose plan names no operating DMC asks nobody: one staff notification per
    quote line (never twice for the same line), on the trip plan, so staff set its supplier or confirm by hand. Codes
    and ids only: nothing the agency typed."""
    for row in rows:
        await notifications.notify_staff_once(
            conn,
            type=NO_SUPPLIER_TYPE,
            title="A tour priced by hand has no operating DMC: no supplier was asked",
            message="Set the tour's supplier on its trip plan, then ask it from the booking's 'Waiting for suppliers'"
            " tab, or confirm the tour with its operator by hand.",
            entity_type="trip_plan",
            entity_id=row["plan_id"],
            reminder_key=f"no_supplier:{quote_id}:{row['line_no']}",
            data={"quote_id": quote_id, "line_no": row["line_no"]},
        )
    if rows:
        log.warning("supplier_request_no_supplier quote=%s lines=%s", quote_id, len(rows))


async def _supersede(
    conn: asyncpg.Connection, partner_id: str, proposal_ref: str, kept: list[str], now: datetime, actor: str
) -> None:
    for row in await conn.fetch(SUPERSEDE_SQL, partner_id, proposal_ref, kept, now, actor):
        await audit.record(
            conn,
            actor_type="system",
            actor_ref=actor,
            action="supplier_request.superseded",
            entity_type=ENTITY,
            entity_id=row["id"],
            entity_label=row["code"],
            summary=f"The new quote of {proposal_ref} no longer asks this supplier for the same items",
        )
        if row["was_confirmed"]:
            await notifications.notify_staff(
                conn,
                type=SUPERSEDED_TYPE,
                title=f"{row['code']} was confirmed, then the agency changed the request",
                message="Tell the supplier its confirmation is no longer needed; the new request is on the B2B desk.",
                entity_type=ENTITY,
                entity_id=row["id"],
                data={"code": row["code"]},
            )


async def emit_status(conn: asyncpg.Connection, request_id: str) -> int:
    """Push ``line.supplier_status`` for the lines the request asks on its newest quote; returns how many."""
    return len(await conn.fetch(EMIT_SQL, request_id))


def _uuid(value: str) -> str | None:
    try:
        return str(uuid.UUID(value))
    except ValueError:
        return None


async def find(conn: asyncpg.Connection, ref: str, *, lock: bool = False) -> dict[str, Any]:
    """One request by id or code (``SR-000123``); 404 ``supplier_request_not_found``."""
    ident = _uuid(ref)
    where = "WHERE r.id = $1::uuid" if ident else "WHERE r.code = $1"
    row = await conn.fetchrow(FIND_SQL + where + (" FOR UPDATE OF r" if lock else ""), ident or ref.strip().upper())
    if row is None:
        raise NotFound("supplier_request_not_found", f"supplier request {ref} not found")
    return dict(row)


async def detail(conn: asyncpg.Connection, ref: str) -> dict[str, Any]:
    row = await find(conn, ref)
    items = [dict(r) for r in await conn.fetch(ITEMS_SQL, row["id"])]
    return {**row, "items": items}


def _answer_values(
    outcome: str, supplier_ref: str | None, new_net: Decimal | None, currency: str | None, decline_code: str | None
) -> tuple[str | None, Decimal | None, str | None, str | None]:
    if outcome not in OUTCOMES:
        raise Invalid("invalid_supplier_answer", f"outcome is one of {', '.join(OUTCOMES)}")
    ref = (supplier_ref or "").strip() or None
    if outcome == "declined":
        if decline_code not in DECLINE_CODES:
            raise Invalid("invalid_supplier_answer", f"decline_code is one of {', '.join(DECLINE_CODES)}")
        return None, None, None, decline_code
    if ref is None or len(ref) > 100:
        raise Invalid("invalid_supplier_answer", "a confirmation needs the supplier's reference (1 to 100 characters)")
    if outcome == "confirmed":
        return ref, None, None, None
    if new_net is None or new_net < 0 or not currency or len(currency) != 3 or not currency.isalpha():
        raise Invalid("invalid_supplier_answer", "a new net needs an amount of 0 or more and a 3-letter currency")
    return ref, new_net.quantize(Decimal("0.01")), currency.upper(), None


async def answer_locked(
    conn: asyncpg.Connection,
    row: dict[str, Any],
    *,
    actor_ref: str,
    outcome: str,
    supplier_ref: str | None = None,
    new_net: Decimal | None = None,
    currency: str | None = None,
    decline_code: str | None = None,
    price_hold_hours: int | None = None,
    note: str | None = None,
) -> dict[str, Any]:
    """Record an answer on ``row`` (a request :func:`find` locked in the caller's transaction). The one path of every
    answer: the desk (``actor_ref`` = the staff id) and the DMC's link (:data:`LINK_ACTOR`, audit actor type
    ``system``). Raises the conflict of :func:`app.b2b.supplier_answer_change.change_refusal`. Returns the desk's
    ``ActionOut`` shape."""
    sref, net, cur, code = _answer_values(outcome, supplier_ref, new_net, currency, decline_code)
    hours, text = change.answer_extras(outcome, price_hold_hours, note)
    refusal = await change.change_refusal(conn, row, outcome)
    if refusal is not None:
        raise refusal
    before = change.answer_state(row)
    try:
        async with conn.transaction():  # a savepoint: a refused update leaves the caller's transaction usable
            await conn.execute(
                "UPDATE booking.supplier_requests SET status = $2, answered_at = now(), answered_by = $3,"
                " supplier_ref = $4, new_net_amount = $5, new_net_currency = $6, decline_code = $7,"
                " answer_price_hold_hours = $8, answer_note = $9, next_reminder_at = NULL WHERE id = $1::uuid",
                row["id"],
                outcome,
                actor_ref,
                sref,
                net,
                cur,
                code,
                hours,
                text,
            )
    except asyncpg.UniqueViolationError as exc:
        # A declined request turned live again while a newer live request asks the supplier the same thing
        # (supplier_requests_live_uq): the case moved on; never a 500.
        raise Conflict(change.MOVED_ON, f"{row['code']}: a newer request asks the supplier the same thing") from exc
    link = actor_ref == LINK_ACTOR
    changed = row["status"] != "open"
    await audit.record(
        conn,
        actor_type="system" if link else "staff",
        actor_ref=actor_ref,
        action=f"supplier_request.{outcome}",
        entity_type=ENTITY,
        entity_id=row["id"],
        before=before,
        after={"status": outcome, "supplier_ref": sref, "new_net": str(net) if net is not None else None,
               "currency": cur, "decline_code": code, "price_hold_hours": hours, "note": text,
               "via": "link" if link else "desk", "changed": changed},
        entity_label=row["code"],
        summary=f"{row['supplier_name']} answered {outcome.replace('_', ' ')}"
        + (" through the link" if link else "") + (" (changed answer)" if changed else ""),
    )  # fmt: skip
    events = await emit_status(conn, row["id"])
    finals = accepted = 0
    if outcome != "declined":
        finals = await _settle(conn, row["id"], actor_ref)
        accepted = await _accept_lines(conn, row["id"])
    log.info("supplier_request_answered code=%s outcome=%s via=%s changed=%s events=%s finals=%s accepted=%s",
             row["code"], outcome, "link" if link else "desk", changed, events, finals, accepted)  # fmt: skip
    return {"code": row["code"], "status": outcome, "events": events, "final_quotes": finals, "auto_accepted": accepted}


async def answer(
    pool: asyncpg.Pool,
    staff_ref: str,
    ref: str,
    *,
    outcome: str,
    supplier_ref: str | None = None,
    new_net: Decimal | None = None,
    currency: str | None = None,
    decline_code: str | None = None,
    price_hold_hours: int | None = None,
    note: str | None = None,
) -> dict[str, Any]:
    """The desk records the supplier's answer (409 when :mod:`app.b2b.supplier_answer_change` refuses it): the same
    path as the DMC's link (:func:`answer_locked`)."""
    _answer_values(outcome, supplier_ref, new_net, currency, decline_code)  # 422 before any lock
    change.answer_extras(outcome, price_hold_hours, note)
    async with pool.acquire() as conn, conn.transaction():
        row = await find(conn, ref, lock=True)
        return await answer_locked(
            conn, row, actor_ref=staff_ref, outcome=outcome, supplier_ref=supplier_ref, new_net=new_net,
            currency=currency, decline_code=decline_code, price_hold_hours=price_hold_hours, note=note,
        )  # fmt: skip


async def _accept_lines(conn: asyncpg.Connection, request_id: str) -> int:
    """Desk UX (tech lead decision 2, 05/12/2026): the on-request lines of confirmed bookings this yes completes are
    accepted by the system (:mod:`app.b2b.auto_accept`), so staff do not accept them again on the desk."""
    from app.b2b import auto_accept  # noqa: PLC0415 — auto_accept reads confirm_gate, which reads this module

    return await auto_accept.accept_for_request(conn, request_id)


async def _settle(conn: asyncpg.Connection, request_id: str, staff_ref: str) -> int:
    """AA-1359: the final quote of every live hold this answer completes (:mod:`app.b2b.final_quote`); a final quote
    that cannot be priced (no approved FX rate for the new net's currency) refuses the answer (503), so staff fix the
    data and record it again instead of booking at a stale price."""
    from app.b2b import final_quote  # noqa: PLC0415 — final_quote reads confirm_gate, which reads this module

    try:
        return await final_quote.settle_for_request(conn, request_id, staff_ref)
    except B2BError as exc:
        raise Unavailable("final_quote_unavailable", exc.message) from None


async def withdraw(pool: asyncpg.Pool, staff_ref: str, ref: str) -> dict[str, Any]:
    """Staff withdraw an open or confirmed request (a declined or cancelled one is final)."""
    async with pool.acquire() as conn, conn.transaction():
        row = await find(conn, ref, lock=True)
        if row["status"] not in LIVE:
            raise Conflict("supplier_request_closed", f"{row['code']} is {row['status']}")
        await conn.execute(
            "UPDATE booking.supplier_requests SET status = 'cancelled', cancelled_at = now(), cancelled_by = $2,"
            " cancel_reason = 'staff_withdrawn', next_reminder_at = NULL WHERE id = $1::uuid",
            row["id"],
            staff_ref,
        )
        await audit.record(
            conn,
            actor_type="staff",
            actor_ref=staff_ref,
            action="supplier_request.withdrawn",
            entity_type=ENTITY,
            entity_id=row["id"],
            before={"status": row["status"]},
            after={"status": "cancelled"},
            entity_label=row["code"],
            summary=f"Withdrew the request to {row['supplier_name']}",
        )
        events = await emit_status(conn, row["id"])
        await _settle_after_withdraw(conn, row, staff_ref)
    return {"code": row["code"], "status": "cancelled", "events": events}


async def _settle_after_withdraw(conn: asyncpg.Connection, row: dict[str, Any], staff_ref: str) -> None:
    """AA-1359: withdrawing the last open request can leave every other supplier confirmed, one at a new net: price
    the holds again now. Best effort (a savepoint): the withdraw stands when the final quote cannot be priced, and the
    agency's confirm prices the hold again anyway (``app.b2b.holds._settle_before_confirm``)."""
    try:
        async with conn.transaction():
            await _settle(conn, row["id"], staff_ref)
    except Unavailable as exc:
        log.warning("supplier_request_withdraw_final_quote_skipped code=%s error=%s", row["code"], exc.message)


async def remind_now(pool: asyncpg.Pool, staff_ref: str, ref: str) -> dict[str, Any]:
    """Bring the next reminder of an open request forward to now (the next reminder run sends it). AA-1358: a request
    that already had ``supplier_request_max_reminders`` reminders is 409 ``reminder_limit`` (the run would send
    nothing; it used to say "goes out within a minute" and send nothing)."""
    async with pool.acquire() as conn, conn.transaction():
        row = await find(conn, ref, lock=True)
        if row["status"] != "open":
            raise Conflict("supplier_request_closed", f"{row['code']} is {row['status']}: nothing to remind")
        await _check_reminder_limit(conn, row)
        await conn.execute(
            "UPDATE booking.supplier_requests SET next_reminder_at = now() WHERE id = $1::uuid", row["id"]
        )
        await audit.record(
            conn,
            actor_type="staff",
            actor_ref=staff_ref,
            action="supplier_request.remind_now",
            entity_type=ENTITY,
            entity_id=row["id"],
            entity_label=row["code"],
            summary="Asked for a reminder now",
        )
    return {"code": row["code"], "status": "open"}


async def _check_reminder_limit(conn: asyncpg.Connection, row: dict[str, Any]) -> None:
    try:
        policy = await policy_values.require(conn, datetime.now(UTC).date(), params.MAX_REMINDERS)
    except policy_values.PolicyUnavailable:
        raise Unavailable("unavailable", "the supplier request reminder limit is not set (Pricing > Policy)") from None
    most = policy.integer(params.MAX_REMINDERS)
    if row["reminder_count"] >= most:
        raise Conflict(
            "reminder_limit",
            f"{row['code']} already had {row['reminder_count']} reminder(s), the most Pricing > Policy allows;"
            " phone the supplier, then record its answer or withdraw the request",
            reminder_count=row["reminder_count"],
            max_reminders=most,
        )


async def require_timings(conn: asyncpg.Connection, on: datetime | None = None) -> None:
    """Before a quote that asks suppliers is priced: both timings it copies need an approved value (503
    ``unavailable`` otherwise, so no quote is stored that cannot ask its suppliers)."""
    try:
        await policy_values.require(conn, (on or datetime.now(UTC)).date(), params.FIRST_REMINDER_HOURS,
                                    *registry.DEFAULT_KEYS)  # fmt: skip
    except policy_values.PolicyUnavailable as exc:
        log.warning("supplier_request_policy_unavailable error=%s", exc)
        raise B2BError("unavailable", "supplier request timings are not available") from None


async def attach_to_quote(ctx: Any, proposal_ref: str, quote: dict[str, Any]) -> dict[str, Any]:
    """Ask the suppliers of a stored quote (contract ``Quote`` body) for the calling agency (``ctx``: the router's
    ``B2BContext``) and set each line's ``supplier_request``."""
    actor = f"m2m:{ctx.caller.client_id}"[:128]
    async with ctx.pool.acquire() as conn:
        states = await open_for_quote(
            conn, partner_id=ctx.partner_id, proposal_ref=proposal_ref, quote_id=quote["quote_id"], actor=actor
        )
    for line in quote["lines"]:
        line["supplier_request"] = states.get(line["line_ref"])
    return quote
