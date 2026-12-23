"""A price option AA withdrew before a hold: the line waits for the agency to pick again (AA-1466, contract 1.26).

The tech lead's rule (S318, 21/12/2026): when the agency picked a price option (AA-1456) and AA later changes the
tour's DMCs so that option is no longer offered to it, the re-quote does not fail the whole quote with 422 and the
price never switches by itself (AA never absorbs a difference):

- the line is **not priced** and not stored with the quote (:func:`app.b2b.dmc_choice.ask_lines` leaves it out); the
  other lines are quoted as usual;
- the quote answer lists it in ``lines_to_repick`` (``reason`` ``price_option_withdrawn``) with the options the agency
  may pick now, the default first, each with the line's price at it now (:func:`app.b2b.quotes.preview_line`, null when
  it cannot be priced now): an opaque ref and a price, never a DMC's identity (root ADR 0024 d13);
- the agency re-quotes with the option it picks; a hold of a quote priced at the withdrawn option is refused 409
  ``price_option_withdrawn`` (:mod:`app.b2b.sale_dmc`). The CRM shows the line's state and tells the agency.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import asyncpg

from app.b2b import quotes
from app.b2b.components import ask_from_request
from app.b2b.dmc_choice import Option
from app.b2b.errors import B2BError

REASON = "price_option_withdrawn"


async def option_prices(
    conn: asyncpg.Connection, partner_id: str, currency: str, line: Any, options: Sequence[Option]
) -> list[dict[str, Any]]:
    """The options of one withdrawn line as the contract's ``RepickOption`` (the line priced at each)."""
    on = datetime.now(UTC).date()
    base = ask_from_request(line)
    out: list[dict[str, Any]] = []
    for option in options:
        ask = replace(base, dmc_supplier_id=option.supplier_id or None, hotel_swaps=option.hotel_swaps)
        engine_line = quotes.AskLine(
            ask=ask, rooms=[r.model_dump() for r in line.rooms], departure_id=line.departure_id
        )
        try:
            price: dict[str, str] | None = quotes.money(
                await quotes.preview_line(conn, partner_id=partner_id, currency=currency, line=engine_line, on=on),
                currency,
            )
        except B2BError:
            price = None  # this option cannot be priced for the line now (no rate, no FX): the agency still sees it
        out.append({"price_option_ref": option.ref, "default": option.default, "b2b_price": price})
    return out


async def lines_out(
    pool: asyncpg.Pool, partner_id: str, currency: str, lines: Sequence[Any], withdrawn: Mapping[str, list[Option]]
) -> list[dict[str, Any]]:
    """The quote answer's ``lines_to_repick`` (request order)."""
    async with pool.acquire() as conn:
        return [
            {
                "line_ref": line.line_ref,
                "reason": REASON,
                "price_options": await option_prices(conn, partner_id, currency, line, withdrawn[line.line_ref]),
            }
            for line in lines
        ]
