"""Amend a confirmed agency booking: new dates and/or a new party (AA-1365 scope 3, bk-095; S302 gap analysis 2.3).

Before, a confirmed B2B booking could only lose travellers on per-person lines (:mod:`app.b2b.amendments`) or be
cancelled with its fee; new dates had no path back through the suppliers. An **amendment** (``booking.b2b_amendments``,
``AM-000123``) re-runs pipeline steps 2 to 4 for the booking:

1. **Ask** (:func:`request_amendment`, staff, ``b2b_desk.book``; the agency asked by e-mail or chat): the booking's
   quote is priced again (:func:`app.b2b.quotes.quote_in`, the agency's own tier, rate card and assortment) with every
   service date moved by the start-date shift and, for a new party, every line's travellers replaced (the room set-up
   is then left to the engine's default: doubles plus one single). The suppliers of that quote's on-request lines are
   asked (:func:`app.b2b.supplier_requests.open_for_quote`) under the amendment's own request key
   (``request_ref`` = the proposal ref + ``~amend-N``), so the booking's confirmed requests are never superseded
   while the amendment waits. ``dry_run`` prices in a rolled-back savepoint and asks nobody.
2. **Wait**: the suppliers answer on the B2B desk as for any request (reminders, due time, new nets).
3. **Apply** (:func:`apply_amendment`): only when every supplier line of the amendment quote said yes (the AA-1358
   gate, :func:`app.b2b.confirm_gate.verdicts`, lapsed DMC price holds included: 409 ``supplier_not_confirmed``) and
   the quote is still valid (409 ``amendment_quote_expired``: withdraw and ask again). A supplier's new net re-prices
   it at the same margin (:func:`app.b2b.final_quote.price_quote`, a new quote row); the **final quote** is recorded
   like any final quote (``b2b_final_quotes``: provisional = the quote the booking held, stage ``after_hold``,
   ``held_total`` = what the agency held at) and the agency gets ``hold.final_quote`` (contract 1.18 unchanged). The
   hold then holds the final quote (the cancellation fee, the settlement draft, the vouchers and the profit view
   follow it), its lines' seats follow the new party, the trip case moves (start, end, party). The booking's earlier
   supplier requests (found by their items on the quotes the hold held, so an earlier amendment's requests too) end
   ``superseded`` the shared way (:func:`app.b2b.supplier_request_hold_end.end_requests`: an audit row each, the
   agency's line event, the DMC's withdrawn e-mail when it got the request); its supplier bookings not yet confirmed
   are cancelled, confirmed ones stay live as on a case cancel (staff cancel each with its supplier and record the
   fee); one staff notification lists them (then Generate again). The old quote is kept (quotes are append-only);
   the amendment row keeps the three quote ids. The sold board of each line is kept (``price_note.board``); the
   children's ages are asked again when a hotel priced children by age (they are not stored).
4. **Withdraw** (:func:`withdraw_amendment`, or the agency's cancel of the booking): the amendment's own requests end
   the same shared way (``staff_withdrawn`` / ``booking_cancelled``); the booking stays as it was. Once applied, the
   amendment's requests are the booking's: a later cancel of the booking withdraws them with the hold's own
   (:func:`app.b2b.supplier_request_hold_end.withdraw_for_hold` reads the applied amendments' keys).

Refused: a booking with a line on a fixed departure (422 ``amend_departure_line``: a departure moves by cancel and
rebook), after a partial cancellation (422 ``amend_after_reduction``), a party change on lines with different parties
(422 ``amend_mixed_party``), children priced by age without their ages (422 ``amend_child_ages_needed`` /
``amend_child_ages_count``), a start before today (ops time zone, 422 ``amend_date_passed``), nothing changed (422
``nothing_to_amend``), a second waiting amendment (409 ``amendment_waiting``), a case not confirmed / supplier
confirming / pre-departure (409 ``booking_not_amendable``). No personal data: counts only; the staff note goes to the
audit row of the trip case (redacted by the tenant erasure).
"""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import asyncpg

from app import audit
from app.auth.staff import Staff
from app.b2b import confirm_gate, final_quote, hotel_choice, quotes, supplier_requests
from app.b2b import supplier_request_hold_end as hold_end
from app.b2b.components import LineAsk, RoomAsk
from app.b2b.desk import ops_today
from app.b2b.desk_bookings import staff_error
from app.b2b.errors import B2BError
from app.errors import Conflict, Invalid, NotFound
from app.notifications import service as notifications
from app.ops import track

log = logging.getLogger(__name__)

