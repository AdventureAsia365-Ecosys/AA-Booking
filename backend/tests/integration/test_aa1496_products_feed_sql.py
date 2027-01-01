"""AA-1496 on a real PostgreSQL: the partner product feed read (``app.b2b.reads.products_sql``) gives the same rows, in
the same order, as the statement it replaced, and no longer ranks the photos of every tour for each plan.

The two statements differ in one thing: the catalog lookups ask for ``source_system = 'cis'`` (the plan is a ``cis``
plan in the WHERE already) and not for ``source_system = p.source_system``. ``catalog.v_tour`` (CIS 574) joins the
cover photo grouped by tour, so PostgreSQL drops that join when no cover column is read; with the plan's column in the
condition it kept the join, a ranking of all photos, once per plan (docs/implementation-notes/AA-1496.md).

* Parity: invented plans, one per reason a product moves or goes, compared for the first full sync, deltas and every
  page size and cursor.
* Plan shape: the stub ``catalog.v_tour`` is a plain table, so a security-barrier view with the cover and photo joins
  of CIS 574 stands in for it, and the custom and the generic plan are read (a pooled connection reuses the
  statement). The replaced form is explained too, to show the check fires on it."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from typing import Any

import asyncpg
import pytest
import pytest_asyncio

from app.b2b.reads import products_sql
from tests.integration.test_aa986_tour_liveness import DROP, STUBS

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

OLD = datetime(2030, 1, 1, tzinfo=UTC)
SINCE = datetime(2030, 3, 1, tzinfo=UTC)
NEW = datetime(2030, 6, 1, tzinfo=UTC)
TODAY = date(2030, 6, 10)
MAKER, CHECKER = "it-aa1496-maker", "it-aa1496-checker"
FULL: tuple[bool, datetime | None] = (False, None)

# Sellable plans of a served tour where only the named fact is newer than SINCE.
MOVED = ("component", "departure", "hotel", "plan", "room", "service", "tour", "version", "withdrawn-version")
LIVE_DELTA = {f"it-1496-{k}" for k in (*MOVED, "ended", "stopped")}
WITHDRAWN = {"it-1496-retired", "it-1496-retired-with-parts"}


def replaced_sql(with_withdrawn: bool) -> str:
    """The statement as it was before AA-1496 (AA-Booking main at ab64b6e9): the lookups by the plan's own column."""
    sql = products_sql(with_withdrawn)
    for alias, count in (("t", 2 if with_withdrawn else 1), ("r", 1 if with_withdrawn else 0)):
        assert sql.count(f"{alias}.source_system = 'cis' AND {alias}.source_id = p.source_id") == count
        sql = sql.replace(f"{alias}.source_system = 'cis' AND", f"{alias}.source_system = p.source_system AND")
    return sql


