"""``booking.notifications`` for staff: the feed, read state and the write helper.

A staff member sees the shared staff queue (``recipient_type = 'staff'`` with no recipient) plus the rows
addressed to them (``recipient_ref`` = their CIS user id, bk-005). Read state is per person in
``booking.notification_reads`` (bk-005), because one queue row is shared by every staff member; the bk-002
``read_at`` column is not used for staff rows. Customer rows (``recipient_type = 'customer'``) never show
here: they were the traveller's feed of the retired B2C half (AA-1046), kept as history; nothing writes one now.

A notification is a row; these helpers send no e-mail (the staff "new inquiry" e-mail went with the inquiry intake).
The feed never returns ``data.mail``, the contract expiry e-mail record of a ``contract.expiring`` row (staff keys of
who was mailed, :mod:`app.supply.contract_expiry_mail`): every staff member reads the shared queue (S291).

A row of a money type (supplier bills, payouts, supplier costs and net rates, supplier bank accounts, agency
billing) shows only to staff holding the
capability that reads that money (:data:`FAMILY_CAPABILITY`, AA-1393): the "B2B desk" custom role (Sales without
``bill.read``) never sees ``supplier_bill.*`` rows in the feed, in the bell count or through mark-read.
"""

from __future__ import annotations

import json
import re
from typing import Any

import asyncpg

from app import audit, paging
from app.auth.staff import Staff

# Fixed vocabulary (S236 UI spec §4.3, shell C-8). trip_case.new_inquiry is what bk-002 intake writes.
STAFF_TYPES = (
    "trip_case.new_inquiry",
    "trip_case.assigned",
    "trip_case.status_changed",
    "proposal.approved",
    # AA-986 L5 (root ADR 0015, Q4): a CIS tour used by an open trip case or a trip plan left the catalog / came back
    # (app.catalog.lifecycle; entity trip_case or trip_plan).
    "tour.retired",
    "tour.reinstated",
    # AA-975: a confirmed B2B booking has on-request lines for the desk to accept or decline (app.b2b.desk).
    "b2b.on_request",
)
# The operations rows (AA-682: supplier_booking.*, trip_check.*, trip_case.gate_blocked; S3 payment.recorded,
# payment.due_soon, invoice.overdue / overpaid / balance_reopened / case_cancelled) are work items, not preferences:
# they are not listed here, so a staff member cannot switch them off.
# Customer feed rows (My Trips, O8); never an e-mail (design D15).
CUSTOMER_TYPES = (
    "proposal.sent",
    "invoice.sent",
    "invoice.updated",
    "invoice.cancelled",
    "payment.reminder",
    "payment.due_soon",
    "invoice.overdue",
)
MAX_PAGE = 100

# AA-1393 (S308 security review): every staff member reads the shared queue, so a row of a money type (bill codes,
# amounts, currencies, supplier names, payout state, bank or agency billing details) shows only to staff who read that
# money elsewhere. The one map, by type family (the part before the first dot) -> the capability that opens it; the
# feed, the bell count and mark-read all apply it. A family that looks like money (MONEY_FAMILY) but is not in the map
# shows to nobody until it is added (default deny); tests/unit/test_aa1393_feed_money.py keeps every type the code
# writes mapped.
FAMILY_CAPABILITY: dict[str, str] = {
    "supplier_bill": "bill.read",  # supplier_bill.approved / .due / .early_payout_requested (bk-030)
    "supplier_payout": "bill.read",
    "payout": "bill.read",
    # What AA pays a supplier (net rates, case and departure costs) reads with the bills (the case cost vs billed panel
    # and the departure costs are bill.read); no row of these families is written yet.
    "supplier_cost": "bill.read",
    "departure_cost": "bill.read",
    "case_cost": "bill.read",
    "supplier_net": "bill.read",
    "supplier_bank": "supplier_bank.read",
    "agency_billing": "agency_billing.read",
    "agency_payment": "agency_billing.read",
    "agency_invoice": "agency_billing.read",
    "billing_entity": "agency_billing.read",
    "billing_terms": "agency_billing.read",
    "invoice": "billing.read",  # the retired B2C money rows (AA-682 S3), kept as history
    "payment": "billing.read",
    # AA-1416: a contract mismatch on an agency cancel (supplier names, fees; app.b2b.cancel_mismatch) and the AA-1412
    # rows kept as history: the business owner and the tech lead, the readers of the audit log and of the watch row.
    "cancel_cost": "audit.read",
}
# "net" only as a whole word of the family (supplier_net, net_rate), not inside one (network). Python re and the
# PostgreSQL ``~`` operator read this pattern the same way.
MONEY_FAMILY = (
    "(bill|payout|bank|payment|invoice|refund|commission|payable|settlement|wallet|deposit|cost|margin|profit"
    "|(^|_)net(_|$))"
)

