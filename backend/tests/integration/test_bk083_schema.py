"""AA-1359 (bk-083) on a real PostgreSQL, as role ``booking`` where the app writes: registration and re-run no-op,
grants, and the database rules of final quotes (business owner decision D4b = C: every final price applies at once):

- a final quote is ``applied``; its direction matches its two totals (higher, lower, unchanged); one per hold and
  provisional quote; append-only (no UPDATE, no DELETE for role ``booking``);
- the legal guard: a row made as the hold was placed (at_hold) holds at its final total and never gives a free cancel;
  a free cancel needs a rise after the hold above the policy value it was judged with;
- the outbox takes hold.final_quote with its hold, final quote and status, never without them;
- the policy parameter final_quote_free_cancel_increase_pct is seeded at 8 % (approved by a second person); the
  supplier request cancel reasons stay bk-081's.

All names are invented."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio

from tests.integration.conftest import apply_migrations

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

MIGRATION = Path(__file__).resolve().parents[3] / "migrations" / "083_final_quotes.sql"
TENANT = "e2000000-0000-4000-8000-000000001359"
CLIENT = "it1359schema"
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


async def _final(
    conn: asyncpg.Connection,
    env: dict[str, str],
    final: str,
    total: str,
    direction: str,
    status: str,
    guard: tuple[str, str, str | None, str | None, bool] = ("after_hold", "500", None, None, False),
):
    """One final quote row; ``guard`` = (stage, held_total, increase_pct, free_cancel_above_pct, free_cancel)."""
    stage, held, increase, above, free = guard
    return await conn.fetchval(
        "INSERT INTO booking.b2b_final_quotes (hold_id, partner_id, provisional_quote_id, final_quote_id, currency,"
        " provisional_total, final_total, direction, status, stage, held_total, increase_pct, free_cancel_above_pct,"
        " free_cancel, created_by)"
        " VALUES ($1::uuid, $2::uuid, $3::uuid, $4::uuid, 'USD', 500, $5::numeric, $6, $7, $8, $9::numeric,"
        " $10::numeric, $11::numeric, $12, 'it-1359') RETURNING id::text",
        env["hold"],
        env["partner"],
        env["q1"],
        final,
        total,
        direction,
        status,
        stage,
        held,
        increase,
        above,
        free,
    )


async def test_registered_once_and_rerun_is_a_no_op(admin: asyncpg.Connection) -> None:
    await admin.execute("SET ROLE bk_owner")
    try:
        await admin.execute(MIGRATION.read_text(encoding="utf-8"))
    finally:
        await admin.execute("RESET ROLE")
    assert await admin.fetchval("SELECT count(*) FROM shared.schema_versions WHERE version = 'bk-083'") == 1


async def test_contract_file_without_a_directive() -> None:
    text = MIGRATION.read_text(encoding="utf-8")
    assert text.startswith("-- Migration bk-083")
    assert "-- migrate:" not in text


async def test_free_cancel_policy_seeded_and_no_new_cancel_reason(admin: asyncpg.Connection) -> None:
    """The legal guard's threshold is a policy parameter (8 %, approved by a second person); no decline to cancel
    supplier requests for (D4b = C)."""
    rows = await admin.fetch(
        "SELECT p.param_key, p.value::text AS value, p.unit, a.actor <> p.created_by AS checked"
        " FROM booking.pricing_policy p"
        " JOIN booking.pricing_policy_events a ON a.policy_id = p.id AND a.event = 'approved'"
        " WHERE p.created_by = 'seed:bk-083'"
    )
    assert [(r["param_key"], r["value"], r["unit"], r["checked"]) for r in rows] == [
        ("final_quote_free_cancel_increase_pct", '"8"', "%", True)
    ]
    definition = await admin.fetchval(
        "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = 'supplier_requests_cancel_chk'"
    )
    assert "staff_withdrawn" in definition and "agency_declined" not in definition


async def test_grants_of_role_booking(admin: asyncpg.Connection) -> None:
    privs = (
        "SELECT array_agg(p ORDER BY p) FROM unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE','TRUNCATE']) p"
        " WHERE has_table_privilege('booking', 'booking.b2b_final_quotes', p)"
    )
    assert await admin.fetchval(privs) == ["INSERT", "SELECT"]
    assert await admin.fetchval("SELECT has_column_privilege('booking', 'booking.outbox', 'final_status', 'INSERT')")


async def test_rules_of_a_final_quote(admin: asyncpg.Connection, app_conn: asyncpg.Connection) -> None:
    env = await _setup(admin)
    for total, direction, status in (
        ("600", "lower", "applied"),  # a rise is higher
        ("400", "higher", "applied"),  # a drop is lower
        ("500", "lower", "applied"),  # the same total is unchanged
        ("600", "higher", "awaiting_acceptance"),  # applied is the only status (D4b = C)
    ):
        with pytest.raises(ERRORS):
            await _final(app_conn, env, env["q2"], total, direction, status)
    with pytest.raises(ERRORS):  # the final quote is another quote
        await _final(app_conn, env, env["q1"], "600", "higher", "applied")
    row = await _final(app_conn, env, env["q2"], "600", "higher", "applied")
    with pytest.raises(ERRORS):  # one row per hold and provisional quote
        await _final(app_conn, env, env["q3"], "400", "lower", "applied")
    with pytest.raises(asyncpg.InsufficientPrivilegeError):  # append-only
        await app_conn.execute("UPDATE booking.b2b_final_quotes SET final_total = 700 WHERE id = $1::uuid", row)
    with pytest.raises(asyncpg.InsufficientPrivilegeError):
        await app_conn.execute("DELETE FROM booking.b2b_final_quotes WHERE id = $1::uuid", row)


async def test_the_legal_guard_columns(admin: asyncpg.Connection, app_conn: asyncpg.Connection) -> None:
    env = await _setup(admin)
    refused = (
        ("before_hold", "600", None, None, False),  # an unknown stage
        ("at_hold", "500", None, None, False),  # at_hold holds at the final total
        ("at_hold", "600", None, "8", False),  # at_hold is never judged
        ("at_hold", "600", None, None, True),  # nor gives a free cancel
        ("after_hold", "500", "20", None, True),  # a free cancel names the value it was judged with
        ("after_hold", "500", "5", "8", True),  # a rise of 5 % is not above 8 %
        ("after_hold", "600", "0", "8", True),  # no rise over the held total
        ("after_hold", "500", "20", "120", False),  # the value is a percentage
        ("after_hold", "500", "20", "8.5", True),  # 8 is the legal maximum, never above it
    )
    for guard in refused:
        with pytest.raises(ERRORS):
            await _final(app_conn, env, env["q2"], "600", "higher", "applied", guard)
    row = await _final(app_conn, env, env["q2"], "600", "higher", "applied", ("after_hold", "500", "20", "8", True))
    stored = await app_conn.fetchrow(
        "SELECT stage, held_total, free_cancel FROM booking.b2b_final_quotes WHERE id = $1::uuid", row
    )
    assert (stored["stage"], str(stored["held_total"]), stored["free_cancel"]) == ("after_hold", "500.00", True)


async def test_the_outbox_takes_hold_final_quote_with_its_parts(
    admin: asyncpg.Connection, app_conn: asyncpg.Connection
) -> None:
    env = await _setup(admin)
    insert = (
        "INSERT INTO booking.outbox (stream, event_type, partner_id, hold_id, quote_id, final_status)"
        " VALUES ('b2b', 'hold.final_quote', $1::uuid, $2::uuid, $3::uuid, $4)"
    )
    await app_conn.execute(insert, env["partner"], env["hold"], env["q2"], "applied")
    refused = (
        (None, env["q2"], "applied"),
        (env["hold"], None, "applied"),
        (env["hold"], env["q2"], None),
        (env["hold"], env["q2"], "awaiting_acceptance"),
    )
    for hold, quote, status in refused:
        with pytest.raises(ERRORS):
            await app_conn.execute(insert, env["partner"], hold, quote, status)
    with pytest.raises(ERRORS):  # final_status belongs to hold.final_quote only
        await app_conn.execute(
            "INSERT INTO booking.outbox (stream, event_type, partner_id, hold_id, final_status)"
            " VALUES ('b2b', 'hold.expired', $1::uuid, $2::uuid, 'applied')",
            env["partner"],
            env["hold"],
        )
