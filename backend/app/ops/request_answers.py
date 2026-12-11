"""The supplier's answer behind a supplier booking (AA-1403): which supplier request (SR) said yes, its ref and net.

When the DMC answers a supplier request "yes", the desk records the DMC's booking reference on the request
(``supplier_requests.supplier_ref``, required for ``confirmed`` / ``confirmed_new_net``; AA-1411: a yes through the
DMC's link with no reference typed stores the request's own code there, which reads as no reference: never
prefilled). The net already reaches the supplier booking (SB): a tour sold at a hand price takes the DMC's confirmed
net (:mod:`app.ops.hand_tour_bookings`), a tour component the part's net, which a final quote scaled to the confirmed
nets (AA-1359). This module finds that answer again for an SB, so the Suppliers tab can prefill the ref when staff
confirm the SB and say where its net came from. The SR yes is a provisional hold, not the booking: the SB is never
confirmed from it (staff click Confirm on each SB after the DMC learnt the booking is final through "Mark requested"
or the PO).

**Matching rules** (all must hold; one lookup for every caller):

- the SR is ``confirmed`` or ``confirmed_new_net`` (a ``cancelled`` one, superseded or withdrawn, never matches);
- the SR asks the SB's supplier (an SB moved to another supplier has no answer);
- the SR item is on the quote the SB was booked from or on that quote's final quote (``b2b_final_quotes``);
- a **tour component** (``quote_part_id``): the item names the part's line and its ``part_no`` is in the item's
  ``part_nos`` (one hotel item answers every night of the stay, so every night SB gets the same ref);
- a **tour sold at a hand price** (a version item, no part): the confirmed hold's line at the item's position, and the
  SR item names that line's trip plan (``trip_plan_id``).

Several matching SRs: the latest answer wins (``answered_at``, then the code). The answer's net is the request's new
net when it was confirmed at a new net (the total of its items), else the item's net as asked.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

import asyncpg

ANSWERS_SQL = """
WITH sb AS (
    SELECT b.id, b.supplier_id, b.trip_case_id, b.quote_part_id, b.version_item_id
    FROM booking.supplier_bookings b WHERE b.id = ANY($1::uuid[])
), keys AS (
    SELECT sb.id AS booking_id, sb.supplier_id, qp.quote_id, qp.line_no, qp.part_no, NULL::text AS trip_plan
    FROM sb JOIN booking.b2b_quote_line_parts qp ON qp.id = sb.quote_part_id
    UNION ALL
    SELECT sb.id, sb.supplier_id, ql.quote_id, ql.line_no, NULL::smallint, split_part(ql.component_id, ':', 2)
    FROM sb
    JOIN booking.trip_case_version_itinerary i ON i.id = sb.version_item_id
    JOIN booking.b2b_holds bh ON bh.trip_case_id = sb.trip_case_id AND bh.status = 'confirmed'
    JOIN booking.b2b_quote_lines ql ON ql.quote_id = bh.quote_id AND ql.line_no = i.position
    WHERE sb.quote_part_id IS NULL AND ql.component_kind = 'trip_plan'
)
SELECT DISTINCT ON (k.booking_id)
       k.booking_id::text AS booking_id, r.code, NULLIF(r.supplier_ref, r.code) AS supplier_ref, r.answered_at,
       r.answered_by,
       st.name AS answered_by_name, r.status,
       CASE WHEN r.status = 'confirmed_new_net' THEN r.new_net_amount ELSE ri.net_amount END AS net_amount,
       CASE WHEN r.status = 'confirmed_new_net' THEN r.new_net_currency ELSE ri.net_currency END::text AS net_currency
FROM keys k
JOIN booking.supplier_request_items ri
  ON ri.line_no = k.line_no
 AND (ri.quote_id = k.quote_id
      OR ri.quote_id IN (SELECT f.final_quote_id FROM booking.b2b_final_quotes f
                          WHERE f.provisional_quote_id = k.quote_id))
 AND (CASE WHEN k.trip_plan IS NULL THEN k.part_no = ANY(ri.part_nos) ELSE ri.trip_plan_id::text = k.trip_plan END)
JOIN booking.supplier_requests r
  ON r.id = ri.supplier_request_id AND r.supplier_id = k.supplier_id AND r.status IN ('confirmed', 'confirmed_new_net')
LEFT JOIN booking.staff_users st ON st.cis_user_id = r.answered_by
ORDER BY k.booking_id, r.answered_at DESC NULLS LAST, r.code DESC
"""


def answer_out(row: Any) -> dict[str, Any]:
    """The ``request_answer`` of an SB (the net is redacted by the caller without ``pricing.read``)."""
    return {
        "code": row["code"],
        "supplier_ref": (row["supplier_ref"] or "").strip() or None,
        "answered_at": row["answered_at"],
        "answered_by": {"id": row["answered_by"], "name": row["answered_by_name"]} if row["answered_by"] else None,
        "status": row["status"],
        "net_amount": row["net_amount"],
        "net_currency": (row["net_currency"] or "").strip() or None,
    }


async def for_bookings(conn: asyncpg.Connection, booking_ids: Iterable[str]) -> dict[str, dict[str, Any]]:
    """The supplier's answer behind each of these supplier bookings, by booking id (absent = no matching answer)."""
    ids = sorted({str(i) for i in booking_ids if i})
    if not ids:
        return {}
    return {r["booking_id"]: answer_out(r) for r in await conn.fetch(ANSWERS_SQL, ids)}


def ref_source(confirmation_ref: str, answer: dict[str, Any] | None) -> str:
    """``supplier_request`` when staff kept the answer's prefilled ref unchanged, else ``typed`` (the confirm audit)."""
    if answer and answer.get("supplier_ref") and confirmation_ref.strip() == answer["supplier_ref"]:
        return "supplier_request"
    return "typed"