# AA-1446: work families that are not money but are meant for one group of staff only: a row shows to the staff who
# hold the capability (the price version end reminders, to the staff who make price versions; the Today tile and the
# e-mail follow the same capability). Bound in the feed queries with the money families ($2).
ROLE_FAMILY_CAPABILITY: dict[str, str] = {
    "price_version": "price_version.write",  # price_version.ending (app.catalog.price_version_expiry)
}
assert all(re.fullmatch(r"[a-z_]+", f) for f in ROLE_FAMILY_CAPABILITY)  # noqa: S101 — inlined into VISIBLE below
_ROLE_FAMILIES = ", ".join(f"'{family}'" for family in sorted(ROLE_FAMILY_CAPABILITY))

VISIBLE = (
    "n.recipient_type = 'staff' AND ((n.recipient_ref IS NULL AND n.recipient_id IS NULL) OR n.recipient_ref = $1)"
    f" AND (split_part(n.type, '.', 1) = ANY($2::text[]) OR (split_part(n.type, '.', 1) !~ '{MONEY_FAMILY}'"
    f" AND split_part(n.type, '.', 1) <> ALL(ARRAY[{_ROLE_FAMILIES}]::text[])))"
)
IS_READ = "EXISTS (SELECT 1 FROM booking.notification_reads r WHERE r.notification_id = n.id AND r.cis_user_id = $1)"


def money_families(staff: Staff) -> list[str]:
    """The gated type families this staff member may read in the feed (``$2`` of :data:`VISIBLE`): the money
    families and (AA-1446) the role families of :data:`ROLE_FAMILY_CAPABILITY`."""
    gated = {**FAMILY_CAPABILITY, **ROLE_FAMILY_CAPABILITY}
    return sorted(family for family, capability in gated.items() if staff.can(capability))


def can_see_type(staff: Staff, type_: str) -> bool:
    """:data:`VISIBLE`'s type rule in Python (tests and any caller that filters rows it already holds)."""
    family = type_.split(".", 1)[0]
    if family in ROLE_FAMILY_CAPABILITY:
        return staff.can(ROLE_FAMILY_CAPABILITY[family])
    if re.search(MONEY_FAMILY, family) is None:
        return True
    capability = FAMILY_CAPABILITY.get(family)
    return capability is not None and staff.can(capability)


async def notify_staff(
    conn: asyncpg.Connection,
    *,
    type: str,  # noqa: A002 — the column name
    title: str,
    message: str | None,
    entity_type: str | None,
    entity_id: str | None,
    data: dict[str, Any] | None = None,
    recipient_ref: str | None = None,
) -> None:
    """``recipient_ref`` None = the shared staff queue."""
    await conn.execute(
        """
        INSERT INTO booking.notifications
            (recipient_type, recipient_id, recipient_ref, type, title, message, entity_type, entity_id, data)
        VALUES ('staff', NULL, $1, $2, $3, $4, $5, $6::uuid, $7::jsonb)
        """,
        recipient_ref,
        type,
        title,
        message,
        entity_type,
        entity_id,
        json.dumps(data or {}, default=str),
    )


async def notify_staff_once(
    conn: asyncpg.Connection,
    *,
    type: str,  # noqa: A002 — the column name
    title: str,
    message: str | None,
    entity_type: str,
    entity_id: str,
    reminder_key: str,
    data: dict[str, Any] | None = None,
    recipient_ref: str | None = None,
) -> bool:
    """A reminder written at most once per ``(type, entity_id, reminder_key)`` (bk-027 ``notifications_reminder_uq``,
    AA-682 critic B7). A duplicate is skipped with ON CONFLICT DO NOTHING, so it never aborts the caller's (job)
    transaction. True when the row was written."""
    written = await conn.fetchval(
        """
        INSERT INTO booking.notifications
            (recipient_type, recipient_id, recipient_ref, type, title, message, entity_type, entity_id, data)
        VALUES ('staff', NULL, $1, $2, $3, $4, $5, $6::uuid, $7::jsonb)
        ON CONFLICT DO NOTHING
        RETURNING id::text
        """,
        recipient_ref,
        type,
        title,
        message,
        entity_type,
        entity_id,
        json.dumps({**(data or {}), "reminder_key": reminder_key}, default=str),
    )
    return written is not None


