"""AA-1323 — the trip checks readiness board and the overdue rule, on a real PostgreSQL as role ``booking``.

- Overdue counts only the open checks of B2B trips that have not departed: a departed B2B trip and a kept b2c case
  (read-only history since AA-1046) carry overdue checks that the Overdue badge, its tab and the board leave out.
- ``GET /trip-checks/readiness`` lists one row per upcoming B2B trip, soonest first, with its checks counted; a trip
  with no open check and its suppliers confirmed (supply ``none`` here) is on the Ready tab, the others need attention.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import date, timedelta
from typing import Any

import asyncpg
import httpx
import pytest
import pytest_asyncio

from app.db import Database
from app.main import create_app
from app.settings import Settings
from tests.integration import ops
from tests.staff_tokens import LocalCis

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

ADMIN = "it-1323-admin"
Client = tuple[httpx.AsyncClient, LocalCis]


@pytest_asyncio.fixture
async def admin(migrated_admin_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    conn = await asyncpg.connect(migrated_admin_dsn)
    await ops.purge_ops(conn)
    await ops.staff(conn, (ADMIN, "admin"))
    try:
        yield conn
    finally:
        await ops.purge_ops(conn)
        await conn.close()


@pytest_asyncio.fixture
async def client(admin: asyncpg.Connection, migrated_booking_dsn: str) -> AsyncIterator[Client]:
    settings = Settings(database_url=migrated_booking_dsn, db_ssl="disable", environment="test", git_sha="ci")
    db, cis = Database(settings), LocalCis()
    app = create_app(settings, db, cis.verifier())
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://booking/booking") as c:
            yield c, cis
    finally:
        await db.close()


async def _ok(response: httpx.Response) -> Any:
    assert response.status_code == 200, response.text
    return response.json()


async def _late_check(conn: asyncpg.Connection, case_id: str, title: str) -> None:
    await conn.execute(
        "INSERT INTO booking.trip_case_checks (trip_case_id, code, title, due_date, created_by)"
        " VALUES ($1::uuid, 'custom', $2, current_date - 2, $3)",
        case_id,
        title,
        ADMIN,
    )


async def test_the_board_and_the_overdue_rule(client: Client, admin: asyncpg.Connection) -> None:
    c, cis = client
    headers = {"Authorization": f"Bearer {cis.token(sub=ADMIN, cis_role='admin')}"}
    later = date.today() + timedelta(days=60)
    soon = await ops.b2b_case(admin, tag="1323-soon")
    ready = await ops.b2b_case(admin, tag="1323-ready", start=later)
    departed = await ops.b2b_case(admin, tag="1323-gone", start=date.today() - timedelta(days=3))
    kept_b2c = await ops.b2c_case(admin, tag="1323-b2c", status="confirmed")
    for case, title in ((soon, "Call the invented lodge"), (departed, "Ring the invented ferry"), (kept_b2c, "Old")):
        await _late_check(admin, case["id"], title)
    # The ready trip: every stored check resolved, nothing to book (supply "none").
    await admin.execute(
        "UPDATE booking.trip_case_checks SET status = 'not_applicable'"
        " WHERE trip_case_id = $1::uuid AND status = 'open'",
        ready["id"],
    )

    # Overdue: only the B2B trip that has not left; the departed trip and the kept b2c case are not anyone's work.
    tab = {"status": "open", "due_before": (date.today() - timedelta(days=1)).isoformat(), "limit": 50}
    overdue = await _ok(await c.get("/trip-checks", params={**tab, "upcoming": "true"}, headers=headers))
    assert [i["trip_case"]["code"] for i in overdue["items"]] == [soon["code"]]
    assert overdue["total"] == overdue["counts"]["overdue"] == 1

    board = await _ok(await c.get("/trip-checks/readiness", params={"state": "all"}, headers=headers))
    assert [r["code"] for r in board["items"]] == [soon["code"], ready["code"]]  # soonest departure first
    assert board["counts"] == {"attention": 1, "ready": 1, "all": 2}
    first, second = board["items"]
    assert first["ready"] is False and first["checks"]["overdue"] == 1 and first["checks"]["open"] >= 1
    assert first["next_due_date"] == (date.today() - timedelta(days=2)).isoformat()
    assert second["ready"] is True and second["checks"]["open"] == 0 and second["suppliers_confirmed"] is True

    attention = await _ok(await c.get("/trip-checks/readiness", headers=headers))  # the default tab
    assert [r["code"] for r in attention["items"]] == [soon["code"]] and attention["total"] == 1
    found = await _ok(
        await c.get("/trip-checks/readiness", params={"state": "all", "q": ready["code"][-4:]}, headers=headers)
    )
    assert ready["code"] in [r["code"] for r in found["items"]]
    bad = await c.get("/trip-checks/readiness", params={"state": "late"}, headers=headers)
    assert bad.status_code == 422
