"""AA-1361 (bk-084; PR-33 steps 4, 5, 7, decision A) on a real PostgreSQL, as role ``booking``: the Linear Done-when
end to end on per-booking invoices.

- a booking confirmed today, far from departure: one deposit invoice (30 % from the default terms) issued the same
  day, due ``agency_deposit_due_business_days`` (3, bk-084 seed) business days later; a re-run writes nothing;
- a booking 20 days out: one full invoice, due before departure;
- a booking found late (confirmed 60 days ago, 40 days out): its deposit and its balance in one run, the balance due
  on the balance date;
- the monthly settlement draft of this month bills none of them (fees only); the staff list finds them by the
  booking's code with their role;
- void the balance invoice: the next run writes the balance again as a draft (never a second automatic issue), which
  finance issues;
- cancel bookings: an unpaid deposit invoice is voided by the cancel (free window: nothing left to remind or to stop
  credit on; inside the fee window: the monthly draft bills the whole fee), a partly paid one stays for finance.

Dates are relative to the database day (the job reads ``current_date``). Names are invented."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import asyncpg
import pytest

from app.agency_billing import booking_invoices as bi
from app.agency_billing import drafts, reminders
from app.b2b import cancellation, desk
from tests.integration import test_aa1037_agency_billing as base
from tests.integration.test_aa1037_agency_billing import FIN_A, Client, _as, _entity, _err, _hold, _ok, _partner

# The AA-1037 fixtures (purge of the it-1037 partners, the CIS billing view stand-in, the staff client, a pool).
admin = base.admin
client = base.client
pool = base.pool

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

INVOICES_SQL = """
SELECT i.id::text AS id, i.number, i.status, i.total, i.due_date, i.issued_on, i.period_start, i.issued_by,
       i.idempotency_key, l.line_role, l.amount
  FROM booking.agency_invoice i JOIN booking.agency_invoice_line l ON l.invoice_id = i.id
 WHERE i.source_hold_id = $1::uuid ORDER BY i.created_at, l.line_no
