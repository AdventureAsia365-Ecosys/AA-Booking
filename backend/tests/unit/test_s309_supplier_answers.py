"""S309 Today UAT (root ADR 0025, a tile equals the list it opens): the "Supplier answers pending" summary and the list
its link opens (``GET /booking/supplier-bookings?status=requested&open_case=true``) share one open-case predicate.
The parity on PostgreSQL: ``test_bk026_supplier_bookings_api.py::test_today_tile_equals_the_list_it_opens``."""

from __future__ import annotations

import pytest

from app.ops import supplier_bookings as sb
from tests.unit.fakes import ScriptedConn
from tests.unit.test_aa682_supplier_bookings_flows import SALES


@pytest.mark.asyncio
async def test_open_case_list_and_summary_share_one_predicate() -> None:
    """S309 UAT (Today tile parity): the tile's count and the list its link opens use the same open-case WHERE."""
    tile = ScriptedConn([("AS overdue", {"requested": 1, "overdue": 0, "pending": 0})])
    await sb.summary(tile)
    assert any(sb.OPEN_CASE_SQL in flat for flat, _ in tile.calls)

    listed = ScriptedConn([("SELECT count(*) FROM booking.supplier_bookings sb", 0)])
    await sb.list_bookings(listed, SALES, status="requested", open_case=True)
    reads = [flat for flat, _ in listed.calls if "booking.supplier_bookings sb" in flat]
    assert len(reads) == 2 and all(sb.OPEN_CASE_SQL in flat for flat in reads)

    plain = ScriptedConn()
    await sb.list_bookings(plain, SALES, status="requested")
    assert all(sb.OPEN_CASE_SQL not in flat for flat, _ in plain.calls)
