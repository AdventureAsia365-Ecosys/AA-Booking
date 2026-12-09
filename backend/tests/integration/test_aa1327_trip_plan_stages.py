"""AA-1327 — the trip plan list's sell-ready segments on PostgreSQL 15 as role ``booking``, on the price chain fixture
of ``test_aa1029_price_chain`` (invented tours only): ``GET /catalog/trip-plans?stage=`` lists exactly the catalog
tours whose price workbench next step is in the segment, and ``/facets?stages=true`` counts them the same way; a
content creator (no ``pricing.read``) is refused the segment and gets no counts."""

from __future__ import annotations

from collections.abc import AsyncIterator

import asyncpg
import httpx
import pytest
import pytest_asyncio

from app.catalog import liveness, price_workbench, trip_plan_sync
from app.db import Database
from app.main import create_app
from app.settings import Settings
from tests.integration import ops
from tests.integration.test_aa1029_price_chain import (  # noqa: F401 — fixtures used by name
    MAKER,
    STAFF_TOUR,
    TOUR,
    _rule,
    _tours,
    admin,
    pool,
)
from tests.staff_tokens import LocalCis

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

WRITER = "it-1327-writer"


@pytest_asyncio.fixture
async def client(
    admin: asyncpg.Connection,  # noqa: F811
    migrated_booking_dsn: str,
) -> AsyncIterator[tuple[httpx.AsyncClient, LocalCis]]:
    await ops.staff(admin, (WRITER, "content_creator"))
    cis = LocalCis()
    settings = Settings(database_url=migrated_booking_dsn, db_ssl="disable", environment="test", git_sha="ci")
    db = Database(settings)
    app = create_app(settings, db, cis.verifier())
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://booking/booking") as c:
            yield c, cis
    finally:
        await db.close()


async def test_segments_follow_the_workbench_next_step(
    admin: asyncpg.Connection,  # noqa: F811
    pool: asyncpg.Pool,  # noqa: F811
    client: tuple[httpx.AsyncClient, LocalCis],
) -> None:
    await _tours(admin)
    liveness.reset_cache()
    assert (await trip_plan_sync.run(pool))["outcome"] == "ok"
    await _rule(pool)
    c, cis = client

    def auth(sub: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {cis.token(sub=sub, cis_role='reviewer')}"}

    bench = await c.get("/catalog/price-workbench", headers=auth(MAKER))
    assert bench.status_code == 200, bench.text
    expected = {stage: set() for stage in price_workbench.STAGES}
    for row in bench.json()["items"]:
        stage = price_workbench.stage_of(row["next_step"])
        if stage:
            expected[stage].add(row["tour_key"])
    # Both invented tours have no component yet: they need prices; nothing is ready to make sellable.
    assert {TOUR, STAFF_TOUR} <= expected["needs_prices"]

    facets = await c.get("/catalog/trip-plans/facets", params={"stages": "true"}, headers=auth(MAKER))
    assert facets.status_code == 200, facets.text
    assert facets.json()["stages"] == {stage: len(keys) for stage, keys in expected.items()}
    for stage, keys in expected.items():
        got = await c.get("/catalog/trip-plans", params={"stage": stage, "limit": 100}, headers=auth(MAKER))
        assert got.status_code == 200, got.text
        assert {r["source_id"] for r in got.json()["items"]} == keys, stage
        assert got.json()["total"] == len(keys)

    writer = await c.get("/catalog/trip-plans", params={"stage": "needs_prices"}, headers=auth(WRITER))
    assert writer.status_code == 403
    plain = await c.get("/catalog/trip-plans/facets", params={"stages": "true"}, headers=auth(WRITER))
    assert plain.status_code == 200 and "stages" not in plain.json()
