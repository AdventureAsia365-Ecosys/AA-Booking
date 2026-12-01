"""AA-1226: the audit page's names read (``app.audit_names.NAMES_SQL``) on a real PostgreSQL, as role ``booking``.

The read names a trip case, a supplier, its hotel and service, and a staff member by their ids; an unknown id has no
name; the catalog title read runs in a savepoint (the stub catalog has no such tour: no tour name, no error).
"""

from __future__ import annotations

import uuid

import asyncpg
import pytest

from app import audit_names
from tests.integration import ops

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

STAFF_ID = str(uuid.uuid4())


async def test_names_read_on_the_real_schema(migrated_admin_dsn: str, migrated_booking_dsn: str) -> None:
    admin = await asyncpg.connect(migrated_admin_dsn)
    try:
        await ops.no_pilot_view(admin)
        sup = await ops.supply(admin, name="it-1226")
        case = await ops.b2b_case(admin, tag="1226")
        await ops.staff(admin, (STAFF_ID, "sales"))
        await admin.execute("UPDATE booking.staff_users SET name = 'IT 1226 Sales' WHERE cis_user_id = $1", STAFF_ID)
    finally:
        await admin.close()
    unknown = str(uuid.uuid4())
    items = [
        {"entity_id": case["id"], "before": {"supplier_id": sup["supplier"]}, "after": {"created_by": STAFF_ID}},
        {"entity_id": sup["hotel"], "before": None, "after": {"service_id": sup["service"], "other": unknown}},
    ]
    conn = await asyncpg.connect(migrated_booking_dsn)
    try:
        names = await audit_names.resolve(conn, items)
    finally:
        await conn.close()
    assert names[case["id"]] == case["code"]
    assert names[sup["supplier"]] == "it-682 it-1226"
    assert names[sup["hotel"]] == "it-1226 Hotel"
    assert names[sup["service"]] == "it-1226 kayak"
    assert names[STAFF_ID] == "IT 1226 Sales"
    assert unknown not in names