REASONS = ("client_request", "agency_request", "other")
AMENDABLE_CASE_STATUSES = frozenset({"confirmed", "supplier_confirming", "pre_departure"})
WAITING, APPLIED, WITHDRAWN = "waiting_suppliers", "applied", "withdrawn"
NOTIFY_APPLIED = "b2b_booking.amended"
REF_SUFFIX = "~amend-"
REF_MAX = 64  # technical-constant: the CHECK bound of supplier_requests.proposal_ref / b2b_amendments.request_ref
NOTE_MAX = 500  # technical-constant: the audit note's length bound (staff text)
LIVE_REQUESTS = supplier_requests.LIVE

BOOKING_SQL = """
SELECT c.id::text AS trip_case_id, c.code, c.status, c.start_date, c.end_date, h.id::text AS hold_id,
       h.partner_id::text AS partner_id, h.quote_id::text AS quote_id, h.proposal_ref, h.proposal_version,
       p.m2m_client_id, q.currency::text AS currency, q.total_b2b_price
FROM booking.trip_cases c
JOIN booking.b2b_holds h ON h.trip_case_id = c.id AND h.status = 'confirmed'
JOIN booking.b2b_partners p ON p.id = h.partner_id
JOIN booking.b2b_quotes q ON q.id = h.quote_id
WHERE c.channel = 'b2b' AND c.deleted_at IS NULL
"""
QUOTE_LINES_SQL = """
SELECT line_no, line_ref, component_id, service_date, nights, pax_adult, pax_child, pax_infant, rooms::text AS rooms,
       departure_id::text AS departure_id, availability, price_note->'board'->>'meal_plan' AS meal_plan,
       COALESCE((price_note->'child_room'->>'children')::int, 0) AS hotel_children,
       (SELECT p.supplier_id::text FROM booking.b2b_quote_line_parts p
          JOIN booking.services s ON s.id = p.service_id AND s.service_type = 'package'
         WHERE p.quote_id = l.quote_id AND p.line_no = l.line_no ORDER BY p.part_no LIMIT 1) AS package_supplier_id,
       (SELECT array_agg(DISTINCT p.day_no::text || ':' || p.hotel_room_type_id::text)
          FROM booking.b2b_quote_line_parts p
          JOIN booking.trip_plan_hotel_assignments a ON a.night_no = p.day_no AND a.room_type_id = p.hotel_room_type_id
         WHERE p.quote_id = l.quote_id AND p.line_no = l.line_no AND l.component_id LIKE 'tp:%'
           AND a.trip_plan_id::text = substr(l.component_id, 4)) AS aa_hotel_nights
FROM booking.b2b_quote_lines l WHERE l.quote_id = $1::uuid ORDER BY l.line_no
"""
AMENDMENT_COLUMNS = """
a.id::text AS id, a.code, a.status, a.reason_code, a.request_ref, a.old_quote_id::text AS old_quote_id,
a.amend_quote_id::text AS amend_quote_id, a.final_quote_id::text AS final_quote_id, a.old_start_date,
a.new_start_date, a.old_adults, a.old_children, a.old_infants, a.new_adults, a.new_children, a.new_infants,
a.currency::text AS currency, a.old_total, a.quoted_total, a.final_total, a.requested_by, a.requested_at,
a.decided_by, a.decided_at, a.hold_id::text AS hold_id, a.partner_id::text AS partner_id,
a.trip_case_id::text AS trip_case_id, q.valid_until AS quote_valid_until
"""
AMENDMENTS_SQL = f"""
SELECT {AMENDMENT_COLUMNS}
FROM booking.b2b_amendments a JOIN booking.b2b_quotes q ON q.id = a.amend_quote_id
WHERE a.trip_case_id = $1::uuid
ORDER BY a.requested_at DESC, a.code DESC
"""  # noqa: S608 — constant fragment
ONE_SQL = f"""
SELECT {AMENDMENT_COLUMNS}
FROM booking.b2b_amendments a JOIN booking.b2b_quotes q ON q.id = a.amend_quote_id
WHERE a.trip_case_id = $1::uuid AND a.code = $2
FOR UPDATE OF a
"""  # noqa: S608 — constant fragment
HOLD_WAITING_SQL = f"""
SELECT {AMENDMENT_COLUMNS}
FROM booking.b2b_amendments a JOIN booking.b2b_quotes q ON q.id = a.amend_quote_id
WHERE a.hold_id = $1::uuid AND a.status = 'waiting_suppliers'
FOR UPDATE OF a
"""  # noqa: S608 — constant fragment
INSERT_SQL = """
INSERT INTO booking.b2b_amendments
    (hold_id, trip_case_id, partner_id, request_ref, reason_code, old_quote_id, amend_quote_id, old_start_date,
     new_start_date, old_adults, old_children, old_infants, new_adults, new_children, new_infants, currency, old_total,
     quoted_total, requested_by)
VALUES ($1::uuid, $2::uuid, $3::uuid, $4, $5, $6::uuid, $7::uuid, $8, $9, $10, $11, $12, $13, $14, $15, $16, $17, $18,
        $19)
RETURNING code
"""
DECIDE_SQL = """
UPDATE booking.b2b_amendments SET status = $2, final_quote_id = $3::uuid, final_total = $4, decided_by = $5,
       decided_at = now()
WHERE id = $1::uuid
"""
REDUCED_SQL = "SELECT EXISTS (SELECT 1 FROM booking.b2b_line_reductions WHERE hold_id = $1::uuid)"
COUNT_SQL = "SELECT count(*) FROM booking.b2b_amendments WHERE hold_id = $1::uuid"
WAITING_SQL = "SELECT 1 FROM booking.b2b_amendments WHERE hold_id = $1::uuid AND status = 'waiting_suppliers'"
# The amendment's own requests (its key) and the booking's earlier ones: found by their items on a quote the hold
# held (the old quote, or a provisional quote a final quote replaced), whatever their key, so the requests of an
# earlier applied amendment (``<ref>~amend-N``) are replaced too. The columns are those
# :func:`app.b2b.supplier_request_hold_end.end_requests` reads.
REQUEST_COLUMNS = """
r.id::text AS id, r.code, r.status, r.mail_status, (r.supplier_ref IS NOT NULL) AS was_confirmed,
s.company_name AS supplier_name
"""
OWN_REQUESTS_SQL = f"""
SELECT {REQUEST_COLUMNS}
FROM booking.supplier_requests r JOIN booking.suppliers s ON s.id = r.supplier_id
WHERE r.partner_id = $1::uuid AND r.proposal_ref = $2 AND r.status = ANY($3::text[])
ORDER BY r.code
FOR UPDATE OF r
"""  # noqa: S608 — constant fragment
EARLIER_REQUESTS_SQL = f"""
SELECT {REQUEST_COLUMNS}
FROM booking.supplier_requests r JOIN booking.suppliers s ON s.id = r.supplier_id
WHERE r.partner_id = $1::uuid AND r.proposal_ref <> $2 AND r.status = ANY($3::text[])
  AND EXISTS (SELECT 1 FROM booking.supplier_request_items i
              WHERE i.supplier_request_id = r.id
                AND (i.quote_id = $4::uuid OR i.quote_id IN (SELECT f.provisional_quote_id
                                                             FROM booking.b2b_final_quotes f
                                                             WHERE f.hold_id = $5::uuid)))
ORDER BY r.code
FOR UPDATE OF r
"""  # noqa: S608 — constant fragment
# Like the case-cancel rule (app.ops.supplier_bookings.on_case_cancelled): bookings not yet confirmed by a supplier
# are cancelled; confirmed ones stay live until staff cancel them with the supplier and record its fee.
UNCONFIRMED_BOOKINGS_SQL = """
UPDATE booking.supplier_bookings SET status = 'cancelled', cancel_reason = $2, cancelled_at = now(), updated_by = $3
WHERE trip_case_id = $1::uuid AND status IN ('pending', 'requested')
RETURNING id::text AS id, code, status
"""
CONFIRMED_BOOKINGS_SQL = """
SELECT code FROM booking.supplier_bookings WHERE trip_case_id = $1::uuid AND status = 'confirmed' ORDER BY code
"""
MOVE_CASE_SQL = """
UPDATE booking.trip_cases SET start_date = $2, end_date = end_date + $3::int, pax = $4, pax_adults = $5,
       pax_children = $6
WHERE id = $1::uuid
"""
SEATS_SQL = "UPDATE booking.b2b_hold_lines SET seats = $2 WHERE hold_id = $1::uuid AND seats <> $2"
REPOINT_SQL = "UPDATE booking.b2b_holds SET quote_id = $2::uuid WHERE id = $1::uuid"


