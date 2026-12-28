"""Agency payments (bk-041 / bk-042; root ADR 0019 b14: no payment provider, money is marked by hand).

**Maker-checker.** Finance (or an admin) records a payment against an issued invoice with a document reference (the
evidence: a bank statement line, a slip or receipt number, an ops file id); another finance or admin user approves or
rejects it (403 ``maker_checker`` for the recorder; a CHECK in the database too). Only approved payments count; an
approval that covers the total marks the invoice paid (database trigger). The decision is final.

Recording needs an ``Idempotency-Key`` (8-200 characters): the same key with the same facts returns the stored payment
(``replayed: true``), other facts are 409 ``idempotency_conflict``. A payment never exceeds what is left to pay after
the approved and the waiting payments (409 ``amount_exceeds_balance``). A card number in any text is 422.
"""

from __future__ import annotations

import json
from decimal import Decimal
from typing import Any

import asyncpg

from app import audit
from app.agency_billing import invoices
from app.auth import self_approval
from app.auth.staff import Staff
from app.errors import Conflict, Forbidden, Invalid, NotFound
from app.ops.money import idempotency_key, looks_like_card_number

COLUMNS = invoices.PAYMENT_COLUMNS
FACTS = ("amount", "method", "received_on", "reference", "document_ref", "note")
LIST_SQL = """
SELECT p.id::text AS id, p.invoice_id::text AS invoice_id, p.amount, p.currency, p.method, p.received_on, p.reference,
       p.document_ref, p.note, p.status, p.recorded_by, p.recorded_at, p.approved_by, p.approved_at, p.rejected_by,
       p.rejected_at, p.reject_reason, p.owner_self_approved, i.number AS invoice_number, i.invoice_kind, b.agency_name
  FROM booking.agency_payment p
  JOIN booking.agency_invoice i ON i.id = p.invoice_id
  JOIN booking.b2b_partners b ON b.tenant_id = i.party_tenant_id
"""


def _out(row: Any) -> dict[str, Any]:
    return dict(row)


async def _audit(conn: asyncpg.Connection, actor: str, action: str, payment: dict[str, Any], label: str,
                 after: dict[str, Any]) -> None:  # fmt: skip
    await audit.record(
        conn,
        actor_type="staff",
        actor_ref=actor,
        action=action,
        entity_type="agency_payment",
        entity_id=payment["id"],
        after=json.loads(json.dumps(after, default=str)),
        entity_label=label[:80],
        summary=action.replace("agency_payment.", "Agency payment ").replace("_", " "),
    )


PAYMENT_FROM = "FROM booking.agency_payment p JOIN booking.agency_invoice i ON i.id = p.invoice_id"


def payment_filter(
    *, state: str | None = None, invoice: str | None = None, actionable_by: str | None = None, owner: bool = False
) -> tuple[str, list[Any]]:
    """The WHERE text and arguments of the payment list (over :data:`PAYMENT_FROM`). The Payments to approve tab and
    the My work tile (AA-1159, :mod:`app.my_work`) both use it: the tile equals the list total for the same filter.
    ``actionable_by``: a staff id; only the payments that person did not record (the recorder never approves or
    rejects their own, 403 ``maker_checker``). ``owner`` (AA-1158): the caller may self-approve (business owner, switch
    on), so their own recorded payments count too (approve only; a rejection stays two-person)."""
    where, args = ["true"], []
    if actionable_by and not owner:
        args.append(actionable_by)
        where.append(f"p.recorded_by <> ${len(args)}")
    if state and state != "all":
        args.append(state)
        where.append(f"p.status = ${len(args)}")
    if invoice:
        args.append(invoice)
        where.append(f"(i.number = ${len(args)} OR i.id::text = ${len(args)})")
    return " AND ".join(where), args


async def queue(conn: asyncpg.Connection, **filters: Any) -> dict[str, Any]:
    """AA-1159 My work: how many payments the list shows for ``filters`` and when the oldest of them was recorded."""
    cond, args = payment_filter(**filters)
    row = await conn.fetchrow(
        f"SELECT count(*)::int AS count, min(p.recorded_at) AS oldest_at {PAYMENT_FROM} WHERE {cond}",  # noqa: S608
        *args,
    )
    return {**dict(row), "earliest_due": None}


async def list_payments(
    conn: asyncpg.Connection,
    *,
    state: str | None = None,
    invoice: str | None = None,
    actionable_by: str | None = None,
    limit: int = 50,
    offset: int = 0,
    owner: bool = False,
) -> dict[str, Any]:
    cond, args = payment_filter(state=state, invoice=invoice, actionable_by=actionable_by, owner=owner)
    total = await conn.fetchval(f"SELECT count(*) {PAYMENT_FROM} WHERE {cond}", *args)  # noqa: S608
    args += [limit, offset]
    rows = await conn.fetch(
        f"{LIST_SQL} WHERE {cond} ORDER BY p.recorded_at DESC, p.id LIMIT ${len(args) - 1} OFFSET ${len(args)}",
        *args,
    )
    items = await invoices.with_people_names(conn, [_out(r) for r in rows])
    return {"items": items, "total": total, "limit": limit, "offset": offset}


