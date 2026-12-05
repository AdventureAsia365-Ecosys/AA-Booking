"""What the agency will see if staff save a supplier's answer (B2B desk UX, phase 1; Jira PR-33 step 3 to 4).

The "Record answer" drawer of the B2B desk shows, before staff save a supplier's answer, the price the agency will see:
"Agency will see: 1,240 -> 1,310 USD (+70, +5.6 %)".
It is computed by the final-quote pricing itself
(:func:`app.b2b.final_quote.price_quote`, the function :func:`app.b2b.final_quote.settle_hold` stores from), with the
answer staff are typing added as if it were saved. No new rule and nothing written: a dry run.

- **Which quotes**: every live hold whose quote carries the request (the holds the answer would price again); with no
  live hold, the newest quote that carries the request (the agency has not held yet: its hold will be priced at that
  price when it is placed).
- **Which answers count**: the other suppliers' new nets the quote does not hold yet
  (:func:`final_quote.answered_since`)
  plus this answer (a new net, or none for "confirmed as asked"); a request holding a tour priced by hand with no
  supplier cost on file never re-prices (:func:`final_quote.repriceable`, ``kept`` = ``unpriced_tour``).
- **When it applies**: the final quote is made only once every supplier line of the hold confirmed; ``waits_for_others``
  says another supplier of the same quote still has to answer (the price shown then applies with that answer).
- **No FX rate** for the new net's currency: 503 ``final_quote_unavailable``, the same refusal the answer itself gives.

Staff only (``b2b_desk.read``): totals and a percentage, never a net to the agency.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

import asyncpg

from app.b2b import final_quote
from app.b2b import supplier_requests as sr
from app.b2b.errors import B2BError
from app.errors import Conflict, Invalid, Unavailable
from app.pricing import engine

PCT_PLACES = Decimal("0.1")  # technical-constant: one decimal of a percentage shown to staff

# The live holds whose quote carries the request (no lock: a preview writes nothing).
HOLDS_SQL = """
SELECT h.id::text AS id, h.quote_id::text AS quote_id FROM booking.b2b_holds h
WHERE h.status = 'active' AND h.expires_at > now()
  AND h.quote_id IN (SELECT i.quote_id FROM booking.supplier_request_items i WHERE i.supplier_request_id = $1::uuid)
ORDER BY h.expires_at, h.id
"""
NEWEST_QUOTE_SQL = """
SELECT i.quote_id::text FROM booking.supplier_request_items i
JOIN booking.b2b_quotes q ON q.id = i.quote_id
WHERE i.supplier_request_id = $1::uuid
ORDER BY q.created_at DESC, i.quote_id
LIMIT 1
"""
# This request's items on one quote, shaped like final_quote.ITEMS_SQL rows (the answer is added as if saved).
OWN_ITEMS_SQL = """
SELECT i.line_no, i.item_no, i.net_amount, i.net_currency::text AS net_currency,
       i.supplier_request_id::text AS request_id, i.trip_plan_id::text AS trip_plan_id
FROM booking.supplier_request_items i
WHERE i.quote_id = $1::uuid AND i.supplier_request_id = $2::uuid
ORDER BY i.line_no, i.item_no
"""
OTHERS_OPEN_SQL = """
SELECT EXISTS (SELECT 1 FROM booking.supplier_request_items i
               JOIN booking.supplier_requests r ON r.id = i.supplier_request_id
               WHERE i.quote_id = $1::uuid AND r.status = 'open' AND r.id <> $2::uuid)
"""


def own_rows(items: list[Any], new_net: Decimal | None, currency: str | None, now: datetime) -> list[dict[str, Any]]:
    """This request's items as new-net rows (the answer as if saved now); none for a confirmation as asked."""
    if new_net is None:
        return []
    return [{**dict(i), "new_net_amount": new_net, "new_net_currency": currency, "answered_at": now} for i in items]


def change_pct(before: Decimal, after: Decimal) -> Decimal | None:
    """``(after - before) / before x 100`` to one decimal (None when the price was 0)."""
    if before <= 0:
        return None
    return ((after - before) * 100 / before).quantize(PCT_PLACES, ROUND_HALF_UP)


def outcome(quote: Any, priced: list[tuple[Any, Decimal, Decimal]] | None) -> dict[str, Any]:
    """The totals of one quote: before (its stored total) and after the answer (unchanged when nothing reprices)."""
    before = Decimal(quote["total_b2b_price"])
    after = before if priced is None else sum((p for _, p, _ in priced), start=engine.ZERO)
    pct = change_pct(before, after)
    return {
        "currency": quote["currency"],
        "current_total": format(before, "f"),
        "new_total": format(after, "f"),
        "change": format(after - before, "f"),
        "change_pct": None if pct is None else format(pct, "f"),
        "direction": final_quote.direction(before, after),
    }


async def _one(
    conn: asyncpg.Connection, request_id: str, quote_id: str, hold_id: str | None, own: list[dict[str, Any]]
) -> dict[str, Any]:
    made_at = await conn.fetchval(final_quote.MADE_AT_SQL, quote_id)
    others = [r for r in await conn.fetch(final_quote.ITEMS_SQL, quote_id) if r["request_id"] != request_id]
    answered = final_quote.answered_since([*others, *own], made_at)
    rows = final_quote.repriceable(answered)
    kept = "unpriced_tour" if request_id in final_quote.unpriced_tour_requests(answered) else None
    if rows:
        quote, priced, _, _ = await final_quote.price_quote(conn, quote_id, rows)
    else:
        quote, priced = await conn.fetchrow(final_quote.QUOTE_SQL, quote_id), None
    return {
        "hold_id": hold_id,
        "quote_id": quote_id,
        **outcome(quote, priced),
        "waits_for_others": bool(await conn.fetchval(OTHERS_OPEN_SQL, quote_id, request_id)),
        "kept": kept,
    }


async def preview(
    conn: asyncpg.Connection, ref: str, *, new_net: Decimal | None, currency: str | None, now: datetime | None = None
) -> dict[str, Any]:
    """The price each affected quote would carry if the answer were saved (see the module docstring)."""
    row = await sr.find(conn, ref)
    if row["status"] != "open":
        raise Conflict("supplier_request_closed", f"{row['code']} is {row['status']}: it is answered once")
    if (new_net is None) != (not currency):
        raise Invalid("invalid_supplier_answer", "a new net needs an amount of 0 or more and a 3-letter currency")
    if new_net is not None:
        new_net, currency = new_net.quantize(Decimal("0.01")), (currency or "").upper()
    holds = [dict(h) for h in await conn.fetch(HOLDS_SQL, row["id"])]
    if not holds:
        newest = await conn.fetchval(NEWEST_QUOTE_SQL, row["id"])
        holds = [{"id": None, "quote_id": newest}] if newest else []
    at = now or datetime.now(UTC)
    quotes: list[dict[str, Any]] = []
    try:
        for hold in holds:
            items = await conn.fetch(OWN_ITEMS_SQL, hold["quote_id"], row["id"])
            own = own_rows(items, new_net, currency, at)
            quotes.append(await _one(conn, row["id"], hold["quote_id"], hold["id"], own))
    except B2BError as exc:
        raise Unavailable("final_quote_unavailable", exc.message) from None
    return {"code": row["code"], "quotes": quotes}