"""


async def _invoices(admin: asyncpg.Connection, hold: str) -> list[asyncpg.Record]:
    return await admin.fetch(INVOICES_SQL, hold)


async def _deposit_due(admin: asyncpg.Connection, hold: str) -> object:
    tz = await desk.ops_timezone(admin)
    return await admin.fetchval(
        "SELECT (booking.b2b_answer_due(confirmed_at, 3, $2) AT TIME ZONE $2)::date FROM booking.b2b_holds"
        " WHERE id = $1::uuid",
        hold,
        tz,
    )


async def test_deposit_on_confirm_and_one_full_invoice_for_a_late_booking(
    client: Client, admin: asyncpg.Connection, pool: asyncpg.Pool
) -> None:
    c, cis = client
    await _entity(c, cis)
    tid, pid = await _partner(admin, "Saffron Cove")
    now = await admin.fetchval("SELECT now()")
    today = await admin.fetchval("SELECT current_date")
    far = await _hold(admin, pid, tid, total="1000.00", confirmed=now, departs=today + timedelta(days=120), tag="far")
    near = await _hold(admin, pid, tid, total="400.00", confirmed=now, departs=today + timedelta(days=20), tag="near")

    out = await bi.run(pool, hold_id=far, actor="job:it1361")
    assert (out["bookings"], out["invoiced"], out["issued"], out["blocked"]) == (1, 1, 1, {})
    [dep] = await _invoices(admin, far)
    assert (dep["status"], dep["line_role"], dep["total"], dep["amount"]) == ("issued", "deposit", Decimal("300.00"),
                                                                              Decimal("300.00"))  # fmt: skip
    assert dep["number"].startswith("AAT-") and dep["issued_on"] == today and dep["period_start"] == today
    assert dep["due_date"] == await _deposit_due(admin, far) and dep["due_date"] > today
    assert dep["issued_by"] == bi.ACTOR and dep["idempotency_key"] == f"booking:{far}:deposit"
    again = await bi.run(pool, hold_id=far, actor="job:it1361")
    assert (again["not_due"], again["issued"]) == (1, 0) and len(await _invoices(admin, far)) == 1

    # Linear "done when": a booking 20 days out gets one full invoice, due before departure.
    await bi.run(pool, hold_id=near, actor="job:it1361")
    [full] = await _invoices(admin, near)
    assert (full["line_role"], full["total"]) == ("full", Decimal("400.00"))
    assert today <= full["due_date"] < today + timedelta(days=20)
    assert full["due_date"] == await _deposit_due(admin, near)

    # the monthly settlement draft of this month bills none of them (fees only)
    month = await drafts.run_settlement(pool, period=today.strftime("%Y-%m"), tenant_id=tid, actor="job:it1361")
    assert month["lines_added"] == 0

    code = await admin.fetchval(
        "SELECT tc.code FROM booking.b2b_holds h JOIN booking.trip_cases tc ON tc.id = h.trip_case_id"
        " WHERE h.id = $1::uuid",
        far,
    )
    listed = await _ok(await c.get("/agency-invoices", params={"q": code}, headers=_as(cis, FIN_A)))
    assert [(i["booking_code"], i["booking_role"], i["source_hold_id"]) for i in listed["items"]] == [
        (code, "deposit", far)
    ]


async def test_a_booking_found_late_and_a_voided_balance(
    client: Client, admin: asyncpg.Connection, pool: asyncpg.Pool
) -> None:
    c, cis = client
    await _entity(c, cis)
    tid, pid = await _partner(admin, "Larkspur Strand")
    now = await admin.fetchval("SELECT now()")
    today = await admin.fetchval("SELECT current_date")
    hold = await _hold(admin, pid, tid, total="1000.00", confirmed=now - timedelta(days=60),
                       departs=today + timedelta(days=40), tag="late")  # fmt: skip

    out = await bi.run(pool, hold_id=hold, actor="job:it1361")
    assert (out["invoiced"], out["issued"]) == (1, 2)
    dep, bal = await _invoices(admin, hold)
    assert (dep["line_role"], dep["amount"], dep["due_date"]) == ("deposit", Decimal("300.00"), today)
    assert (bal["line_role"], bal["amount"], bal["due_date"]) == ("balance", Decimal("700.00"),
                                                                  today + timedelta(days=10))  # fmt: skip
    _err(await c.post(f"/agency-invoices/{dep['id']}/payments", json={"amount": "800.00", "method": "cash",
         "received_on": today.isoformat(), "document_ref": "receipt 61"},
         headers=_as(cis, FIN_A, "pay-it1361-over")), 409, "amount_exceeds_balance")  # fmt: skip

    voided = await _ok(await c.post(f"/agency-invoices/{bal['id']}/void", json={"reason": "wrong amount"},
                                    headers=_as(cis, FIN_A)))  # fmt: skip
    assert voided["status"] == "void"
    redo = await bi.run(pool, hold_id=hold, actor="job:it1361")
    assert (redo["issued"], redo["drafted"]) == (0, 1)
    draft = (await _invoices(admin, hold))[-1]
    assert (draft["status"], draft["line_role"], draft["amount"]) == ("draft", "balance", Decimal("700.00"))
    assert (await bi.run(pool, hold_id=hold, actor="job:it1361"))["drafted"] == 0  # the draft counts as billed
    issued = await _ok(await c.post(f"/agency-invoices/{draft['id']}/issue",
                                    json={"due_date": (today + timedelta(days=10)).isoformat()},
                                    headers=_as(cis, FIN_A)))  # fmt: skip
    assert issued["status"] == "issued" and issued["booking_role"] == "balance"


async def _cancel(admin: asyncpg.Connection, pool: asyncpg.Pool, pid: str, hold: str) -> dict[str, object]:
    case = await admin.fetchval("SELECT trip_case_id::text FROM booking.b2b_holds WHERE id = $1::uuid", hold)
    return await cancellation.cancel_booking(pool, partner_id=pid, client_id=base.CLIENT, booking_id=case,
                                             reason_code="client_cancelled", dry_run=False,
                                             idempotency_key=f"cancel-it1361-{hold[:8]}")  # fmt: skip


MONTHLY_SQL = """
SELECT l.source_hold_id::text AS hold, l.line_role, l.amount FROM booking.agency_invoice_line l
  JOIN booking.agency_invoice i ON i.id = l.invoice_id
 WHERE i.party_tenant_id = $1::uuid AND i.source_hold_id IS NULL AND NOT l.voided ORDER BY l.amount