async def unread_count(conn: asyncpg.Connection, staff: Staff) -> int:
    return await conn.fetchval(
        f"SELECT count(*) FROM booking.notifications n WHERE {VISIBLE} AND NOT {IS_READ}",  # noqa: S608 — constants
        staff.cis_user_id,
        money_families(staff),
    )


async def list_feed(
    conn: asyncpg.Connection,
    staff: Staff,
    *,
    unread: bool | None = None,
    type: str | None = None,  # noqa: A002
    q: str | None = None,
    before: str | None = None,
    limit: int = 20,
) -> dict[str, Any]:
    args: list[Any] = [staff.cis_user_id, money_families(staff)]
    where = [VISIBLE]
    if unread is True:
        where.append(f"NOT {IS_READ}")
    elif unread is False:
        where.append(IS_READ)
    if type:
        args.append(type)
        where.append(f"n.type = ${len(args)}")
    if q:
        args.append(paging.contains(q))
        where.append(f"(n.title ILIKE ${len(args)} OR n.message ILIKE ${len(args)})")
    cursor = paging.decode(before)
    if cursor:
        args.extend(cursor)
        where.append(f"(n.created_at, n.id) < (${len(args) - 1}, ${len(args)}::uuid)")
    args.append(min(limit, MAX_PAGE))
    rows = await conn.fetch(
        f"""
        SELECT n.id::text AS id, n.type, n.title, n.message, n.entity_type, n.entity_id::text AS entity_id,
               (n.data - 'mail')::text AS data, n.created_at, {IS_READ} AS read
        FROM booking.notifications n
        WHERE {" AND ".join(where)}
        ORDER BY n.created_at DESC, n.id DESC
        LIMIT ${len(args)}
        """,  # noqa: S608 — fixed fragments, values are bound
        *args,
    )
    items = [{**dict(r), "data": json.loads(r["data"]) if r["data"] else {}} for r in rows]
    return {
        "items": items,
        "unread_count": await unread_count(conn, staff),
        "next_before": paging.next_cursor(items, args[-1], at_key="created_at"),
    }


async def mark_read(conn: asyncpg.Connection, staff: Staff, *, ids: list[str] | None, all_: bool) -> dict[str, Any]:
    """Mark the given visible notifications (or all of them) read for this staff member. Idempotent."""
    if all_:
        status = await conn.execute(
            f"""
            INSERT INTO booking.notification_reads (notification_id, cis_user_id)
            SELECT n.id, $1 FROM booking.notifications n WHERE {VISIBLE}
            ON CONFLICT DO NOTHING
            """,  # noqa: S608 — constants
            staff.cis_user_id,
            money_families(staff),
        )
    else:
        status = await conn.execute(
            f"""
            INSERT INTO booking.notification_reads (notification_id, cis_user_id)
            SELECT n.id, $1 FROM booking.notifications n WHERE {VISIBLE} AND n.id = ANY($3::uuid[])
            ON CONFLICT DO NOTHING
            """,  # noqa: S608 — constants
            staff.cis_user_id,
            money_families(staff),
            ids or [],
        )
    marked = _rowcount(status)
    if marked:
        await audit.record(
            conn,
            actor_type="staff",
            actor_ref=staff.cis_user_id,
            action="notification.read",
            entity_type="staff_user",
            entity_id=staff.cis_user_id,
            after={"marked": marked, "all": all_},
            entity_label=staff.name or staff.cis_user_id,
            summary=f"Marked {marked} notification(s) as read",
        )
    return {"marked": marked, "unread_count": await unread_count(conn, staff)}


def _rowcount(status: str | None) -> int:
    """asyncpg ``execute`` returns a command tag such as ``INSERT 0 3``."""
    try:
        return int((status or "").rsplit(" ", 1)[-1])
    except ValueError:
        return 0
