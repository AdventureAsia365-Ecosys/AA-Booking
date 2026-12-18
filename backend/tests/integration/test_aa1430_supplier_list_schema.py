"""The real DMC list fields of a supplier (bk-100, AA-1430) on a real PostgreSQL: registration and re-run no-op,
the new choice kinds and their seeds, the shapes of the new columns (countries, codes, lists, link), the hidden trio
(all or none) and the merge link (only on a hidden supplier, never itself, never to a missing supplier), and the two
columns appended to the CIS supplier list (hidden, merged_into). The running code reads and writes none of it until
the code PR."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

MIGRATION = Path(__file__).resolve().parents[3] / "migrations" / "100_supplier_list_fields.sql"
SEEDS = "SELECT kind, code FROM booking.supplier_profile_option WHERE created_by = 'seed:bk-100' ORDER BY kind, code"


@pytest_asyncio.fixture
async def admin(migrated_admin_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    conn = await asyncpg.connect(migrated_admin_dsn)
    try:
        yield conn
    finally:
        await conn.close()


async def _supplier(admin: asyncpg.Connection, name: str) -> str:
    return await admin.fetchval(
        "INSERT INTO booking.suppliers (company_name, categories, status)"
        " VALUES ($1, ARRAY['dmc'], 'pending') RETURNING id::text",
        name,
    )


async def test_registered_once_and_rerun_is_a_no_op(admin: asyncpg.Connection) -> None:
    before = [tuple(r) for r in await admin.fetch(SEEDS)]
    await admin.execute("SET ROLE bk_owner")
    try:
        await admin.execute(MIGRATION.read_text(encoding="utf-8"))
    finally:
        await admin.execute("RESET ROLE")
    assert [tuple(r) for r in await admin.fetch(SEEDS)] == before
    assert await admin.fetchval("SELECT count(*) FROM shared.schema_versions WHERE version = 'bk-100'") == 1


async def test_contract_file_without_a_directive() -> None:
    text = MIGRATION.read_text(encoding="utf-8")
    assert text.startswith("-- Migration bk-100")
    assert "-- migrate:" not in text


async def test_the_two_new_kinds_are_seeded(admin: asyncpg.Connection) -> None:
    rows = [tuple(r) for r in await admin.fetch(SEEDS)]
    assert rows == [
        ("contact_stage", "contacted"),
        ("contact_stage", "contracted"),
        ("contact_stage", "in_talks"),
        ("contact_stage", "not_pursued"),
        ("contact_stage", "to_contact"),
        ("lead_source", "existing"),
        ("lead_source", "referral"),
        ("lead_source", "trade_fair"),
    ]
    with pytest.raises(asyncpg.CheckViolationError):
        await admin.execute(
            "INSERT INTO booking.supplier_profile_option (kind, code, label_en, label_vi, created_by, updated_by)"
            " VALUES ('unknown_kind', 'abc', 'A', 'A', 't', 't')"
        )


async def test_new_columns_default_empty_and_keep_their_shapes(admin: asyncpg.Connection) -> None:
    sid = await _supplier(admin, "Lane Test Tidewater DMC")
    try:
        row = await admin.fetchrow(
            "SELECT countries_served, specialties, hidden_at, merged_into FROM booking.suppliers WHERE id = $1::uuid",
            sid,
        )
        assert (list(row["countries_served"]), list(row["specialties"]), row["hidden_at"], row["merged_into"]) == (
            [], [], None, None)  # fmt: skip
        await admin.execute(
            "UPDATE booking.suppliers SET countries_served = ARRAY['VN','LA'], lead_source = 'trade_fair',"
            " contact_stage = 'in_talks', specialties = ARRAY['cycling'], contact_channel2 = 'Chat app: @tidewater',"
            " document_url = 'https://example.org/profile.pdf', lead_source_note = 'Fair hall 3' WHERE id = $1::uuid",
            sid,
        )
        for bad in (
            "countries_served = ARRAY['vn']",
            "countries_served = ARRAY['VNM']",
            "countries_served = ARRAY[NULL]::text[]",
            "lead_source = 'Trade Fair'",
            "contact_stage = ''",
            "document_url = 'ftp://example.org/x'",
            "contact_channel2 = '   '",
            "specialties = ARRAY[NULL]::text[]",
        ):
            with pytest.raises(asyncpg.CheckViolationError):
                await admin.execute(f"UPDATE booking.suppliers SET {bad} WHERE id = $1::uuid", sid)  # noqa: S608
    finally:
        await admin.execute("DELETE FROM booking.suppliers WHERE id = $1::uuid", sid)


async def test_hidden_is_all_or_none_and_the_merge_link_only_on_a_hidden_supplier(admin: asyncpg.Connection) -> None:
    old = await _supplier(admin, "Lane Test Old Harbour Tours")
    new = await _supplier(admin, "Lane Test New Harbour Tours")
    try:
        with pytest.raises(asyncpg.CheckViolationError):
            await admin.execute("UPDATE booking.suppliers SET hidden_at = now() WHERE id = $1::uuid", old)
        with pytest.raises(asyncpg.CheckViolationError):
            await admin.execute("UPDATE booking.suppliers SET merged_into = $2::uuid WHERE id = $1::uuid", old, new)
        hide = (
            "UPDATE booking.suppliers SET hidden_at = now(), hidden_by = 'test:aa1430', hidden_reason = 'old list',"
            " merged_into = $2::uuid WHERE id = $1::uuid"
        )
        with pytest.raises(asyncpg.CheckViolationError):
            await admin.execute(hide, old, old)
        with pytest.raises(asyncpg.ForeignKeyViolationError):
            await admin.execute(hide, old, "00000000-0000-4000-8000-00000000dead")
        await admin.execute(hide, old, new)
        assert await admin.fetchval("SELECT merged_into::text FROM booking.suppliers WHERE id = $1::uuid", old) == new
        with pytest.raises(asyncpg.ForeignKeyViolationError):
            await admin.execute("DELETE FROM booking.suppliers WHERE id = $1::uuid", new)
    finally:
        await admin.execute("UPDATE booking.suppliers SET merged_into = NULL WHERE id = $1::uuid", old)
        await admin.execute("DELETE FROM booking.suppliers WHERE id = ANY($1::uuid[])", [old, new])


async def test_role_booking_writes_the_new_columns_and_never_deletes(admin: asyncpg.Connection) -> None:
    for column in ("countries_served", "lead_source", "contact_stage", "hidden_at", "merged_into"):
        assert await admin.fetchval("SELECT has_column_privilege('booking', 'booking.suppliers', $1, 'UPDATE')", column)
    assert not await admin.fetchval("SELECT has_table_privilege('booking', 'booking.suppliers', 'DELETE')")


async def test_the_cis_supplier_list_shows_hidden_and_the_replacement(admin: asyncpg.Connection) -> None:
    cols = await admin.fetch(
        "SELECT column_name FROM information_schema.columns WHERE table_schema = 'booking'"
        " AND table_name = 'v_supply_suppliers' ORDER BY ordinal_position"
    )
    assert [r["column_name"] for r in cols] == [
        *("id", "code", "company_name", "categories", "country_code", "status", "updated_at"),  # bk-073, unchanged
        *("hidden", "merged_into"),
    ]
    old = await _supplier(admin, "Lane Test Old Copper Trails")
    new = await _supplier(admin, "Lane Test New Copper Trails")
    try:
        await admin.execute(
            "UPDATE booking.suppliers SET hidden_at = now(), hidden_by = 'test:aa1430', hidden_reason = 'old list',"
            " merged_into = $2::uuid WHERE id = $1::uuid",
            old,
            new,
        )
        await admin.execute("SET ROLE cis_app")
        try:
            rows = await admin.fetch(
                "SELECT id::text AS id, hidden, merged_into::text AS merged_into FROM booking.v_supply_suppliers"
                " WHERE id = ANY($1::uuid[])",
                [old, new],
            )
            with pytest.raises(asyncpg.InsufficientPrivilegeError):
                await admin.fetch("SELECT hidden_reason FROM booking.suppliers LIMIT 1")
        finally:
            await admin.execute("RESET ROLE")
        assert {r["id"]: (r["hidden"], r["merged_into"]) for r in rows} == {old: (True, new), new: (False, None)}
    finally:
        await admin.execute("UPDATE booking.suppliers SET merged_into = NULL WHERE id = $1::uuid", old)
        await admin.execute("DELETE FROM booking.suppliers WHERE id = ANY($1::uuid[])", [old, new])