@dataclass(frozen=True)
class Party:
    adults: int
    children: int
    infants: int


@dataclass(frozen=True)
class Plan:
    """What an amendment asks (pure): the start shift, the parties, the lines to price."""

    shift: int
    old_party: Party
    new_party: Party
    lines: list[quotes.AskLine]


def _rooms(raw: Any) -> list[dict[str, Any]]:
    rooms = json.loads(raw) if isinstance(raw, str) else (raw or [])
    return [r for r in rooms if isinstance(r, dict)]


def plan(
    lines: list[Any],
    *,
    old_start: date,
    new_start: date | None,
    party: Party | None,
    child_ages: tuple[int, ...] | None = None,
) -> Plan:
    """The quote request of an amendment from the booking's quote lines (pure). Raises 422 :class:`Invalid`.

    Each line keeps the board it was sold at (``price_note.board.meal_plan``, AA-1153; none = the default board, as
    sold). The children's ages are not stored on a quote line: a line whose hotel priced children by age
    (``price_note.child_room``) needs them again (``child_ages``, one per child, else 422 ``amend_child_ages_needed``),
    so the amendment never prices them at another age band than the agency's; given ages go to every line with
    children."""
    if not lines:
        raise Invalid("nothing_to_amend", "the booking has no line to amend")
    if any(line["departure_id"] for line in lines):
        raise Invalid("amend_departure_line", "a line on a fixed departure moves by cancel and rebook, not here")
    parties = {Party(line["pax_adult"], line["pax_child"], line["pax_infant"]) for line in lines}
    old_party = max(parties, key=lambda p: (p.adults + p.children, p.infants))
    if party is not None and party != old_party and len(parties) > 1:
        raise Invalid("amend_mixed_party", "the lines carry different parties: change the dates only, or rebook")
    new_party = party or old_party
    shift = ((new_start or old_start) - old_start).days
    if shift == 0 and new_party == old_party:
        raise Invalid("nothing_to_amend", "the new start date and party are the booking's own")
    same_party = new_party == old_party
    ages = _ages(lines, new_party, child_ages)
    asks = []
    for line in lines:
        rooms = _rooms(line["rooms"]) if same_party else []
        ask = LineAsk(
            line_ref=line["line_ref"],
            component_id=line["component_id"],
            service_date=line["service_date"] + timedelta(days=shift),
            nights=line["nights"],
            adult=line["pax_adult"] if same_party else new_party.adults,
            child=line["pax_child"] if same_party else new_party.children,
            infant=line["pax_infant"] if same_party else new_party.infants,
            rooms=tuple(RoomAsk(r["occupancy"], int(r.get("count") or 1), r.get("room_type_id")) for r in rooms),
            meal_plan=line["meal_plan"] or None,
            child_ages=ages if (line["pax_child"] if same_party else new_party.children) else (),
            # AA-1447: a tour line priced by a DMC package stays with that DMC (the agency's pick, not today's default)
            dmc_supplier_id=line.get("package_supplier_id"),
            # AA-1448: a night priced by an AA hotel stays with it while AA still assigns that hotel to the night
            hotel_swaps=hotel_choice.parse_nights(line.get("aa_hotel_nights")),
        )
        asks.append(quotes.AskLine(ask=ask, rooms=rooms, departure_id=None))
    return Plan(shift=shift, old_party=old_party, new_party=new_party, lines=asks)


