"""AA-1364 (bk-108) over HTTP on a real PostgreSQL, as role ``booking`` — the Done-when, end to end:

- a confirmed agency booking that is not completed yet cannot close (409 ``case_not_completed``);
- a completed case with an unpaid supplier bill and an unpaid agency invoice cannot close (409 ``case_close_blocked``,
  the open bill and invoice listed, staff wording); the preview says the same;
- a paid deposit alone does not close it (409, ``agency_not_fully_invoiced``): the balance must be billed and paid too;
- the supplier bill has no trip case and covers a booking of another case too: the close counts only its line on this
  case;
- once the agency paid and the bill is paid, finance closes it: the final margin (received - supplier cost) is stored
  in the case currency with its FX basis, an audit row without the money is written (the case activity feed, read by
  sales and contracting, shows the close and no amount), a second close is refused and the preview shows the stored
  closure; a new bill on the closed case is refused by the database, and by the route as a staff-worded 409;
- roles: sales and contracting neither read nor close; finance and admin do (every route of the slice).

Names are invented."""

from __future__ import annotations

import json
from datetime import timedelta
from decimal import Decimal
from typing import Any

import asyncpg
import pytest
import pytest_asyncio

from app.agency_billing import booking_invoices as bi
from app.ops.closed_case import TEXT as CLOSED_CASE_TEXT
from tests.integration import ops
from tests.integration import test_aa1037_agency_billing as base
from tests.integration.test_aa1037_agency_billing import FIN_A, FIN_B, SALES, Client, _entity, _hold, _ok, _partner
from tests.integration.test_aa1362_payout_gate import _ops_today
from tests.staff_tokens import LocalCis

admin = base.admin
client = base.client
pool = base.pool

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

MAKER, ADMIN_A, ADMIN_B = "it-1364-maker", "it-1364-admin-a", "it-1364-admin-b"
CIS_ROLE = {MAKER: "reviewer", ADMIN_A: "admin", ADMIN_B: "admin", FIN_A: "reviewer", FIN_B: "reviewer",
            SALES: "reviewer"}  # fmt: skip
SUPPLIER = "it-1364 Juniper Cove Tours"
SUPPLIERS = f"SELECT id FROM booking.suppliers WHERE company_name = '{SUPPLIER}'"


def _as(cis: LocalCis, sub: str, key: str | None = None) -> dict[str, str]:
    headers = {"Authorization": f"Bearer {cis.token(sub=sub, cis_role=CIS_ROLE[sub])}"}
    if key:
        headers["Idempotency-Key"] = key
    return headers


async def _purge(conn: asyncpg.Connection) -> None:
    async with conn.transaction():
        await conn.execute("SET LOCAL ROLE bk_owner")
        await conn.execute("DELETE FROM booking.trip_case_closures")
        await conn.execute("DELETE FROM booking.audit_logs WHERE action = 'trip_case.closed'")
        await ops.purge_bills(conn)
        await conn.execute(f"DELETE FROM booking.supplier_bookings WHERE supplier_id IN ({SUPPLIERS})")  # noqa: S608
        await conn.execute(f"DELETE FROM booking.suppliers WHERE company_name = '{SUPPLIER}'")  # noqa: S608


@pytest_asyncio.fixture
async def world(admin: asyncpg.Connection) -> Any:
    await _purge(admin)
    await ops.staff(admin, (MAKER, "contracting"), (ADMIN_A, "admin"), (ADMIN_B, "admin"))
    yield admin
    await _purge(admin)


async def _complete(admin: asyncpg.Connection, case_id: str, today: Any) -> None:
    """The case reaches ``completed`` (the daily lifecycle job moves it the day after its end date; its gates are tested
    in their own files): its dates move into the past, so the agency balance falls due."""
    triggers = "trip_cases_check_transition, trip_cases_post_sale_guard"
    async with admin.transaction():
        await admin.execute("SET LOCAL ROLE bk_owner")
        for trigger in triggers.split(", "):
            await admin.execute(f"ALTER TABLE booking.trip_cases DISABLE TRIGGER {trigger}")
        await admin.execute(
            "UPDATE booking.trip_cases SET status = 'completed', start_date = $2, end_date = $3 WHERE id = $1::uuid",
            case_id,
            today - timedelta(days=10),
            today - timedelta(days=5),
        )
        for trigger in triggers.split(", "):
            await admin.execute(f"ALTER TABLE booking.trip_cases ENABLE TRIGGER {trigger}")


