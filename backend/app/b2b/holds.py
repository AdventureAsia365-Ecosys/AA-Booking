"""B2B holds and their confirmation (AA-973, bk-020; contract booking.b2b.v1 ``/holds``).

- **Place** (``POST /holds``, scope ``hold``): the caller presents ``quote_id`` + ``price_hash`` for one proposal
  version. Idempotent twice over: on the ``Idempotency-Key`` (unique per partner; the same key for another request is
  422 ``invalid``) and on the proposal version (one ``active`` or ``confirmed`` set per ``(partner, proposal_ref,
  proposal_version)``: the same quote again returns that hold, another quote is 422 ``invalid`` until the first is
  released). A hash that is not the quote's, or a quote past ``valid_until``, is 409 ``price_changed`` (re-quote; the
  quote is honoured as quoted within its validity, no re-pricing). The departures of the lines are locked
  (``app.b2b.departures.lock_departures``) and counted; a line that does not fit is 422 ``sold_out`` and nothing is
  held. Length: policy parameter ``b2b_hold_hours`` (Pricing > Policy, bk-056), capped by the earliest departure
  start.
- **Re-hold limit** (AA-974, Fix A3): at most ``b2b_rehold_limit_per_day`` re-holds per UTC day, the next is 429
  ``rehold_limit``, counted two ways: per proposal ref (each hold after its first one, any version) and per departure
  (each hold of a departure after a hold of it placed the same day was let go, whatever the proposal ref, so a fresh
  ref per hold does not get around the limit).
- **Extend** (AA-974, Fix A8, ``POST /holds/{id}/extend``): at most ``b2b_hold_max_extensions`` times per hold (the
  table allows 0 or 1; 0 = never), + ``b2b_hold_extend_hours`` capped by the departure start and the DMC price hold
  (AA-1355); one more is 409 ``extend_limit`` (a retry with the same key returns the hold).
- **Policy values** (S279 L3, bk-056): the four hold values above are pricing policy parameters
  (:mod:`app.pricing.policy_values`, the value in force on the UTC day); a missing one is 503 ``unavailable``.
- **Read / release** (``GET``, ``DELETE /holds/{id}``): another partner's hold is 404. An ``active`` hold past
  ``expires_at`` reads as ``expired`` (the expiry job writes it later, ``app.b2b.expiry``). Release: active →
  ``released``; released / expired → no-op; confirmed → 422 (cancel the booking instead, ``app.b2b.cancellation``).
  AA-1383 (bk-088): a release (or the expiry it writes) withdraws the supplier requests only this hold needed
  (:mod:`app.b2b.supplier_request_hold_end`, reasons ``hold_released`` / ``hold_expired``).
  Every ``Hold`` answer also carries the quote it holds (AA-952, contract 1.2): ``price_hash``, ``currency``, ``fx``
  and each line's ``b2b_price`` (the CRM writes its AA lines from them after the client accepts and confirms with
  that hash after the deposit). Never a net cost or a supplier rate.
- **Served tours only** (AA-986 L5, root ADR 0015 decision 5): a new hold and a confirm refuse a ``tp:`` line whose
  tour is not served with 409 ``tour_not_served`` (``app.b2b.served``); replays and confirmed bookings are kept.
- **Confirm** (``POST /holds/{id}/confirm``, scope ``book``; memo seam 1): the only place Booking creates a commercial
  record for B2B. Expired / released → 410 ``hold_expired``; wrong hash → 409 ``price_changed``; a cancelled
  departure → 422 ``sold_out``; already confirmed → the same booking. Otherwise, in one transaction: a **B2B trip
  case** (``channel = 'b2b'``, no customer, ``party_tenant_id`` = the agency, ``source_system = 'crm'``, status
  ``confirmed``, ``idempotency_key = b2b_hold:<id>``), **one approved version** (channel ``b2b``, the quote's total,
  currency and FX lock) with one item and one cost row per line (net from the quote, never shown to the agency), the
  hold ``confirmed`` with the cancellation policy in force that day locked on it (AA-974; written first, so the
  ``line.confirmed`` events name the booking), the lines held from AA's contracted space confirmed (AA-1358: named),
  and the ``on_request`` lines opened on the on-request desk with their answer deadline (AA-975, ``app.b2b.desk``).
- **Supplier gate** (AA-1358, PR-33 step 3 to 4, :mod:`app.b2b.confirm_gate`): a line without its suppliers' yes
  makes the confirm 409 ``supplier_not_confirmed`` (the open ``lines``, one audit row, nothing else written).
- **Final quote** (AA-1359, PR-33 R3, :mod:`app.b2b.final_quote`): once every supplier said yes and one gave a new
  net, Booking prices the hold's quote again (same margin) and re-points the hold at the final quote at once, lower
  or higher (business owner decision D4b = C; the agency is told by the event ``hold.final_quote``). A confirm
  presenting the provisional hash books at the final quote after a fall; a rise is 409 ``final_quote_changed`` (AA-1355,
  ADR 0024 7d). The hold is kept at the new price ``b2b_hold_after_price_change_hours``, never past the DMC price hold
  (:mod:`app.terms.price_hold`, bk-089). A hold placed on a quote whose suppliers already answered
  is priced again at the place. Every ``Hold`` answer carries ``final_quote`` (1.18; null when the hold was never
  priced again).

No personal data anywhere: seats and pax are counts, the proposal ref and deposit ref are opaque CRM ids.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

import asyncpg

from app import audit
from app.agency_billing import booking_invoices
from app.b2b import (
    auto_accept,
    cancellation,
    confirm_gate,
    departures,
    desk,
    final_quote,
    hold_answer,
    plan_span,
    room_hold,
    sale_dmc,
    served,
    supplier_request_hold_end,
)
from app.b2b.components import PREFIX_PLAN, PREFIX_ROOM, PREFIX_SERVICE, parse_component
from app.b2b.errors import B2BError
from app.pricing import policy_values
from app.terms import price_hold

log = logging.getLogger(__name__)

# The contract Hold answer (split out: file size limit); the names stay here for the callers and tests.
_hold_out = hold_answer.hold_out
_hold_policy = hold_answer.hold_policy
EXTEND_REASONS = ("payment_claimed", "client_recheck")
REHOLD_SQL = """
SELECT count(*) FILTER (WHERE created_at >= $3)::int AS today, min(created_at) AS first
FROM booking.b2b_holds WHERE partner_id = $1::uuid AND proposal_ref = $2
"""
# Holds of this partner on one of the departures, placed today and let go (released, expired, or active past expiry):
# each one makes the next hold of that departure a re-hold (per departure, whatever the proposal ref).
DEPARTURE_REHOLD_SQL = """
SELECT l.departure_id::text AS departure_id, count(DISTINCT h.id)::int AS dropped
FROM booking.b2b_holds h
JOIN booking.b2b_hold_lines l ON l.hold_id = h.id
WHERE h.partner_id = $1::uuid AND l.departure_id = ANY($2::uuid[]) AND h.created_at >= $3
  AND (h.status IN ('released', 'expired') OR (h.status = 'active' AND h.expires_at <= $4))