def _ages(lines: list[Any], party: Party, given: tuple[int, ...] | None) -> tuple[int, ...]:
    if given:
        if len(given) != party.children:
            raise Invalid("amend_child_ages_count", f"give one age per child ({party.children})")
        return tuple(given)
    if party.children and any(line["hotel_children"] for line in lines):
        raise Invalid(
            "amend_child_ages_needed", "a hotel of this booking prices children by age: give each child's age"
        )
    return ()


def request_ref(proposal_ref: str, number: int) -> str:
    """The key of an amendment's supplier requests (at most 64 characters, the agency ref cut first)."""
    suffix = f"{REF_SUFFIX}{number}"
    return f"{proposal_ref[: REF_MAX - len(suffix)]}{suffix}"


def _staff(exc: B2BError) -> Exception:
    return staff_error(exc)


async def _booking(conn: asyncpg.Connection, ref: str, *, lock: bool) -> Any:
    where = " AND c.code = $1" if not _is_uuid(ref) else " AND c.id = $1::uuid"
    row = await conn.fetchrow(BOOKING_SQL + where + (" FOR UPDATE OF h" if lock else ""), ref)
    if row is None:
        raise NotFound("booking_not_found", f"no confirmed agency booking {ref}")
    return row


def _is_uuid(value: str) -> bool:
    try:
        uuid.UUID(value)
    except (TypeError, ValueError):
        return False
    return True


def _note(text: str | None) -> str | None:
    clean = " ".join((text or "").split())
    if len(clean) > NOTE_MAX:
        raise Invalid("note_too_long", f"the note is at most {NOTE_MAX} characters")
    return clean or None


