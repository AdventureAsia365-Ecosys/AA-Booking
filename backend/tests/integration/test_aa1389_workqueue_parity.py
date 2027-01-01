"""AA-1389 — GET /booking/workqueue/v1/counts on a real PostgreSQL, as role ``booking`` (root ADR 0025 6.4, threat T5):
a parity test per role fixture. For each person of the AA-1159 My work fixture (admin, two contracting people, finance,
a content creator), bound to a WORKFORCE identity, the peer route answered with the CIS admin client's token gives:

- the same queue keys, in the same order, as the person's own My work tiles limited to the tabs ``GET /staff/me`` shows
  them (AA-1390; registry keys only; a content creator, 403 on My work, has no queue and gets ``granted`` with ``[]``);
- each ``counted`` equal to the My work tile count and to the total of the list the tile opens (the same WHERE);
- a write-free request (the counters run in a READ ONLY transaction: a write would fail the request);
- bk-093: the switch row is there, on, with the seeded limits, and role ``booking`` may change only that row.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from dataclasses import replace

import asyncpg
import httpx
import pytest
import pytest_asyncio

from app import role_tabs
from app import workqueue as wq
from app import workqueue_settings as ws
from app.auth import identity_config
from app.db import Database
from app.main import create_app
from tests.integration.test_aa1159_my_work import (  # noqa: F401 — `admin` is a fixture this module uses
    ADMIN,
    CHECKER,
    CREATOR,
    FINANCE,
    MAKER,
    _as,
    _list_total,
    _ok,
    _seed,
    _stop_sales,
    _tiles,
    admin,
)
from tests.staff_tokens import CIS_ADMIN_CLIENT, LocalCis

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

ROLES = {MAKER: "contracting", CHECKER: "admin", ADMIN: "admin", FINANCE: "finance", CREATOR: "content_creator"}
Client = tuple[httpx.AsyncClient, LocalCis]


@pytest_asyncio.fixture
async def client(admin: asyncpg.Connection, migrated_booking_dsn: str) -> AsyncIterator[Client]:  # noqa: F811
    cis = LocalCis()
    settings = replace(
        cis.settings(),
        database_url=migrated_booking_dsn,
        db_ssl="disable",
        environment="test",
        git_sha="ci",
        cognito_cis_admin_client_id=CIS_ADMIN_CLIENT,
    )
    db = Database(settings)
    peers = identity_config.build_workqueue_verifier(settings, cis.fetch)
    app = create_app(settings, db, cis.verifier(), workqueue_verifier=peers)
    ws.clear_cache()
    role_tabs.clear_cache()
    wq.LIMITER.clear()
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://booking/booking") as c:
            yield c, cis
    finally:
        role_tabs.clear_cache()
        await db.close()


def _peer(cis: LocalCis, who: str) -> dict[str, str]:
    """The person's own WORKFORCE access token of the CIS admin client (what the CIS relay forwards)."""
    token = cis.workforce.token(
        [f"booking-{ROLES[who]}", "cis-content"],
        sub=who,
        client_id=CIS_ADMIN_CLIENT,
        email=f"{who}@example.test",
        amr=["pwd", "otp"],
    )
    return {"Authorization": f"Bearer {token}"}


async def test_the_served_queues_equal_my_work_for_every_role(client: Client, admin: asyncpg.Connection) -> None:  # noqa: F811
    c, cis = client
    sup = await _seed(admin)
    await _stop_sales(c, cis, admin, sup)

    seen_counts = 0
    for who in ROLES:
        served = await c.get("/workqueue/v1/counts", headers=_peer(cis, who))
        body = await _ok(served)
        assert body["access"] == "granted", (who, body)
        assert served.headers["cache-control"] == "no-store"
        queues = {q["key"]: q for q in body["queues"]}
        assert all(q["available"] for q in queues.values()), (who, queues)

        mine = await c.get("/my-work/summary", headers=_as(cis, who))
        if mine.status_code == 403:  # a content creator: no My work, no queue
            assert queues == {}, who
            continue
        tabs = (await _ok(await c.get("/staff/me", headers=_as(cis, who))))["tabs"]
        tiles = {
            k: t
            for k, t in _tiles(await _ok(mine)).items()
            if k in wq.QUEUES and (tabs is None or wq.QUEUE_TABS[k] in tabs)
        }
        assert list(queues) == list(tiles), who
        for key, tile in tiles.items():
            assert queues[key]["counted"] == tile["count"], (who, key)
            assert queues[key]["counted"] == await _list_total(c, _as(cis, who), key, tile), (who, key)
            seen_counts += queues[key]["counted"]
    assert seen_counts > 0  # the fixture makes several queues non-zero: the parity is not 0 == 0 everywhere


