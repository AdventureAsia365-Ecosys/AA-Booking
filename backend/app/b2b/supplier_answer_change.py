"""Whether a supplier request takes an answer now, and what an answer carries besides its outcome (AA-1411, bk-096).

Split out of :mod:`app.b2b.supplier_requests` (file size limit); that module's ``answer_locked`` is the one answer path
of the desk and of the DMC's link (:mod:`app.b2b.supplier_request_links`).

- **The latest answer wins**: an open request takes any answer; an answered one (confirmed, confirmed at a new net,
  declined) may be answered again until a confirmed booking holds a quote of it (``supplier_answer_locked``); a new
  net a final quote already carries never goes back to "as asked" (``new_net_passed_on``); a cancelled request takes
  none (``supplier_request_closed``).
- **Extras**: the price hold the supplier states with a new net (1-720 hours) and a short note.
"""

from __future__ import annotations

from typing import Any

import asyncpg

from app.errors import Conflict, Invalid

ANSWERED = ("confirmed", "confirmed_new_net", "declined")
NOTE_MAX = 500  # technical-constant: the answer_note column's CHECK bound (bk-096)

# AA-1411: may an answered request still change? Not once a confirmed booking holds a quote that carries it; a new
# net is "passed on" once a final quote (AA-1359) carries the request.
CHANGE_SQL = """
WITH q AS (SELECT DISTINCT i.quote_id FROM booking.supplier_request_items i WHERE i.supplier_request_id = $1::uuid)
SELECT EXISTS (SELECT 1 FROM booking.b2b_holds h
               WHERE h.status = 'confirmed' AND h.quote_id IN (SELECT quote_id FROM q)) AS booked,
       EXISTS (SELECT 1 FROM booking.b2b_final_quotes f WHERE f.final_quote_id IN (SELECT quote_id FROM q))
           AS passed_on
"""


def answer_extras(outcome: str, price_hold_hours: int | None, note: str | None) -> tuple[int | None, str | None]:
    """AA-1411: the price hold the supplier states for a new net (1-720 hours; dropped for any other answer) and the
    optional note (trimmed, at most :data:`NOTE_MAX` characters, empty = none)."""
    hours = price_hold_hours if outcome == "confirmed_new_net" else None
    if hours is not None and not 1 <= hours <= 720:  # the registry bound of price_hold_hours (app.terms.registry)
        raise Invalid("invalid_supplier_answer", "a price hold is 1 to 720 hours")
    text = (note or "").strip() or None
    if text is not None and len(text) > NOTE_MAX:
        raise Invalid("invalid_supplier_answer", f"a note is at most {NOTE_MAX} characters")
    return hours, text


def answer_state(row: Any) -> dict[str, Any]:
    """The answer a request holds now (the ``before`` of an audit row): status and what was answered, by whom."""
    net = row.get("new_net_amount")
    return {"status": row["status"], "supplier_ref": row.get("supplier_ref"),
            "new_net": str(net) if net is not None else None, "currency": row.get("new_net_currency"),
            "decline_code": row.get("decline_code"), "price_hold_hours": row.get("answer_price_hold_hours"),
            "answered_by": row.get("answered_by"),
            "answered_at": row["answered_at"].isoformat() if row.get("answered_at") else None}  # fmt: skip


async def change_refusal(conn: asyncpg.Connection, row: dict[str, Any], outcome: str) -> Conflict | None:
    """Why the answer ``outcome`` cannot be recorded on ``row`` now (None: it can). An open request takes any answer;
    a cancelled one none (``supplier_request_closed``); an answered one may change (AA-1411) until a confirmed booking
    holds a quote of it (``supplier_answer_locked``), and a new net already passed on to the agency never goes back
    to "as asked" (``new_net_passed_on``: the supplier gives the price again, or declines)."""
    status = row["status"]
    if status == "open":
        return None
    if status not in ANSWERED:
        return Conflict("supplier_request_closed", f"{row['code']} is {status}: it takes no answer")
    found = await conn.fetchrow(CHANGE_SQL, row["id"])
    if found["booked"]:
        return Conflict(
            "supplier_answer_locked",
            f"{row['code']}: a confirmed booking holds this answer; change the booking from its trip case instead",
        )
    if status == "confirmed_new_net" and outcome == "confirmed" and found["passed_on"]:
        return Conflict(
            "new_net_passed_on",
            f"{row['code']}: the new net is already in the agency's price; record the price again (a new net) or a"
            " decline",
        )
    return None