async def _dmc_booking(admin: asyncpg.Connection, case_id: str, day: Any) -> tuple[str, str]:
    sid = await admin.fetchval(
        "INSERT INTO booking.suppliers (company_name, categories, country_code) VALUES ($1, ARRAY['dmc'], 'VN')"
        " RETURNING id::text",
        SUPPLIER,
    )
    booking = await admin.fetchval(
        "INSERT INTO booking.supplier_bookings (trip_case_id, supplier_id, item_description, net_amount, net_currency,"
        " service_date) VALUES ($1::uuid, $2::uuid, 'Three-day lagoon tour', 120, 'USD', $3) RETURNING id::text",
        case_id,
        sid,
        day,
    )
    await admin.execute(
        "UPDATE booking.supplier_bookings SET status = 'requested', requested_at = now() WHERE id = $1::uuid", booking
    )
    await admin.execute(
        "UPDATE booking.supplier_bookings SET status = 'confirmed', confirmed_at = now(), confirmation_ref = 'JC-1'"
        " WHERE id = $1::uuid",
        booking,
    )
    return sid, booking


async def _other_case_booking(admin: asyncpg.Connection, sid: str, day: Any) -> str:
    """A confirmed booking of the same supplier on another (open) trip case."""
    other = await ops.b2b_case(admin, tag="1364-other", status="confirmed")
    booking = await admin.fetchval(
        "INSERT INTO booking.supplier_bookings (trip_case_id, supplier_id, item_description, net_amount, net_currency,"
        " service_date) VALUES ($1::uuid, $2::uuid, 'Harbour transfer', 80, 'USD', $3) RETURNING id::text",
        other["id"],
        sid,
        day,
    )
    for step in ("status = 'requested', requested_at = now()",
                 "status = 'confirmed', confirmed_at = now(), confirmation_ref = 'JC-2'"):  # fmt: skip
        await admin.execute(f"UPDATE booking.supplier_bookings SET {step} WHERE id = $1::uuid", booking)  # noqa: S608
    return booking


async def _pay_invoice(c: Client, cis: LocalCis, invoice: dict[str, str], day: Any, tag: str) -> None:
    """The agency pays an invoice: finance records it, another finance user approves."""
    body = {"amount": invoice["total"], "method": "bank_transfer", "received_on": day.isoformat(), "document_ref": tag}
    payment = await _ok(await c.post(f"/agency-invoices/{invoice['id']}/payments", json=body,
                                     headers=_as(cis, FIN_A, f"it-1364-{tag}")), 201)  # fmt: skip
    await _ok(await c.post(f"/agency-payments/{payment['id']}/approve", headers=_as(cis, FIN_B)))


INVOICES = "SELECT i.id::text AS id, i.total::text AS total FROM booking.agency_invoice i WHERE i.source_hold_id = $1"


