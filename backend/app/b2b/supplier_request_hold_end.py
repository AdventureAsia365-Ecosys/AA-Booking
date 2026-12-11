"""A supplier request ends with its agency hold (AA-1383, bk-088; root ADR 0024; owner meeting of 04/12/2026, D4a).

The B2B pipeline rehearsal of 06/12/2026 found that a hold the agency released, a hold that ran out and a booking the
agency cancelled all left their supplier requests open: the DMC kept getting reminders (12 h, 20 h) and the staff an
overdue alert for a request nobody needed. :func:`withdraw_for_hold` closes them, in the caller's transaction:

- **Which requests**: the live requests (open, confirmed, confirmed at a new net) of the hold's agency and proposal ref
  that carry an item of one of the hold's quotes (its own quote, or a provisional quote its final quote replaced,
  AA-1359) and that nothing else still needs: no item on a quote of another live (active or confirmed) hold of the
  same agency request, and no item on a quote priced after the hold was placed (a re-check: the CRM quotes the
  client's new choice, which reuses the same requests, before it releases the old hold and places the new one).
- **What happens to each**: ``cancelled`` with the reason (``hold_released``, ``hold_expired`` or
  ``booking_cancelled``), the actor and the time, no next reminder (the reminder run reads open requests only, so the
  DMC hears nothing more); one audit row ``supplier_request.withdrawn`` (``after.reason``, ``after.hold_id``); the
  ``line.supplier_status`` event to the agency feed (:func:`app.b2b.supplier_requests.emit_status`, like a staff
  withdraw: the line reads ``not_requested``).
- **Who is told**: the DMC only when the request e-mail reached it (``mail_status = 'sent'``): one "withdrawn" e-mail on
  the job worker (``bk_supplier_request_mail`` with ``notice = 'withdrawn'``, :mod:`app.b2b.supplier_request_mail`;
  a supplier without an address or a request whose e-mail never left hears nothing, as nothing was asked of it). A
  request the DMC had already confirmed also tells the staff (as a superseded one does), so they make sure the DMC lets
  the space go.

No personal data: codes, ids and a reason. The hold of a staff-entered desk booking ends the same way.

AA-1365 (bk-095): the requests of the hold's **applied amendments** (their own key ``<ref>~amend-N``, items on the
amendment quote) are the booking's live supply, so they are found too. :func:`end_requests` is the per-request part,
shared with :mod:`app.b2b.booking_amend` (a withdrawn amendment, the earlier requests an applied one replaces).
"""

from __future__ import annotations

import logging
from typing import Any

import asyncpg

from app import audit
from app.b2b import supplier_request_mail as mail
from app.b2b import supplier_requests as sr
from app.jobs import queue
from app.notifications import service as notifications

log = logging.getLogger("booking.b2b.supplier_request_hold_end")

REASONS = ("hold_released", "hold_expired", "booking_cancelled")
# AA-1365: the reasons a booking amendment ends requests with (end_requests): the staff withdrew the amendment, or an
# applied amendment replaced the booking's earlier requests (bk-081 cancel_reason values).
AMEND_REASONS = ("staff_withdrawn", "superseded")
NOTICE = mail.WITHDRAWN
HOLD_ENDED_TYPE = "supplier_request.hold_ended"
_WHY = {
    "hold_released": "the agency released its hold",
    "hold_expired": "the agency's hold ran out",
    "booking_cancelled": "the agency cancelled the booking",
    "staff_withdrawn": "the staff withdrew the booking amendment",
    "superseded": "the booking was amended (new dates or party)",
}

# $1 the hold. The live requests of the hold's agency request that carry an item of one of the hold's quotes and no
# item of a quote another live hold of the same request holds, nor of a quote priced after this hold was placed.
HOLD_REQUESTS_SQL = """
WITH h AS (
    SELECT id, partner_id, proposal_ref, created_at FROM booking.b2b_holds WHERE id = $1::uuid
), amended AS (
    SELECT request_ref, amend_quote_id FROM booking.b2b_amendments WHERE hold_id = $1::uuid AND status = 'applied'
), mine AS (
    SELECT quote_id FROM booking.b2b_holds WHERE id = $1::uuid
    UNION SELECT provisional_quote_id FROM booking.b2b_final_quotes WHERE hold_id = $1::uuid
    UNION SELECT amend_quote_id FROM amended
), others AS (
    SELECT o.quote_id FROM booking.b2b_holds o JOIN h ON o.partner_id = h.partner_id
     AND o.proposal_ref = h.proposal_ref AND o.id <> h.id
     WHERE o.status IN ('active', 'confirmed')
    UNION SELECT f.provisional_quote_id FROM booking.b2b_final_quotes f
      JOIN booking.b2b_holds o ON o.id = f.hold_id JOIN h ON o.partner_id = h.partner_id
       AND o.proposal_ref = h.proposal_ref AND o.id <> h.id
     WHERE o.status IN ('active', 'confirmed')
)
SELECT r.id::text AS id, r.code, r.status, r.mail_status, (r.supplier_ref IS NOT NULL) AS was_confirmed,
       s.company_name AS supplier_name
FROM booking.supplier_requests r
JOIN h ON r.partner_id = h.partner_id
 AND (r.proposal_ref = h.proposal_ref OR r.proposal_ref IN (SELECT request_ref FROM amended))
JOIN booking.suppliers s ON s.id = r.supplier_id
WHERE r.status IN ('open', 'confirmed', 'confirmed_new_net')
  AND EXISTS (SELECT 1 FROM booking.supplier_request_items i
              WHERE i.supplier_request_id = r.id AND i.quote_id IN (SELECT quote_id FROM mine))
  AND NOT EXISTS (SELECT 1 FROM booking.supplier_request_items i JOIN booking.b2b_quotes q ON q.id = i.quote_id
                  WHERE i.supplier_request_id = r.id AND i.quote_id NOT IN (SELECT quote_id FROM mine)
                    AND (i.quote_id IN (SELECT quote_id FROM others) OR q.created_at > h.created_at))
ORDER BY r.code
FOR UPDATE OF r
"""
CANCEL_SQL = """
UPDATE booking.supplier_requests
SET status = 'cancelled', cancelled_at = now(), cancelled_by = $2, cancel_reason = $3, next_reminder_at = NULL
WHERE id = $1::uuid AND status IN ('open', 'confirmed', 'confirmed_new_net')
"""