"""


async def test_a_cancelled_booking_keeps_no_open_booking_invoice(
    client: Client, admin: asyncpg.Connection, pool: asyncpg.Pool
) -> None:
    c, cis = client
    await _entity(c, cis)
    tid, pid = await _partner(admin, "Cobalt Reach")
    now = await admin.fetchval("SELECT now()")
    today = await admin.fetchval("SELECT current_date")
    free = await _hold(admin, pid, tid, total="1000.00", confirmed=now, departs=today + timedelta(days=120), tag="free")
    feed = await _hold(admin, pid, tid, total="1000.00", confirmed=now, departs=today + timedelta(days=50), tag="fee")
    paid = await _hold(admin, pid, tid, total="1000.00", confirmed=now, departs=today + timedelta(days=40), tag="paid")
    for hold in (free, feed, paid):
        await bi.run(pool, hold_id=hold, actor="job:it1361")
    [part] = await _invoices(admin, paid)
    assert (part["line_role"], part["status"]) == ("full", "issued")
    pay = await _ok(await c.post(f"/agency-invoices/{part['id']}/payments", json={"amount": "100.00",
                    "method": "cash", "received_on": today.isoformat(), "document_ref": "receipt 62"},
                    headers=_as(cis, FIN_A, "pay-it1361-part")), 201)  # fmt: skip
    await _ok(await c.post(f"/agency-payments/{pay['id']}/approve", headers=_as(cis, base.FIN_B)))

    # the free window (120 days out, fee 0): the deposit invoice is voided by the cancel, by the system
    assert (await _cancel(admin, pool, pid, free))["fee"]["amount"] == "0.00"
    [dep] = await _invoices(admin, free)
    assert (dep["line_role"], dep["status"]) == ("deposit", "void")
    voided = await admin.fetchrow("SELECT voided_by, void_reason FROM booking.agency_invoice WHERE id = $1::uuid",
                                  dep["id"])  # fmt: skip
    assert (voided["voided_by"], voided["void_reason"]) == (bi.ACTOR, bi.CANCEL_VOID_REASON)
    # inside the fee window (50 days out, 25 %): the deposit is voided too, the monthly draft bills the whole fee
    assert (await _cancel(admin, pool, pid, feed))["fee"]["amount"] == "250.00"
    assert [r["status"] for r in await _invoices(admin, feed)] == ["void"]
    # partly paid: finance decides, the invoice stays issued and the fee line nets what it billed
    assert (await _cancel(admin, pool, pid, paid))["fee"]["amount"] == "250.00"
    assert [r["status"] for r in await _invoices(admin, paid)] == ["issued"]

    # nothing more is written for a cancelled booking, and no reminder ever picks up a voided invoice
    assert (await bi.run(pool, hold_id=free, actor="job:it1361"))["bookings"] == 0
    overdue = {r["id"] for r in await admin.fetch(reminders.OVERDUE_SQL, today + timedelta(days=400), 1000)}
    assert dep["id"] not in overdue and part["id"] in overdue
    month = await drafts.run_settlement(pool, period=today.strftime("%Y-%m"), tenant_id=tid, actor="job:it1361")
    assert month["lines_added"] == 2
    assert [(r["hold"], r["line_role"], r["amount"]) for r in await admin.fetch(MONTHLY_SQL, tid)] == [
        (paid, "cancellation_fee", Decimal("-750.00")),
        (feed, "cancellation_fee", Decimal("250.00")),
    ]