GROUP BY l.departure_id
ORDER BY dropped DESC, l.departure_id
LIMIT 1
"""
CASE_KEY_PREFIX = "b2b_hold:"
ACTOR_PREFIX = "m2m:"

EFFECTIVE_STATUS = "CASE WHEN h.status = 'active' AND h.expires_at <= now() THEN 'expired' ELSE h.status END"
HOLD_SQL = f"""
SELECT h.id::text AS id, h.partner_id::text AS partner_id, h.quote_id::text AS quote_id, h.proposal_ref,
       h.proposal_version, h.idempotency_key, h.status AS stored_status, {EFFECTIVE_STATUS} AS status, h.expires_at,
       h.extended_count, h.extend_idempotency_key, h.trip_case_id::text AS trip_case_id, h.deposit_ref,
       h.cancellation_policy_id::text AS cancellation_policy_id, h.confirmed_at
FROM booking.b2b_holds h
"""  # noqa: S608 — constant fragment
LINES_SQL = """
SELECT line_no, line_ref, departure_id::text AS departure_id, seats, held_as, status
FROM booking.b2b_hold_lines WHERE hold_id = $1::uuid ORDER BY line_no
"""
QUOTE_SQL = """
SELECT id::text AS id, proposal_ref, proposal_version, currency::text AS currency, fx_rate_per_usd, fx_as_of,
       total_b2b_price, price_hash::text AS price_hash, valid_until
FROM booking.b2b_quotes WHERE id = $1::uuid AND partner_id = $2::uuid
"""
# AA-1037 G4 (credit stop): the agency's billing status (bk-042, the same view CIS reads). past_due = its oldest
# overdue agency invoice is past the agency's suspend_after_days (billing_terms, else the default row).
BILLING_STATUS_SQL = """
SELECT status, oldest_overdue_days, overdue_invoices, suspend_after_days
FROM booking.v_tenant_billing_status WHERE tenant_id = $1::uuid
"""
CREDIT_STOP_STATUS = "past_due"
# AA-1013: the names staff read on the B2B case's items (the tour, the hotel room, the service), not component ids.
PLAN_TITLES_SQL = "SELECT source_id, title::text AS title FROM catalog.v_tour WHERE source_id = ANY($1::text[])"
ROOM_TITLES_SQL = (
    "SELECT t.id::text AS id, h.name || ' · ' || t.name AS title FROM booking.hotel_room_types t"
    " JOIN booking.hotels h ON h.id = t.hotel_id WHERE t.id = ANY($1::uuid[])"
)
SERVICE_TITLES_SQL = "SELECT id::text AS id, title FROM booking.services WHERE id = ANY($1::uuid[])"
KIND_LABELS = {"trip_plan": "Trip plan", "hotel_room": "Hotel room"}
QUOTE_LINES_SQL = """
SELECT line_no, line_ref, component_id, component_kind, service_date, nights, pax_adult, pax_child,
       departure_id::text AS departure_id, net_cost_usd, supplier_rate_ids::text[] AS supplier_rate_ids, availability,
       price_version_id, operating_supplier_id::text AS operating_supplier_id
