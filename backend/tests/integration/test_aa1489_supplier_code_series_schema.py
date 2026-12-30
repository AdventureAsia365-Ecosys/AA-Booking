"""AA-1489 on a real PostgreSQL: test suppliers get TEST- codes and real ones a SUP- series without gaps.

The renumbering runs once on Dev over live rows, so it is tested by replaying the file over a small history inside one
transaction that is rolled back: codes in the bk-008 shape with gaps, hidden, replaced and inactive suppliers,
contracts, a DMC list batch and a sale exception. Every name here is invented."""

from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import asyncpg
import pytest
import pytest_asyncio

from app.auth.staff import Staff
from app.suppliers import list_batches

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

# By slug: the number is given when the file ships.
[MIGRATION] = (Path(__file__).resolve().parents[3] / "migrations").glob("*_supplier_code_series.sql")
SQL = MIGRATION.read_text(encoding="utf-8")
KEY = re.search(r"VALUES \('(bk-\w+)'", SQL)[1]  # type: ignore[index]
MAKER, OTHER = "it-1489s-maker", "it-1489s-other"

# (digits of the old code, name, status, hidden): 90.. so no code of another test module is near.
HISTORY = (
    ("900001", "SYNTHETIC Lantern Bay", "active", False),
    ("900003", "zz quiet harbour", "inactive", False),
    ("900004", "Invented Amber Trails", "active", False),
    ("900007", "Invented Cedar Lodge", "pending", False),
    ("900009", "ZZ Old Pier", "active", True),
    ("900010", "Invented Dune Rides", "inactive", False),
    ("900012", "Invented Zz Walks", "active", True),
)


