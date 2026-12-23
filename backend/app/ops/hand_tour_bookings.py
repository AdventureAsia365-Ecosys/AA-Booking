"""Supplier bookings of a tour sold at a hand price (AA-1362; AA-1383 asks its operating DMC, AA-1189 D3 prices it).

A tour priced by hand from a price list version (``b2b_quote_lines.price_version_id``) has no component parts
(``booking.b2b_quote_line_parts`` names a room type or a service, never a whole tour), so the part-based Generate of
:mod:`app.ops.component_bookings` made nothing for it and listed it as ``sold_before_split``: the S306 B2B rehearsal
found that the operating DMC that had confirmed the tour (``booking.trip_plans.supplier_id``, asked by AA-1383) never
got a supplier booking, so it could never be billed nor paid. Generate now makes **one pending booking for the whole
tour** with that DMC (AA-1466, bk-107: the DMC the line was quoted with, ``b2b_quote_lines.operating_supplier_id``;
the tour's only for a line quoted before bk-107, so a later change of the tour's DMC never moves a sale):

- **What it books**: the hold line's item of the approved version (``trip_case_version_itinerary`` at the line's
  position; ``holds._open_case`` writes one per hold line), so the database keeps one live booking per tour
  (``supplier_bookings_item_live_uq``) and a second Generate makes nothing. The booking is never linked to the hold
  line (no ``b2b_hold_id``): the desk answered the line, confirming or declining the booking never answers the agency.
- **The facts**: the tour's start date, the line's current pax (sold adults, children and infants minus the
  travellers the agency removed after the sale, :mod:`app.b2b.amendments`), quantity 1, a description naming the tour
  and its days.
- **The net** is the DMC's own answer to its supplier request for this tour (the request item names the plan,
  bk-085): ``confirmed_new_net`` on a request that asked only this tour = its new net; ``confirmed`` = the item's net
  as asked (none when the hand price had no supplier cost on file). Anything else (a request mixing this tour with
  other items: its one new net cannot be split; no confirmed request) books without a net and says so in the notes,
  for staff to enter the DMC's amount on the booking before the bill (AA-1403: the Suppliers tab flags such a
  booking, ``net_missing``, since "Create orders" skips a booking without a net). The same answer (code, ref, who
  recorded it) is read back for the booking by :mod:`app.ops.request_answers`: the ref is prefilled when staff
  confirm the booking, and the tab names the request the net came from.
- **Skip reasons** shown on the Suppliers tab: ``booked`` (a live booking of the item), ``b2b_line_closed``,
  ``line_not_confirmed``, ``no_operating_dmc`` (the plan names no DMC: add the booking by hand, an extra item),
  ``supplier_not_active``.

A tour line sold before tours were split (no part and no price version) keeps ``sold_before_split``
(:mod:`app.ops.component_bookings`). Every write runs in the caller's transaction, after the case lock.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import asyncpg

from app.auth.staff import Staff

LINES_SQL = """
SELECT ql.line_no, ql.line_ref, ql.service_date, l.status AS line_status,
       i.id::text AS version_item_id, i.title AS item_title, i.day_from, i.day_to,
       coalesce(ql.operating_supplier_id, tp.supplier_id)::text AS supplier_id, su.code AS supplier_code,
       su.company_name AS supplier_name,
       su.status AS supplier_status,
       ql.pax_adult + ql.pax_child + ql.pax_infant
         - (SELECT coalesce(sum(r.removed_adults + r.removed_children), 0) FROM booking.b2b_line_reductions r
             WHERE r.hold_id = bh.id AND r.line_ref = ql.line_ref) AS line_pax,
       (SELECT b.code FROM booking.supplier_bookings b WHERE b.version_item_id = i.id
         AND b.status IN ('pending', 'requested', 'confirmed')) AS live_booking,
       rq.status AS request_status, rq.new_net_amount, rq.new_net_currency::text AS new_net_currency,
       rq.item_net_amount, rq.item_net_currency, rq.request_items
FROM booking.b2b_holds bh
JOIN booking.b2b_hold_lines l ON l.hold_id = bh.id
JOIN booking.b2b_quote_lines ql ON ql.quote_id = bh.quote_id AND ql.line_no = l.line_no
JOIN booking.trip_case_versions v ON v.trip_case_id = bh.trip_case_id AND v.is_approved AND v.deleted_at IS NULL
JOIN booking.trip_case_version_itinerary i ON i.trip_case_version_id = v.id AND i.position = ql.line_no
LEFT JOIN booking.trip_plans tp ON tp.id = split_part(ql.component_id, ':', 2)::uuid
LEFT JOIN booking.suppliers su ON su.id = coalesce(ql.operating_supplier_id, tp.supplier_id)
LEFT JOIN LATERAL (
    SELECT r.status, r.new_net_amount, r.new_net_currency, ri.net_amount AS item_net_amount,
           ri.net_currency::text AS item_net_currency,
           (SELECT count(*) FROM booking.supplier_request_items x
             WHERE x.supplier_request_id = r.id AND x.quote_id = ri.quote_id)::int AS request_items
    FROM booking.supplier_request_items ri
    JOIN booking.supplier_requests r ON r.id = ri.supplier_request_id
    WHERE ri.quote_id = ql.quote_id AND ri.line_no = ql.line_no AND ri.trip_plan_id IS NOT NULL
      AND r.supplier_id = coalesce(ql.operating_supplier_id, tp.supplier_id)
      AND r.status IN ('confirmed', 'confirmed_new_net')
    ORDER BY r.answered_at DESC NULLS LAST, r.code DESC
    LIMIT 1
) rq ON true
WHERE bh.trip_case_id = $1::uuid AND bh.status = 'confirmed' AND ql.component_kind = 'trip_plan'
  AND ql.departure_id IS NULL AND ql.price_version_id IS NOT NULL
  AND NOT EXISTS (SELECT 1 FROM booking.b2b_quote_line_parts x WHERE x.quote_id = ql.quote_id
                   AND x.line_no = ql.line_no)