FROM booking.b2b_quote_lines WHERE quote_id = $1::uuid ORDER BY line_no
"""


@dataclass(frozen=True)
class Caller:
    """Who acts: the partner row id, its agency tenant and the M2M client (``app.b2b.access.B2BContext``).

    AA-1075 (bk-11): ``staff_ref`` is set when AA staff act for the agency (``app.b2b.desk_bookings``): the quote and
    hold still carry the partner's M2M client (the CHECKs of bk-019 / bk-020), the audit rows name the staff member and
    the trip case is stamped ``entered_via = 'staff'``."""

    partner_id: str
    tenant_id: str
    client_id: str
    staff_ref: str | None = None
    # The staff member who keyed the booking in, when another one confirms it (an approved price override); the
    # trip case names this person (``entered_by``), the audit rows the one acting (``staff_ref``).
    entered_by: str | None = None

    @property
    def actor(self) -> str:
        return self.staff_ref or f"{ACTOR_PREFIX}{self.client_id}"

    @property
    def actor_type(self) -> str:
        return "staff" if self.staff_ref else "system"


def _id(value: str) -> str | None:
    try:
        return str(uuid.UUID(value))
    except ValueError:
        return None


async def hold_policy(conn: asyncpg.Connection, on: date) -> policy_values.Policy:
    """The pricing policy in force on ``on`` with the four hold values present (S279 L3, bk-056): ``b2b_hold_hours``,
    ``b2b_hold_extend_hours``, ``b2b_hold_max_extensions``, ``b2b_rehold_limit_per_day``. A missing one is AA-side
    data missing: 503 ``unavailable`` (like a missing pricing rule); there is no fallback value in code."""
    try:
        policy = await policy_values.load(conn, on)
        policy.b2b_hold_hours, policy.b2b_hold_extend_hours  # noqa: B018
        policy.b2b_hold_max_extensions, policy.b2b_rehold_limit_per_day  # noqa: B018
    except policy_values.PolicyUnavailable as exc:
        log.warning("b2b_hold_policy_unavailable error=%s", exc)
        raise B2BError("unavailable", "hold policy is not available") from None
    return policy


async def _rehold_limit(conn: asyncpg.Connection, now: datetime) -> int:
    return (await hold_policy(conn, now.astimezone(UTC).date())).b2b_rehold_limit_per_day


def day_start(now: datetime) -> datetime:
    """00:00 UTC of ``now``'s UTC day (the re-hold limit's day)."""
    return datetime.combine(now.astimezone(UTC).date(), datetime.min.time(), tzinfo=UTC)


async def _lock_proposal(conn: asyncpg.Connection, caller: Caller, proposal_ref: str) -> None:
    """Serialise the holds of one (partner, proposal ref) for the rest of the transaction (advisory lock), so two
    concurrent re-holds cannot both pass the daily count."""
    await conn.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended($1 || ':' || $2, 974))", caller.partner_id, proposal_ref
    )


async def _check_rehold_limit(conn: asyncpg.Connection, caller: Caller, proposal_ref: str, now: datetime) -> None:
    """Fix A3: a proposal ref may be held again (a "re-hold": any hold after its first one, whatever its version) at
    most ``b2b_rehold_limit_per_day`` times per UTC day; the next is 429 ``rehold_limit`` with ``retry_after_s`` until
    00:00 UTC. Idempotent answers (same key, same version) never reach this check."""
    start = day_start(now)
    counts = await conn.fetchrow(REHOLD_SQL, caller.partner_id, proposal_ref, start)
    if counts is None or counts["first"] is None:
        return  # the proposal's first hold is not a re-hold
    reholds_today = int(counts["today"]) - (1 if counts["first"] >= start else 0)
    limit = await _rehold_limit(conn, now)
    if reholds_today >= limit:
        log.info("b2b_rehold_limit partner=%s reholds_today=%s limit=%s", caller.partner_id, reholds_today, limit)
        raise _rehold_refused(
            start, now, f"this proposal was held again {reholds_today} times today (limit {limit} a day)"
        )


def _rehold_refused(start: datetime, now: datetime, message: str) -> B2BError:
    retry = max(int((start + timedelta(days=1) - now).total_seconds()), 1)
    return B2BError("rehold_limit", f"{message}; try after 00:00 UTC", retry_after_s=retry)


async def _check_departure_rehold_limit(
    conn: asyncpg.Connection, caller: Caller, departure_ids: list[str], now: datetime
) -> None:
    """Fix A3 per departure: a hold that follows a hold of the same departure the partner placed today and let go is a
    re-hold of that departure; once the partner let ``b2b_rehold_limit_per_day`` + 1 such holds go today (so the
    limit's re-holds are used), the next hold of it is 429 ``rehold_limit``. Runs under the departure locks, so two
    concurrent holds of one departure are counted one after the other."""
    if not departure_ids:
        return
    start = day_start(now)
    worst = await conn.fetchrow(DEPARTURE_REHOLD_SQL, caller.partner_id, sorted(departure_ids), start, now)
    if worst is None:
        return
    limit = await _rehold_limit(conn, now)
    if int(worst["dropped"]) > limit:
        log.info(
            "b2b_rehold_limit partner=%s departure=%s dropped_today=%s limit=%s",
            caller.partner_id,
            worst["departure_id"],
            worst["dropped"],
            limit,
        )
        raise _rehold_refused(
            start,
            now,
            f"departure {worst['departure_id']} was held again {int(worst['dropped'])} times today"
            f" (limit {limit} a day)",
        )


async def check_credit(conn: asyncpg.Connection, caller: Caller) -> None:
    """AA-1037 G4 (credit stop, like a wholesaler suspending credit on overdue invoices): while the agency's billing
    status is ``past_due`` (bk-042 ``booking.v_tenant_billing_status``: its oldest overdue agency invoice is past
    ``suspend_after_days``), a new hold is 409 ``credit_hold_overdue``. Replays and confirms of holds placed before
    are still answered, and the status clears as soon as the payments that settle the invoices are approved."""
    row = await conn.fetchrow(BILLING_STATUS_SQL, caller.tenant_id)
    if row is None or row["status"] != CREDIT_STOP_STATUS:
        return
    log.info(
        "b2b_hold_credit_stop partner=%s overdue_days=%s invoices=%s",
        caller.partner_id,
        row["oldest_overdue_days"],
        row["overdue_invoices"],
    )
    raise B2BError(
        "credit_hold_overdue",
        f"new holds are paused: {int(row['overdue_invoices'])} AA invoice(s) overdue, the oldest by"
        f" {int(row['oldest_overdue_days'])} days (credit terms: {row['suspend_after_days']} days);"
        " holds resume once the overdue invoices are paid",
    )


async def _find(conn: asyncpg.Connection, caller: Caller, hold_id: str, *, lock: bool = False) -> Any:
    ident = _id(hold_id)
    row = None
    if ident is not None:
        row = await conn.fetchrow(
            HOLD_SQL + " WHERE h.id = $1::uuid AND h.partner_id = $2::uuid" + (" FOR UPDATE" if lock else ""),
            ident,
            caller.partner_id,
        )
    if row is None:
        raise B2BError("not_found", "hold not found")
    return row


async def _quote(conn: asyncpg.Connection, caller: Caller, quote_id: str) -> Any:
    ident = _id(quote_id)
    row = await conn.fetchrow(QUOTE_SQL, ident, caller.partner_id) if ident else None
    if row is None:
        raise B2BError("not_found", "quote not found")
    return row


def _same_hash(quote: Any, price_hash: str, replaced: frozenset[str] | set[str] = frozenset()) -> None:
    """409 ``price_changed`` unless ``price_hash`` is the quote's (or, on a confirm, AA-1359: the hash of a provisional
    quote a final quote of the hold replaced)."""
    if quote["price_hash"] != price_hash and price_hash not in replaced:
        raise B2BError(
            "price_changed",
            "price_hash is not the quote's; re-quote or present the quote's hash",
            price_hash=quote["price_hash"],
        )


# ── Place ────────────────────────────────────────────────────────────────────


async def create_hold(
    pool: asyncpg.Pool,
    caller: Caller,
    *,
    quote_id: str,
    price_hash: str,
    proposal_ref: str,
    proposal_version: int,
    idempotency_key: str,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Place (or return) the hold set of one proposal version; the contract ``Hold`` body. Raises B2BError."""
    for attempt in (1, 2):
        try:
            async with pool.acquire() as conn, conn.transaction():
                return await _create(
                    conn,
                    caller,
                    quote_id=quote_id,
                    price_hash=price_hash,
                    proposal_ref=proposal_ref,
                    proposal_version=proposal_version,
                    idempotency_key=idempotency_key,
                    now=now or datetime.now(UTC),
                    settle=True,
                )
        except asyncpg.UniqueViolationError:
            # A concurrent request with the same key or for the same proposal version won the insert: the second pass
            # answers from the winner (same request → its hold; another request → 422).
            if attempt == 2:
                raise
    raise AssertionError("unreachable")  # pragma: no cover


