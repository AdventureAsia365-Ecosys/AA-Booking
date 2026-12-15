"""AA-1362 (bk-086) over HTTP on a real PostgreSQL, as role ``booking`` — the Done-when, end to end:

- a confirmed agency booking gets its deposit invoice (bk-084 job); a DMC's published contract states its payment
  terms (30 % two days after the supplier confirms, the balance 21 days before the service);
- a deposit bill entered without a due date takes the contract's day; the schedule read shows the contract dates;
- its payout is refused while the agency deposit is unpaid (409 ``agency_deposit_unpaid`` with the reason) and the
  bill detail turns Pay off with the same reason;
- an early payout: asked by one admin, refused to the same admin, approved by another, fixed once approved; the
  payout then goes through, flagged in its audit row;
- once the agency paid its deposit (recorded and approved by finance), a balance bill still waits for the agency
  balance, and its gate shows the paid deposit invoice;
- review S305: once an early payout is asked, the bill's amount, kind and lines are refused (409
  ``early_payout_asked``) until the request is withdrawn; a cancelled agency booking is settled by its cancellation
  fee (a fee still owed holds the supplier's cancellation charge with ``agency_cancellation_fee_unpaid``, a free
  cancellation opens it), whatever the bill's kind.

Names are invented."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import asyncpg
import pytest
import pytest_asyncio

from app.agency_billing import booking_invoices as bi
from app.ops import lifecycle, payout_gate
from tests.integration import ops
from tests.integration import test_aa1037_agency_billing as base
from tests.integration.test_aa1037_agency_billing import FIN_A, FIN_B, Client, _entity, _hold, _ok, _partner
from tests.staff_tokens import LocalCis

admin = base.admin
client = base.client
pool = base.pool

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

MAKER, ADMIN_A, ADMIN_B = "it-1362-maker", "it-1362-admin-a", "it-1362-admin-b"
CIS_ROLE = {MAKER: "reviewer", ADMIN_A: "admin", ADMIN_B: "admin", FIN_A: "reviewer", FIN_B: "reviewer"}
SUPPLIER = "it-1362 Heron Point Cruises"


def _as(cis: LocalCis, sub: str, key: str | None = None) -> dict[str, str]:
    headers = {"Authorization": f"Bearer {cis.token(sub=sub, cis_role=CIS_ROLE[sub])}"}
    if key:
        headers["Idempotency-Key"] = key
    return headers


async def _purge(conn: asyncpg.Connection) -> None:
    suppliers = f"SELECT id FROM booking.suppliers WHERE company_name = '{SUPPLIER}'"
    contracts = f"SELECT id FROM booking.supplier_contracts WHERE supplier_id IN ({suppliers})"  # noqa: S608
    async with conn.transaction():
        await conn.execute("SET LOCAL ROLE bk_owner")
        await ops.purge_bills(conn)
        await conn.execute(f"DELETE FROM booking.supplier_bookings WHERE supplier_id IN ({suppliers})")  # noqa: S608
        await conn.execute("ALTER TABLE booking.supplier_contract_terms DISABLE TRIGGER supplier_contract_terms_guard")
        await conn.execute(f"DELETE FROM booking.supplier_contract_terms WHERE supplier_contract_id IN ({contracts})")  # noqa: S608
        await conn.execute("ALTER TABLE booking.supplier_contract_terms ENABLE TRIGGER supplier_contract_terms_guard")
        await conn.execute(f"DELETE FROM booking.supplier_contracts WHERE supplier_id IN ({suppliers})")  # noqa: S608
        await conn.execute(f"DELETE FROM booking.suppliers WHERE company_name = '{SUPPLIER}'")  # noqa: S608


async def _ops_today(conn: asyncpg.Connection) -> Any:
    """Today in the ops time zone, the day the schedule counts from (the DB's current_date is UTC: between 17:00Z and
    midnight UTC it is still yesterday in Ho Chi Minh City, and the expected due dates came out one day early)."""
    tz = await lifecycle.ops_timezone(conn)
    return await conn.fetchval("SELECT (now() AT TIME ZONE $1)::date", tz)


@pytest_asyncio.fixture
async def world(admin: asyncpg.Connection) -> Any:
    await _purge(admin)
    await ops.staff(admin, (MAKER, "contracting"), (ADMIN_A, "admin"), (ADMIN_B, "admin"))
    yield admin
    await _purge(admin)


async def _dmc(admin: asyncpg.Connection, case_id: str, service_day: Any) -> tuple[str, str]:
    """The DMC with a published contract (terms set while draft) and one confirmed booking on the case."""
    sid = await admin.fetchval(
        "INSERT INTO booking.suppliers (company_name, categories, country_code) VALUES ($1, ARRAY['dmc'], 'VN')"
        " RETURNING id::text",
        SUPPLIER,
    )
    cid = await admin.fetchval(
        "INSERT INTO booking.supplier_contracts (supplier_id, title, valid_from, currency, status, created_by)"
        " VALUES ($1::uuid, 'Heron Point 2027', current_date - 30, 'USD', 'draft', $2) RETURNING id::text",
        sid,
        MAKER,
    )
    await admin.execute(
        "INSERT INTO booking.supplier_contract_terms (supplier_contract_id, deposit_pct, deposit_due_days,"
        " balance_due_days_before, created_by) VALUES ($1::uuid, 30, 2, 21, $2)",
        cid,
        MAKER,
    )
    await admin.execute(
        "UPDATE booking.supplier_contracts SET status = 'published', published_by = $2, published_at = now()"
        " WHERE id = $1::uuid",
        cid,
        ADMIN_A,
    )
    booking = await admin.fetchval(
        "INSERT INTO booking.supplier_bookings (trip_case_id, supplier_id, item_description, net_amount, net_currency,"
        " service_date) VALUES ($1::uuid, $2::uuid, 'Two-day river cruise', 500, 'USD', $3) RETURNING id::text",
        case_id,
        sid,
        service_day,
    )
    await admin.execute(
        "UPDATE booking.supplier_bookings SET status = 'requested', requested_at = now() WHERE id = $1::uuid", booking
    )
    await admin.execute(
        "UPDATE booking.supplier_bookings SET status = 'confirmed', confirmed_at = now(), confirmation_ref = 'HP-C1'"
        " WHERE id = $1::uuid",
        booking,
    )
    return sid, booking


def _bill(sid: str, case: str, booking: str, kind: str, n: int, amount: str, day: Any) -> dict[str, Any]:
    line = {"supplier_booking_id": booking, "amount": amount}
    return {"supplier_id": sid, "trip_case": case, "bill_number": f"HP-{n}", "currency": "USD", "amount": amount,
            "issue_date": day.isoformat(), "bill_kind": kind, "lines": [line]}  # fmt: skip


async def test_the_payout_waits_for_the_agency_and_the_dates_come_from_the_contract(
    client: Client, world: asyncpg.Connection, pool: asyncpg.Pool
) -> None:
    admin_conn = world
    c, cis = client
    await _entity(c, cis)
    tid, pid = await _partner(admin_conn, "Heron Point Travel")
    now = await admin_conn.fetchval("SELECT now()")
    today = await _ops_today(admin_conn)
    departs = today + timedelta(days=60)
    hold = await _hold(admin_conn, pid, tid, total="1000.00", confirmed=now, departs=departs, tag="1362")
    case_id, case = await admin_conn.fetchrow(
        "SELECT tc.id::text, tc.code FROM booking.b2b_holds h JOIN booking.trip_cases tc ON tc.id = h.trip_case_id"
        " WHERE h.id = $1::uuid",
        hold,
    )
    await bi.run(pool, hold_id=hold, actor="job:it1362")  # the agency deposit invoice, issued, unpaid
    sid, booking = await _dmc(admin_conn, case_id, departs)

    # the contract's dates: deposit 2 days after the supplier confirmed (today), balance 21 days before the service
    sched = await _ok(await c.get("/supplier-bills/schedule", params={"supplier_id": sid, "case": case},
                                  headers=_as(cis, MAKER)))  # fmt: skip
    [item] = sched["items"]
    assert (item["deposit_due"], item["balance_due"]) == (
        (today + timedelta(days=2)).isoformat(), (departs - timedelta(days=21)).isoformat()
    )  # fmt: skip
    assert (item["deposit_pct"], item["deposit_amount"], item["balance_amount"]) == ("30.00", "150.00", "350.00")
    assert item["set_by"]["balance"]["contract"] == "Heron Point 2027"

    # a deposit bill entered without a due date takes the contract's day
    body = _bill(sid, case, booking, "deposit", 1, "150.00", today)
    made = await _ok(await c.post("/supplier-bills", json=body, headers=_as(cis, MAKER, "it-1362-bill-1")), 201)
    assert made["due_date"] == (today + timedelta(days=2)).isoformat() and made["bill_kind"] == "deposit"
    await _ok(await c.post(f"/supplier-bills/{made['id']}/approve", headers=_as(cis, ADMIN_A)))

    pay = {"amount": "150.00", "method": "bank_transfer", "paid_on": today.isoformat(), "reference": "HP-T1"}
    refused = await c.post(f"/supplier-bills/{made['id']}/payouts", json=pay, headers=_as(cis, ADMIN_B, "it-1362-p1"))
    assert refused.status_code == 409 and refused.json()["detail"] == "agency_deposit_unpaid", refused.text
    assert case in refused.json()["message"] and refused.json()["payout_gate"]["state"] == "blocked"
    detail = await _ok(await c.get(f"/supplier-bills/{made['id']}", headers=_as(cis, ADMIN_B)))
    assert detail["actions"]["pay"] is False and detail["actions"]["pay_blocker"] == "agency_deposit_unpaid"
    assert detail["actions"]["early_payout_request"] is True
    assert detail["schedule"][0]["deposit_due"] == made["due_date"]

    # the early payout: one admin asks, the same admin cannot approve, another does; then it is fixed
    asked = await _ok(await c.post(f"/supplier-bills/{made['id']}/early-payout", json={"reason": "season deal"},
                                   headers=_as(cis, ADMIN_B)))  # fmt: skip
    assert asked["early_payout"]["requested_by"]["id"] == ADMIN_B and asked["actions"]["early_payout_approve"]
    own = await c.post(f"/supplier-bills/{made['id']}/early-payout/approve", headers=_as(cis, ADMIN_B))
    assert own.status_code == 403 and own.json()["detail"] == "maker_checker"
    approved = await _ok(await c.post(f"/supplier-bills/{made['id']}/early-payout/approve", headers=_as(cis, ADMIN_A)))
    assert approved["payout_gate"]["state"] == "released" and approved["early_payout"]["owner_self"] is False
    payer_view = await _ok(await c.get(f"/supplier-bills/{made['id']}", headers=_as(cis, ADMIN_B)))
    assert payer_view["actions"]["pay"] is True  # ADMIN_A approved the bill, so ADMIN_B records the payout
    late = await c.post(f"/supplier-bills/{made['id']}/early-payout/withdraw", json={"reason": "x"},
                        headers=_as(cis, ADMIN_B))  # fmt: skip
    assert late.status_code == 409 and late.json()["detail"] == "early_payout_approved"
    paid = await _ok(await c.post(f"/supplier-bills/{made['id']}/payouts", json=pay,
                                  headers=_as(cis, ADMIN_B, "it-1362-p1")), 201)  # fmt: skip
    assert paid["bill"]["status"] == "paid"
    audit = await admin_conn.fetchval(
        "SELECT after ->> 'early_payout' FROM booking.audit_logs WHERE action = 'supplier_payout.recorded'"
        " AND entity_label LIKE $1",
        f"{made['code']}%",
    )
    assert audit == "true"

    # the agency pays its deposit: a deposit bill goes at once, a balance bill still waits for the agency balance
    [dep] = await admin_conn.fetch(
        "SELECT i.id::text AS id, i.total::text AS total FROM booking.agency_invoice i WHERE i.source_hold_id = $1",
        hold,
    )
    payment = await _ok(await c.post(f"/agency-invoices/{dep['id']}/payments", json={"amount": dep["total"],
                        "method": "bank_transfer", "received_on": today.isoformat(), "document_ref": "slip 1362"},
                        headers=_as(cis, FIN_A, "it-1362-agency-pay")), 201)  # fmt: skip
    await _ok(await c.post(f"/agency-payments/{payment['id']}/approve", headers=_as(cis, FIN_B)))
    body = _bill(sid, case, booking, "balance", 2, "350.00", today)
    balance = await _ok(await c.post("/supplier-bills", json=body, headers=_as(cis, MAKER, "it-1362-bill-2")), 201)
    assert balance["due_date"] == (departs - timedelta(days=21)).isoformat()
    await _ok(await c.post(f"/supplier-bills/{balance['id']}/approve", headers=_as(cis, ADMIN_A)))
    pay2 = {**pay, "amount": "350.00", "reference": "HP-T2"}
    held = await c.post(f"/supplier-bills/{balance['id']}/payouts", json=pay2, headers=_as(cis, ADMIN_B, "it-1362-p2"))
    assert held.status_code == 409 and held.json()["detail"] == "agency_balance_unpaid", held.text
    gate = (await _ok(await c.get(f"/supplier-bills/{balance['id']}", headers=_as(cis, ADMIN_B))))["payout_gate"]
    assert gate["holds"][0]["paid"] is False and gate["holds"][0]["invoices"][0]["status"] == "paid"


async def test_an_early_payout_request_fixes_the_bill_until_it_is_withdrawn(
    client: Client, world: asyncpg.Connection, pool: asyncpg.Pool
) -> None:
    admin_conn = world
    c, cis = client
    await _entity(c, cis)
    tid, pid = await _partner(admin_conn, "Heron Point Scope")
    now = await admin_conn.fetchval("SELECT now()")
    today = await _ops_today(admin_conn)
    departs = today + timedelta(days=60)
    hold = await _hold(admin_conn, pid, tid, total="1000.00", confirmed=now, departs=departs, tag="1362s")
    case_id, case = await admin_conn.fetchrow(
        "SELECT tc.id::text, tc.code FROM booking.b2b_holds h JOIN booking.trip_cases tc ON tc.id = h.trip_case_id"
        " WHERE h.id = $1::uuid",
        hold,
    )
    await bi.run(pool, hold_id=hold, actor="job:it1362")
    sid, booking = await _dmc(admin_conn, case_id, departs)
    body = _bill(sid, case, booking, "deposit", 3, "150.00", today)
    made = await _ok(await c.post("/supplier-bills", json=body, headers=_as(cis, MAKER, "it-1362-bill-3")), 201)
    url = f"/supplier-bills/{made['id']}"
    await _ok(await c.post(f"{url}/early-payout", json={"reason": "first booking"}, headers=_as(cis, ADMIN_A)))
    for change in ({"amount": "500.00", "lines": [{"supplier_booking_id": booking, "amount": "500.00"}]},
                   {"bill_kind": "full"}):  # fmt: skip
        refused = await c.patch(url, json=change, headers=_as(cis, MAKER))
        assert refused.status_code == 409 and refused.json()["detail"] == "early_payout_asked", refused.text
    assert (await _ok(await c.patch(url, json={"notes": "ok"}, headers=_as(cis, MAKER))))["changed"] == ["notes"]
    await _ok(
        await c.post(f"{url}/early-payout/withdraw", json={"reason": "fix the amount"}, headers=_as(cis, ADMIN_A))
    )
    edited = await _ok(await c.patch(url, json={"bill_kind": "full"}, headers=_as(cis, MAKER)))
    assert edited["changed"] == ["bill_kind"]


async def _cancel(admin: asyncpg.Connection, hold: str, policy: str, fee: str) -> None:
    """Cancel a confirmed agency booking the way the API does: its cancellation row, then its unpaid booking invoices
    voided (:func:`app.agency_billing.booking_invoices.release_cancelled`)."""
    row = await admin.fetchrow(
        "SELECT h.trip_case_id, h.partner_id, h.m2m_client_id, q.total_b2b_price FROM booking.b2b_holds h"
        " JOIN booking.b2b_quotes q ON q.id = h.quote_id WHERE h.id = $1::uuid",
        hold,
    )
    await admin.execute(
        "INSERT INTO booking.b2b_cancellations (hold_id, trip_case_id, partner_id, m2m_client_id, policy_id,"
        " reason_code, idempotency_key, departure_date, days_before_departure, fee_pct, currency, total_b2b_price,"
        " fee_amount, refundable_amount)"
        " VALUES ($1::uuid, $2, $3, $4, $5::uuid, 'client_cancelled', $6, current_date + 60, 60, 0, 'USD', $7,"
        " $8::numeric, $7 - $8::numeric)",
        hold,
        row["trip_case_id"],
        row["partner_id"],
        row["m2m_client_id"],
        policy,
        f"it-1362-cancel-{hold}",
        row["total_b2b_price"],
        fee,
    )
    async with admin.transaction():
        await bi.release_cancelled(admin, hold)


async def test_a_cancelled_agency_booking_is_settled_by_its_cancellation_fee(
    client: Client, world: asyncpg.Connection, pool: asyncpg.Pool
) -> None:
    admin_conn = world
    c, cis = client
    await _entity(c, cis)
    tid, pid = await _partner(admin_conn, "Heron Point Cancels")
    now = await admin_conn.fetchval("SELECT now()")
    departs = (await admin_conn.fetchval("SELECT current_date")) + timedelta(days=60)
    policy = await admin_conn.fetchval(
        "INSERT INTO booking.cancellation_policies (channel, valid_from, title, tiers)"
        " VALUES ('b2b', current_date - 1000, 'it-1362 terms', '[{\"min_days\": 0, \"fee_pct\": 50}]')"
        " RETURNING id::text"
    )
    try:
        gates = {}
        for tag, fee in (("owed", "250.00"), ("free", "0.00")):
            hold = await _hold(admin_conn, pid, tid, total="1000.00", confirmed=now, departs=departs, tag=f"1362{tag}")
            case_id = await admin_conn.fetchval("SELECT trip_case_id::text FROM booking.b2b_holds WHERE id = $1", hold)
            await bi.run(pool, hold_id=hold, actor="job:it1362")  # the deposit invoice, issued, unpaid
            if tag == "owed":
                sid, booking = await _dmc(admin_conn, case_id, departs)
            else:
                booking = await admin_conn.fetchval(
                    "INSERT INTO booking.supplier_bookings (trip_case_id, supplier_id, item_description)"
                    " VALUES ($1::uuid, $2::uuid, 'Cabin') RETURNING id::text",
                    case_id,
                    sid,
                )
                await admin_conn.execute(
                    "UPDATE booking.supplier_bookings SET status = 'requested', requested_at = now() WHERE id = $1",
                    booking,
                )
                await admin_conn.execute(
                    "UPDATE booking.supplier_bookings SET status = 'confirmed', confirmed_at = now(),"
                    " confirmation_ref = 'HP-C2' WHERE id = $1::uuid",
                    booking,
                )
            await _cancel(admin_conn, hold, policy, fee)
            bill_id = await admin_conn.fetchval(
                "INSERT INTO booking.supplier_bills (supplier_id, trip_case_id, bill_number, currency, amount,"
                " issue_date, due_date, idempotency_key, request_sha256, created_by, facts_edited_by, bill_kind)"
                " VALUES ($1::uuid, $2::uuid, $3, 'USD', 80, current_date, current_date + 7, $4, $5, $6, $6, 'full')"
                " RETURNING id::text",
                sid,
                case_id,
                f"HP-CXL-{tag}",
                f"it-1362-cxl-{tag}",
                "c" * 64,
                MAKER,
            )
            await admin_conn.execute(
                "INSERT INTO booking.supplier_bill_items (bill_id, supplier_booking_id, amount, created_by)"
                " VALUES ($1::uuid, $2::uuid, 80, $3)",
                bill_id,
                booking,
                MAKER,
            )
            gates[tag] = await payout_gate.gate_for(admin_conn, {"id": bill_id, "bill_kind": "full"})
        owed, free = gates["owed"], gates["free"]
        assert (owed.state, owed.reason) == ("blocked", "agency_cancellation_fee_unpaid")
        assert owed.holds[0]["cancelled"] is True and "cancellation fee" in (owed.message or "")
        assert owed.holds[0]["invoices"] == []  # the unpaid deposit invoice was voided at the cancel
        assert free.state == "open" and free.holds[0]["cancelled"] is True
    finally:
        async with admin_conn.transaction():
            await admin_conn.execute("SET LOCAL ROLE bk_owner")
            await admin_conn.execute("DELETE FROM booking.supplier_cancel_requests")  # AA-1416 (bk-098)
            await admin_conn.execute("DELETE FROM booking.b2b_cancellations WHERE policy_id = $1::uuid", policy)
            await admin_conn.execute("DELETE FROM booking.cancellation_policies WHERE id = $1::uuid", policy)