async def withdraw_for_hold(
    conn: asyncpg.Connection, hold_id: str, *, reason: str, actor_type: str, actor_ref: str
) -> list[str]:
    """Cancel the live supplier requests only this ended hold needed (see the module docstring); returns their codes.
    Runs in the caller's transaction (the hold's own change is written there too). AA-1365: the requests of the
    hold's applied amendments (their own key ``request_ref``, items on the amendment quote) are the booking's too."""
    if reason not in REASONS:
        raise ValueError(f"reason is one of {', '.join(REASONS)}")
    codes = await end_requests(
        conn, await conn.fetch(HOLD_REQUESTS_SQL, hold_id), reason=reason, actor_type=actor_type,
        actor_ref=actor_ref, hold_id=hold_id,
    )  # fmt: skip
    if codes:
        log.info("supplier_requests_hold_ended hold=%s reason=%s requests=%s", hold_id, reason, len(codes))
    return codes


async def end_requests(
    conn: asyncpg.Connection,
    rows: list[Any],
    *,
    reason: str,
    actor_type: str,
    actor_ref: str,
    hold_id: str,
    tell_staff: bool = True,
) -> list[str]:
    """End each live request of ``rows`` the one way (AA-1365 shares it with :mod:`app.b2b.booking_amend`):
    ``cancelled`` with the reason, one audit row per request (``supplier_request.withdrawn``, or
    ``supplier_request.superseded`` for a request an applied amendment replaced), the agency's ``line.supplier_status``
    event, the DMC's withdrawn e-mail when the request e-mail reached it and, with ``tell_staff``, the staff
    notification of a request the DMC had confirmed. ``rows`` carry ``id``, ``code``, ``status``, ``mail_status``,
    ``was_confirmed`` and ``supplier_name`` (:data:`HOLD_REQUESTS_SQL`). Returns the codes."""
    if reason not in REASONS + AMEND_REASONS:
        raise ValueError(f"reason is one of {', '.join(REASONS + AMEND_REASONS)}")
    actor = actor_ref[:128]
    action = "supplier_request.superseded" if reason == "superseded" else "supplier_request.withdrawn"
    codes: list[str] = []
    for row in rows:
        await conn.execute(CANCEL_SQL, row["id"], actor, reason)
        await audit.record(
            conn,
            actor_type=actor_type,
            actor_ref=actor,
            action=action,
            entity_type=sr.ENTITY,
            entity_id=row["id"],
            before={"status": row["status"]},
            after={"status": "cancelled", "reason": reason, "hold_id": hold_id},
            entity_label=row["code"],
            summary=f"Withdrew the request to {row['supplier_name']}: {_WHY[reason]}",
        )
        await sr.emit_status(conn, row["id"])
        await _tell(conn, row, reason, actor, tell_staff=tell_staff)
        codes.append(row["code"])
    return codes


async def _tell(conn: asyncpg.Connection, row: Any, reason: str, actor: str, *, tell_staff: bool = True) -> None:
    """The DMC hears of it only when the request e-mail reached it; staff too when the DMC had confirmed."""
    if row["mail_status"] == "sent":
        await queue.enqueue(
            conn,
            sr.MAIL_KIND,
            {"request_id": row["id"], "reminder": 0, "notice": NOTICE},
            idempotency_key=f"{sr.MAIL_KIND}:{row['id']}:{NOTICE}",
            created_by=actor,
        )
    if tell_staff and row["was_confirmed"]:
        await notifications.notify_staff(
            conn,
            type=HOLD_ENDED_TYPE,
            title=f"{row['code']} was confirmed, then {_WHY[reason]}",
            message="The request is withdrawn. Make sure the supplier releases what it held for it.",
            entity_type=sr.ENTITY,
            entity_id=row["id"],
            data={"code": row["code"], "reason": reason},
        )
