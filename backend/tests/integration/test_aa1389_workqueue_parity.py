"""AA-1389 — GET /booking/workqueue/v1/counts on a real PostgreSQL, as role ``booking`` (root ADR 0025 6.4, threat T5):
a parity test per role fixture. For each person of the AA-1159 My work fixture (admin, two contracting people, finance,
a content creator), bound to a WORKFORCE identity, the peer route answered with the CIS admin client's token gives:

- the same queue keys, in the same order, as the person's own My work tiles (registry keys only; a content creator,
  403 on My work, has no queue and gets ``granted`` with ``[]``);
- each ``counted`` equal to the My work tile count and to the total of the list the tile opens (the same WHERE);
- a write-free request (the counters run in a READ ONLY transaction: a write would fail the request);
- bk-092: the switch row is there, on, with the seeded limits, and role ``booking`` may change only that row.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import replace

import asyncpg
import httpx
import pytest
import pytest_asyncio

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
from tests.staff_tokens import CIS_ADMIN_CLIENT, WORKFORCE_ISSUER, LocalCis

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

ROLES = {MAKER: "contracting", CHECKER: "contracting", ADMIN: "admin", FINANCE: "finance", CREATOR: "content_creator"}
Client = tuple[httpx.AsyncClient, LocalCis]


def _wf_sub(who: str) -> str:
    return f"wf-{who}"


async def _bind(conn: asyncpg.Connection, bind: bool) -> None:
    """Give (or take back) each fixture person a WORKFORCE identity, as their first CIS-admin sign-in would."""
    async with conn.transaction():
        owner = await conn.fetchval("SELECT nspowner::regrole::text FROM pg_namespace WHERE nspname = 'booking'")
        if owner != await conn.fetchval("SELECT current_user"):
            await conn.execute(f'SET LOCAL ROLE "{owner}"')
        for who in ROLES:
            await conn.execute(
                "UPDATE booking.staff_users SET cognito_iss = $2, cognito_sub = $3 WHERE cis_user_id = $1",
                who,
                WORKFORCE_ISSUER if bind else None,
                _wf_sub(who) if bind else None,
            )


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
    await _bind(admin, True)
    ws.clear_cache()
    wq.LIMITER.clear()
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://booking/booking") as c:
            yield c, cis
    finally:
        await _bind(admin, False)
        await db.close()


def _peer(cis: LocalCis, who: str) -> dict[str, str]:
    """The person's own WORKFORCE access token of the CIS admin client (what the CIS relay forwards)."""
    token = cis.workforce.token(
        [f"booking-{ROLES[who]}", "cis-content"],
        sub=_wf_sub(who),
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
        tiles = {k: t for k, t in _tiles(await _ok(mine)).items() if k in wq.QUEUES}
        assert list(queues) == list(tiles), who
        for key, tile in tiles.items():
            assert queues[key]["counted"] == tile["count"], (who, key)
            assert queues[key]["counted"] == await _list_total(c, _as(cis, who), key, tile), (who, key)
            seen_counts += queues[key]["counted"]
    assert seen_counts > 0  # the fixture makes several queues non-zero: the parity is not 0 == 0 everywhere


async def test_the_switch_row_is_seeded_and_the_app_may_change_only_it(
    client: Client, migrated_booking_dsn: str
) -> None:
    conn = await asyncpg.connect(migrated_booking_dsn)  # role booking
    try:
        raw = await conn.fetchval("SELECT value::text FROM booking.settings WHERE key = 'workqueue'")
        assert ws.parse(raw) == ws.Values(True, 30, 300)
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