@pytest_asyncio.fixture
async def conn(migrated_admin_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    """The admin login inside a transaction rolled back at the end (the rows never reach other tests)."""
    c = await asyncpg.connect(migrated_admin_dsn)
    tx = c.transaction()
    await tx.start()
    try:
        await c.execute(DROP)
        await c.execute(STUBS)
        yield c
    finally:
        await tx.rollback()
        await c.close()


async def _tour(c: asyncpg.Connection, key: str, at: datetime = OLD) -> None:
    await c.execute(
        "INSERT INTO catalog.v_tour (source_id, title, country, duration_days, updated_at)"
        " VALUES ($1, 'Invented river walk', 'Laos', 3, $2)",
        key,
        at,
    )


async def _plan(c: asyncpg.Connection, key: str, *, sellable: bool = True, at: datetime = OLD) -> str:
    return await c.fetchval(
        "INSERT INTO booking.trip_plans (source_system, source_id, sellable, updated_at) VALUES ('cis', $1, $2, $3)"
        " RETURNING id::text",
        key,
        sellable,
        at,
    )


async def _component(c: asyncpg.Connection, plan: str, column: str, target: str, at: datetime = OLD) -> None:
    await c.execute(
        f"INSERT INTO booking.trip_plan_components (trip_plan_id, day_no, {column}, created_at)"  # noqa: S608
        " VALUES ($1::uuid, 1, $2::uuid, $3)",
        plan,
        target,
        at,
    )


async def _version(c: asyncpg.Connection, plan: str, no: int, *, approved: datetime, withdrawn: bool = False) -> str:
    version = await c.fetchval(
        "INSERT INTO booking.price_list_versions (trip_plan_id, version_no, label, tariff_year, travel_from, travel_to,"
        " created_by) VALUES ($1::uuid, $2, 'Invented list', 2030, '2030-01-01', '2030-12-31', $3) RETURNING id::text",
        plan,
        no,
        MAKER,
    )
    await c.execute(
        "UPDATE booking.price_list_versions SET status = 'pending', reason = 'invented', submitted_at = $2,"
        " diff = '{}'::jsonb, impact = '{}'::jsonb, diff_sha256 = repeat('a', 64) WHERE id = $1::uuid",
        version,
        OLD,
    )
    await c.execute(
        "UPDATE booking.price_list_versions SET status = 'published', approved_by = $2, approved_at = $3"
        " WHERE id = $1::uuid",
        version,
        CHECKER,
        approved,
    )
    if withdrawn:
        await c.execute(
            "UPDATE booking.price_list_versions SET status = 'withdrawn', withdrawn_by = $2, withdrawn_at = $3,"
            " withdraw_reason = 'invented' WHERE id = $1::uuid",
            version,
            CHECKER,
            NEW,
        )
    return version


async def _stamp(c: asyncpg.Connection, table: str, row: str, at: datetime) -> None:
    """Set ``updated_at`` past the trigger that stamps it with now()."""
    await c.execute(f"ALTER TABLE booking.{table} DISABLE TRIGGER USER")
    await c.execute(f"UPDATE booking.{table} SET updated_at = $2 WHERE id = $1::uuid", row, at)  # noqa: S608
    await c.execute(f"ALTER TABLE booking.{table} ENABLE TRIGGER USER")


async def _seed(c: asyncpg.Connection) -> None:
    for name in (*MOVED, "quiet", "ended", "priced", "stopped", "stopped-before"):
        await _tour(c, f"it-1496-{name}", NEW if name == "tour" else OLD)
    # Served again after a retirement: the live row wins, never listed twice.
    await _tour(c, "it-1496-restored")
    await _tour(c, "it-1496-still-served")
    await c.executemany(
        "INSERT INTO catalog.v_tour_retired (source_id, state, reason, changed_at) VALUES ($1, $2, $3, $4)",
        [
            ("it-1496-retired", "retired", "source_deleted", OLD),  # two tombstones: the newest one counts
            ("it-1496-retired", "retired", "master_trashed", NEW),
            ("it-1496-retired-with-parts", "retired", "master_trashed", NEW),
            ("it-1496-retired-before", "retired", "master_trashed", OLD),
            ("it-1496-retired-never-offered", "retired", "master_trashed", NEW),
            ("it-1496-paused", "paused", "master_inactive", NEW),
            ("it-1496-restored", "restored", "master_trashed", NEW),
            ("it-1496-still-served", "retired", "master_trashed", NEW),
        ],
    )
    await c.execute("SET LOCAL ROLE bk_owner")
    await c.execute(
        "INSERT INTO booking.staff_users (cis_user_id, role, active, name) VALUES ($1, 'contracting', true, $1)", MAKER
    )
    plans = {}
    for name in (*MOVED, "quiet", "ended", "priced", "restored", "still-served", "gone", "paused", "retired"):
        plans[name] = await _plan(c, f"it-1496-{name}", at=NEW if name == "plan" else OLD)
    plans["retired-before"] = await _plan(c, "it-1496-retired-before")
    plans["stopped"] = await _plan(c, "it-1496-stopped", sellable=False, at=NEW)
    await _plan(c, "it-1496-stopped-before", sellable=False)
    await _plan(c, "it-1496-retired-never-offered", sellable=False)
    plans["retired-with-parts"] = await _plan(c, "it-1496-retired-with-parts", sellable=False)

    supplier = await c.fetchval(
        "INSERT INTO booking.suppliers (company_name, categories, country_code) VALUES ('Invented Ferry Co',"
        " ARRAY['transport'], 'LA') RETURNING id::text"
    )
    service = (
        "INSERT INTO booking.services (supplier_id, service_type, title, updated_at)"
        " VALUES ($1::uuid, 'meal', $2, $3) RETURNING id::text"
    )
    calm = await c.fetchval(service, supplier, "Invented lunch", OLD)
    fresh = await c.fetchval(service, supplier, "Invented dinner", NEW)
    await _component(c, plans["service"], "service_id", fresh)
    await _component(c, plans["component"], "service_id", calm, NEW)
    await _component(c, plans["quiet"], "service_id", calm)
    await _component(c, plans["retired-with-parts"], "service_id", calm)
    for name, hotel_at, room_at in (("hotel", NEW, OLD), ("room", OLD, NEW)):
        hotel = await c.fetchval(
            "INSERT INTO booking.hotels (supplier_id, name, updated_at) VALUES ($1::uuid, $2, $3) RETURNING id::text",
            supplier,
            f"Invented lodge {name}",
            hotel_at,
        )
        room = await c.fetchval(
            "INSERT INTO booking.hotel_room_types (hotel_id, name, updated_at) VALUES ($1::uuid, 'Invented twin', $2)"
            " RETURNING id::text",
            hotel,
            room_at,
        )
        await _component(c, plans[name], "hotel_room_type_id", room)
        await _stamp(c, "hotels", hotel, hotel_at)  # the new room moved it
    # A departure edit touches the plan row (app.b2b.departures), which is what moves its product.
    await c.execute(
        "INSERT INTO booking.departures (trip_plan_id, start_date, capacity) VALUES ($1::uuid, $2, 8)",
        plans["departure"],
        datetime.now(UTC).date() + timedelta(days=90),
    )
    await _stamp(c, "trip_plans", plans["departure"], NEW)

    await _version(c, plans["version"], 1, approved=NEW)
    await _version(c, plans["withdrawn-version"], 1, approved=OLD, withdrawn=True)
    for name, last in (("ended", TODAY - timedelta(days=1)), ("priced", TODAY)):
        version = await _version(c, plans[name], 1, approved=OLD)
        await c.execute(
            "INSERT INTO booking.trip_plan_prices (trip_plan_id, position, channel, peak, valid_from, valid_to,"
            " pax_min, currency, amount, created_by, version_id)"
            " VALUES ($1::uuid, 1, 'b2b', false, '2030-01-01', $2, 1, 'USD', 900, $3, $4::uuid)",
            plans[name],
            last,
            MAKER,
            version,
        )
    await c.execute("RESET ROLE")


async def _rows(c: asyncpg.Connection, sql: str, *args: Any) -> list[dict[str, Any]]:
    return [dict(r) for r in await c.fetch(sql, *args)]


async def test_the_feed_rows_match_the_replaced_statement(conn: asyncpg.Connection) -> None:
    await _seed(conn)
    everything = datetime(2029, 1, 1, tzinfo=UTC)
    after_all = NEW + timedelta(days=60)
    for with_withdrawn, since in (
        FULL,
        (False, SINCE),
        (True, SINCE),
        (True, NEW),
        (True, everything),
        (True, after_all),
    ):
        new, old = products_sql(with_withdrawn), replaced_sql(with_withdrawn)
        whole = await _rows(conn, new, None, since, 1000, TODAY)
        assert whole == await _rows(conn, old, None, since, 1000, TODAY), (with_withdrawn, since)
        keys = [r["source_id"] for r in whole]
        assert keys == sorted(set(keys)), "one row per plan, in the order of the cursor"
        for limit in (1, 2, 5, len(whole) or 1):  # len(whole): the last page is exactly full
            seen: list[dict[str, Any]] = []
            after = None
            while True:
                page = await _rows(conn, new, after, since, limit, TODAY)
                assert page == await _rows(conn, old, after, since, limit, TODAY), (since, limit, after)
                seen += page
                if len(page) < limit:
                    break
                after = page[-1]["source_id"]
            assert seen == whole, (since, limit)


async def test_the_feed_lists_what_moved_and_what_went(conn: asyncpg.Connection) -> None:
    await _seed(conn)
    full = await _rows(conn, products_sql(False), None, None, 1000, TODAY)
    mine = {r["source_id"] for r in full if r["source_id"].startswith("it-1496-")}
    served = {f"it-1496-{k}" for k in (*MOVED, "quiet", "ended", "priced", "restored", "still-served")}
    assert mine == served and all(r["sellable"] and not r["withdrawn"] for r in full)
    assert [r["source_id"] for r in full if r["has_fixed_departures"]] == ["it-1496-departure"]

    delta = {r["source_id"]: r for r in await _rows(conn, products_sql(True), None, SINCE, 1000, TODAY)}
    assert {k for k, r in delta.items() if not r["withdrawn"]} == LIVE_DELTA
    assert {k for k, r in delta.items() if r["withdrawn"]} == WITHDRAWN  # not the paused, restored or never offered
    assert delta["it-1496-stopped"]["sellable"] is False
    assert delta["it-1496-retired"]["withdrawn_reason"] == "master_trashed"
    ended = datetime(TODAY.year, TODAY.month, TODAY.day, tzinfo=UTC)  # the day after its last price
    assert delta.pop("it-1496-ended")["updated_at"] == ended
    assert {r["updated_at"] for r in delta.values()} == {NEW}


# The joins of CIS 574 over stub rows: the cover grouped by tour over a ranking of all photos, the photo dates per tour.
VIEW = """
ALTER TABLE catalog.v_tour RENAME TO stub_v_tour_rows;
CREATE INDEX ON catalog.stub_v_tour_rows (source_id);
CREATE TABLE catalog.stub_photo (source_id text NOT NULL, path text NOT NULL, updated_at timestamptz NOT NULL);
CREATE INDEX ON catalog.stub_photo (source_id);
CREATE VIEW catalog.stub_ranked_photo AS
SELECT s.source_id, s.path, s.updated_at,
       row_number() OVER (PARTITION BY s.source_id ORDER BY s.path) AS position
  FROM catalog.stub_photo s;
CREATE VIEW catalog.v_tour WITH (security_barrier = true) AS
WITH enriched AS (
    SELECT l.source_id, l.title, l.updated_at, cover.path AS cover_photo_path, photos.last_update
      FROM catalog.stub_v_tour_rows l
      LEFT JOIN (SELECT c.source_id, max(c.path) AS path FROM catalog.stub_ranked_photo c
                  WHERE c.position = 1 GROUP BY c.source_id) cover ON cover.source_id = l.source_id
      LEFT JOIN LATERAL (SELECT max(p.updated_at) AS last_update FROM catalog.stub_ranked_photo p
                          WHERE p.source_id = l.source_id) photos ON true
)
SELECT 'cis'::text AS source_system, e.source_id, e.title, e.cover_photo_path,
       GREATEST(e.updated_at, e.last_update) AS updated_at
  FROM enriched e;
"""


async def _plan_text(c: asyncpg.Connection, sql: str, mode: str, since: str) -> str:
    """The plan a pooled connection runs: a prepared statement, EXPLAIN EXECUTE (an EXPLAIN with bound parameters
    always shows a custom plan)."""
    await c.execute(f"SET LOCAL plan_cache_mode = {mode}")
    await c.execute(f"PREPARE aa1496 (text, timestamptz, bigint, date) AS {sql}")
    try:
        rows = await c.fetch(f"EXPLAIN EXECUTE aa1496 (NULL, {since}, 100, '2030-06-10')")
    finally:
        await c.execute("DEALLOCATE aa1496")
    return "\n".join(r[0] for r in rows)


@pytest.mark.parametrize("mode", ["force_custom_plan", "force_generic_plan"])
async def test_the_feed_never_ranks_the_photos_of_every_tour(conn: asyncpg.Connection, mode: str) -> None:
    await conn.execute(VIEW)
    await _plan_rows(conn)
    for with_withdrawn, since in ((False, "NULL"), (True, "'2030-03-01 00:00+00'")):
        new = await _plan_text(conn, products_sql(with_withdrawn), mode, since)
        assert "stub_v_tour_rows" in new and "WindowAgg" not in new, new
        assert ("$2" in new) is (mode == "force_generic_plan"), new  # the mode asked for is the plan shown
        assert "WindowAgg" in await _plan_text(conn, replaced_sql(with_withdrawn), mode, since)  # the check fires


async def _plan_rows(c: asyncpg.Connection) -> None:
    await c.execute(
        "INSERT INTO catalog.stub_v_tour_rows (source_id, title, updated_at)"
        " SELECT 'it-1496-' || g, 'Invented tour ' || g, $1 FROM generate_series(1, 300) g",
        OLD,
    )
    await c.execute(
        "INSERT INTO catalog.stub_photo"
        " SELECT 'it-1496-' || (1 + g % 300), 'p' || g, $1 FROM generate_series(1, 900) g",
        OLD,
    )
    await c.execute("SET LOCAL ROLE bk_owner")
    await c.execute(
        "INSERT INTO booking.trip_plans (source_system, source_id, sellable)"
        " SELECT 'cis', 'it-1496-' || g, g % 20 = 0 FROM generate_series(1, 300) g"
    )
    await c.execute("RESET ROLE")
    await c.execute("ANALYZE catalog.stub_v_tour_rows")
    await c.execute("ANALYZE catalog.stub_photo")
