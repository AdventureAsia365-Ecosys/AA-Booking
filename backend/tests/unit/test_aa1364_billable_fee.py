"""AA-1364 (S322): the bookings a supplier bill can name include a cancelled one with a cancellation fee, with its
status and fee; the fee is a supplier net amount, so it needs ``pricing.read`` like the net. No database."""

from __future__ import annotations

import pytest

from app.ops import supplier_bills as bills
from tests.unit.test_aa682_supplier_bills import CONTENT, CONTRACTING, SB_ID, SUP_ID, ScriptedConn

ROW = {"id": SB_ID, "code": "SB-1", "net_amount": "80.00", "net_currency": "USD", "status": "cancelled",
       "supplier_cancel_fee": "25.00", "supplier_cancel_fee_currency": "USD", "billed": "[]"}  # fmt: skip


@pytest.mark.asyncio
async def test_a_cancelled_booking_with_a_fee_is_billable() -> None:
    conn = ScriptedConn([("FROM booking.supplier_bookings sb", [dict(ROW)])])
    [item] = (await bills.billable(conn, CONTRACTING, supplier=SUP_ID))["items"]
    assert "sb.status = 'cancelled' AND sb.supplier_cancel_fee > 0" in conn.calls[0][0]
    assert (item["status"], item["supplier_cancel_fee"], item["supplier_cancel_fee_currency"]) == (
        "cancelled",
        "25.00",
        "USD",
    )


@pytest.mark.asyncio
async def test_the_fee_is_hidden_without_pricing_read() -> None:
    conn = ScriptedConn([("FROM booking.supplier_bookings sb", [dict(ROW)])])
    [item] = (await bills.billable(conn, CONTENT, supplier=SUP_ID))["items"]
    assert item["status"] == "cancelled"
    assert item["net_amount"] is item["net_currency"] is None
    assert item["supplier_cancel_fee"] is item["supplier_cancel_fee_currency"] is None