async def test_a_queue_leaves_the_counts_when_an_administrator_hides_its_tab(client: Client) -> None:
    """AA-1390: the stored tabs-per-role row decides, for the role it narrows only."""
    c, cis = client

    async def keys(who: str) -> list[str]:
        return [q["key"] for q in (await _ok(await c.get("/workqueue/v1/counts", headers=_peer(cis, who))))["queues"]]

    before, admin_before = await keys(MAKER), await keys(ADMIN)
    assert {wq.QUEUE_TABS[k] for k in before} > {"billing"}
    pool = await c._transport.app.state.db.pool()  # type: ignore[attr-defined]  # role booking
    stored = await pool.fetchval("SELECT value::text FROM booking.settings WHERE key = 'role_tabs'")
    try:
        await role_tabs.write(pool, actor_ref="cog:test-tabs", change={"contracting": ("billing",)})
        assert await keys(MAKER) == [k for k in before if wq.QUEUE_TABS[k] == "billing"]
        assert await keys(ADMIN) == admin_before
    finally:
        await pool.execute("UPDATE booking.settings SET value = $1::jsonb WHERE key = 'role_tabs'", stored)


async def test_the_switch_row_is_seeded_and_the_app_may_change_only_it(
    client: Client, migrated_booking_dsn: str
) -> None:
    conn = await asyncpg.connect(migrated_booking_dsn)  # role booking
    try:
        raw = await conn.fetchval("SELECT value::text FROM booking.settings WHERE key = 'workqueue'")
        assert ws.parse(raw) == ws.Values(**ws.SEED)  # with the bk-113 relay keys
        other = await conn.fetchval("SELECT key FROM booking.settings WHERE key <> 'workqueue' ORDER BY key LIMIT 1")
        if other is not None:
            with pytest.raises(asyncpg.InsufficientPrivilegeError):
                await conn.execute("UPDATE booking.settings SET updated_at = now() WHERE key = $1", other)
        with pytest.raises(asyncpg.CheckViolationError):
            await conn.execute(
                'UPDATE booking.settings SET value = \'{"serve_enabled": true, "serve_per_minute": 500,'
                " \"serve_per_client_per_minute\": 300}'::jsonb WHERE key = 'workqueue'"
            )
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await conn.execute("UPDATE booking.settings SET key = 'workqueue2' WHERE key = 'workqueue'")
    finally:
        await conn.close()


async def test_a_save_of_the_serve_keys_keeps_the_relay_keys_in_the_row(migrated_booking_dsn: str) -> None:
    """AA-1390: role booking, the real CHECK (bk-113) and the audit row: all eight keys stored, a left-out one kept."""
    read = "SELECT value::text FROM booking.settings WHERE key = 'workqueue'"
    pool = await asyncpg.create_pool(migrated_booking_dsn, min_size=1, max_size=1)
    stored = await pool.fetchval(read)
    try:
        await ws.write(pool, actor_ref="cog:test-relay", changes={"relay_enabled": False, "relay_max_parallel": 3})
        got = await ws.write(pool, actor_ref="cog:test-relay", changes={"serve_per_minute": 31})
        expected = {**ws.SEED, "relay_enabled": False, "relay_max_parallel": 3, "serve_per_minute": 31}
        assert json.loads(await pool.fetchval(read)) == expected == {k: got[k] for k in ws.SEED}
        said = await pool.fetch(
            "SELECT summary FROM booking.audit_logs WHERE actor_ref = 'cog:test-relay' ORDER BY summary"
        )
        assert [r["summary"] for r in said] == ["changed serve_per_minute", "relay switched off"]
    finally:
        await pool.execute("UPDATE booking.settings SET value = $1::jsonb WHERE key = 'workqueue'", stored)
        await pool.close()
        ws.clear_cache()
