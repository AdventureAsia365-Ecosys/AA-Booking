"""The closure of a trip case (bk-108, AA-1364) on a real PostgreSQL: registration and re-run no-op, the append-only
grants of role ``booking``, the CHECKs of ``booking.trip_case_closures`` (the margin is received - supplier cost -
shared cost) and the supplier bill guards of a closed case (no new bill, no status / amount change; notes stay
editable), for a bill of the case and for a bill without a trip case that covers bookings of several cases (no new
line on a closed case's booking either). The running code reads and writes none of it until the code PR."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio

from tests.integration import ops

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

MIGRATION = Path(__file__).resolve().parents[3] / "migrations" / "108_trip_case_closures.sql"
TABLE = "booking.trip_case_closures"
CLOSE = (
    "INSERT INTO booking.trip_case_closures (trip_case_id, currency, received, supplier_cost, shared_cost, margin,"
    " fx_basis, closed_by) VALUES ($1::uuid, 'USD', $2::numeric, $3::numeric, 0, $4::numeric, $5::jsonb, 'it-1364')"
)


@pytest_asyncio.fixture
async def admin(migrated_admin_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    conn = await asyncpg.connect(migrated_admin_dsn)
    try:
        yield conn
    finally:
        await conn.close()


async def _cleanup(conn: asyncpg.Connection, case_id: str | None) -> None:
    async with conn.transaction():
        if case_id:
            await conn.execute(f"DELETE FROM {TABLE} WHERE trip_case_id = $1::uuid", case_id)  # noqa: S608
        await ops.purge_bills(conn)


async def test_registered_once_and_rerun_is_a_no_op(admin: asyncpg.Connection) -> None:
    await admin.execute("SET ROLE bk_owner")
    try:
        await admin.execute(MIGRATION.read_text(encoding="utf-8"))
    finally:
        await admin.execute("RESET ROLE")
    assert await admin.fetchval("SELECT count(*) FROM shared.schema_versions WHERE version = 'bk-108'") == 1
    triggers = await admin.fetchval(
        "SELECT count(*) FROM pg_trigger WHERE tgrelid = 'booking.supplier_bills'::regclass"
        " AND tgname = 'supplier_bills_closed_case_guard'"
    )
    assert triggers == 1
    line_triggers = await admin.fetchval(
        "SELECT count(*) FROM pg_trigger WHERE tgrelid = 'booking.supplier_bill_items'::regclass"
        " AND tgname = 'supplier_bill_items_closed_case_guard'"
    )
    assert line_triggers == 1


async def test_role_booking_reads_and_inserts_only(admin: asyncpg.Connection) -> None:
    privileges = await admin.fetchrow(
        "SELECT has_table_privilege('booking', $1, 'SELECT') AS can_select,"
        " has_table_privilege('booking', $1, 'INSERT') AS can_insert,"
        " has_table_privilege('booking', $1, 'UPDATE') AS can_update,"
        " has_table_privilege('booking', $1, 'DELETE') AS can_delete",
        TABLE,
    )
    assert dict(privileges) == {"can_select": True, "can_insert": True, "can_update": False, "can_delete": False}


async def test_margin_check_and_one_closure_per_case(admin: asyncpg.Connection) -> None:
    case = await ops.b2b_case(admin, tag="bk108-check", status="completed")
    try:
        with pytest.raises(asyncpg.CheckViolationError):
            await admin.execute(CLOSE, case["id"], "1000.00", "700.00", "250.00", "{}")
        with pytest.raises(asyncpg.CheckViolationError):
            await admin.execute(CLOSE, case["id"], "1000.00", "700.00", "300.00", "[]")
        await admin.execute(CLOSE, case["id"], "1000.00", "700.00", "300.00", json.dumps({"case_currency": "USD"}))
        with pytest.raises(asyncpg.UniqueViolationError):
            await admin.execute(CLOSE, case["id"], "1000.00", "700.00", "300.00", "{}")
        # A loss is a margin too (AA never hides a supplier fee): negative margins are stored as they are.
        loss = await ops.b2b_case(admin, tag="bk108-loss", status="completed")
        try:
            await admin.execute(CLOSE, loss["id"], "500.00", "650.00", "-150.00", "{}")
        finally:
            await admin.execute(f"DELETE FROM {TABLE} WHERE trip_case_id = $1::uuid", loss["id"])  # noqa: S608
    finally:
        await _cleanup(admin, case["id"])


async def test_a_closed_case_keeps_its_bills(admin: asyncpg.Connection) -> None:
    await ops.staff(admin, ("it-1364-maker", "contracting"), ("it-1364-admin", "admin"), ("it-1364-payer", "admin"))
    sup = await ops.supply(admin, "Lantern Bay")
    case = await ops.b2b_case(admin, tag="bk108-bills", status="completed")
    try:
        booked = await ops.confirmed_booking(admin, case, sup["supplier"], net="400.00")
        paid = await ops.bill(
            admin,
            sup["supplier"],
            by="it-1364-maker",
            case_id=case["id"],
            number="LB-108-1",
            lines=((booked, "400.00"),),
        )
        await ops.approve_bill(admin, paid["id"], by="it-1364-admin")
        payout = await ops.payout(admin, paid["id"], "400.00", by="it-1364-payer", tag="bk108-payout")
        assert await admin.fetchval("SELECT status FROM booking.supplier_bills WHERE id = $1::uuid", paid["id"]) == (
            "paid"
        )
        await admin.execute(CLOSE, case["id"], "1000.00", "400.00", "600.00", "{}")

        with pytest.raises(asyncpg.CheckViolationError, match="closed"):
            await ops.bill(admin, sup["supplier"], by="it-1364-maker", case_id=case["id"], number="LB-108-2")
        # A line of a closed case's booking is refused through its bill: a bill of that case cannot be made.
        with pytest.raises(asyncpg.CheckViolationError, match="closed"):
            await admin.execute(
                "UPDATE booking.supplier_payouts SET voided_at = now(), voided_by = 'it-1364-admin',"
                " void_reason = 'wrong' WHERE id = $1::uuid",
                payout,
            )
        with pytest.raises(asyncpg.CheckViolationError, match="closed"):
            await admin.execute(
                "UPDATE booking.supplier_bills SET amount = 450 WHERE id = $1::uuid",
                paid["id"],
            )
        await admin.execute("UPDATE booking.supplier_bills SET notes = 'kept' WHERE id = $1::uuid", paid["id"])
        # A bill of another (open) case is untouched by the guard.
        other = await ops.b2b_case(admin, tag="bk108-open", status="completed")
        await ops.bill(admin, sup["supplier"], by="it-1364-maker", case_id=other["id"], number="LB-108-3")
    finally:
        await _cleanup(admin, case["id"])


async def test_a_bill_without_a_trip_case_keeps_its_closed_case_lines(admin: asyncpg.Connection) -> None:
    """One bill without a trip case covers bookings of two cases; once one case is closed, the bill stays as it was
    paid and no new line lands on the closed case's booking; the open case's booking still takes lines."""
    await ops.staff(admin, ("it-1364-maker", "contracting"), ("it-1364-admin", "admin"), ("it-1364-payer", "admin"))
    sup = await ops.supply(admin, "Willow Reach")
    closed = await ops.b2b_case(admin, tag="bk108-shared-a", status="completed")
    open_case = await ops.b2b_case(admin, tag="bk108-shared-b", status="completed")
    try:
        on_closed = await ops.confirmed_booking(admin, closed, sup["supplier"], net="120.00")
        on_open = await ops.confirmed_booking(admin, open_case, sup["supplier"], net="80.00")
        shared = await ops.bill(
            admin,
            sup["supplier"],
            by="it-1364-maker",
            amount="200.00",
            number="WR-108-1",
            lines=((on_closed, "120.00"), (on_open, "80.00")),
        )
        await ops.approve_bill(admin, shared["id"], by="it-1364-admin")
        payout = await ops.payout(admin, shared["id"], "200.00", by="it-1364-payer", tag="bk108-shared-payout")
        await admin.execute(CLOSE, closed["id"], "1000.00", "120.00", "880.00", "{}")

        with pytest.raises(asyncpg.CheckViolationError, match="closed"):
            await admin.execute(
                "UPDATE booking.supplier_payouts SET voided_at = now(), voided_by = 'it-1364-admin',"
                " void_reason = 'wrong' WHERE id = $1::uuid",
                payout,
            )
        with pytest.raises(asyncpg.CheckViolationError, match="closed"):
            await admin.execute("UPDATE booking.supplier_bills SET amount = 210 WHERE id = $1::uuid", shared["id"])
        with pytest.raises(asyncpg.CheckViolationError, match="closed"):
            await ops.bill(
                admin,
                sup["supplier"],
                by="it-1364-maker",
                amount="50.00",
                number="WR-108-2",
                lines=((on_closed, "50.00"),),
            )
        # The open case's booking still takes a line on a bill without a trip case.
        await ops.bill(
            admin, sup["supplier"], by="it-1364-maker", amount="30.00", number="WR-108-3", lines=((on_open, "30.00"),)
        )
    finally:
        await _cleanup(admin, closed["id"])