async def _check(conn: asyncpg.Connection, booking: Any, new_start: date | None) -> None:
    if booking["status"] not in AMENDABLE_CASE_STATUSES:
        raise Conflict("booking_not_amendable", f"{booking['code']} is {booking['status']}: nothing to amend")
    if await conn.fetchval(WAITING_SQL, booking["hold_id"]):
        raise Conflict(
            "amendment_waiting", "an amendment of this booking waits for its suppliers: apply or withdraw it"
        )
    if await conn.fetchval(REDUCED_SQL, booking["hold_id"]):
        raise Invalid("amend_after_reduction", "travellers were removed from a line: cancel and rebook instead")
    today = await ops_today(conn)
    if new_start is not None and today is not None and new_start < today:
        raise Invalid("amend_date_passed", f"the new start date is before today ({today})")


async def request_amendment(
    pool: asyncpg.Pool,
    staff: Staff,
    ref: str,
    *,
    start_date: date | None,
    party: Party | None,
    reason_code: str,
    note: str | None = None,
    child_ages: tuple[int, ...] | None = None,
    dry_run: bool = False,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Price the booking for new dates / party and ask its suppliers (or preview it with ``dry_run``)."""
    if reason_code not in REASONS:
        raise Invalid("invalid_reason_code", f"reason_code must be one of {', '.join(REASONS)}")
    note = _note(note)
    now = now or datetime.now(UTC)
    async with pool.acquire() as conn, conn.transaction():
        booking = await _booking(conn, ref, lock=True)
        await _check(conn, booking, start_date)
        try:
            wanted = plan(await conn.fetch(QUOTE_LINES_SQL, booking["quote_id"]), old_start=booking["start_date"],
                          new_start=start_date, party=party, child_ages=child_ages)  # fmt: skip
            if dry_run:
                return await _preview(conn, booking, wanted, now)
            await supplier_requests.require_timings(conn, now)
            stored = await _price(conn, booking, wanted, now)
        except B2BError as exc:
            raise _staff(exc) from None
        number = int(await conn.fetchval(COUNT_SQL, booking["hold_id"])) + 1
        key = request_ref(booking["proposal_ref"], number)
        states = await supplier_requests.open_for_quote(
            conn, partner_id=booking["partner_id"], proposal_ref=key, quote_id=stored.quote_id,
            actor=staff.cis_user_id[:128], now=now,
        )  # fmt: skip
        new_start = booking["start_date"] + timedelta(days=wanted.shift)
        old, new = wanted.old_party, wanted.new_party
        code = await conn.fetchval(
            INSERT_SQL, booking["hold_id"], booking["trip_case_id"], booking["partner_id"], key, reason_code,
            booking["quote_id"], stored.quote_id, booking["start_date"], new_start, old.adults, old.children,
            old.infants, new.adults, new.children, new.infants, booking["currency"].strip(),
            booking["total_b2b_price"], stored.total, staff.cis_user_id,
        )  # fmt: skip
        await audit.record(
            conn,
            actor_type="staff",
            actor_ref=staff.cis_user_id,
            action="b2b_booking.amendment_requested",
            entity_type="trip_case",
            entity_id=booking["trip_case_id"],
            after={"amendment": code, "start_date": new_start, "party": old.__dict__, "new_party": new.__dict__,
                   "quote_id": stored.quote_id, "reason_code": reason_code, "note": note,
                   "suppliers_asked": len(states)},
            entity_label=booking["code"],
            summary=f"Amendment {code} asked: start {booking['start_date']} -> {new_start},"
            f" {old.adults}+{old.children}+{old.infants} -> {new.adults}+{new.children}+{new.infants};"
            f" {len(states)} line(s) asked of their suppliers",
        )  # fmt: skip
        row = await _one(conn, booking["trip_case_id"], code)
        return await amendment_out(conn, staff, row)


async def _price(conn: asyncpg.Connection, booking: Any, wanted: Plan, now: datetime) -> quotes.StoredQuote:
    return await quotes.quote_in(
        conn,
        partner_id=booking["partner_id"],
        client_id=booking["m2m_client_id"],
        proposal_ref=booking["proposal_ref"],
        proposal_version=booking["proposal_version"],
        currency=booking["currency"].strip(),
        lines=wanted.lines,
        now=now,
    )


class _Rollback(Exception):
    """Leaves the dry run's savepoint (nothing it priced is kept)."""


async def _preview(conn: asyncpg.Connection, booking: Any, wanted: Plan, now: datetime) -> dict[str, Any]:
    out: dict[str, Any] = {}
    try:
        async with conn.transaction():
            stored = await _price(conn, booking, wanted, now)
            out = {
                "dry_run": True,
                "trip_case_code": booking["code"],
                "old_start_date": booking["start_date"],
                "new_start_date": booking["start_date"] + timedelta(days=wanted.shift),
                "old_party": wanted.old_party.__dict__,
                "new_party": wanted.new_party.__dict__,
                "old_total": quotes.money(Decimal(booking["total_b2b_price"]), booking["currency"].strip()),
                "quoted_total": quotes.money(stored.total, booking["currency"].strip()),
                "lines": [{"line_ref": x["line_ref"], "availability": x["availability"]}
                          for x in stored.body["lines"]],
            }  # fmt: skip
            raise _Rollback
    except _Rollback:
        pass
    return out


async def _one(conn: asyncpg.Connection, case_id: str, code: str) -> Any:
    row = await conn.fetchrow(ONE_SQL, case_id, code)
    if row is None:
        raise NotFound("amendment_not_found", f"no amendment {code} on this booking")
    return row


async def _verdicts(conn: asyncpg.Connection, quote_id: str, now: datetime | None = None) -> list[Any]:
    held = [
        {"line_no": r["line_no"], "line_ref": r["line_ref"], "held_as": r["availability"], "departure_id": None}
        for r in await conn.fetch(QUOTE_LINES_SQL, quote_id)
    ]
    found = await confirm_gate.verdicts(conn, quote_id, held)
    return await confirm_gate.mark_lapsed(conn, quote_id, found, now)


def _money(value: Any, currency: str) -> dict[str, str] | None:
    return None if value is None else quotes.money(Decimal(value), currency)


async def amendment_out(conn: asyncpg.Connection, staff: Staff, row: Any) -> dict[str, Any]:
    currency = row["currency"].strip()
    lines = None
    if row["status"] == WAITING:
        found = await _verdicts(conn, row["amend_quote_id"])
        lines = [{**v.out(), "basis": v.basis, "blocking": v.blocking} for v in found]
    show_money = staff.can("b2b_desk.read")
    return {
        "code": row["code"],
        "status": row["status"],
        "reason_code": row["reason_code"],
        "request_ref": row["request_ref"],
        "old_start_date": row["old_start_date"],
        "new_start_date": row["new_start_date"],
        "old_party": {"adults": row["old_adults"], "children": row["old_children"], "infants": row["old_infants"]},
        "new_party": {"adults": row["new_adults"], "children": row["new_children"], "infants": row["new_infants"]},
        "old_total": _money(row["old_total"], currency) if show_money else None,
        "quoted_total": _money(row["quoted_total"], currency) if show_money else None,
        "final_total": _money(row["final_total"], currency) if show_money else None,
        "quote_valid_until": row["quote_valid_until"],
        "requested_by": row["requested_by"],
        "requested_at": row["requested_at"],
        "decided_by": row["decided_by"],
        "decided_at": row["decided_at"],
        "lines": lines,
        "ready": lines is not None and not any(line["blocking"] for line in lines),
    }


async def list_amendments(conn: asyncpg.Connection, staff: Staff, ref: str) -> dict[str, Any]:
    booking = await _booking(conn, ref, lock=False)
    rows = await conn.fetch(AMENDMENTS_SQL, booking["trip_case_id"])
    return {"trip_case_code": booking["code"], "items": [await amendment_out(conn, staff, r) for r in rows]}


# ── Apply / withdraw ─────────────────────────────────────────────────────────────────────────────────────────────


async def _final(conn: asyncpg.Connection, row: Any, now: datetime) -> tuple[str, Decimal]:
    """The quote the booking will hold: the amendment quote, or its copy at the suppliers' new nets (same margin)."""
    rows = final_quote.repriceable(await conn.fetch(final_quote.ITEMS_SQL, row["amend_quote_id"]))
    if rows:
        quote, priced, items, new_net = await final_quote.price_quote(conn, row["amend_quote_id"], rows)
        if any(price != Decimal(line["b2b_price"]) for line, price, _ in priced):
            total = sum((price for _, price, _ in priced), start=Decimal("0"))
            digest = final_quote.final_hash(
                quote["price_hash"], quote["currency"], [(line["line_ref"], p) for line, p, _ in priced], total
            )
            ratios = final_quote.request_ratios(items, new_net)
            until = max(quote["valid_until"], now)
            final_id = await final_quote.copy_priced(
                conn, quote, priced, ratios, total=total, digest=digest, until=until, now=now
            )
            return final_id, total
    return row["amend_quote_id"], Decimal(row["quoted_total"])


async def _record_final(conn: asyncpg.Connection, staff: Staff, row: Any, final_id: str, total: Decimal) -> None:
    """The final quote row the agency reads (``Hold.final_quote``) and its ``hold.final_quote`` event."""
    held = Decimal(row["old_total"])
    guard = final_quote.hold_stage(final_quote.AFTER_HOLD, held, total)
    await conn.execute(
        final_quote.INSERT_FINAL_SQL, row["hold_id"], row["partner_id"], row["old_quote_id"], final_id,
        row["currency"].strip(), held, total, final_quote.direction(held, total), final_quote.APPLIED,
        staff.cis_user_id[:128], guard.stage, guard.held_total, guard.increase_pct, None, None,
    )  # fmt: skip
    await conn.execute(final_quote.EVENT_SQL, row["partner_id"], row["hold_id"], final_id, final_quote.APPLIED)


async def _release_old_supply(conn: asyncpg.Connection, staff: Staff, booking: Any, row: Any) -> dict[str, Any]:
    """The supply of the old dates / party: the booking's earlier supplier requests end ``superseded`` (the DMC that
    got the request e-mail gets the withdrawn e-mail, one audit row each); its supplier bookings not yet confirmed are
    cancelled (one audit row each); confirmed ones stay live, as on a case cancel, until staff cancel each with its
    supplier and record the supplier's fee. One staff notification lists them all."""
    earlier = await conn.fetch(EARLIER_REQUESTS_SQL, booking["partner_id"], row["request_ref"], list(LIVE_REQUESTS),
                               row["old_quote_id"], booking["hold_id"])  # fmt: skip
    replaced = await hold_end.end_requests(
        conn, list(earlier), reason="superseded", actor_type="staff", actor_ref=staff.cis_user_id,
        hold_id=booking["hold_id"], tell_staff=False,
    )  # fmt: skip
    cause = f"Amended by {row['code']}: new dates or party"
    cancelled = await conn.fetch(UNCONFIRMED_BOOKINGS_SQL, booking["trip_case_id"], cause, staff.cis_user_id)
    for sb in cancelled:
        await audit.record(
            conn,
            actor_type="staff",
            actor_ref=staff.cis_user_id,
            action="supplier_booking.cancelled",
            entity_type="supplier_booking",
            entity_id=sb["id"],
            before={"status": sb["status"]},
            after={"status": "cancelled", "amendment": row["code"]},
            entity_label=f"{booking['code']} {sb['code']}",
            summary=f"Cancelled {sb['code']}: {cause}",
        )
    confirmed = [r["code"] for r in await conn.fetch(CONFIRMED_BOOKINGS_SQL, booking["trip_case_id"])]
    told = [r["code"] for r in cancelled if r["status"] != "pending"]
    await track.advance_case(
        conn, {"id": booking["trip_case_id"], "code": booking["code"]}, cause=f"amendment {row['code']} applied"
    )
    if replaced or told or confirmed:
        await notifications.notify_staff(
            conn,
            type=NOTIFY_APPLIED,
            title=f"{booking['code']} amended ({row['code']}): release the old supply, then generate the bookings"
            " again",
            message=" ".join(filter(None, [
                f"Earlier requests withdrawn (the supplier is e-mailed when it got the request): {', '.join(replaced)}."
                if replaced else "",
                f"Requested supplier bookings for the old dates or party, now cancelled: {', '.join(told)}. Tell the"
                " supplier." if told else "",
                f"Confirmed supplier bookings for the old dates or party: {', '.join(confirmed)}. Cancel each with its"
                " supplier, then mark it cancelled with the supplier's fee." if confirmed else "",
            ])),
            entity_type="trip_case",
            entity_id=booking["trip_case_id"],
            data={"code": booking["code"], "amendment": row["code"], "requests": replaced,
                  "supplier_bookings": [r["code"] for r in cancelled], "to_cancel_with_supplier": confirmed},
        )  # fmt: skip
    return {"requests": replaced, "supplier_bookings": [r["code"] for r in cancelled],
            "to_cancel_with_supplier": confirmed}  # fmt: skip


async def apply_amendment(
    pool: asyncpg.Pool, staff: Staff, ref: str, code: str, now: datetime | None = None
) -> dict[str, Any]:
    """Every supplier of the amendment said yes: the booking holds its final quote and moves to the new dates /
    party (see the module notes)."""
    now = now or datetime.now(UTC)
    async with pool.acquire() as conn, conn.transaction():
        booking = await _booking(conn, ref, lock=True)
        row = await _one(conn, booking["trip_case_id"], code)
        if row["status"] == APPLIED:
            return await amendment_out(conn, staff, row)
        if row["status"] != WAITING:
            raise Conflict("amendment_closed", f"{code} is {row['status']}")
        if booking["status"] not in AMENDABLE_CASE_STATUSES:
            raise Conflict("booking_not_amendable", f"{booking['code']} is {booking['status']}: nothing to amend")
        if row["quote_valid_until"] <= now:
            raise Conflict("amendment_quote_expired", f"the price of {code} expired: withdraw it and ask again")
        blocked = confirm_gate.open_lines(await _verdicts(conn, row["amend_quote_id"], now))
        if blocked:
            raise _staff(confirm_gate.refusal(blocked))
        try:
            final_id, total = await _final(conn, row, now)
        except B2BError as exc:  # no FX rate for a new net's currency
            raise _staff(exc) from None
        await _record_final(conn, staff, row, final_id, total)
        await conn.execute(REPOINT_SQL, booking["hold_id"], final_id)
        new = Party(row["new_adults"], row["new_children"], row["new_infants"])
        await conn.execute(SEATS_SQL, booking["hold_id"], new.adults + new.children)
        shift = (row["new_start_date"] - row["old_start_date"]).days
        await conn.execute(MOVE_CASE_SQL, booking["trip_case_id"], row["new_start_date"], shift,
                           new.adults + new.children, new.adults, new.children)  # fmt: skip
        released = await _release_old_supply(conn, staff, booking, row)
        await conn.execute(DECIDE_SQL, row["id"], APPLIED, final_id, total, staff.cis_user_id)
        await audit.record(
            conn,
            actor_type="staff",
            actor_ref=staff.cis_user_id,
            action="b2b_booking.amended",
            entity_type="trip_case",
            entity_id=booking["trip_case_id"],
            before={"start_date": row["old_start_date"], "quote_id": row["old_quote_id"],
                    "total": str(row["old_total"])},
            after={"amendment": code, "start_date": row["new_start_date"], "quote_id": final_id, "total": str(total),
                   "party": new.__dict__, **released},
            entity_label=booking["code"],
            summary=f"Amendment {code} applied: start {row['old_start_date']} -> {row['new_start_date']},"
            f" total {row['old_total']} -> {total} {row['currency'].strip()} (the agency is told)",
        )  # fmt: skip
        log.info("b2b_amendment_applied case=%s amendment=%s final=%s", booking["trip_case_id"], code, final_id)
        return await amendment_out(conn, staff, await _one(conn, booking["trip_case_id"], code))


async def _withdraw(conn: asyncpg.Connection, row: Any, actor: str, reason: str, *, actor_type: str) -> None:
    """The amendment's own requests end the shared way (audit row, agency event, the DMC's withdrawn e-mail)."""
    own = await conn.fetch(OWN_REQUESTS_SQL, row["partner_id"], row["request_ref"], list(LIVE_REQUESTS))
    await hold_end.end_requests(
        conn, list(own), reason=reason, actor_type=actor_type, actor_ref=actor, hold_id=row["hold_id"]
    )
    await conn.execute(DECIDE_SQL, row["id"], WITHDRAWN, None, None, actor[:128])


async def withdraw_amendment(pool: asyncpg.Pool, staff: Staff, ref: str, code: str) -> dict[str, Any]:
    """Withdraw a waiting amendment: its own supplier requests end (``staff_withdrawn``); the booking is unchanged."""
    async with pool.acquire() as conn, conn.transaction():
        booking = await _booking(conn, ref, lock=True)
        row = await _one(conn, booking["trip_case_id"], code)
        if row["status"] == WITHDRAWN:
            return await amendment_out(conn, staff, row)
        if row["status"] != WAITING:
            raise Conflict("amendment_closed", f"{code} is {row['status']}")
        await _withdraw(conn, row, staff.cis_user_id, "staff_withdrawn", actor_type="staff")
        await audit.record(
            conn,
            actor_type="staff",
            actor_ref=staff.cis_user_id,
            action="b2b_booking.amendment_withdrawn",
            entity_type="trip_case",
            entity_id=booking["trip_case_id"],
            after={"amendment": code},
            entity_label=booking["code"],
            summary=f"Amendment {code} withdrawn; the booking keeps its dates and party",
        )
        return await amendment_out(conn, staff, await _one(conn, booking["trip_case_id"], code))


async def on_booking_cancelled(
    conn: asyncpg.Connection, hold_id: str, actor: str, *, actor_type: str = "system"
) -> int:
    """In the agency's (or staff's) cancel transaction: a waiting amendment is withdrawn with its requests (an applied
    amendment's requests are the booking's: :func:`app.b2b.supplier_request_hold_end.withdraw_for_hold` ends them)."""
    rows = await conn.fetch(HOLD_WAITING_SQL, hold_id)
    for row in rows:
        await _withdraw(conn, row, actor, "booking_cancelled", actor_type=actor_type)
    return len(rows)