async def record(
    conn: asyncpg.Connection, ref: str, body: dict[str, Any], actor: str, key: str | None
) -> dict[str, Any]:
    key = idempotency_key(key)
    if any(looks_like_card_number(body.get(k)) for k in ("reference", "document_ref", "note")):
        raise Invalid("card_number_not_allowed", "a payment card number never goes into Booking")
    async with conn.transaction():
        inv = await invoices._row(conn, ref, lock=True)
        stored = await conn.fetchrow(
            f"SELECT {COLUMNS} FROM booking.agency_payment WHERE invoice_id = $1::uuid AND idempotency_key = $2",  # noqa: S608
            inv["id"],
            key,
        )
        if stored is not None:
            same = all(
                (str(stored[k]) if stored[k] is not None else None)
                == (str(body.get(k)) if body.get(k) is not None else None)
                for k in FACTS
            )
            if not same:
                raise Conflict("idempotency_conflict", "this Idempotency-Key was already used for another payment")
            return {**_out(stored), "replayed": True}
        if inv["status"] != "issued":
            raise Conflict("invoice_not_issued", f"the invoice is {inv['status']}: payments go on an issued invoice")
        left = Decimal(inv["total"]) - Decimal(inv["paid"]) - Decimal(inv["waiting"])
        if Decimal(body["amount"]) > left:
            raise Conflict("amount_exceeds_balance", f"at most {left} {inv['currency']} is left to record",
                           left=str(left))  # fmt: skip
        row = await conn.fetchrow(
            "INSERT INTO booking.agency_payment (invoice_id, amount, currency, method, received_on, reference,"  # noqa: S608
            " document_ref, note, recorded_by, idempotency_key)"
            f" VALUES ($1::uuid, $2, $3, $4, $5, $6, $7, $8, $9, $10) RETURNING {COLUMNS}",
            inv["id"],
            body["amount"],
            inv["currency"],
            body["method"],
            body["received_on"],
            body.get("reference"),
            body["document_ref"].strip(),
            body.get("note"),
            actor,
            key,
        )
        out = _out(row)
        await _audit(conn, actor, "agency_payment.recorded", out, f"{inv['number']} · {inv['agency_name']}",
                     {"amount": out["amount"], "currency": out["currency"], "method": out["method"],
                      "received_on": out["received_on"]})  # fmt: skip
    return {**out, "replayed": False}


def _actor_id(actor: Staff | str) -> str:
    return actor if isinstance(actor, str) else actor.cis_user_id


async def _decide(conn: asyncpg.Connection, payment_id: str, staff: Staff | str, *, approve: bool,
                  reason: str | None = None) -> dict[str, Any]:  # fmt: skip
    """Approve or reject a recorded payment. ``staff`` is the caller (a bare staff id never self-approves). AA-1158
    Q5: the business owner may approve a payment she recorded, flagged ``owner_self_approved``; a rejection is never
    by the recorder."""
    actor = _actor_id(staff)
    flagged = False
    async with conn.transaction():
        row = await conn.fetchrow(
            f"SELECT {COLUMNS} FROM booking.agency_payment WHERE id = $1::uuid FOR UPDATE",  # noqa: S608
            payment_id,
        )
        if row is None:
            raise NotFound("payment_not_found", "no agency payment with this id")
        if row["status"] != "recorded":
            raise Conflict("payment_decided", f"the payment is already {row['status']}")
        if row["recorded_by"] == actor:
            if not approve or isinstance(staff, str):
                raise Forbidden("maker_checker", "the person who recorded a payment cannot approve or reject it")
            flagged = await self_approval.check(
                conn, staff, [row["recorded_by"]], message="the person who recorded a payment cannot approve it"
            )
        inv = await invoices._row(conn, row["invoice_id"], lock=True)
        if approve:
            if inv["status"] != "issued":
                raise Conflict("invoice_not_issued", f"the invoice is {inv['status']}")
            new = await conn.fetchrow(
                "UPDATE booking.agency_payment SET status = 'approved', approved_by = $2, approved_at = now(),"  # noqa: S608
                f" owner_self_approved = $3 WHERE id = $1::uuid RETURNING {COLUMNS}",
                payment_id,
                actor,
                flagged,
            )
        else:
            new = await conn.fetchrow(
                "UPDATE booking.agency_payment SET status = 'rejected', rejected_by = $2, rejected_at = now(),"  # noqa: S608
                f" reject_reason = $3 WHERE id = $1::uuid RETURNING {COLUMNS}",
                payment_id,
                actor,
                (reason or "").strip(),
            )
        out = _out(new)
        status = await conn.fetchval("SELECT status FROM booking.agency_invoice WHERE id = $1::uuid", inv["id"])
        await _audit(conn, actor, "agency_payment.approved" if approve else "agency_payment.rejected", out,
                     f"{inv['number']} · {inv['agency_name']}",
                     {"amount": out["amount"], "invoice_status": status, "reason": out["reject_reason"],
                      **({"owner_self_approved": True} if flagged else {})})  # fmt: skip
    return {**out, "invoice_status": status, "invoice_number": inv["number"]}


async def approve(conn: asyncpg.Connection, payment_id: str, actor: Staff | str) -> dict[str, Any]:
    return await _decide(conn, payment_id, actor, approve=True)


async def reject(conn: asyncpg.Connection, payment_id: str, reason: str, actor: Staff | str) -> dict[str, Any]:
    if looks_like_card_number(reason):
        raise Invalid("card_number_not_allowed", "a payment card number never goes into Booking")
    return await _decide(conn, payment_id, actor, approve=False, reason=reason)