@pytest_asyncio.fixture
async def admin(migrated_admin_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    """One transaction as bk_owner over a table that holds only this module's suppliers' codes; rolled back."""
    conn = await asyncpg.connect(migrated_admin_dsn)
    tx = conn.transaction()
    await tx.start()
    try:
        await conn.execute(
            "INSERT INTO booking.staff_users (cis_user_id, email, name, role) VALUES"
            " ($1, 'it-1489s-maker@example.test', 'Maker', 'admin'),"
            " ($2, 'it-1489s-other@example.test', 'Other', 'admin')",
            MAKER,
            OTHER,
        )
        await conn.execute("SET LOCAL ROLE bk_owner")
        yield conn
    finally:
        await tx.rollback()
        await conn.close()


async def _replay(conn: asyncpg.Connection) -> None:
    """The file inside this transaction (its own BEGIN / COMMIT taken out)."""
    body = re.sub(r"^(BEGIN|COMMIT);$", "", SQL, flags=re.MULTILINE)
    await conn.execute(body)
    await conn.execute("SET LOCAL lock_timeout = 0")


async def _unregister(conn: asyncpg.Connection) -> None:
    """As if the file had never run (bk_owner may insert a version, not delete one)."""
    await conn.execute("RESET ROLE")
    await conn.execute("DELETE FROM shared.schema_versions WHERE version = $1", KEY)
    await conn.execute("SET LOCAL ROLE bk_owner")


async def _history(conn: asyncpg.Connection) -> dict[str, str]:
    """The table as before the file: only bk-008 shaped codes, everything else of other modules out of the way."""
    await conn.execute("UPDATE booking.suppliers SET code = 'OTHER-' || id::text")  # not this module's
    ids: dict[str, str] = {}
    for digits, name, status, hidden in HISTORY:
        ids[digits] = await conn.fetchval(
            "INSERT INTO booking.suppliers (code, company_name, categories, country_code, status, created_by,"
            " updated_by, hidden_at, hidden_by, hidden_reason)"
            " VALUES ('SUP-' || $1, $2, '{dmc}', 'VN', $3, $4, $5, CASE WHEN $6 THEN now() END,"
            " CASE WHEN $6 THEN $4 END, CASE WHEN $6 THEN 'old one' END) RETURNING id::text",
            digits,
            name,
            status,
            MAKER,
            OTHER,
            hidden,
        )
    await conn.execute(
        "UPDATE booking.suppliers SET merged_into = $2::uuid WHERE id = $1::uuid", ids["900012"], ids["900004"]
    )
    await conn.execute(
        "INSERT INTO booking.supplier_contracts (supplier_id, title, valid_from, currency, created_by)"
        " VALUES ($1::uuid, 'Invented contract', DATE '2027-01-01', 'USD', $2)",
        ids["900010"],
        MAKER,
    )
    await _unregister(conn)
    return ids


async def _rows(conn: asyncpg.Connection, ids: dict[str, str]) -> dict[str, dict[str, Any]]:
    rows = await conn.fetch("SELECT * FROM booking.suppliers WHERE id = ANY($1::uuid[])", list(ids.values()))
    return {str(r["id"]): dict(r) for r in rows}


async def test_only_the_codes_move(admin: asyncpg.Connection) -> None:
    ids = await _history(admin)
    # An old date: a renumbering that touched the row would show it.
    await admin.execute("ALTER TABLE booking.suppliers DISABLE TRIGGER USER")
    await admin.execute("UPDATE booking.suppliers SET updated_at = '2026-12-01', writers = '{}'")
    await admin.execute("ALTER TABLE booking.suppliers ENABLE TRIGGER USER")
    before = await _rows(admin, ids)
    contracts = await admin.fetch("SELECT * FROM booking.supplier_contracts ORDER BY created_at, id")
    audits = await admin.fetchval("SELECT count(*) FROM booking.audit_logs")
    await _replay(admin)
    after = await _rows(admin, ids)
    code_of = {digits: after[i]["code"] for digits, i in ids.items()}
    assert code_of == {
        "900001": "TEST-900001",
        "900003": "TEST-900003",
        "900004": "SUP-000001",
        "900007": "SUP-000002",
        "900009": "TEST-900009",
        "900010": "SUP-000003",
        "900012": "SUP-000004",  # the mark counts at the start of the name only
    }
    assert {digits: after[i]["former_code"] for digits, i in ids.items()} == {d: f"SUP-{d}" for d in ids}
    moved = {"code", "former_code"}
    assert {i: {k: v for k, v in r.items() if k not in moved} for i, r in after.items()} == {
        i: {k: v for k, v in r.items() if k not in moved} for i, r in before.items()
    }
    assert await admin.fetch("SELECT * FROM booking.supplier_contracts ORDER BY created_at, id") == contracts
    assert await admin.fetchval("SELECT count(*) FROM booking.audit_logs") == audits
    assert await admin.fetchval("SELECT count(*) = count(DISTINCT code) FROM booking.suppliers")


async def _new(conn: asyncpg.Connection, name: str) -> str:
    return await conn.fetchval(
        "INSERT INTO booking.suppliers (company_name, categories, status, created_by, updated_by)"
        " VALUES ($1, '{dmc}', 'pending', $2, $2) RETURNING code",
        name,
        MAKER,
    )


async def test_the_next_codes(admin: asyncpg.Connection) -> None:
    ids = await _history(admin)
    await _replay(admin)
    assert await _new(admin, "Invented Elm Coaches") == "SUP-000005"
    assert await _new(admin, " Synthetic Fern Boats") == "TEST-900010"
    assert await _new(admin, "Invented Fir Ferries") == "SUP-000006"  # a test supplier takes no SUP- number
    # A rename moves no supplier from one series to the other.
    await admin.execute("UPDATE booking.suppliers SET company_name = 'ZZ renamed' WHERE id = $1::uuid", ids["900004"])
    assert (await _rows(admin, ids))[ids["900004"]]["code"] == "SUP-000001"


async def test_the_application_role_gets_codes_and_never_changes_one(migrated_booking_dsn: str) -> None:
    conn = await asyncpg.connect(migrated_booking_dsn)
    tx = conn.transaction()
    await tx.start()
    try:
        new = (
            "INSERT INTO booking.suppliers (company_name, categories, status) VALUES ($1, '{dmc}', 'pending')"
            " RETURNING code"
        )
        real, test = await conn.fetchval(new, "Invented Juniper Jeeps"), await conn.fetchval(new, "SYNTHETIC Juniper")
        assert re.fullmatch(r"SUP-\d{6}", real) and re.fullmatch(r"TEST-\d{6}", test)
        for change in ("code = 'SUP-777777'", "former_code = 'SUP-777777'"):
            with pytest.raises(asyncpg.CheckViolationError, match="code never changes"):
                async with conn.transaction():
                    await conn.execute(f"UPDATE booking.suppliers SET {change} WHERE code = $1", real)  # noqa: S608
    finally:
        await tx.rollback()
        await conn.close()


async def test_it_runs_once(admin: asyncpg.Connection) -> None:
    ids = await _history(admin)
    await _replay(admin)
    await _new(admin, "Invented Gorse Guides")
    await admin.execute("DELETE FROM booking.suppliers WHERE id = $1::uuid", ids["900007"])  # a gap made later
    first = await admin.fetch("SELECT id, code, former_code FROM booking.suppliers ORDER BY code")
    await _replay(admin)
    assert await admin.fetch("SELECT id, code, former_code FROM booking.suppliers ORDER BY code") == first
    assert await _new(admin, "Invented Hazel Hotels") == "SUP-000006"


async def test_an_empty_table_starts_both_series_at_one(admin: asyncpg.Connection) -> None:
    await admin.execute("UPDATE booking.suppliers SET code = 'OTHER-' || id::text")
    await _unregister(admin)
    await _replay(admin)
    assert [await _new(admin, "Invented Iris Inns"), await _new(admin, "ZZ Ivy")] == ["SUP-000001", "TEST-000001"]


async def test_a_sale_exception_keeps_its_supplier(admin: asyncpg.Connection) -> None:
    """SUP-900004 becomes SUP-000001 while the old SUP-000001 text may name another one: the key must follow."""
    await _history(admin)
    plans = [
        await admin.fetchval(
            "INSERT INTO booking.trip_plans (source_system, source_id) VALUES ('cis', $1) RETURNING id::text", key
        )
        for key in ("it-1489s-live", "it-1489s-revoked")
    ]
    keys = ["N1:night:2", "N3:supplier:SUP-900010", "N3:supplier:SUP-900001", "N3:supplier:SUP-123456"]
    ids = [
        await admin.fetchval(
            "INSERT INTO booking.trip_plan_operable_overrides (trip_plan_id, rules, findings, reason, expires_at,"
            " created_by) VALUES ($1::uuid, '{N1,N3}', $2::text[], 'An invented reason, long enough.',"
            " now() + interval '10 days', $3) RETURNING id::text",
            plan,
            keys,
            MAKER,
        )
        for plan in plans
    ]
    await admin.execute(
        "UPDATE booking.trip_plan_operable_overrides SET revoked_by = $2, revoked_at = now(), revoke_reason = 'done'"
        " WHERE id = $1::uuid",
        ids[1],
        OTHER,
    )
    await _replay(admin)
    findings = "SELECT findings FROM booking.trip_plan_operable_overrides WHERE id = $1::uuid"
    assert await admin.fetchval(findings, ids[0]) == [
        "N1:night:2",
        "N3:supplier:SUP-000003",
        "N3:supplier:TEST-900001",
        "N3:supplier:SUP-123456",
    ]
    assert await admin.fetchval(findings, ids[1]) == keys  # history


async def test_a_dmc_list_batch_from_before_is_undone(admin: asyncpg.Connection) -> None:
    ids = await _history(admin)
    batch = await admin.fetchval(
        "INSERT INTO booking.supplier_import_batches (file_sha256, counts, created_by)"
        " VALUES (repeat('a', 64), '{}'::jsonb, $1) RETURNING id::text",
        MAKER,
    )
    for seq, (digits, kind, old, new) in enumerate(
        (
            ("900007", "created", None, {"code": "SUP-900007"}),
            ("900010", "updated", {"website": None}, {"website": "https://dune.example.test"}),
        ),
        start=1,
    ):
        await admin.execute(
            "INSERT INTO booking.supplier_import_changes (batch_id, seq, supplier_id, sheet_row, kind, before, after)"
            " VALUES ($1::uuid, $2, $3::uuid, $4, $5, $6::jsonb, $7::jsonb)",
            batch,
            seq,
            ids[digits],
            seq + 1,
            kind,
            None if old is None else json.dumps(old),
            json.dumps(new),
        )
    # The batch and its suppliers a day ago, as on Dev when the file is applied.
    await admin.execute("ALTER TABLE booking.suppliers DISABLE TRIGGER USER")
    await admin.execute(
        "UPDATE booking.suppliers SET updated_at = now() - interval '1 day',"
        " website = CASE WHEN id = $1::uuid THEN 'https://dune.example.test' END",
        ids["900010"],
    )
    await admin.execute("ALTER TABLE booking.suppliers ENABLE TRIGGER USER")
    await admin.execute(
        "UPDATE booking.supplier_import_batches SET created_at = now() - interval '1 day' WHERE id = $1::uuid", batch
    )
    await _replay(admin)
    done = await list_batches.undo(admin, Staff(MAKER, None, "Maker", "admin", True, None), batch)
    assert done["undone_by"] == MAKER
    rows = await _rows(admin, ids)
    assert rows[ids["900007"]]["hidden_at"] is not None
    assert rows[ids["900010"]]["website"] is None
    assert (rows[ids["900007"]]["code"], rows[ids["900010"]]["code"]) == ("SUP-000002", "SUP-000003")


async def test_the_old_codes_can_come_back(admin: asyncpg.Connection) -> None:
    ids = await _history(admin)
    await _replay(admin)
    await admin.execute("UPDATE booking.suppliers SET code = 'MOVING-' || id::text WHERE former_code IS NOT NULL")
    await admin.execute("UPDATE booking.suppliers SET code = former_code WHERE former_code IS NOT NULL")
    assert {d: r["code"] for d, r in zip(ids, (await _ordered(admin, ids)), strict=True)} == {
        d: f"SUP-{d}" for d in ids
    }


async def _ordered(conn: asyncpg.Connection, ids: dict[str, str]) -> list[dict[str, Any]]:
    rows = await _rows(conn, ids)
    return [rows[i] for i in ids.values()]
