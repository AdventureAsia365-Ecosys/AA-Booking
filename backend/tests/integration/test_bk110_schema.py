"""A supplier's cancellation fee can be billed (bk-110, AA-1364) on a real PostgreSQL: registration and re-run no-op,
and the bill line guard: a line names a confirmed booking or a cancelled one with a fee above 0; a
cancelled booking without a fee and every other status stay refused, and the other rules of the guard still hold."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import asyncpg
import pytest
import pytest_asyncio

from tests.integration import ops

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

MIGRATION = Path(__file__).resolve().parents[3] / "migrations" / "110_supplier_cancel_fee_billable.sql"
MAKER = "it-1364-maker"
CANCEL = "status = 'cancelled', cancelled_at = now(), cancel_reason = 'Trip changed'"
FEE = "supplier_cancel_fee = {}, supplier_cancel_fee_currency = 'USD'"


@pytest_asyncio.fixture
async def admin(migrated_admin_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    conn = await asyncpg.connect(migrated_admin_dsn)
    try:
        yield conn
    finally:
        await conn.execute("RESET ROLE")
        await ops.purge_ops(conn)
        await conn.close()


async def _set(conn: asyncpg.Connection, booking: str, sets: str) -> None:
    await conn.execute(f"UPDATE booking.supplier_bookings SET {sets} WHERE id = $1::uuid", booking)  # noqa: S608


async def _line(conn: asyncpg.Connection, bill: dict[str, Any], booking: str, *, by: str = MAKER) -> None:
    """One line of 25.00, undone at once (the guard is what is tested)."""
    tx = conn.transaction()
    await tx.start()
    try:
        await conn.execute(
            "INSERT INTO booking.supplier_bill_items (bill_id, supplier_booking_id, amount, created_by)"
            " VALUES ($1::uuid, $2::uuid, 25, $3)",
            bill["id"],
            booking,
            by,
        )
    finally:
        await tx.rollback()


async def test_registered_once_and_rerun_is_a_no_op(admin: asyncpg.Connection) -> None:
    text = MIGRATION.read_text(encoding="utf-8")
    assert not any(line.startswith("-- migrate:") for line in text.splitlines())
    await admin.execute("SET ROLE bk_owner")
    await admin.execute(text)
    await admin.execute("RESET ROLE")
    assert await admin.fetchval("SELECT count(*) FROM shared.schema_versions WHERE version = 'bk-110'") == 1


async def test_a_line_names_a_cancelled_booking_only_with_a_fee(admin: asyncpg.Connection) -> None:
    await ops.staff(admin, (MAKER, "contracting"))
    sup, other = await ops.supply(admin, "Lantern Bay"), await ops.supply(admin, "Willow Reach")
    case = await ops.b2b_case(admin, tag="bk110", status="completed")
    booked = await ops.confirmed_booking(admin, case, sup["supplier"], net="80.00")
    bill = await ops.bill(admin, sup["supplier"], by=MAKER, amount="25.00", case_id=case["id"], number="LB-110-1")
    foreign = await ops.bill(admin, other["supplier"], by=MAKER, amount="25.00", number="WR-110-1")
    await _line(admin, bill, booked)  # confirmed: as before

    await _set(admin, booked, CANCEL)
    for fee in (None, "0"):
        if fee is not None:
            await _set(admin, booked, FEE.format(fee))
        with pytest.raises(asyncpg.CheckViolationError, match="with a cancellation fee"):
            await _line(admin, bill, booked)

    await _set(admin, booked, FEE.format("25"))
    await _line(admin, bill, booked)
    # the other rules of the guard still hold for it
    with pytest.raises(asyncpg.CheckViolationError, match="another supplier"):
        await _line(admin, foreign, booked)
    with pytest.raises(asyncpg.CheckViolationError, match="person editing the bill"):
        await _line(admin, bill, booked, by="it-1364-admin")


async def test_a_requested_booking_stays_refused(admin: asyncpg.Connection) -> None:
    await ops.staff(admin, (MAKER, "contracting"))
    sup = await ops.supply(admin, "Lantern Bay")
    case = await ops.b2b_case(admin, tag="bk110-req", status="completed")
    booked = await ops.confirmed_booking(admin, case, sup["supplier"], net="80.00")
    await _set(admin, booked, "status = 'requested', confirmation_ref = NULL, confirmed_at = NULL")
    bill = await ops.bill(admin, sup["supplier"], by=MAKER, amount="25.00", case_id=case["id"], number="LB-110-2")
    with pytest.raises(asyncpg.CheckViolationError, match="is requested"):
        await _line(admin, bill, booked)
