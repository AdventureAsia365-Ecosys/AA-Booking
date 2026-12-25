"""AA-1364 (S322) over HTTP on a real PostgreSQL, as role ``booking``: a completed trip does not close while a supplier
booking AA owes money for has no supplier bill (``supplier_not_billed``). Found live: a confirmed booking of 30.00 USD
without a bill answered ``can_close`` with a margin of 100 %, and a close is final.

Each trip is paid in full by the agency, so only the supplier side can block it. Names are invented."""

from __future__ import annotations

import asyncio
from typing import Any

import asyncpg
import pytest
import pytest_asyncio

from tests.integration import ops
from tests.integration import test_aa1037_agency_billing as base
from tests.integration import test_aa1364_case_close as close_it
from tests.integration.test_aa1037_agency_billing import FIN_A, Client, _entity, _ok, _partner
from tests.integration.test_aa1362_payout_gate import _ops_today
from tests.integration.test_aa1364_case_close import ADMIN_A, ADMIN_B, MAKER, _as
from tests.integration.test_aa1364_close_queue import _mine, _trip
from tests.staff_tokens import LocalCis

admin = base.admin
client = base.client
pool = base.pool
world = close_it.world

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

REASON = "supplier_not_billed"
CONFIRM = "status = 'confirmed', confirmed_at = now(), confirmation_ref = 'JC-9'"
CANCEL = "status = 'cancelled', cancelled_at = now(), cancel_reason = 'Trip changed'"


async def _supplier(conn: asyncpg.Connection) -> str:
    return await conn.fetchval(
        "INSERT INTO booking.suppliers (company_name, categories, country_code) VALUES ($1, ARRAY['dmc'], 'VN')"
        " RETURNING id::text",
        close_it.SUPPLIER,
    )


async def _set(conn: asyncpg.Connection, booking: str, sets: str) -> None:
    await conn.execute(f"UPDATE booking.supplier_bookings SET {sets} WHERE id = $1::uuid", booking)  # noqa: S608


async def _booking(conn: asyncpg.Connection, sid: str, case_id: str, net: str | None, *, confirm: bool = True) -> Any:
    """A requested (``confirm``: confirmed) booking of the supplier on the trip: its id and code."""
    row = await conn.fetchrow(
        "INSERT INTO booking.supplier_bookings (trip_case_id, supplier_id, item_description, net_amount, net_currency)"
        " VALUES ($1::uuid, $2::uuid, 'Harbour walk', $3::numeric, CASE WHEN $3::numeric IS NULL THEN NULL ELSE 'USD'"
        " END) RETURNING id::text AS id, code",
        case_id,
        sid,
        net,
    )
    await _set(conn, row["id"], "status = 'requested', requested_at = now()")
    if confirm:
        await _set(conn, row["id"], CONFIRM)
    return row


async def _blockers(c: Client, cis: LocalCis, code: str) -> dict[str, Any]:
    view = await _ok(await c.get(f"/trip-cases/{code}/close", headers=_as(cis, FIN_A)))
    assert view["can_close"] is (view["blockers"]["reasons"] == [])
    return view["blockers"]


async def _pay(c: Client, cis: LocalCis, conn: asyncpg.Connection, bill_id: str, amount: str) -> None:
    today = await _ops_today(conn)
    await _ok(await c.post(f"/supplier-bills/{bill_id}/approve", headers=_as(cis, ADMIN_A)))
    pay = {"amount": amount, "method": "bank_transfer", "paid_on": today.isoformat(), "reference": "JC-T9"}
    paid = await _ok(await c.post(f"/supplier-bills/{bill_id}/payouts", json=pay,
                                  headers=_as(cis, ADMIN_B, f"it-1364u-{bill_id}")), 201)  # fmt: skip
    assert paid["bill"]["status"] == "paid"


@pytest_asyncio.fixture
async def paid_trip(client: Client, world: asyncpg.Connection, pool: asyncpg.Pool) -> Any:
    """A completed trip the agency paid in full: ``(case id, case code, supplier id)``."""
    c, cis = client
    await _entity(c, cis)
    ids = await _partner(world, "Juniper Cove Travel")
    case_id, code = await _trip(world, pool, c, cis, ids, "1364u", deposit=True, balance=True, pay=True)
    try:
        yield case_id, code, await _supplier(world)
    finally:
        await ops.purge_ops(world)