async def place_in(
    conn: asyncpg.Connection,
    caller: Caller,
    *,
    quote_id: str,
    price_hash: str,
    proposal_ref: str,
    proposal_version: int,
    idempotency_key: str,
    now: datetime,
) -> dict[str, Any]:
    """:func:`create_hold` inside the caller's transaction (AA-1075: the staff desk books in one transaction)."""
    return await _create(
        conn,
        caller,
        quote_id=quote_id,
        price_hash=price_hash,
        proposal_ref=proposal_ref,
        proposal_version=proposal_version,
        idempotency_key=idempotency_key,
        now=now,
    )


async def _create(
    conn: asyncpg.Connection,
    caller: Caller,
    *,
    quote_id: str,
    price_hash: str,
    proposal_ref: str,
    proposal_version: int,
    idempotency_key: str,
    now: datetime,
    settle: bool = False,
) -> dict[str, Any]:
    replay = await _replay(conn, caller, idempotency_key, quote_id, proposal_ref, proposal_version)
    if replay is not None:
        return await _hold_out(conn, replay)

    quote = await _quote(conn, caller, quote_id)
    if (quote["proposal_ref"], quote["proposal_version"]) != (proposal_ref, proposal_version):
        raise B2BError("invalid", "proposal_ref / proposal_version are not the quote's")
    _same_hash(quote, price_hash)
    if quote["valid_until"] <= now:
        raise B2BError("price_changed", "the quote has expired; re-quote", price_hash=quote["price_hash"])

    await _lock_proposal(conn, caller, proposal_ref)
    # Write down holds of this proposal version that are already past their expiry, so they free the version.
    await conn.execute(
        "UPDATE booking.b2b_holds SET status = 'expired', expired_at = now() WHERE partner_id = $1::uuid"
        " AND proposal_ref = $2 AND proposal_version = $3 AND status = 'active' AND expires_at <= now()",
        caller.partner_id,
        proposal_ref,
        proposal_version,
    )
    current = await conn.fetchrow(
        HOLD_SQL + " WHERE h.partner_id = $1::uuid AND h.proposal_ref = $2 AND h.proposal_version = $3"
        " AND h.status IN ('active', 'confirmed') FOR UPDATE",
        caller.partner_id,
        proposal_ref,
        proposal_version,
    )
    if current is not None:
        if not await _holds_quote(conn, current, quote["id"]):
            raise B2BError(
                "invalid",
                f"hold {current['id']} already holds this proposal version ({current['stored_status']});"
                " release it before holding another quote",
            )
        return await _hold_out(conn, current)

    # AA-1037 G4: no new hold while the agency's AA invoices are overdue past its credit terms (replays above still
    # answer).
    await check_credit(conn, caller)
    lines = await conn.fetch(QUOTE_LINES_SQL, quote["id"])
    # AA-986 L5: no new hold on a tour that left the catalog (a replay still answers); AA-1189 D2: nor off-assortment
    await served.require_served(conn, [(r["line_ref"], r["component_id"]) for r in lines], sale=caller)
    if not lines:  # AA-1466: a quote whose every line waits for a new price option pick holds nothing
        raise B2BError("invalid", "the quote has no line to hold; re-quote with a price option the tour offers")
    # AA-1466 (BK-06): the sale as quoted still stands (its price option, its operator) and the tour can operate.
    await sale_dmc.check_at_hold(conn, caller.partner_id, quote, lines, now)
    await _check_rehold_limit(conn, caller, proposal_ref, now)
    asks = [
        departures.SeatAsk(
            line_ref=r["line_ref"],
            component_id=r["component_id"],
            service_date=r["service_date"],
            departure_id=r["departure_id"],
            seats=departures.seats(r["pax_adult"], r["pax_child"]),
        )
        for r in lines
    ]
    result, locked = await departures.lock_departures(conn, asks, today=now.date(), partner_id=caller.partner_id)
    await _check_departure_rehold_limit(conn, caller, list(locked), now)
    for ask, (availability, _, why) in zip(asks, result, strict=True):
        if availability == departures.SOLD_OUT:
            raise B2BError("sold_out", f"line {ask.line_ref}: {why}")
    # AA-1091 (ADR 0005b Q9): a quote's on-request line is held on request; AA-1153 B8: a room line the quote answered
    # available is held available only while its DMC's allotment / free sale still holds it (app.b2b.room_hold).
    result = await room_hold.held(conn, quote["id"], lines, result, today=now.astimezone(UTC).date())
    expires_at = now + timedelta(hours=(await hold_policy(conn, now.astimezone(UTC).date())).b2b_hold_hours)
    for dep_id in {d for _, d, _ in result if d}:
        expires_at = min(expires_at, departures.start_of(locked[dep_id]["start_date"]))

    hold_id = await conn.fetchval(
        "INSERT INTO booking.b2b_holds (partner_id, m2m_client_id, quote_id, proposal_ref, proposal_version,"
        " idempotency_key, expires_at, created_at) VALUES ($1::uuid, $2, $3::uuid, $4, $5, $6, $7, $8)"
        " RETURNING id::text",
        caller.partner_id,
        caller.client_id,
        quote["id"],
        proposal_ref,
        proposal_version,
        idempotency_key,
        expires_at,
        now,
    )
    await conn.executemany(
        "INSERT INTO booking.b2b_hold_lines (hold_id, line_no, line_ref, departure_id, seats, held_as, status)"
        " VALUES ($1::uuid, $2, $3, $4::uuid, $5, $6, $6)",
        [
            # seats count only on a departure (column comment: 0 without one); usage filters by departure anyway
            (hold_id, r["line_no"], ask.line_ref, dep_id, ask.seats if dep_id else 0, availability)
            for r, ask, (availability, dep_id, _) in zip(lines, asks, result, strict=True)
        ],
    )
    await audit.record(
        conn,
        actor_type=caller.actor_type,
        actor_ref=caller.actor,
        action="b2b_hold.placed",
        entity_type="b2b_hold",
        entity_id=hold_id,
        after={
            "quote_id": quote["id"],
            "proposal_version": proposal_version,
            "expires_at": expires_at,
            "lines": [
                {"line_ref": a.line_ref, "held_as": av, "departure_id": d}
                for a, (av, d, _) in zip(asks, result, strict=True)
            ],
        },
        entity_label=f"hold {hold_id[:8]}",
        summary=f"B2B hold of {len(lines)} lines until {expires_at.isoformat(timespec='minutes')}",
    )
    log.info("b2b_hold_placed hold=%s partner=%s lines=%s", hold_id, caller.partner_id, len(lines))
    if settle:
        # AA-1359: the quote's suppliers may already have answered (at a new net): price the hold again now.
        await final_quote.settle_hold(conn, hold_id, caller.actor, now, at_placement=True)  # stage at_hold
    return await _hold_out(conn, await conn.fetchrow(HOLD_SQL + " WHERE h.id = $1::uuid", hold_id))


