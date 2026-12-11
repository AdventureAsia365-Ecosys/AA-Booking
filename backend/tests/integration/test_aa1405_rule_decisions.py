"""AA-1405 "Decided by rules" over HTTP on a real PostgreSQL (role ``booking``; needs bk-097).

- The tile counts exactly the rows its audit list opens (``/audit-logs?auto_decided=true&from=<ICT day>&ops_days=
  true``): rule decisions only, never a staff accept, a price recompute or a tenant pull; ``by_rule`` sums to it.
- Changing the window on Pricing > Policy (a new version approved by a second person) changes the count without a
  deploy. (No value in force = "not available", and count 0 still answered: tests/unit/test_aa1405_rule_decisions.py.)
- A reader without ``audit.read`` gets no tile and 403 on the list; an unknown rule is 422.
- The bk-097 CHECK keeps the marker off money, approval, staff and housekeeping rows (tests/integration/
  test_bk097_schema.py on the migration PR covers each); the existing two-person suites stay as they are.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import asyncpg
import httpx
import pytest
import pytest_asyncio

from app import rule_decisions
from app.db import Database
from app.main import create_app
from app.settings import Settings
from tests.integration import ops
from tests.staff_tokens import LocalCis

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

ADMIN, SALES = "it-1405-admin", "it-1405-sales"
CIS_ROLE = {ADMIN: "admin", SALES: "reviewer"}
RULE = "supplier_full_confirm"
TAG = "it-1405"
Client = tuple[httpx.AsyncClient, LocalCis]

# "today" in the ops time zone, as the code counts it (lessons: never current_date, a UTC day)
OPS_TODAY = "(now() AT TIME ZONE 'Asia/Ho_Chi_Minh')::date"
INSERT = (
    "INSERT INTO booking.audit_logs (actor_type, actor_ref, action, entity_type, entity_label, after, created_at)"
    f" VALUES ($1, $2, $3, 'trip_case', '{TAG}', $4::jsonb,"
    f" (({OPS_TODAY} - $5::int)::timestamp + time '12:00') AT TIME ZONE 'Asia/Ho_Chi_Minh')"
    " RETURNING id::text"
)
WINDOW_SQL = """
WITH last AS (
    SELECT id, version_no FROM booking.pricing_policy WHERE param_key = 'rule_decisions_window_days'
    ORDER BY version_no DESC LIMIT 1
), added AS (
    INSERT INTO booking.pricing_policy (param_key, version_no, value, unit, effective_from, reason, replaces_id,
                                        created_by)
    SELECT 'rule_decisions_window_days', last.version_no + 1, to_jsonb($1::int), 'days',
           (now() AT TIME ZONE 'UTC')::date, 'integration test', last.id, 'it-1405-maker'
    FROM last RETURNING id
), submitted AS (
    INSERT INTO booking.pricing_policy_events (policy_id, maker, event, actor)
    SELECT id, 'it-1405-maker', 'submitted', 'it-1405-maker' FROM added
)
INSERT INTO booking.pricing_policy_events (policy_id, maker, event, actor)
SELECT id, 'it-1405-maker', 'approved', 'it-1405-checker' FROM added
"""


async def _purge(conn: asyncpg.Connection) -> None:
    async with conn.transaction():
        await conn.execute("SET LOCAL ROLE bk_owner")
        for table in ("pricing_policy_events", "pricing_policy"):
            await conn.execute(f"ALTER TABLE booking.{table} DISABLE TRIGGER USER")
        await conn.execute(
            "DELETE FROM booking.pricing_policy_events WHERE policy_id IN"
            " (SELECT id FROM booking.pricing_policy WHERE created_by = 'it-1405-maker')"
        )
        await conn.execute("DELETE FROM booking.pricing_policy WHERE created_by = 'it-1405-maker'")
        for table in ("pricing_policy_events", "pricing_policy"):
            await conn.execute(f"ALTER TABLE booking.{table} ENABLE TRIGGER USER")
        await conn.execute("ALTER TABLE booking.audit_logs DISABLE TRIGGER USER")
        await conn.execute(f"DELETE FROM booking.audit_logs WHERE entity_label = '{TAG}'")  # noqa: S608
        await conn.execute("ALTER TABLE booking.audit_logs ENABLE TRIGGER USER")


@pytest_asyncio.fixture
async def admin(migrated_admin_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    conn = await asyncpg.connect(migrated_admin_dsn)
    await _purge(conn)
    await ops.staff(conn, (ADMIN, "admin"), (SALES, "sales"))
    try:
        yield conn
    finally:
        await _purge(conn)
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


def _as(cis: LocalCis, sub: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {cis.token(sub=sub, cis_role=CIS_ROLE[sub])}"}


async def _ok(response: httpx.Response) -> Any:
    assert response.status_code == 200, response.text
    return response.json()


async def _row(conn: asyncpg.Connection, actor_type: str, actor: str, action: str, after: dict, days_ago: int) -> str:
    async with conn.transaction():
        await conn.execute("SET LOCAL ROLE bk_owner")
        return await conn.fetchval(INSERT, actor_type, actor, action, json.dumps(after), days_ago)


async def _decision(conn: asyncpg.Connection, days_ago: int = 0) -> str:
    after = {"line_ref": "L1", "status": "confirmed", "auto_rule": RULE}
    return await _row(conn, "system", "system:supplier_confirmation", "b2b_line.accepted", after, days_ago)


async def _tile(c: httpx.AsyncClient, cis: LocalCis) -> dict[str, Any]:
    body = await _ok(await c.get("/my-work/summary", headers=_as(cis, ADMIN)))
    return next(t for t in body["tiles"] if t["key"] == "rule_decisions")


async def _mine(c: httpx.AsyncClient, cis: LocalCis, f: dict[str, str]) -> tuple[list[str], dict[str, Any]]:
    """This module's rows of the list the tile opens (every page), and the first page."""
    page = await _ok(await c.get("/audit-logs", params={**f, "limit": 200}, headers=_as(cis, ADMIN)))
    return [i["id"] for i in page["items"] if i["entity_label"] == TAG], page