async def test_an_unbilled_confirmed_booking_blocks_until_its_bill_is_entered_and_paid(
    client: Client, world: asyncpg.Connection, paid_trip: Any
) -> None:
    c, cis = client
    case_id, code, sid = paid_trip
    booking = await _booking(world, sid, case_id, "30.00")
    listed = {"id": booking["id"], "code": booking["code"], "status": "confirmed",
              "supplier_name": close_it.SUPPLIER, "amount": "30.00", "currency": "USD"}  # fmt: skip

    found = await _blockers(c, cis, code)
    assert found["reasons"] == [REASON] and found["unbilled_bookings"] == [listed]
    refused = await c.post(f"/trip-cases/{code}/close", headers=_as(cis, FIN_A))
    assert refused.status_code == 409 and refused.json()["detail"] == "case_close_blocked", refused.text
    assert refused.json()["reasons"] == [REASON] and refused.json()["unbilled_bookings"] == [listed]
    assert f"({booking['code']} {close_it.SUPPLIER})" in refused.json()["message"]
    queued = (await _mine(c, cis, {code}, reason=REASON))[code]
    assert queued["ready"] is False and queued["unbilled_bookings"] == [listed]

    # a bill of the trip that names no booking hides nothing: it is open itself and the booking is still unbilled
    header = await ops.bill(world, sid, by=MAKER, amount="30.00", number="JC-U1", case_id=case_id, tag="it-1364u-1")
    assert (await _blockers(c, cis, code))["reasons"] == ["supplier_bills_open", REASON]
    unmatched = await c.post(f"/supplier-bills/{header['id']}/approve", headers=_as(cis, ADMIN_A))
    assert unmatched.status_code == 409, unmatched.text  # so a paid bill always names its bookings
    cancel = {"reason": "Entered without its booking"}
    await _ok(await c.post(f"/supplier-bills/{header['id']}/cancel", json=cancel, headers=_as(cis, MAKER)))

    # a cancelled bill bills nothing
    void = await ops.bill(world, sid, by=MAKER, amount="30.00", number="JC-U2", case_id=case_id,
                          lines=((booking["id"], "30.00"),), tag="it-1364u-2")  # fmt: skip
    assert (await _blockers(c, cis, code))["reasons"] == ["supplier_bills_open"]
    await _ok(await c.post(f"/supplier-bills/{void['id']}/cancel", json=cancel, headers=_as(cis, MAKER)))
    assert (await _blockers(c, cis, code))["reasons"] == [REASON]

    # billed and unpaid blocks as before; billed and paid closes with the cost in the margin
    bill = await ops.bill(world, sid, by=MAKER, amount="30.00", number="JC-U3", case_id=case_id,
                          lines=((booking["id"], "30.00"),), tag="it-1364u-3")  # fmt: skip
    assert (await _blockers(c, cis, code))["reasons"] == ["supplier_bills_open"]
    await _pay(c, cis, world, bill["id"], "30.00")
    closed = await _ok(await c.post(f"/trip-cases/{code}/close", headers=_as(cis, FIN_A)))
    assert (closed["closure"]["supplier_cost"], closed["closure"]["margin"]) == ("30.00", "970.00")


async def test_a_cancelled_booking_owes_its_recorded_fee_only(
    client: Client, world: asyncpg.Connection, paid_trip: Any
) -> None:
    c, cis = client
    case_id, code, sid = paid_trip
    free, zero, fee = [await _booking(world, sid, case_id, "80.00") for _ in range(3)]
    await _set(world, free["id"], CANCEL)
    await _set(world, zero["id"], f"{CANCEL}, supplier_cancel_fee = 0, supplier_cancel_fee_currency = 'USD'")
    await _set(world, fee["id"], CANCEL)
    assert (await _blockers(c, cis, code))["reasons"] == []

    await _set(world, fee["id"], "supplier_cancel_fee = 25, supplier_cancel_fee_currency = 'USD'")
    found = await _blockers(c, cis, code)
    assert found["reasons"] == [REASON]
    [owed] = found["unbilled_bookings"]
    assert (owed["code"], owed["status"], owed["amount"], owed["currency"]) == (
        fee["code"],
        "cancelled",
        "25.00",
        "USD",
    )