async def _replay(
    conn: asyncpg.Connection, caller: Caller, key: str, quote_id: str, proposal_ref: str, proposal_version: int
) -> Any:
    """The hold this ``Idempotency-Key`` already made, or None; 422 ``invalid`` when it was made for another request."""
    replay = await conn.fetchrow(HOLD_SQL + " WHERE h.partner_id = $1::uuid AND h.idempotency_key = $2",
                                 caller.partner_id, key)  # fmt: skip
    if replay is None:
        return None
    same = (replay["proposal_ref"], replay["proposal_version"]) == (proposal_ref, proposal_version)
    if not same or not await _holds_quote(conn, replay, _id(quote_id)):
        raise B2BError("invalid", "this Idempotency-Key was already used for another request")
    return replay


async def _holds_quote(conn: asyncpg.Connection, hold: Any, quote_id: str | None) -> bool:
    """The hold holds ``quote_id``: its own quote, or (AA-1359) the provisional quote its final quote replaced."""
    if quote_id is None:
        return False
    return hold["quote_id"] == quote_id or quote_id in await final_quote.provisional_of(conn, hold["id"])


# ── Read / release ───────────────────────────────────────────────────────────


async def get_hold(pool: asyncpg.Pool, caller: Caller, hold_id: str) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return await _hold_out(conn, await _find(conn, caller, hold_id))


async def release_hold(pool: asyncpg.Pool, caller: Caller, hold_id: str) -> None:
    async with pool.acquire() as conn, conn.transaction():
        hold = await _find(conn, caller, hold_id, lock=True)
        if hold["stored_status"] == "confirmed":
            raise B2BError("invalid", "the hold is confirmed; cancel the booking instead")
        if hold["status"] != "active":
            if hold["stored_status"] == "active":  # past expiry, not yet written by the job
                await conn.execute(
                    "UPDATE booking.b2b_holds SET status = 'expired', expired_at = now() WHERE id = $1::uuid",
                    hold["id"],
                )
                await _end_requests(conn, caller, hold["id"], "hold_expired")
            return
        await conn.execute(
            "UPDATE booking.b2b_holds SET status = 'released', released_at = now() WHERE id = $1::uuid", hold["id"]
        )
        await _end_requests(conn, caller, hold["id"], "hold_released")
        await audit.record(
            conn,
            actor_type=caller.actor_type,
            actor_ref=caller.actor,
            action="b2b_hold.released",
            entity_type="b2b_hold",
            entity_id=hold["id"],
            before={"status": "active"},
            after={"status": "released"},
            entity_label=f"hold {hold['id'][:8]}",
            summary="B2B hold released by the agency",
        )
    log.info("b2b_hold_released hold=%s partner=%s", hold["id"], caller.partner_id)


async def _end_requests(conn: asyncpg.Connection, caller: Caller, hold_id: str, reason: str) -> None:
    """AA-1383 (bk-088): the supplier requests only this hold needed end with it (no more reminders to the DMC)."""
    await supplier_request_hold_end.withdraw_for_hold(
        conn, hold_id, reason=reason, actor_type=caller.actor_type, actor_ref=caller.actor
    )


# ── Extend once (AA-974, Fix A8) ─────────────────────────────────────────────


async def extend_hold(
    pool: asyncpg.Pool,
    caller: Caller,
    hold_id: str,
    *,
    reason: str,
    idempotency_key: str,
) -> dict[str, Any]:
    """``POST /holds/{id}/extend`` (scope ``hold``): an active hold gains ``b2b_hold_extend_hours`` on its expiry,
    capped by the earliest departure start, at most ``b2b_hold_max_extensions`` times (0 or 1). A retry with the same
    ``Idempotency-Key`` returns the hold; any other extend past the limit is 409 ``extend_limit``, as is an extend that
    would not move the expiry (the hold already runs until its departure starts, or, once a final quote passed a new
    price on, until the DMC price hold that final quote was kept on lapses:
    :func:`app.terms.price_hold.capped_extension`). Expired / released → 410
    ``hold_expired``; confirmed → 422.

    Like confirm, it locks the hold, then its departures, and judges expiry on the clock read after the locks: a hold
    that expired while the extend waited is 410, so a place that already counted those seats as free keeps them."""
    if reason not in EXTEND_REASONS:
        raise B2BError("invalid", f"reason must be one of {', '.join(EXTEND_REASONS)}")
    async with pool.acquire() as conn, conn.transaction():
        hold = await _find(conn, caller, hold_id, lock=True)
        extended = int(hold["extended_count"])
        if extended >= 1 and hold.get("extend_idempotency_key") == idempotency_key:
            return await _hold_out(conn, hold)
        policy = await hold_policy(conn, await policy_values.today_utc(conn))
        if extended >= policy.b2b_hold_max_extensions:
            if extended:
                raise B2BError("extend_limit", "this hold was already extended; a hold is extended at most once")
            raise B2BError("extend_limit", "holds cannot be extended (pricing policy)")
        if hold["stored_status"] == "confirmed":
            raise B2BError("invalid", "the hold is confirmed; there is nothing to extend")
        if hold["status"] != "active":
            raise B2BError("hold_expired", f"the hold is {hold['status']}; place a new hold")
        rows = await _recheck_under_lock(conn, hold, await conn.fetch(LINES_SQL, hold["id"]))
        new_expiry = hold["expires_at"] + timedelta(hours=policy.b2b_hold_extend_hours)
        for row in rows.values():
            new_expiry = min(new_expiry, departures.start_of(row["start_date"]))
        if new_expiry <= hold["expires_at"]:
            raise B2BError("extend_limit", "the hold already runs until its departure starts; it cannot be extended")
        # AA-1355 (root ADR 0024 decision 12): after a price change, never past the DMC price hold it was kept on.
        new_expiry = await price_hold.capped_extension(
            conn, hold["id"], hold["quote_id"], hold["expires_at"], new_expiry
        )
        await conn.execute(
            "UPDATE booking.b2b_holds SET expires_at = $2, extended_count = extended_count + 1, extended_at = now(),"
            " extend_reason = $3,"
            " extend_idempotency_key = $4 WHERE id = $1::uuid",
            hold["id"],
            new_expiry,
            reason,
            idempotency_key,
        )
        await audit.record(
            conn,
            actor_type=caller.actor_type,
            actor_ref=caller.actor,
            action="b2b_hold.extended",
            entity_type="b2b_hold",
            entity_id=hold["id"],
            before={"expires_at": hold["expires_at"], "extended_count": extended},
            after={"expires_at": new_expiry, "extended_count": extended + 1, "reason": reason},
            entity_label=f"hold {hold['id'][:8]}",
            summary=f"B2B hold extended ({reason}) until {new_expiry.isoformat(timespec='minutes')}",
        )
        out = await _hold_out(conn, await conn.fetchrow(HOLD_SQL + " WHERE h.id = $1::uuid", hold["id"]))
    log.info("b2b_hold_extended hold=%s partner=%s reason=%s", hold["id"], caller.partner_id, reason)
    return out


