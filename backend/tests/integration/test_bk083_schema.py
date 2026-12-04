"""AA-1359 (bk-083) on a real PostgreSQL, as role ``booking`` where the app writes: registration and re-run no-op, the
policy seed, grants, and the database rules of final quotes:

- a final quote starts applied or awaiting_acceptance; only awaiting_acceptance moves (to accepted or declined, once,
  with its time and actor); what it priced is fixed; a rise is ``higher``, anything else ``lower``; one waits per hold;
- the outbox takes hold.final_quote with its hold, final quote and status, never without them;
- a supplier request may be cancelled ``agency_declined``.

All names are invented."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from datetime import date
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio

from tests.integration.conftest import apply_migrations

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

MIGRATION = Path(__file__).resolve().parents[3] / "migrations" / "083_final_quotes.sql"
TENANT = "e2000000-0000-4000-8000-000000001359"
CLIENT = "it1359schema"
SEEDED = (
    "SELECT p.param_key, p.version_no, p.value::text AS value, p.unit, p.effective_from, e.actor AS approved_by"
    " FROM booking.pricing_policy p"
    " JOIN booking.pricing_policy_events e ON e.policy_id = p.id AND e.event = 'approved'"
    " WHERE p.created_by = 'seed:bk-083' ORDER BY p.param_key"
)
ERRORS = (asyncpg.CheckViolationError, asyncpg.UniqueViolationError, asyncpg.InsufficientPrivilegeError)


async def _purge(admin: asyncpg.Connection) -> None:
    async with admin.transaction():
        await admin.execute("SET LOCAL ROLE bk_owner")
        partners = "(SELECT id FROM booking.b2b_partners WHERE m2m_client_id = $1)"
        await admin.execute(f"DELETE FROM booking.outbox WHERE partner_id IN {partners}", CLIENT)
        await admin.execute(f"DELETE FROM booking.b2b_final_quotes WHERE partner_id IN {partners}", CLIENT)
        await admin.execute("DELETE FROM booking.b2b_holds WHERE m2m_client_id = $1", CLIENT)
        await admin.execute("DELETE FROM booking.b2b_quotes WHERE m2m_client_id = $1", CLIENT)
        await admin.execute("DELETE FROM booking.b2b_partners WHERE m2m_client_id = $1", CLIENT)


@pytest_asyncio.fixture
async def admin(migrated_admin_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    conn = await asyncpg.connect(migrated_admin_dsn)
    # bk-081 and bk-083: an older file's re-run (bk-022, bk-048) may have reset the outbox CHECKs
    await apply_migrations(conn, only=[81, 83])
    await _purge(conn)
    try:
        yield conn
    finally:
        await _purge(conn)
        await conn.close()


@pytest_asyncio.fixture
async def app_conn(admin: asyncpg.Connection, migrated_booking_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    conn = await asyncpg.connect(migrated_booking_dsn)
    try:
        yield conn
    finally:
        await conn.close()


async def _setup(admin: asyncpg.Connection) -> dict[str, str]:
    partner = await admin.fetchval(
        "INSERT INTO booking.b2b_partners (tenant_id, agency_name, m2m_client_id) VALUES ($1::uuid, 'Agency 1359', $2)"
        " RETURNING id::text",
        TENANT,
        CLIENT,
    )
    quotes = []
    for digest in ("a", "b", "c"):
        quotes.append(
            await admin.fetchval(
                "INSERT INTO booking.b2b_quotes (partner_id, m2m_client_id, proposal_ref, proposal_version, currency,"
                " fx_rate_per_usd, fx_buffer_pct, fx_as_of, fx_source, pricing_rule_valid_from, margin_applied,"
                " card_fee_pct, rounding, priced_on, total_b2b_price, price_hash, valid_until)"
                " VALUES ($1::uuid, $2, 'crm-line:it-1359', 1, 'USD', 1, 0, current_date, 'base', current_date, 0.2,"
                " 0, 'cent', current_date, 500, repeat($3, 64), now() + interval '7 days') RETURNING id::text",
                partner,
                CLIENT,
                digest,
            )
        )
    hold = await admin.fetchval(
        "INSERT INTO booking.b2b_holds (partner_id, m2m_client_id, quote_id, proposal_ref, proposal_version,"
        " idempotency_key, expires_at) VALUES ($1::uuid, $2, $3::uuid, 'crm-line:it-1359', 1, 'it-1359-hold',"
        " now() + interval '2 days') RETURNING id::text",
        partner,
        CLIENT,
        quotes[0],
    )
    return {"partner": partner, "q1": quotes[0], "q2": quotes[1], "q3": quotes[2], "hold": hold}


async def _final(conn: asyncpg.Connection, env: dict[str, str], final: str, total: str, direction: str, status: str):
    return await conn.fetchval(
        "INSERT INTO booking.b2b_final_quotes (hold_id, partner_id, provisional_quote_id, final_quote_id, currency,"
        " provisional_total, final_total, direction, accept_increase_pct, status, created_by)"
        " VALUES ($1::uuid, $2::uuid, $3::uuid, $4::uuid, 'USD', 500, $5::numeric, $6, 0, $7, 'it-1359')"
        " RETURNING id::text",
        env["hold"],
        env["partner"],
        env["q1"],
        final,
        total,
        direction,
        status,
    )


async def test_registered_once_and_rerun_is_a_no_op(admin: asyncpg.Connection) -> None:
    before = [tuple(r) for r in await admin.fetch(SEEDED)]
    await admin.execute("SET ROLE bk_owner")
    try:
        await admin.execute(MIGRATION.read_text(encoding="utf-8"))
    finally:
        await admin.execute("RESET ROLE")
    assert [tuple(r) for r in await admin.fetch(SEEDED)] == before
    assert await admin.fetchval("SELECT count(*) FROM shared.schema_versions WHERE version = 'bk-083'") == 1


async def test_contract_file_without_a_directive() -> None:
    text = MIGRATION.read_text(encoding="utf-8")
    assert text.startswith("-- Migration bk-083")
    assert "-- migrate:" not in text


async def test_policy_seeded_and_approved_by_another_actor(admin: asyncpg.Connection) -> None:
    rows = await admin.fetch(SEEDED)
    assert [(r["param_key"], json.loads(r["value"]), r["unit"], r["version_no"]) for r in rows] == [
        ("final_quote_accept_increase_pct", "0", "%", 1)
    ]
    assert rows[0]["effective_from"] == date(2026, 1, 1) and rows[0]["approved_by"] != "seed:bk-083"


async def test_grants_of_role_booking(admin: asyncpg.Connection) -> None:
    privs = (
        "SELECT array_agg(p ORDER BY p) FROM unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE','TRUNCATE']) p"
        " WHERE has_table_privilege('booking', 'booking.b2b_final_quotes', p)"
    )
    assert await admin.fetchval(privs) == ["INSERT", "SELECT", "UPDATE"]
    assert await admin.fetchval("SELECT has_column_privilege('booking', 'booking.outbox', 'final_status', 'INSERT')")


async def test_life_of_a_final_quote(admin: asyncpg.Connection, app_conn: asyncpg.Connection) -> None:
    env = await _setup(admin)
    for total, direction, status in (
        ("600", "lower", "applied"),  # a rise is higher
        ("400", "higher", "applied"),  # a drop is lower
        ("400", "lower", "accepted"),  # starts applied or awaiting
        ("400", "lower", "awaiting_acceptance"),  # only a rise waits
    ):
        with pytest.raises(ERRORS):
            await _final(app_conn, env, env["q2"], total, direction, status)
    with pytest.raises(ERRORS):  # the final quote is another quote
        await _final(app_conn, env, env["q1"], "600", "higher", "awaiting_acceptance")
    row = await _final(app_conn, env, env["q2"], "600", "higher", "awaiting_acceptance")
    with pytest.raises(ERRORS):  # one row per hold and provisional quote
        await _final(app_conn, env, env["q3"], "600", "higher", "awaiting_acceptance")
    with pytest.raises(ERRORS):  # what it priced is fixed
        await app_conn.execute("UPDATE booking.b2b_final_quotes SET final_total = 700 WHERE id = $1::uuid", row)
    with pytest.raises(ERRORS):  # a decision needs its time and actor
        await app_conn.execute("UPDATE booking.b2b_final_quotes SET status = 'accepted' WHERE id = $1::uuid", row)
    await app_conn.execute(
        "UPDATE booking.b2b_final_quotes SET status = 'accepted', decided_at = now(), decided_by = 'm2m:it'"
        " WHERE id = $1::uuid",
        row,
    )
    with pytest.raises(ERRORS):  # decided once
        await app_conn.execute(
            "UPDATE booking.b2b_final_quotes SET status = 'declined', decided_by = 'm2m:other' WHERE id = $1::uuid", row
        )
    with pytest.raises(asyncpg.InsufficientPrivilegeError):
        await app_conn.execute("DELETE FROM booking.b2b_final_quotes WHERE id = $1::uuid", row)


async def test_the_outbox_takes_hold_final_quote_with_its_parts(
    admin: asyncpg.Connection, app_conn: asyncpg.Connection
) -> None:
    env = await _setup(admin)
    insert = (
        "INSERT INTO booking.outbox (stream, event_type, partner_id, hold_id, quote_id, final_status)"
        " VALUES ('b2b', 'hold.final_quote', $1::uuid, $2::uuid, $3::uuid, $4)"
    )
    await app_conn.execute(insert, env["partner"], env["hold"], env["q2"], "awaiting_acceptance")
    for hold, quote, status in ((None, env["q2"], "applied"), (env["hold"], None, "applied"),
                                (env["hold"], env["q2"], None), (env["hold"], env["q2"], "maybe")):  # fmt: skip
        with pytest.raises(ERRORS):
            await app_conn.execute(insert, env["partner"], hold, quote, status)
    with pytest.raises(ERRORS):  # final_status belongs to hold.final_quote only
        await app_conn.execute(
            "INSERT INTO booking.outbox (stream, event_type, partner_id, hold_id, final_status)"
            " VALUES ('b2b', 'hold.expired', $1::uuid, $2::uuid, 'applied')",
            env["partner"],
            env["hold"],
        )


async def test_a_supplier_request_may_be_cancelled_agency_declined(admin: asyncpg.Connection) -> None:
    definition = await admin.fetchval(
        "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = 'supplier_requests_cancel_chk'"
    )
    assert "agency_declined" in definition and "staff_withdrawn" in definition
