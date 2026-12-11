"""The contract ``Hold`` answer of a B2B hold (AA-973; split out of :mod:`app.b2b.holds`, file size limit).

Since 1.2 (AA-952) it carries the quote it holds (``price_hash``, ``currency``, ``fx``, each line's ``b2b_price``),
since 1.3 (AA-1037 G1) the cancellation policy, since 1.18 (AA-1359) the hold's ``final_quote``. Never a net cost or a
supplier rate.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import asyncpg

from app.b2b import cancellation, final_quote, quotes
from app.pricing import engine

LINES_SQL = """
SELECT line_no, line_ref, departure_id::text AS departure_id, seats, held_as, status
FROM booking.b2b_hold_lines WHERE hold_id = $1::uuid ORDER BY line_no
"""
# AA-952 (booking.b2b.v1 1.2): what a hold answer says of its quote, so the CRM can write the agency's AA lines (net =
# the line's b2b_price, with the quote's FX lock) and present the quote's price_hash at confirm without keeping its
# own copy. The b2b price only: never the net cost or the supplier rates (conf:commercial).
HOLD_QUOTE_SQL = """
SELECT q.currency::text AS currency, q.fx_rate_per_usd, q.fx_buffer_pct, q.fx_as_of, q.fx_source,
       q.price_hash::text AS price_hash
FROM booking.b2b_quotes q WHERE q.id = $1::uuid
"""
HOLD_PRICES_SQL = (
    "SELECT ql.line_no, ql.line_ref, ql.component_id, ql.b2b_price FROM booking.b2b_quote_lines ql"
    " WHERE ql.quote_id = $1::uuid"
)


async def hold_out(conn: asyncpg.Connection, hold: Any) -> dict[str, Any]:
    """The contract ``Hold``. Since 1.2 (AA-952) also the quote it holds: ``price_hash`` (what a confirm presents),
    ``currency``, ``fx`` (the quote's lock, as ``POST /quotes`` gave it) and each line's ``b2b_price``. They are left
    out only when the quote row cannot be read (never on a hold this API made)."""
    lines = await conn.fetch(LINES_SQL, hold["id"])
    quote = await conn.fetchrow(HOLD_QUOTE_SQL, hold["quote_id"])
    quote_lines = await conn.fetch(HOLD_PRICES_SQL, hold["quote_id"])
    prices = {r["line_ref"]: r.get("b2b_price") for r in quote_lines}
    out: dict[str, Any] = {
        "hold_id": hold["id"],
        "quote_id": hold["quote_id"],
        "status": hold["status"],
        "expires_at": hold["expires_at"].isoformat(),
        "extended_count": int(hold["extended_count"]),
        "lines": [{"line_ref": r["line_ref"], "line_status": r["held_as"]} for r in lines],
        "cancellation_policy": await hold_policy(conn, hold, quote_lines),
        "final_quote": await final_quote.hold_part(conn, hold["id"]),  # 1.18 (AA-1359)
    }
    if quote is None:
        return out
    currency = quote["currency"]
    fx = quotes.FxLock(
        currency=currency,
        rate_per_usd=Decimal(quote["fx_rate_per_usd"]),
        buffer_pct=Decimal(quote["fx_buffer_pct"]),
        as_of=quote["fx_as_of"],
        source=quote["fx_source"],
    )
    out["price_hash"] = quote["price_hash"]
    out["currency"] = currency
    out["fx"] = {
        "base_currency": engine.BASE_CURRENCY,
        "quote_currency": currency,
        "rate_per_usd": format(fx.selling_rate, "f"),
        "rate_date": fx.as_of.isoformat(),
        "source": fx.source,
    }
    for line in out["lines"]:
        price = prices.get(line["line_ref"])
        if price is not None:
            line["b2b_price"] = quotes.money(Decimal(price), currency)
    return out


async def hold_policy(conn: asyncpg.Connection, hold: Any, quote_lines: list[Any]) -> dict[str, Any] | None:
    """AA-1037 G1 (contract 1.3): a confirmed hold shows the policy locked on it (what its cancel charges by); any
    other hold the policy a confirm today would lock. None when no approved policy applies."""
    if hold.get("stored_status") == "confirmed":
        policy = await cancellation.policy_of_booking(
            conn,
            policy_id=hold.get("cancellation_policy_id"),
            quote_id=hold["quote_id"],
            confirmed_at=hold.get("confirmed_at"),
        )
        return cancellation.policy_out(policy, basis=cancellation.BASIS_LOCKED)
    if not quote_lines:
        return None
    policy = await cancellation.policy_for_lines(
        conn, quote_lines, datetime.now(UTC).date(), partner_id=hold.get("partner_id")
    )
    return cancellation.policy_out(policy, basis=cancellation.BASIS_TODAY)