async def test_close_is_refused_until_the_money_moved_then_stores_the_margin(
    client: Client, world: asyncpg.Connection, pool: asyncpg.Pool
) -> None:
    admin_conn = world
    c, cis = client
    await _entity(c, cis)
    tid, pid = await _partner(admin_conn, "Juniper Cove Travel")
    now = await admin_conn.fetchval("SELECT now()")
    today = await _ops_today(admin_conn)
    departs = today + timedelta(days=60)
    hold = await _hold(admin_conn, pid, tid, total="1000.00", confirmed=now, departs=departs, tag="1364")
    case_id, case = await admin_conn.fetchrow(
        "SELECT tc.id::text, tc.code FROM booking.b2b_holds h JOIN booking.trip_cases tc ON tc.id = h.trip_case_id"
        " WHERE h.id = $1::uuid",
        hold,
    )
    await bi.run(pool, hold_id=hold, actor="job:it1364")  # the agency deposit invoice, issued, unpaid
    sid, booking = await _dmc_booking(admin_conn, case_id, departs)
    elsewhere = await _other_case_booking(admin_conn, sid, departs)
    # One DMC bill without a trip case: 120 for this case's booking, 80 for a booking of another case.
    bill_body = {"supplier_id": sid, "bill_number": "JC-1", "currency": "USD", "amount": "200.00",
                 "issue_date": today.isoformat(), "due_date": (today + timedelta(days=7)).isoformat(),
                 "bill_kind": "deposit",
                 "lines": [{"supplier_booking_id": booking, "amount": "120.00"},
                           {"supplier_booking_id": elsewhere, "amount": "80.00"}]}  # fmt: skip
    bill = await _ok(await c.post("/supplier-bills", json=bill_body, headers=_as(cis, MAKER, "it-1364-bill-1")), 201)
    await _ok(await c.post(f"/supplier-bills/{bill['id']}/approve", headers=_as(cis, ADMIN_A)))

    # not completed yet
    early = await c.post(f"/trip-cases/{case}/close", headers=_as(cis, FIN_A))
    assert early.status_code == 409 and early.json()["detail"] == "case_not_completed", early.text

    # completed, but the supplier bill and the agency invoice are not paid
    await _complete(admin_conn, case_id, today)
    refused = await c.post(f"/trip-cases/{case}/close", headers=_as(cis, FIN_A))
    assert refused.status_code == 409, refused.text
    body = refused.json()
    assert body["detail"] == "case_close_blocked"
    assert [b["code"] for b in body["open_bills"]] == [bill["code"]] and body["open_bills"][0]["status"] == "approved"
    assert len(body["open_invoices"]) == 1 and body["open_invoices"][0]["status"] == "issued"
    assert body["message"].startswith("This trip cannot be closed yet: 1 supplier bill is not paid yet (")
    view = await _ok(await c.get(f"/trip-cases/{case}/close", headers=_as(cis, FIN_A)))
    assert view["closed"] is False and view["can_close"] is False
    assert view["blockers"]["reasons"] == ["supplier_bills_open", "agency_invoices_open", "agency_not_fully_invoiced"]
    assert await admin_conn.fetchval("SELECT count(*) FROM booking.trip_case_closures") == 0

    # the agency pays its deposit invoice, AA pays the DMC: the balance is not billed yet, so the close is refused
    [dep] = await admin_conn.fetch(INVOICES, hold)
    await _pay_invoice(c, cis, dep, today, "deposit")
    pay = {"amount": "200.00", "method": "bank_transfer", "paid_on": today.isoformat(), "reference": "JC-T1"}
    paid = await _ok(await c.post(f"/supplier-bills/{bill['id']}/payouts", json=pay,
                                  headers=_as(cis, ADMIN_B, "it-1364-p1")), 201)  # fmt: skip
    assert paid["bill"]["status"] == "paid"
    deposit_only = await c.post(f"/trip-cases/{case}/close", headers=_as(cis, FIN_A))
    assert deposit_only.status_code == 409, deposit_only.text
    assert deposit_only.json()["reasons"] == ["agency_not_fully_invoiced"]
    assert "not been invoiced for the whole booking" in deposit_only.json()["message"]

    # the balance falls due (the trip has ended): the booking invoices job bills it and the agency pays it
    await bi.run(pool, hold_id=hold, actor="job:it1364")
    invoices = await admin_conn.fetch(INVOICES + " AND i.id <> $2::uuid", hold, dep["id"])
    assert len(invoices) == 1, invoices
    await _pay_invoice(c, cis, invoices[0], today, "balance")
    received = await admin_conn.fetchval(
        "SELECT sum(amount) FROM booking.agency_invoice_line WHERE source_hold_id = $1::uuid AND NOT voided", hold
    )

    ready = await _ok(await c.get(f"/trip-cases/{case}/close", headers=_as(cis, FIN_A)))
    assert ready["can_close"] is True and ready["blockers"]["reasons"] == []
    assert Decimal(ready["preview"]["margin"]) == received - Decimal("120.00")

    closed = await _ok(await c.post(f"/trip-cases/{case}/close", headers=_as(cis, FIN_A)))
    assert closed["closed"] is True
    stored = closed["closure"]
    assert stored["currency"] == "USD" and stored["closed_by"]["id"] == FIN_A
    assert (Decimal(stored["received"]), Decimal(stored["supplier_cost"]), Decimal(stored["margin"])) == (
        received,
        Decimal("120.00"),
        received - Decimal("120.00"),
    )
    [counted] = stored["fx_basis"]["bills"]
    assert (counted["code"], counted["counted_by"], counted["bill_amount"], counted["amount"]) == (
        bill["code"],
        "lines",
        "200.00",
        "120.00",
    )
    assert received == Decimal("1000.00")
    row = await admin_conn.fetchrow(
        "SELECT margin, fx_basis FROM booking.trip_case_closures WHERE trip_case_id = $1::uuid", case_id
    )
    assert row["margin"] == received - Decimal("120.00") and json.loads(row["fx_basis"])["case_currency"] == "USD"
    logged = await admin_conn.fetchrow(
        "SELECT actor_ref, entity_label, after FROM booking.audit_logs WHERE action = 'trip_case.closed'"
        " AND entity_id = $1::uuid",
        case_id,
    )
    assert logged["actor_ref"] == FIN_A and logged["entity_label"] == case
    assert json.loads(logged["after"]) == {"closed": True}  # the money stays behind profit.read
    margin = str(received - Decimal("120.00"))
    for who in (SALES, MAKER):  # trip_case.read without profit.read: the activity feed shows the close, no money
        feed = await _ok(await c.get(f"/trip-cases/{case}/activity", headers=_as(cis, who)))
        [entry] = [x for x in feed["items"] if x["action"] == "trip_case.closed"]
        assert (entry["summary"], entry["after"]) == (f"Closed {case}", {"closed": True})
        assert "margin" not in json.dumps(feed) and margin not in json.dumps(feed)

    again = await c.post(f"/trip-cases/{case}/close", headers=_as(cis, ADMIN_A))
    assert again.status_code == 409 and again.json()["detail"] == "case_already_closed"
    shown = await _ok(await c.get(f"/trip-cases/{case}/close", headers=_as(cis, ADMIN_A)))
    assert shown["closed"] is True and shown["closure"]["margin"] == stored["margin"]
    with pytest.raises(asyncpg.CheckViolationError, match="closed"):
        await ops.bill(admin_conn, sid, by=MAKER, case_id=case_id, number="JC-2", tag="it-1364-late")
    # a late DMC bill through the route: a staff-worded 409, on the case or by a line on its booking
    late = {**bill_body, "bill_number": "JC-3", "amount": "120.00", "trip_case": case,
            "lines": [{"supplier_booking_id": booking, "amount": "120.00"}]}  # fmt: skip
    for key, body_ in (("late-case", late), ("late-line", {**late, "trip_case": None, "bill_number": "JC-4"})):
        refused_bill = await c.post("/supplier-bills", json=body_, headers=_as(cis, MAKER, f"it-1364-{key}"))
        assert refused_bill.status_code == 409, refused_bill.text
        assert refused_bill.json() == {"detail": "trip_case_closed", "message": f"Trip {case} {CLOSED_CASE_TEXT}"}


async def test_only_finance_and_admin_read_and_close(client: Client, world: asyncpg.Connection) -> None:
    admin_conn = world
    c, cis = client
    case = await ops.b2b_case(admin_conn, tag="1364-roles", status="completed")
    try:
        for who in (SALES, MAKER):
            read = await c.get(f"/trip-cases/{case['code']}/close", headers=_as(cis, who))
            write = await c.post(f"/trip-cases/{case['code']}/close", headers=_as(cis, who))
            assert (read.status_code, write.status_code) == (403, 403), (who, read.text, write.text)
        for who in (FIN_A, ADMIN_A):
            read = await c.get(f"/trip-cases/{case['code']}/close", headers=_as(cis, who))
            assert read.status_code == 200, read.text
            assert read.json()["blockers"]["reasons"][0] == "not_a_b2b_booking"
            write = await c.post(f"/trip-cases/{case['code']}/close", headers=_as(cis, who))
            assert write.status_code == 409 and write.json()["detail"] == "not_a_b2b_booking", write.text
    finally:
        await ops.purge_ops(admin_conn)