ORDER BY ql.line_no
"""
INSERT_SQL = """
INSERT INTO booking.supplier_bookings (trip_case_id, version_item_id, supplier_id, item_description, service_date,
    pax, quantity, net_amount, net_currency, notes, created_by, updated_by)
VALUES ($1::uuid, $2::uuid, $3::uuid, $4, $5, $6, 1, $7, $8, $9, $10, $10)
ON CONFLICT (version_item_id) WHERE status IN ('pending', 'requested', 'confirmed') AND version_item_id IS NOT NULL
DO NOTHING
RETURNING id::text
"""
NO_NET_NOTE = "No confirmed net of the DMC for this tour on file: enter the DMC's amount before the supplier bill."
SPLIT_NET_NOTE = (
    "The DMC confirmed one net for this tour and other items of the same request: enter this tour's share before the"
    " supplier bill."
)


def skip_reason(line: Any) -> str | None:
    """Why a hand-priced tour line gets no booking from Generate (None = it gets one)."""
    if line["live_booking"] is not None:
        return "booked"
    if line["line_status"] in ("declined", "cancelled"):
        return "b2b_line_closed"
    if line["line_status"] != "confirmed":
        return "line_not_confirmed"
    if line["supplier_id"] is None:
        return "no_operating_dmc"
    if line["supplier_status"] != "active":
        return "supplier_not_active"
    return None


def net(line: Any) -> tuple[Decimal | None, str | None, str | None]:
    """``(net amount, currency, note)`` of the booking from the DMC's confirmed answer (module docstring)."""
    status = line["request_status"]
    if status == "confirmed_new_net" and line["new_net_amount"] is not None:
        if int(line["request_items"] or 0) == 1:
            return Decimal(line["new_net_amount"]), str(line["new_net_currency"]).strip(), None
        return None, None, SPLIT_NET_NOTE
    if status == "confirmed" and line["item_net_amount"] is not None:
        return Decimal(line["item_net_amount"]), str(line["item_net_currency"]).strip(), None
    return None, None, NO_NET_NOTE


def pax(line: Any) -> int:
    return max(1, min(120, int(line["line_pax"] or 1)))


def description(line: Any) -> str:
    days = max(int(line["day_to"] or 0) - int(line["day_from"] or 0) + 1, 1)
    title = " ".join(str(line["item_title"] or "Tour").split())
    span = "1 day" if days == 1 else f"{days} days"
    return f"{title} · whole tour, {span} · {pax(line)} pax"[:500]


def row(line: Any) -> dict[str, Any]:
    amount, currency, note = net(line)
    return {
        "version_item_id": line["version_item_id"],
        "supplier_id": line["supplier_id"],
        "item_description": description(line),
        "service_date": line["service_date"],
        "pax": pax(line),
        "net_amount": amount,
        "net_currency": currency,
        "notes": note,
    }


async def lines(conn: asyncpg.Connection, case_id: str) -> list[Any]:
    return list(await conn.fetch(LINES_SQL, case_id))


async def generate(conn: asyncpg.Connection, staff: Staff, case_id: str) -> list[str]:
    """One pending booking per bookable hand-priced tour line of the (locked) case; the new booking ids."""
    created: list[str] = []
    for line in await lines(conn, case_id):
        if skip_reason(line) is not None:
            continue
        r = row(line)
        new_id = await conn.fetchval(
            INSERT_SQL,
            case_id,
            r["version_item_id"],
            r["supplier_id"],
            r["item_description"],
            r["service_date"],
            r["pax"],
            r["net_amount"],
            r["net_currency"],
            r["notes"],
            staff.cis_user_id,
        )
        if new_id is not None:
            created.append(new_id)
    return created


def unbooked_row(line: Any) -> dict[str, Any]:
    """The Suppliers tab row of a hand-priced tour line without a live booking (the shape of a tour part's row)."""
    reason = skip_reason(line)
    supplier = (
        {"id": line["supplier_id"], "code": line["supplier_code"], "name": line["supplier_name"]}
        if line["supplier_id"]
        else None
    )
    return {
        "version_item_id": None,
        "quote_part_id": None,
        "position": line["line_no"],
        "tour_day": None,
        "title": f"Line {line['line_ref']}",
        "supply_label": description(line),
        "supplier": supplier,
        "b2b_line_status": line["line_status"],
        "bookable": reason is None,
        "skip_reason": reason,
        "waive_reason": None,
        "line_item_id": line["version_item_id"],  # AA-1363: a line with no operating DMC is booked by hand on it
    }


async def unbooked(conn: asyncpg.Connection, case_id: str) -> list[dict[str, Any]]:
    return [unbooked_row(line) for line in await lines(conn, case_id) if line["live_booking"] is None]
