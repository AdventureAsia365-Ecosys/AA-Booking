"""Same-class alternatives after a supplier declines (AA-1365 scope 4; S302 gap analysis 2.2, "step 3: decline").

Before, a supplier's decline ended the line: the agency got ``line.declined`` (or ``line.supplier_status`` declined)
and staff looked for a replacement by hand. Now the B2B desk shows, for each item of a **declined** supplier request,
the same kind of supply from other suppliers (:func:`alternatives`):

- **a hotel room** (the item names a room type): active room types of other active hotels in the **same destination
  with the same star rating** (the hotel's class), of an active supplier other than the one that declined;
- **a service** (the item names a service): active services of the **same type in the same destination**, of an
  active supplier other than the one that declined;
- **a whole tour** asked of its operating DMC (AA-1383): no automatic alternative (the tour's operator is a contract
  decision), the item says so (``kind`` ``tour``, no candidates).

Each candidate says whether it has a published rate in force on the item's first service date for the item's party
(:func:`app.supply.rates.rates_in_force_many`, the quote engine's own lookup) and, with ``pricing.read`` only, that
rate's net per unit beside the declined item's net per unit. Candidates with a rate come first, then by name. At most
:data:`MAX_CANDIDATES` per item (a display bound). Stop-sale and allotment are judged when the agency quotes again.

**The agency chooses** (:func:`offer`): staff pick candidates; the offer is audited on the supplier request
(``supplier_request.alternatives_offered``: the component ids) and answers the text staff send the agency (names,
dates, the ``rt:`` / ``sv:`` component ids the agency's CRM quotes with). The agency picks one by quoting it again in
its CRM; that new quote asks the new supplier first (pipeline steps 1 to 3). No price, net or supplier contact is in
the text (B2B data filter).
"""

from __future__ import annotations

import logging
from datetime import date
from decimal import Decimal
from typing import Any

import asyncpg

from app import audit
from app.auth.staff import Staff
from app.b2b import supplier_requests
from app.errors import Conflict, Invalid
from app.suppliers import code_series
from app.supply import rates as supply_rates

log = logging.getLogger(__name__)

MAX_CANDIDATES = 8  # technical-constant: how many alternatives one item lists (a display bound, not a business rule)
MAX_OFFERED = 10  # technical-constant: how many candidates one offer names (the text staff send)

ITEMS_SQL = """
SELECT DISTINCT ON (i.item_no) i.item_no, i.line_ref, i.service_date, i.nights, i.quantity, i.pax, i.description,
       i.hotel_room_type_id::text AS room_type_id, i.service_id::text AS service_id, i.trip_plan_id::text AS plan_id,
       i.net_amount, i.net_currency::text AS net_currency
FROM booking.supplier_request_items i
WHERE i.supplier_request_id = $1::uuid
ORDER BY i.item_no, i.created_at DESC
"""
ROOM_CANDIDATES_SQL = """
SELECT 'rt:' || rt.id::text AS component_id, rt.id::text AS room_type_id, NULL::text AS service_id,
       h2.name || ' - ' || rt.name AS title, h2.star_rating, s2.company_name AS supplier, s2.id::text AS supplier_id
FROM booking.hotel_room_types r0
JOIN booking.hotels h0 ON h0.id = r0.hotel_id
JOIN booking.hotels h2 ON h2.destination_id = h0.destination_id AND h2.id <> h0.id AND h2.status = 'active'
     AND h2.star_rating IS NOT DISTINCT FROM h0.star_rating
JOIN booking.hotel_room_types rt ON rt.hotel_id = h2.id AND rt.status = 'active'
JOIN booking.suppliers s2 ON s2.id = h2.supplier_id AND s2.status = 'active'
     AND s2.hidden_at IS NULL AND s2.id <> $2::uuid AND ($4::boolean OR s2.code NOT LIKE 'TEST-%')
WHERE r0.id = $1::uuid AND h0.destination_id IS NOT NULL
ORDER BY h2.name, rt.name
LIMIT $3
"""
SERVICE_CANDIDATES_SQL = """
SELECT 'sv:' || sv.id::text AS component_id, NULL::text AS room_type_id, sv.id::text AS service_id,
       sv.title, NULL::smallint AS star_rating, s2.company_name AS supplier, s2.id::text AS supplier_id
FROM booking.services s0
JOIN booking.services sv ON sv.service_type = s0.service_type AND sv.destination_id = s0.destination_id
     AND sv.id <> s0.id AND sv.status = 'active'
JOIN booking.suppliers s2 ON s2.id = sv.supplier_id AND s2.status = 'active'
     AND s2.hidden_at IS NULL AND s2.id <> $2::uuid AND ($4::boolean OR s2.code NOT LIKE 'TEST-%')
WHERE s0.id = $1::uuid AND s0.destination_id IS NOT NULL
ORDER BY sv.title
LIMIT $3
"""


def _kind(item: Any) -> str:
    if item["room_type_id"]:
        return "hotel_room"
    return "service" if item["service_id"] else "tour"


def _unit_net(item: Any) -> str | None:
    """The declined item's net per unit (per room night for a stay, per unit for a service)."""
    if item["net_amount"] is None:
        return None
    units = max(int(item["quantity"] or 1) * (int(item["nights"] or 1) if item["room_type_id"] else 1), 1)
    return format((Decimal(item["net_amount"]) / units).quantize(Decimal("0.01")), "f")