async def test_a_cancelled_booking_with_a_fee_closes_once_the_fee_is_billed_and_paid(
    client: Client, world: asyncpg.Connection, paid_trip: Any
) -> None:
    """The order staff work in, over HTTP: cancel with the fee, enter the supplier's bill of it later, approve, pay,
    close (bk-110: a bill line may name a cancelled booking with a fee)."""
    c, cis = client
    case_id, code, sid = paid_trip
    booking, free = [await _booking(world, sid, case_id, "80.00") for _ in range(2)]
    body = {"reason": "Trip changed", "supplier_cancel_fee": "25.00", "supplier_cancel_fee_currency": "USD"}
    await _ok(await c.post(f"/supplier-bookings/{booking['id']}/cancel", json=body, headers=_as(cis, MAKER)))
    no_fee = {"reason": "Trip changed"}
    await _ok(await c.post(f"/supplier-bookings/{free['id']}/cancel", json=no_fee, headers=_as(cis, MAKER)))
    assert (await _blockers(c, cis, code))["reasons"] == [REASON]

    params = {"supplier_id": sid, "case": code}
    [listed] = (await _ok(await c.get("/supplier-bills/billable", params=params, headers=_as(cis, MAKER))))["items"]
    assert (listed["id"], listed["status"], listed["supplier_cancel_fee"], listed["supplier_cancel_fee_currency"]) == (
        booking["id"],
        "cancelled",
        "25.00",
        "USD",
    )
    today = (await _ops_today(world)).isoformat()
    bill = {"supplier_id": sid, "trip_case": code, "bill_number": "JC-U4", "currency": "USD", "amount": "25.00",
            "issue_date": today, "due_date": today}  # fmt: skip
    wrong = {**bill, "lines": [{"supplier_booking_id": free["id"], "amount": "25.00"}]}
    refused = await c.post("/supplier-bills", json=wrong, headers=_as(cis, MAKER, "it-1364u-fee-0"))
    assert refused.status_code == 409 and refused.json()["detail"] == "invalid_bill_line", refused.text
    lines = [{"supplier_booking_id": booking["id"], "amount": "25.00"}]
    entered = await _ok(await c.post("/supplier-bills", json={**bill, "lines": lines},
                                     headers=_as(cis, MAKER, "it-1364u-fee-1")), 201)  # fmt: skip
    assert (await _blockers(c, cis, code))["reasons"] == ["supplier_bills_open"]
    await _pay(c, cis, world, entered["id"], "25.00")
    closed = await _ok(await c.post(f"/trip-cases/{code}/close", headers=_as(cis, FIN_A)))
    assert (closed["closure"]["supplier_cost"], closed["closure"]["margin"]) == ("25.00", "975.00")


async def test_a_zero_net_does_not_block_and_an_unknown_net_does(
    client: Client, world: asyncpg.Connection, paid_trip: Any
) -> None:
    c, cis = client
    case_id, code, sid = paid_trip
    await _booking(world, sid, case_id, "0.00")
    await _booking(world, sid, case_id, "45.00", confirm=False)  # never confirmed: AA owes nothing for it
    assert (await _blockers(c, cis, code))["reasons"] == []
    unknown = await _booking(world, sid, case_id, None)
    found = await _blockers(c, cis, code)
    assert found["reasons"] == [REASON]
    assert [(b["code"], b["amount"]) for b in found["unbilled_bookings"]] == [(unknown["code"], None)]


async def _shared_departure(conn: asyncpg.Connection, sid: str, case_id: str) -> str:
    """A departure the trip fills alone, with one confirmed, unbilled shared cost of 200 USD: the departure's id."""
    plan = await conn.fetchval(
        "INSERT INTO booking.trip_plans (source_system, source_id, sellable) VALUES ('cis', 'it-1364u-plan', true)"
        " RETURNING id"
    )
    day = await conn.fetchval("SELECT current_date + 30")
    departure = await conn.fetchval(
        "INSERT INTO booking.departures (trip_plan_id, start_date, capacity) VALUES ($1, $2, 10) RETURNING id::text",
        plan,
        day,
    )
    await conn.execute(
        "INSERT INTO booking.b2b_hold_lines (hold_id, line_no, line_ref, departure_id, seats, held_as, status)"
        " SELECT id, 1, 'L1', $2::uuid, 2, 'available', 'confirmed' FROM booking.b2b_holds"
        " WHERE trip_case_id = $1::uuid",
        case_id,
        departure,
    )
    cost = await conn.fetchval(
        "INSERT INTO booking.departure_costs (departure_id, supplier_id, item_description, service_date, basis,"
        " quantity, pricing, unit_amount, net_amount, currency, priced_for_pax, created_by)"
        " VALUES ($1::uuid, $2::uuid, 'Shared boat', $3, 'group', 1, 'manual', 200, 200, 'USD', 2, $4) RETURNING id",
        departure,
        sid,
        day,
        MAKER,
    )
    booking = await conn.fetchval(
        "INSERT INTO booking.supplier_bookings (departure_id, supplier_id, item_description, service_date, net_amount,"
        " net_currency) VALUES ($1::uuid, $2::uuid, 'Shared boat', $3, 200, 'USD') RETURNING id::text",
        departure,
        sid,
        day,
    )
    await conn.execute("UPDATE booking.departure_costs SET supplier_booking_id = $2::uuid WHERE id = $1", cost, booking)
    await _set(conn, booking, "status = 'requested', requested_at = now()")
    await _set(conn, booking, CONFIRM)
    return departure


