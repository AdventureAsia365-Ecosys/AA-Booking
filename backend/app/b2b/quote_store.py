"""The stored lines of a B2B quote (AA-972 bk-019; split out of :mod:`app.b2b.quotes`, file size limit).

``booking.b2b_quote_lines`` is append-only (role ``booking``: INSERT, SELECT). Each line keeps what it was priced with:
the net behind it (``net_cost_usd``, ``conf:commercial``, never serialised), the supplier rates, the agency discount
and card, the price note, the sale exception that covered it, and (bk-078, AA-1189 D3) the published price list
version a hand-priced tour line was priced from (``price_version_id``) and its ``provisional`` flag; (bk-107, AA-1466)
the DMC that operates a tour line as quoted (``operating_supplier_id``, :mod:`app.b2b.sale_dmc`).
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

import asyncpg

LINES_SQL = """
INSERT INTO booking.b2b_quote_lines
    (quote_id, line_no, line_ref, component_id, component_kind, service_date, nights, pax_adult,
     pax_child, pax_infant, rooms, unit, availability, b2b_price, net_cost_usd, supplier_rate_ids,
     departure_id, agency_discount_pct, rate_card_id, price_note, operable_override_id, price_version_id, provisional,
     operating_supplier_id)
VALUES ($1::uuid, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11::jsonb, $12, $13, $14, $15, $16::uuid[],
        $17::uuid, $18, $19::uuid, $20::jsonb, $21::uuid, $22::uuid, $23, $24::uuid)
"""


def line_row(quote_id: str, p: dict[str, Any]) -> tuple[Any, ...]:
    return (
        quote_id,
        p["line_no"],
        p["line_ref"],
        p["component_id"],
        p["component_kind"],
        p["service_date"],
        p["nights"],
        p["pax_adult"],
        p["pax_child"],
        p["pax_infant"],
        json.dumps(p["rooms"]),
        p["unit"],
        p["availability"],
        p["b2b_price"],
        p["net_cost_usd"],
        p["supplier_rate_ids"],
        p["departure_id"],
        p["agency_discount_pct"],
        p["rate_card_id"],
        json.dumps(p["price_note"], sort_keys=True) if p["price_note"] else None,
        p["operable_override_id"],
        p.get("price_version_id"),
        bool(p.get("provisional")),
        p.get("operating_supplier_id"),  # AA-1466 (bk-107): the DMC of the sale as quoted
    )


async def store_lines(conn: asyncpg.Connection, quote_id: str, priced: Sequence[dict[str, Any]]) -> None:
    await conn.executemany(LINES_SQL, [line_row(quote_id, p) for p in priced])
