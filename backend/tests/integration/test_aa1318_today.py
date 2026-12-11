"""AA-1318 — My work v2 (``open_items.v1``) for the Booking Today page, on a real PostgreSQL as role ``booking``.

- Overdue trip checks count only the trips that have not departed (root ADR 0025 decision 2 rule 6), and the Overdue
  tab lists the same rows with its ``upcoming`` filter; without it the departed trip's check is still listed.
- Each tile answers its band, severity, late / due_today and due_at; ``?items=N`` adds the first named items of the
  queue, read with the list's own WHERE (case codes and bill codes, no UUID in a label).
- A bill due today puts the due-soon tile in the ``due_today`` band; the month's self-approvals are ``watch``.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import date, timedelta
from typing import Any

import asyncpg
import httpx
import pytest
import pytest_asyncio

from app import my_work_open_items as open_items
from app.db import Database
from app.main import create_app
from app.settings import Settings
from tests.integration import ops
from tests.staff_tokens import LocalCis

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

ADMIN = "it-1318-admin"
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


def _headers(cis: LocalCis) -> dict[str, str]:
    return {"Authorization": f"Bearer {cis.token(sub=ADMIN, cis_role='admin')}"}


async def _ok(response: httpx.Response) -> Any:
    assert response.status_code == 200, response.text
    return response.json()


async def _check(conn: asyncpg.Connection, case_id: str, title: str) -> None:
    await conn.execute(
        "INSERT INTO booking.trip_case_checks (trip_case_id, code, title, due_date, assignee_ref, created_by)"
        " VALUES ($1::uuid, 'custom', $2, current_date - 2, $3, $3)",
        case_id,
        title,
        ADMIN,
    )


async def test_today_fields_items_and_the_departed_trip_rule(client: Client, admin: asyncpg.Connection) -> None:
    c, cis = client
    headers = _headers(cis)
    upcoming = await ops.b2b_case(admin, tag="1318-up")
    departed = await ops.b2b_case(admin, tag="1318-gone", start=date.today() - timedelta(days=3))
    await _check(admin, upcoming["id"], "Call the invented lodge")
    await _check(admin, departed["id"], "Check the invented ferry")
    sup = await ops.supply(admin, "Osprey")
    late = await ops.bill(admin, sup["supplier"], by=ADMIN, number="OS-1", tag="1318-a")
    await admin.execute(
        "UPDATE booking.supplier_bills SET issue_date = current_date - 10, due_date = current_date - 3"
        " WHERE id = $1::uuid",
        late["id"],
    )
    today_bill = await ops.bill(admin, sup["supplier"], by=ADMIN, number="OS-2", due=date.today(), tag="1318-b")

    body = await _ok(await c.get("/my-work/summary", params={"items": 5}, headers=headers))
    assert body["contract"] == "open_items.v1" and body["app"] == "booking" and body["as_of"]
    tiles = {t["key"]: t for t in body["tiles"]}

    # Overdue checks: only the trip that has not left; the tile is late, every item of it late.
    checks = tiles["trip_checks_overdue"]
    assert checks["count"] == 1 and checks["band"] == "late" and checks["severity"] == "danger"
    assert (checks["late"], checks["due_today"]) == (1, 0)
    assert checks["due_at"] == (date.today() - timedelta(days=2)).isoformat()
    assert [(i["label"], i["reason"], i["href"]) for i in checks["items"]] == [
        (upcoming["code"], "Call the invented lodge", f"/cases/{upcoming['code']}?tab=checks")
    ]
    # The Overdue tab (status open, due before today, upcoming) lists exactly the counted check; its badge agrees.
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    tab = {"status": "open", "due_before": yesterday, "assignee": "me", "limit": 50}
    listed = await _ok(await c.get("/trip-checks", params={**tab, "upcoming": "true"}, headers=headers))
    assert listed["total"] == checks["count"] == listed["counts"]["overdue"]
    every = await _ok(await c.get("/trip-checks", params=tab, headers=headers))
    assert every["total"] == 2  # the departed trip's check is still on the Open list

    # Bills: the overdue one is late; the one due today puts the due-soon tile in "due today".
    overdue = tiles["supplier_bills_overdue"]
    assert overdue["band"] == "late" and overdue["late"] == overdue["count"] == 1
    assert [i["href"] for i in overdue["items"]] == [f"/billing?bill={late['code']}"]
    assert overdue["items"][0]["reason"] == "it-682 Osprey"
    soon = tiles["supplier_bills_due_soon"]
    assert soon["count"] == 1 and soon["band"] == "due_today" and soon["severity"] == "warn"
    assert (soon["late"], soon["due_today"]) == (0, 1)
    assert soon["items"][0]["label"] == today_bill["code"]

    # Approvals are "decide"; the self-approvals of the month (and, AA-1405, the rule decisions) are watched, never
    # counted.
    assert tiles["supplier_bills_to_approve"]["band"] == "decide"
    assert tiles["supplier_bills_to_approve"]["late"] is None  # no due date on an approval
    watch = tiles["owner_self_approvals"]
    assert watch["band"] == "watch" and watch["counts_toward_total"] is False
    assert all(t["counts_toward_total"] for k, t in tiles.items() if k not in open_items.WATCH_TILES)

    # Without ?items the answer has no items (the v1 callers are unchanged).
    plain = await _ok(await c.get("/my-work/summary", headers=headers))
    assert all("items" not in t for t in plain["tiles"])
    assert (await c.get("/my-work/summary", params={"items": 6}, headers=headers)).status_code == 422