async def _purge_departure(conn: asyncpg.Connection) -> None:
    mine = "(SELECT id FROM booking.trip_plans WHERE source_id = 'it-1364u-plan')"
    departures = f"(SELECT id FROM booking.departures WHERE trip_plan_id IN {mine})"  # noqa: S608
    tables = ("departure_costs", "supplier_bookings", "b2b_hold_lines")
    async with conn.transaction():
        await conn.execute("SET LOCAL ROLE bk_owner")
        for table in tables:
            await conn.execute(f"ALTER TABLE booking.{table} DISABLE TRIGGER USER")
            await conn.execute(f"DELETE FROM booking.{table} WHERE departure_id IN {departures}")  # noqa: S608
            await conn.execute(f"ALTER TABLE booking.{table} ENABLE TRIGGER USER")
        await conn.execute(f"DELETE FROM booking.departures WHERE trip_plan_id IN {mine}")  # noqa: S608
        await conn.execute(f"DELETE FROM booking.trip_plans WHERE id IN {mine}")  # noqa: S608


async def test_a_shared_departure_booking_blocks_no_trip(
    client: Client, world: asyncpg.Connection, paid_trip: Any
) -> None:
    """A departure's shared booking has no trip case: the trip carries its share (``shared_cost``), no blocker."""
    c, cis = client
    case_id, code, sid = paid_trip
    try:
        await _shared_departure(world, sid, case_id)
        assert (await _blockers(c, cis, code))["reasons"] == []
        view = await _ok(await c.get(f"/trip-cases/{code}/close", headers=_as(cis, FIN_A)))
        assert (view["preview"]["shared_cost"], view["preview"]["margin"]) == ("200.00", "800.00")
    finally:
        await _purge_departure(world)


async def test_a_booking_confirmed_during_the_close_cannot_slip_through(
    client: Client, world: asyncpg.Connection, pool: asyncpg.Pool, paid_trip: Any
) -> None:
    c, cis = client
    case_id, code, sid = paid_trip
    booking = await _booking(world, sid, case_id, "30.00", confirm=False)
    free = await _booking(world, sid, case_id, "0.00")

    # the confirm holds the case row first: the close waits for it, then sees the booking
    async with pool.acquire() as other:
        tx = other.transaction()
        await tx.start()
        await other.execute("SELECT 1 FROM booking.trip_cases WHERE id = $1::uuid FOR UPDATE", case_id)
        await _set(other, booking["id"], CONFIRM)
        closing = asyncio.create_task(c.post(f"/trip-cases/{code}/close", headers=_as(cis, FIN_A)))
        await asyncio.sleep(0.5)
        assert not closing.done()
        await tx.commit()
    refused = await closing
    assert refused.status_code == 409 and refused.json()["reasons"] == [REASON], refused.text

    # the close came first: the confirm and a cancellation fee are refused afterwards
    await _set(world, booking["id"], "status = 'requested', confirmation_ref = NULL, confirmed_at = NULL")
    await _ok(await c.post(f"/trip-cases/{code}/close", headers=_as(cis, FIN_A)))
    path = f"/supplier-bookings/{booking['id']}"
    again = await c.post(
        f"/supplier-bookings/{free['id']}/confirm", json={"confirmation_ref": "JC-9"}, headers=_as(cis, MAKER)
    )
    assert again.status_code == 200, again.text  # a repeat of an answer given before the close adds no cost
    late = await c.post(f"{path}/confirm", json={"confirmation_ref": "JC-10"}, headers=_as(cis, MAKER))
    assert late.status_code == 409 and late.json()["detail"] == "trip_case_closed", late.text
    body = {"reason": "Not needed", "supplier_cancel_fee": "10.00", "supplier_cancel_fee_currency": "USD"}
    fee = await c.post(f"{path}/cancel", json=body, headers=_as(cis, MAKER))
    assert fee.status_code == 409 and fee.json()["detail"] == "trip_case_closed", fee.text

    # a cancel without a fee is allowed on the closed trip; a new fee after it is refused, never dropped silently
    await _ok(await c.post(f"{path}/cancel", json={"reason": "Not needed"}, headers=_as(cis, MAKER)))
    dropped = await c.post(f"{path}/cancel", json=body, headers=_as(cis, MAKER))
    assert dropped.status_code == 409 and dropped.json()["detail"] == "trip_case_closed", dropped.text
    await _ok(await c.post(f"{path}/cancel", json={"reason": "Not needed"}, headers=_as(cis, MAKER)))