# ── Confirm → B2B trip case + approved version ───────────────────────────────


async def _booking_out(conn: asyncpg.Connection, hold: Any) -> dict[str, Any]:
    code = await conn.fetchval("SELECT code FROM booking.trip_cases WHERE id = $1::uuid", hold["trip_case_id"])
    lines = await conn.fetch(LINES_SQL, hold["id"])
    return {
        "booking_id": hold["trip_case_id"],
        "hold_id": hold["id"],
        "trip_case_code": code,
        "lines": [{"line_ref": r["line_ref"], "status": r["status"]} for r in lines],
    }


def _cents(value: Decimal) -> Decimal:
    return Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


async def confirm_hold(
    pool: asyncpg.Pool,
    caller: Caller,
    hold_id: str,
    *,
    price_hash: str,
    deposit_ref: str | None,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    """Confirm an active hold (contract ``Booking`` body). Idempotent on the hold itself: a confirmed hold returns its
    booking whatever ``Idempotency-Key`` the retry carries (the key is kept in the audit row)."""
    async with pool.acquire() as conn, conn.transaction():
        await _settle_before_confirm(conn, caller, hold_id)
    gate = confirm_gate.audit_refusal(pool, hold_id, caller.actor_type, caller.actor)  # AA-1358: after the rollback
    async with gate, pool.acquire() as conn, conn.transaction():
        out, code = await confirm_in(
            conn, caller, hold_id, price_hash=price_hash, deposit_ref=deposit_ref, idempotency_key=idempotency_key
        )
    log.info("b2b_hold_confirmed hold=%s trip_case=%s partner=%s", out["hold_id"], code, caller.partner_id)
    return out


async def _settle_before_confirm(conn: asyncpg.Connection, caller: Caller, hold_id: str) -> None:
    """AA-1359 backstop: price the hold again from its suppliers' confirmed nets before the agency confirms it. A
    supplier answer prices it at once, but the suppliers can also become "all confirmed" another way (staff withdraw
    the last open request, a request is cancelled): the confirm must never book at the provisional price then. Its own
    transaction, so the final quote (applied at once, D4b = C) stays when the confirm is refused for another reason.
    The staff desk (``confirm_in`` direct) books its keyed quote and is not re-priced."""
    hold = await _find(conn, caller, hold_id, lock=True)
    if hold["stored_status"] != "confirmed" and hold["status"] == "active":
        await final_quote.settle_hold(conn, hold["id"], caller.actor)


async def confirm_in(
    conn: asyncpg.Connection,
    caller: Caller,
    hold_id: str,
    *,
    price_hash: str,
    deposit_ref: str | None,
    idempotency_key: str | None = None,
    supplier_override: str | None = None,
) -> tuple[dict[str, Any], str]:
    """:func:`confirm_hold` inside the caller's transaction (AA-1075: the staff desk books in one transaction).
    Returns the contract ``Booking`` body and the trip case code. ``supplier_override``: see ``confirm_gate``."""
    hold = await _find(conn, caller, hold_id, lock=True)
    quote = await _quote(conn, caller, hold["quote_id"])
    # AA-1359 (D4b = C): the provisional hash of a hold priced again still confirms, at the final quote it holds,
    # unless the final price is higher than the one that hash names (ADR 0024 7d: 409 final_quote_changed).
    replaced = await final_quote.replaced_hashes(conn, hold["id"]) if quote["price_hash"] != price_hash else set()
    _same_hash(quote, price_hash, replaced)
    if hold["stored_status"] == "confirmed":
        out = await _booking_out(conn, hold)
        return out, out["trip_case_code"]
    if hold["status"] != "active":  # 410 before the unseen-rise 409 (an unknown hash was 409 price_changed above)
        raise B2BError("hold_expired", f"the hold is {hold['status']}; place a new hold")
    if price_hash in replaced:  # a live hold only: a rise the agency has not seen (ADR 0024 7d)
        await final_quote.refuse_unseen_rise(conn, hold["id"], price_hash, quote)
    lines = await conn.fetch(QUOTE_LINES_SQL, quote["id"])
    # AA-986 L5: never sell a tour that left the catalog (AA-1189 D2: nor outside the agency's assortment).
    await served.require_served(conn, [(r["line_ref"], r["component_id"]) for r in lines], sale=caller)
    await sale_dmc.check_at_confirm(conn, lines, datetime.now(UTC))  # AA-1466: N1-N3 again, departures included
    held = await conn.fetch(LINES_SQL, hold["id"])
    await _recheck_under_lock(conn, hold, held)
    found = await confirm_gate.require(conn, hold, held, caller, supplier_override)  # AA-1358: suppliers said yes
    case_id, code = await _open_case(conn, caller, hold, quote, lines)
    # AA-974: the cancellation policy in force today is locked on the hold; a later cancel charges by it.
    policy = await cancellation.policy_for_lines(conn, lines, datetime.now(UTC).date(), partner_id=hold["partner_id"])
    # The hold first: the line.confirmed events (bk-022 trigger on the lines) read its trip case as booking_id.
    await conn.execute(
        "UPDATE booking.b2b_holds SET status = 'confirmed', confirmed_at = now(), trip_case_id = $2::uuid,"
        " deposit_ref = $3, cancellation_policy_id = $4::uuid WHERE id = $1::uuid",
        hold["id"],
        case_id,
        deposit_ref,
        policy.id if policy is not None else None,
    )
    await confirm_gate.confirm_lines(conn, hold["id"], found)  # AA-1358: contract space only; on-request: the desk
    # Desk UX (tech lead decision 2, 05/12/2026): a line whose suppliers all said yes is accepted now, not by hand.
    await auto_accept.accept_confirmed_lines(conn, hold["id"], cause="agency_confirm")
    # AA-975: on-request lines go to the desk with their answer deadline (1 business day, ops time zone).
    try:
        await desk.open_requests(conn, hold_id=hold["id"], case_id=case_id, case_code=code)
    except policy_values.PolicyUnavailable as exc:  # the on-request SLA (S279 L3): AA-side data missing
        log.warning("b2b_desk_policy_unavailable error=%s", exc)
        raise B2BError("unavailable", "on-request policy is not available") from None
    await audit.record(conn, actor_type=caller.actor_type, actor_ref=caller.actor, action="b2b_hold.confirmed",
                       entity_type="b2b_hold", entity_id=hold["id"], before={"status": "active"},
                       after={"status": "confirmed", "trip_case_id": case_id, "deposit_ref": deposit_ref,
                              "idempotency_key": idempotency_key},
                       entity_label=code, summary=f"B2B hold confirmed as {code}")  # fmt: skip
    # AA-1361 (PR-33 step 4): the deposit invoice is issued as soon as the confirm commits (a run for this hold).
    await booking_invoices.enqueue_for_hold(conn, hold["id"])
    confirmed = await conn.fetchrow(HOLD_SQL + " WHERE h.id = $1::uuid", hold["id"])
    out = await _booking_out(conn, confirmed)
    return out, code


async def _recheck_under_lock(conn: asyncpg.Connection, hold: Any, held: list[Any]) -> dict[str, Any]:
    """Lock the hold's departures (id order, as a place does), then judge the hold again on the wall clock read AFTER
    the locks. The first check (``_find``) used the transaction's ``now()``: a confirm that began just before
    ``expires_at`` could otherwise wait on the lock while a place that began after it counted these seats as free,
    took them and committed, and then turn the expired hold into a sale (capacity exceeded). Read after the locks, the
    clock is past any such place's start, so that hold now reads expired (410). The seats are then re-counted without
    this hold, judged at the same instant: other live holds + sold + this hold's seats must fit (defensive; a staff
    capacity edit also locks the departure and keeps capacity >= held + sold). Returns the locked departure rows
    (extend caps the new expiry by them)."""
    dep_ids = sorted({r["departure_id"] for r in held if r["departure_id"]})
    rows = {r["id"]: r for r in await conn.fetch(departures.LOCK_SQL, dep_ids)} if dep_ids else {}
    checked_at = await conn.fetchval("SELECT clock_timestamp()")
    if hold["expires_at"] <= checked_at:
        raise B2BError("hold_expired", "the hold expired while it was being confirmed; place a new hold")
    for row in rows.values():
        if row["status"] == "cancelled":
            raise B2BError("sold_out", f"departure {row['id']} was cancelled; the hold cannot be confirmed")
    if not rows:
        return rows
    used = await departures.usage(conn, list(rows), at=checked_at, exclude_hold=hold["id"])
    mine: dict[str, int] = {}
    for line in held:
        if line["departure_id"]:
            mine[line["departure_id"]] = mine.get(line["departure_id"], 0) + int(line["seats"])
    for dep_id, row in rows.items():
        others_held, sold = used.get(dep_id, (0, 0))
        if others_held + sold + mine.get(dep_id, 0) > int(row["capacity"]):
            log.warning("b2b_hold_confirm_over_capacity hold=%s departure=%s", hold["id"], dep_id)
            raise B2BError("hold_expired", f"departure {dep_id} no longer has this hold's seats; place a new hold")
    return rows


async def line_titles(conn: asyncpg.Connection, lines: list[Any], plan_source: dict[str, str]) -> dict[int, str]:
    """{line_no: the item title}: a trip plan line = the CIS tour title (``catalog.v_tour``), a room line = "hotel ·
    room type", a service line = the service title (AA-1013). A name that cannot be read falls back to the kind and
    the catalog key (a trip plan) or the kind alone; a catalog read error never fails the confirm (it already read
    the catalog once to check the tour is served)."""
    parsed = {r["line_no"]: parse_component(r["component_id"]) for r in lines}
    wanted: dict[str, set[str]] = {PREFIX_PLAN: set(), PREFIX_ROOM: set(), PREFIX_SERVICE: set()}
    for prefix, ident in parsed.values():
        wanted[prefix].add(plan_source.get(ident, "") if prefix == PREFIX_PLAN else ident)
    wanted[PREFIX_PLAN].discard("")
    names: dict[tuple[str, str], str] = {}
    if wanted[PREFIX_PLAN]:
        try:
            async with conn.transaction():  # a savepoint: a catalog error must not abort the confirm
                rows = await conn.fetch(PLAN_TITLES_SQL, sorted(wanted[PREFIX_PLAN]))
        except (asyncpg.PostgresError, TimeoutError) as exc:
            log.warning("b2b_confirm_tour_titles_unread error=%s", type(exc).__name__)
            rows = []
        names |= {(PREFIX_PLAN, r["source_id"]): r["title"] for r in rows if (r["title"] or "").strip()}
    for prefix, statement in ((PREFIX_ROOM, ROOM_TITLES_SQL), (PREFIX_SERVICE, SERVICE_TITLES_SQL)):
        if wanted[prefix]:
            rows = await conn.fetch(statement, sorted(wanted[prefix]))
            names |= {(prefix, r["id"]): r["title"] for r in rows if (r["title"] or "").strip()}
    out: dict[int, str] = {}
    for line in lines:
        prefix, ident = parsed[line["line_no"]]
        key = plan_source.get(ident, ident) if prefix == PREFIX_PLAN else ident
        kind = KIND_LABELS.get(line["component_kind"], str(line["component_kind"]).replace("_", " ").capitalize())
        fallback = f"{kind} {key}" if prefix == PREFIX_PLAN else kind
        out[line["line_no"]] = " ".join((names.get((prefix, key)) or fallback).split())
    return out


async def _open_case(
    conn: asyncpg.Connection, caller: Caller, hold: Any, quote: Any, lines: list[Any]
) -> tuple[str, str]:
    """The B2B trip case + its approved V1 (items, costs). Returns (case id, code)."""
    plan_ids = sorted(
        {ident for prefix, ident in (parse_component(r["component_id"]) for r in lines) if prefix == PREFIX_PLAN}
    )
    # AA-1088 (M13): a trip plan line covers the tour's catalog days (was: its highest component day only, so a 6-day
    # tour priced on day 1 stored end_date = start_date); app/b2b/plan_span.py
    plan_days, plan_source = await plan_span.plan_days(conn, plan_ids)
    start = min(r["service_date"] for r in lines)
    end = plan_span.trip_end(lines, plan_days) or start
    biggest = max(lines, key=lambda r: (r["pax_adult"] + r["pax_child"], r["pax_adult"]))

    # The status history's changed_by is a staff key (FK): a machine change is a system change (empty actor); the
    # note names the M2M client and the hold.
    # A staff booking (AA-1075) names the staff member; the trip case says it was entered by AA staff, so the
    # b2b_holds trigger (bk-047) emits booking.created_by_aa when the hold is confirmed below.
    await conn.execute("SELECT set_config('booking.actor', $1, true)", caller.staff_ref or "")
    await conn.execute(
        "SELECT set_config('booking.status_note', $1, true)", f"B2B confirm by {caller.actor} of hold {hold['id']}"
    )
    case = await conn.fetchrow(
        "INSERT INTO booking.trip_cases (status, source_system, source_id, channel, party_tenant_id,"
        " start_date, end_date, pax, pax_adults, pax_children, currency, idempotency_key, entered_via, entered_by)"
        " VALUES ('confirmed', 'crm', $1, 'b2b', $2::uuid, $3, $4, $5, $6, $7, $8, $9, $10, $11)"
        " RETURNING id::text AS id, code",
        hold["proposal_ref"],
        caller.tenant_id,
        start,
        end,
        biggest["pax_adult"] + biggest["pax_child"],
        biggest["pax_adult"],
        biggest["pax_child"],
        quote["currency"],
        f"{CASE_KEY_PREFIX}{hold['id']}",
        "staff" if caller.staff_ref else "api",
        caller.entered_by or caller.staff_ref,
    )
    titles = await line_titles(conn, lines, plan_source)
    # AA-1013: the version reads as the trip sold (the first trip plan line's tour, else the first line); the agency's
    # proposal ref and version stay findable in the version notes (and the case's source_id).
    headline = next(
        (titles[r["line_no"]] for r in lines if parse_component(r["component_id"])[0] == PREFIX_PLAN),
        titles[lines[0]["line_no"]],
    )
    version_id = await conn.fetchval(
        "INSERT INTO booking.trip_case_versions (trip_case_id, version_number, title, notes, total_price, currency,"
        " channel, valid_until, fx_rate_locked, fx_as_of) VALUES ($1::uuid, 1, $2, $3, $4, $5, 'b2b', $6, $7, $8)"
        " RETURNING id::text",
        case["id"],
        headline[:200],
        f"Agency proposal {hold['proposal_ref']} v{hold['proposal_version']}"[:5000],
        quote["total_b2b_price"],
        quote["currency"],
        quote["valid_until"].date(),
        quote["fx_rate_per_usd"],
        quote["fx_as_of"],
    )
    for line in lines:
        prefix, ident = parse_component(line["component_id"])
        day_from = (line["service_date"] - start).days + 1
        item_id = await conn.fetchval(
            "INSERT INTO booking.trip_case_version_itinerary (trip_case_version_id, position, title, day_from, day_to,"
            " source_tour_id, notes, hotel_room_type_id, service_id)"
            " VALUES ($1::uuid, $2, $3, $4, $5, $6, $7, $8::uuid, $9::uuid) RETURNING id::text",
            version_id,
            line["line_no"],
            titles[line["line_no"]][:500],
            day_from,
            day_from + plan_span.line_span(line, plan_days) - 1,
            plan_source.get(ident) if prefix == PREFIX_PLAN else None,
            f"Agency line {line['line_ref']}"[:5000],
            ident if prefix == PREFIX_ROOM else None,
            ident if prefix == PREFIX_SERVICE else None,
        )
        rate_ids = list(line["supplier_rate_ids"] or [])
        basis = f"{len(rate_ids)} supplier rates, USD at the plain rate"
        basis = "hand price version" if line.get("price_version_id") else basis  # AA-1189 D3: no supplier cost
        await conn.execute(
            "INSERT INTO booking.version_item_costs (version_item_id, net_amount, net_currency, supplier_note,"
            " supplier_rate_id) VALUES ($1::uuid, $2, 'USD', $3, $4::uuid)",
            item_id,
            _cents(line["net_cost_usd"]),
            f"B2B quote {quote['id']} line {line['line_no']} ({basis})",
            rate_ids[0] if len(set(rate_ids)) == 1 else None,
        )
    # Approved last: the bk-003 / bk-004 locks refuse item and cost writes on an approved version.
    await conn.execute(
        "UPDATE booking.trip_case_versions SET is_approved = true, approved_at = now(), approval_note = $2"
        " WHERE id = $1::uuid",
        version_id,
        f"Approved by the B2B confirm of hold {hold['id']}",
    )
    await audit.record(
        conn,
        actor_type=caller.actor_type,
        actor_ref=caller.actor,
        action="trip_case.created",
        entity_type="trip_case",
        entity_id=case["id"],
        after={
            "channel": "b2b",
            "party_tenant_id": caller.tenant_id,
            "status": "confirmed",
            "source_system": "crm",
            "entered_via": "staff" if caller.staff_ref else "api",
            "hold_id": hold["id"],
            "quote_id": quote["id"],
            "lines": len(lines),
        },
        entity_label=case["code"],
        summary=f"Created {case['code']} (B2B, confirmed) from a B2B hold",
    )
    return case["id"], case["code"]
