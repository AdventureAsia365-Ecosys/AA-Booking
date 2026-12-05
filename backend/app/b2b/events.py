"""The B2B event feed ``GET /booking/b2b/v1/events`` (AA-975, bk-022; contract booking.b2b.v1 ``EventPage``).

The calling agency reads its own events (``booking.outbox`` rows with ``stream = 'b2b'`` and its ``partner_id``) after
a cursor, oldest first. The feed stamps pending rows first (:func:`app.outbox.sequence_pending`), so a poll sees
every change committed before it.

- **Cursor**: ``after`` is the ``cursor`` of the last event the caller stored (``bk1.<n>``); omitted = from the start.
  ``next_cursor`` is the cursor of the last item, or ``after`` itself when there is nothing new, so a caller always
  stores ``next_cursor`` and polls again with it. A malformed cursor, or one ahead of the caller's own feed (never
  issued to it), is 422 ``invalid``.
- **At least once**: replaying from an older cursor returns the same events again, same ``event_id`` and order, each
  once (Linear AA-975 E); consumers dedupe on ``event_id``.
- **No personal data**: ids and codes only, and since 1.8 (AA-1073 rest, bk-048) the ``fee`` of
  ``departure.fee_charged`` (fee id, amount, currency). ``departure.updated`` names the departure only: the agency reads
  the new meeting point and time from ``GET /departures``. 1.15 (AA-1357, bk-081): ``line.supplier_status`` carries the
  line's supplier state and, while it waits, the due time (``supplier_state``, ``supplier_due_at``), plus the quote
  the state belongs to (``quote_id``), so the agency skips an event about a quote its line has since replaced.
  1.18 (AA-1359, bk-083): ``hold.final_quote`` names the hold, its final quote (``quote_id``) and ``final_status``;
  the agency reads the prices from ``GET /holds/{id}``.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import asyncpg

from app import outbox
from app.b2b.errors import B2BError

DEFAULT_LIMIT = 200
MAX_LIMIT = 500

FEED_SQL = """
SELECT event_id::text AS event_id, feed_seq, event_type, occurred_at, hold_id::text AS hold_id,
       booking_id::text AS booking_id, line_ref, departure_id::text AS departure_id, incident_code, decline_code,
       fee_id::text AS fee_id, amount, currency, supplier_state, supplier_due_at, quote_id::text AS quote_id,
       final_status
FROM booking.outbox
WHERE stream = 'b2b' AND partner_id = $1::uuid AND feed_seq IS NOT NULL AND feed_seq > $2
ORDER BY feed_seq
LIMIT $3
"""
# The caller's own head, not the global one: feed_seq is one sequence for all agencies, so comparing with the global
# max would let an agency probe how many events the others produce. Every cursor this feed issues to an agency is
# one of its own event cursors (or the ``after`` it sent), so it is never above its own head.
HEAD_SQL = (
    "SELECT coalesce(max(feed_seq), 0) FROM booking.outbox"
    " WHERE stream = 'b2b' AND partner_id = $1::uuid AND feed_seq IS NOT NULL"
)


def fee_out(row: Any) -> dict[str, Any] | None:
    """1.8 (AA-1073 rest): the fee of a ``departure.fee_charged`` event; None on every other event."""
    fee_id = row.get("fee_id") if hasattr(row, "get") else None
    if fee_id is None:
        return None
    amount = row["amount"]
    return {
        "fee_id": fee_id,
        "amount": format(amount.quantize(Decimal("0.01")), "f"),
        "currency": row["currency"].strip(),
    }


def event_out(row: Any) -> dict[str, Any]:
    return {
        "event_id": row["event_id"],
        "cursor": outbox.encode_cursor(row["feed_seq"]),
        "type": row["event_type"],
        "occurred_at": row["occurred_at"],
        "hold_id": row["hold_id"],
        "booking_id": row["booking_id"],
        "line_ref": row["line_ref"],
        "departure_id": row["departure_id"],
        "incident_code": row["incident_code"],
        "decline_code": row["decline_code"],
        "new_start_time": None,  # departure.time_change has no producer yet (departures carry no start time)
        "fee": fee_out(row),
        # 1.15 (AA-1357): line.supplier_status only (null on every other event)
        "supplier_state": row.get("supplier_state") if hasattr(row, "get") else None,
        "supplier_due_at": row.get("supplier_due_at") if hasattr(row, "get") else None,
        "quote_id": row.get("quote_id") if hasattr(row, "get") else None,
        # 1.18 (AA-1359): hold.final_quote only (quote_id = the final quote)
        "final_status": row.get("final_status") if hasattr(row, "get") else None,
    }


async def list_events(pool: asyncpg.Pool, *, partner_id: str, after: str | None, limit: int) -> dict[str, Any]:
    try:
        position = outbox.decode_cursor(after)
    except outbox.CursorError:
        raise B2BError("invalid", "after must be a cursor returned by this feed") from None
    if not 1 <= limit <= MAX_LIMIT:
        raise B2BError("invalid", f"limit must be between 1 and {MAX_LIMIT}")
    async with pool.acquire() as conn:
        await outbox.sequence_pending(conn)
        if position and position > await conn.fetchval(HEAD_SQL, partner_id):
            raise B2BError("invalid", "after is ahead of the feed; use a cursor returned by this feed")
        rows = await conn.fetch(FEED_SQL, partner_id, position, limit)
    items = [event_out(r) for r in rows]
    next_cursor = items[-1]["cursor"] if items else outbox.encode_cursor(position)
    return {"items": items, "next_cursor": next_cursor}
