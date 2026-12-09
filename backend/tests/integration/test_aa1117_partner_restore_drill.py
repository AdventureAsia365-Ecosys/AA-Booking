"""AA-1117 (go-live gate GL-11) on PostgreSQL 15 with the RDS role shape, as role ``booking``: the per-partner restore
drill (:mod:`app.b2b.partner_restore_drill`) exports one agency's footprint, restores it into temporary tables of the
live tables' shape, compares counts and digests and leaves nothing behind.

The three invented agencies of the tenant erasure test are reused (their fixtures are imported): the drilled agency's
rows are restored in full, the other agencies' rows are never part of its footprint, and the live tables hold the same
rows before and after.
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any

import asyncpg
import pytest

from app.b2b import partner_restore_drill as drill
from tests.integration import test_aa1093_tenant_erase as erase_test

ERASED, OTHER = erase_test.ERASED, erase_test.OTHER
# The erasure test's fixtures, under the same names so pytest finds them here.
admin = erase_test.admin
pool = erase_test.pool
agencies = erase_test.agencies

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

LIVE_SQL = """
SELECT (SELECT count(*) FROM booking.b2b_partners)::int AS partners,
       (SELECT count(*) FROM booking.trip_cases)::int AS cases,
       (SELECT count(*) FROM booking.agency_invoice)::int AS invoices,
       (SELECT md5(string_agg(to_jsonb(p)::text, '' ORDER BY p.id)) FROM booking.b2b_partners p) AS partners_md5
"""


async def test_drill_restores_one_partner_and_leaves_the_live_tables_alone(
    pool: asyncpg.Pool, agencies: dict[uuid.UUID, dict[str, Any]], tmp_path: Path
) -> None:
    async with pool.acquire() as conn:
        before = dict(await conn.fetchrow(LIVE_SQL))
        report = await drill.run_drill(conn, ERASED, tmp_path)
        after = dict(await conn.fetchrow(LIVE_SQL))
        leftover = await conn.fetchval("SELECT count(*)::int AS n FROM pg_class WHERE relname LIKE 'drill_%'")
    assert report["passed"] is True, report
    assert report["partner_id"] == agencies[ERASED]["partner"]
    rows = {t["table"]: t["restored_rows"] for t in report["tables"]}
    assert rows["booking.b2b_partners"] == 1
    assert rows["booking.trip_cases"] == 1
    assert rows["booking.supplier_bookings"] == 1
    assert rows["booking.agency_invoice"] == 1
    assert rows["booking.agency_payment"] == 1
    assert rows["booking.notifications"] == 1
    assert rows["booking.audit_logs"] >= 2
    assert all(t["digest_ok"] and t["manifest_rows"] == t["restored_rows"] for t in report["tables"])
    assert before == after
    assert leftover == 0
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    assert {t["table"] for t in manifest["tables"]} == {t.table for t in drill.footprint()}
    assert "Willowmere" not in json.dumps(report), "the report carries no row value"


async def test_every_booking_table_with_a_partner_key_is_drilled_or_excluded(pool: asyncpg.Pool) -> None:
    """The catalog after every migration: a table that holds one agency's rows must be in the footprint or in
    EXCLUDED with a reason (a new table with a partner key fails here until it is listed)."""
    async with pool.acquire() as conn:
        keyed = [r["name"] for r in await conn.fetch(drill.KEYED_TABLES_SQL, list(drill.PARTNER_KEYS))]
        tables = {r["name"] for r in await conn.fetch(
            "SELECT n.nspname || '.' || c.relname AS name FROM pg_catalog.pg_class c"
            " JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace"
            " WHERE n.nspname = 'booking' AND c.relkind IN ('r', 'p')"
        )}  # fmt: skip
    assert drill.unlisted(keyed) == [], "add the table to EXTRA (with its predicate) or to EXCLUDED (with a reason)"
    listed = {t.table for t in drill.footprint()} | set(drill.EXCLUDED)
    assert listed <= tables, sorted(listed - tables)
    assert len(keyed) >= 40, "the catalog query found the partner tables"


async def test_drill_restores_the_tables_the_erasure_does_not_list(
    admin: asyncpg.Connection, pool: asyncpg.Pool, agencies: dict[uuid.UUID, dict[str, Any]]
) -> None:
    case = agencies[ERASED]["case"]
    await admin.execute(
        "INSERT INTO booking.trip_case_legs (trip_case_id, position, source_tour_id, day_from, day_to)"
        " VALUES ($1::uuid, 7, 'INVENTED-TOUR-1117', 1, 3)",
        case,
    )
    country = await admin.fetchval("SELECT iso2 FROM booking.countries ORDER BY iso2 LIMIT 1")
    await admin.execute(
        "INSERT INTO booking.trip_case_countries (trip_case_id, country_code, position) VALUES ($1::uuid, $2, 9)"
        " ON CONFLICT DO NOTHING",
        case,
        country,
    )
    async with pool.acquire() as conn:
        report = await drill.run_drill(conn, ERASED)
        legs = await conn.fetchval(
            "SELECT count(*)::int AS n FROM booking.trip_case_legs WHERE trip_case_id = $1::uuid", case
        )
    rows = {t["table"]: t["restored_rows"] for t in report["tables"]}
    assert report["passed"] is True, report
    assert report["unlisted_tables"] == []
    assert rows["booking.trip_case_legs"] == legs >= 1
    assert rows["booking.trip_case_countries"] >= 1
    assert report["excluded"] == drill.excluded_entries()


async def test_drill_twice_in_one_session_and_another_agency(
    pool: asyncpg.Pool, agencies: dict[uuid.UUID, dict[str, Any]]
) -> None:
    async with pool.acquire() as conn:
        first = await drill.run_drill(conn, ERASED)
        again = await drill.run_drill(conn, ERASED)
        other = await drill.run_drill(conn, OTHER)
    assert first["passed"] and again["passed"] and other["passed"]
    assert [t["sha256"] for t in first["tables"]] == [t["sha256"] for t in again["tables"]]
    assert first["partner_id"] != other["partner_id"]
    assert [t["sha256"] for t in first["tables"]] != [t["sha256"] for t in other["tables"]]


async def test_drill_of_an_unknown_tenant_says_no_partner(pool: asyncpg.Pool) -> None:
    async with pool.acquire() as conn:
        report = await drill.run_drill(conn, uuid.UUID("00000000-0000-4000-8000-000000111799"))
    assert report["passed"] is False and report["error"] == "no_partner"