def rank(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Candidates with a rate in force first, then by title (pure)."""
    return sorted(candidates, key=lambda c: (not c["has_rate"], c["title"] or ""))


async def _candidates(
    conn: asyncpg.Connection, item: Any, declined_supplier: str, include_test: bool
) -> list[dict[str, Any]]:
    kind = _kind(item)
    if kind == "tour":
        return []
    sql, ident = (ROOM_CANDIDATES_SQL, item["room_type_id"]) if kind == "hotel_room" else (
        SERVICE_CANDIDATES_SQL, item["service_id"])  # fmt: skip
    rows = [dict(r) for r in await conn.fetch(sql, ident, declined_supplier, MAX_CANDIDATES, include_test)]
    asks = [
        supply_rates.RateAsk(
            room_type_id=r["room_type_id"],
            service_id=r["service_id"],
            on=item["service_date"],
            pax=None if kind == "hotel_room" else int(item["pax"]),
            supplier_id=r["supplier_id"],
        )
        for r in rows
    ]
    found = await supply_rates.rates_in_force_many(conn, asks) if asks else []
    for row, rate in zip(rows, found, strict=True):
        row["has_rate"] = rate is not None
        row["net"] = None if rate is None else {"amount": rate["net_amount"], "currency": rate["currency"]}
        row["unit"] = None if rate is None else rate["unit"]
    return rank(rows)


def _out(item: Any, candidates: list[dict[str, Any]], *, nets: bool) -> dict[str, Any]:
    return {
        "item_no": item["item_no"],
        "line_ref": item["line_ref"],
        "kind": _kind(item),
        "description": item["description"],
        "service_date": item["service_date"],
        "nights": item["nights"],
        "pax": item["pax"],
        "declined_net_per_unit": (
            {"amount": _unit_net(item), "currency": item["net_currency"]} if nets and item["net_amount"] else None
        ),
        "candidates": [
            {
                "component_id": c["component_id"],
                "title": c["title"],
                "star_rating": c["star_rating"],
                "supplier": c["supplier"],
                "has_rate": c["has_rate"],
                "unit": c["unit"],
                "net": c["net"] if nets else None,
            }
            for c in candidates
        ],
    }


async def alternatives(conn: asyncpg.Connection, staff: Staff, ref: str) -> dict[str, Any]:
    """The same-class alternatives of every item of a declined supplier request (409 ``not_declined`` otherwise)."""
    row = await supplier_requests.find(conn, ref)
    if row["status"] != "declined":
        raise Conflict("not_declined", f"{row['code']} is {row['status']}: alternatives follow a decline")
    nets, with_test = staff.can("pricing.read"), code_series.sees(staff)  # AA-1489: test suppliers for E2E only
    items = []
    for item in await conn.fetch(ITEMS_SQL, row["id"]):
        items.append(_out(item, await _candidates(conn, item, row["supplier_id"], with_test), nets=nets))
    return {
        "code": row["code"],
        "supplier": row["supplier_name"],
        "decline_code": row["decline_code"],
        "proposal_ref": row["proposal_ref"],
        "agency_name": row["agency_name"],
        "items": items,
    }


def offer_text(code: str, items: list[dict[str, Any]], chosen: set[str]) -> str:
    """The plain text staff send the agency (pure): per item the chosen options, never a price or a contact."""
    lines = [f"The supplier could not confirm part of your request ({code}). Options of the same class:"]
    for item in items:
        picked = [c for c in item["candidates"] if c["component_id"] in chosen]
        if not picked:
            continue
        when = _when(item["service_date"], item["nights"])
        lines.append(f"- {item['description']} ({when}):")
        lines += [f"    {c['title']} [{c['component_id']}]" for c in picked]
    lines.append("Quote your choice again in your CRM; AA asks that supplier before it confirms.")
    return "\n".join(lines)


def _when(day: date, nights: int | None) -> str:
    return f"{day.isoformat()}, {nights} night(s)" if nights and nights > 1 else day.isoformat()


async def offer(conn: asyncpg.Connection, staff: Staff, ref: str, component_ids: list[str]) -> dict[str, Any]:
    """Record the alternatives offered to the agency (audit) and answer the text to send it."""
    chosen = {c.strip() for c in component_ids if c and c.strip()}
    if not 1 <= len(chosen) <= MAX_OFFERED:
        raise Invalid("invalid_offer", f"offer 1 to {MAX_OFFERED} alternatives")
    found = await alternatives(conn, staff, ref)
    listed = {c["component_id"] for item in found["items"] for c in item["candidates"]}
    unknown = sorted(chosen - listed)
    if unknown:
        raise Invalid("not_an_alternative", f"not an alternative of {found['code']}: {', '.join(unknown)}")
    text = offer_text(found["code"], found["items"], chosen)
    row = await supplier_requests.find(conn, ref)
    await audit.record(
        conn,
        actor_type="staff",
        actor_ref=staff.cis_user_id,
        action="supplier_request.alternatives_offered",
        entity_type=supplier_requests.ENTITY,
        entity_id=row["id"],
        after={"component_ids": sorted(chosen)},
        entity_label=row["code"],
        summary=f"Offered {len(chosen)} same-class alternative(s) to the agency after the decline",
    )
    log.info("supplier_request_alternatives_offered code=%s count=%s", row["code"], len(chosen))
    return {"code": found["code"], "offered": sorted(chosen), "text": text}
