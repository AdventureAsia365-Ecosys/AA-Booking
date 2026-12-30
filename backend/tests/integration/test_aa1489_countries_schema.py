"""AA-1489 on a real PostgreSQL: the United Arab Emirates and the Maldives are in Booking's country list under CIS's
names and active, the file registers itself and re-runs as a no-op, a row changed later keeps its values, and role
``booking`` reads the two rows but still cannot write the list."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

# By slug: the number is given when the file ships.
[MIGRATION] = (Path(__file__).resolve().parents[3] / "migrations").glob("*_countries_ae_mv.sql")
ADDED = {"AE": "United Arab Emirates", "MV": "Maldives"}


@pytest_asyncio.fixture
async def admin(migrated_admin_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    conn = await asyncpg.connect(migrated_admin_dsn)
    try:
        yield conn
    finally:
        await conn.close()


async def _run_again(admin: asyncpg.Connection) -> None:
    await admin.execute("SET ROLE bk_owner")
    try:
        await admin.execute(MIGRATION.read_text(encoding="utf-8"))
    finally:
        await admin.execute("RESET ROLE")


async def test_the_rows_are_there_and_the_file_is_rerunnable(admin: asyncpg.Connection) -> None:
    await _run_again(admin)
    key = re.search(r"VALUES \('(bk-\w+)'", MIGRATION.read_text(encoding="utf-8"))
    assert key and await admin.fetchval("SELECT count(*) FROM shared.schema_versions WHERE version = $1", key[1]) == 1
    rows = await admin.fetch(
        "SELECT iso2::text AS iso2, name, active FROM booking.countries WHERE iso2 = ANY($1)", list(ADDED)
    )
    assert {r["iso2"]: (r["name"], r["active"]) for r in rows} == {k: (v, True) for k, v in ADDED.items()}


async def test_a_later_change_is_never_overwritten(admin: asyncpg.Connection) -> None:
    await admin.execute("UPDATE booking.countries SET active = false WHERE iso2 = 'MV'")
    try:
        await _run_again(admin)
        assert await admin.fetchval("SELECT active FROM booking.countries WHERE iso2 = 'MV'") is False
    finally:
        await admin.execute("UPDATE booking.countries SET active = true WHERE iso2 = 'MV'")


async def test_role_booking_reads_them_and_still_cannot_write(migrated_booking_dsn: str) -> None:
    conn = await asyncpg.connect(migrated_booking_dsn)
    try:
        listed = {r["iso2"] for r in await conn.fetch("SELECT iso2::text AS iso2 FROM booking.countries WHERE active")}
        assert set(ADDED) <= listed
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await conn.execute("INSERT INTO booking.countries (iso2, name) VALUES ('KZ', 'Kazakhstan')")
    finally:
        await conn.close()