async def test_tile_count_equals_the_list(client: Client, admin: asyncpg.Connection) -> None:
    c, cis = client
    before = await _tile(c, cis)
    assert before["available"] is True and before["band"] == "watch" and before["counts_toward_total"] is False
    decided = [await _decision(admin) for _ in range(3)]
    # Never counted: a staff accept, the price recompute, a tenant pull (no marker; the CHECK refuses one anyway).
    await _row(admin, "staff", ADMIN, "b2b_line.accepted", {"line_ref": "L2", "status": "confirmed"}, 0)
    await _row(admin, "system", "system:bk_price_recompute", "trip_plan.recomputed", {"n": 1}, 0)
    await _row(admin, "system", "system:bk_tenant_pull", "tenant.pulled", {"n": 1}, 0)

    tile = await _tile(c, cis)
    assert tile["count"] == before["count"] + 3
    f = tile["filter"]
    assert f["auto_decided"] == "true" and f["ops_days"] == "true"
    today = await admin.fetchval(f"SELECT {OPS_TODAY}")  # noqa: S608
    assert f["from"] == rule_decisions.window_start(today, tile["days"]).isoformat()
    mine, page = await _mine(c, cis, f)
    assert sorted(mine) == sorted(decided)
    assert len(page["items"]) == tile["count"]
    assert sum(r["count"] for r in page["by_rule"]) == tile["count"]
    assert {r["rule"] for r in page["by_rule"]} == {RULE}
    assert page["by_rule"][0]["label"] == "Line accepted on the suppliers' full confirmation"
    assert all(i["after"]["auto_rule"] == RULE for i in page["items"])
    # one rule's rows
    one, _ = await _mine(c, cis, {**f, "auto_rule": RULE})
    assert sorted(one) == sorted(decided)


async def test_window_setting_changes_the_count_without_deploy(client: Client, admin: asyncpg.Connection) -> None:
    c, cis = client
    old = await _decision(admin, days_ago=3)
    narrow = await _tile(c, cis)
    mine, _ = await _mine(c, cis, narrow["filter"])
    weekday = await admin.fetchval(f"SELECT extract(isodow FROM {OPS_TODAY})::int")  # noqa: S608
    if weekday != 1:  # a Monday reaches back to Saturday only, still not 3 days
        assert old not in mine
    async with admin.transaction():
        await admin.execute("SET LOCAL ROLE bk_owner")
        await admin.execute(WINDOW_SQL, 5)
    wide = await _tile(c, cis)
    assert wide["days"] == 5
    mine, page = await _mine(c, cis, wide["filter"])
    assert old in mine and len(page["items"]) == wide["count"]
    events = await admin.fetch(
        "SELECT e.event, e.actor FROM booking.pricing_policy_events e"
        " JOIN booking.pricing_policy p ON p.id = e.policy_id"
        " WHERE p.created_by = 'it-1405-maker' ORDER BY e.event DESC"
    )
    expected = [("submitted", "it-1405-maker"), ("approved", "it-1405-checker")]
    assert [(e["event"], e["actor"]) for e in events] == expected


async def test_a_reader_without_audit_read_gets_no_tile_and_403(client: Client) -> None:
    c, cis = client
    body = await _ok(await c.get("/my-work/summary", headers=_as(cis, SALES)))
    assert "rule_decisions" not in [t["key"] for t in body["tiles"]]
    r = await c.get("/audit-logs", params={"auto_decided": "true"}, headers=_as(cis, SALES))
    assert r.status_code == 403


async def test_unknown_rule_is_422(client: Client) -> None:
    c, cis = client
    r = await c.get("/audit-logs", params={"auto_rule": "supplier_payout"}, headers=_as(cis, ADMIN))
    assert r.status_code == 422
