"""AA-1383 (bk-085) on a real PostgreSQL, as role ``booking`` where the app writes: registration and re-run no-op, a
contract file, and the database rules it adds (owner meeting of 04/12/2026, decision D4a = A + C):

- a supplier request item may name a tour (``trip_plan_id``, a hand-priced tour asks its operating DMC); still exactly
  one target per item (a room type, a service or a tour), never two, never none;
- the policy parameter ``supplier_request_second_reminder_hours`` is seeded at 20 hours, approved by a second actor;
  bk-081's three other timings are unchanged (24 / 12 / 8).

All names are invented."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio

from tests.integration import ops

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

MIGRATION = Path(__file__).resolve().parents[3] / "migrations" / "085_supplier_request_tours.sql"
TENANT = "e2000000-0000-4000-8000-000000001383"
CLIENT = "it1383schema"
SOURCE_ID = "e1000000-0000-4000-8000-000000001383"
ERRORS = (asyncpg.CheckViolationError, asyncpg.UniqueViolationError, asyncpg.InsufficientPrivilegeError)


async def _purge(admin: asyncpg.Connection) -> None:
    async with admin.transaction():
        await admin.execute("SET LOCAL ROLE bk_owner")
        partners = "(SELECT id FROM booking.b2b_partners WHERE m2m_client_id = $1)"
        await admin.execute(
            "DELETE FROM booking.supplier_request_items WHERE supplier_request_id IN (SELECT id FROM"
            f" booking.supplier_requests WHERE partner_id IN {partners})",  # noqa: S608 — constant fragment
            CLIENT,
        )
        await admin.execute(f"DELETE FROM booking.supplier_requests WHERE partner_id IN {partners}", CLIENT)  # noqa: S608
        await admin.execute("DELETE FROM booking.b2b_quotes WHERE m2m_client_id = $1", CLIENT)
        await admin.execute("DELETE FROM booking.b2b_partners WHERE m2m_client_id = $1", CLIENT)
        await admin.execute("DELETE FROM booking.trip_plans WHERE source_id = $1", SOURCE_ID)
    await ops.purge_ops(admin)


@pytest_asyncio.fixture
async def admin(migrated_admin_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    conn = await asyncpg.connect(migrated_admin_dsn)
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


async def _setup(admin: asyncpg.Connection, app_conn: asyncpg.Connection) -> dict[str, str]:
    sup = await ops.supply(admin, "Kestrel")
    partner = await admin.fetchval(
        "INSERT INTO booking.b2b_partners (tenant_id, agency_name, m2m_client_id) VALUES ($1::uuid, 'Agency 1383', $2)"
        " RETURNING id::text",
        TENANT,
        CLIENT,
    )
    quote = await admin.fetchval(
        "INSERT INTO booking.b2b_quotes (partner_id, m2m_client_id, proposal_ref, proposal_version, currency,"
        " fx_rate_per_usd, fx_buffer_pct, fx_as_of, fx_source, pricing_rule_valid_from, margin_applied, card_fee_pct,"
        " rounding, priced_on, total_b2b_price, price_hash, valid_until)"
        " VALUES ($1::uuid, $2, 'crm-line:it-1383', 1, 'USD', 1, 0, current_date, 'base', current_date, 0.2, 0,"
        " 'cent', current_date, 900, repeat('a', 64), now() + interval '7 days') RETURNING id::text",
        partner,
        CLIENT,
    )
    plan = await admin.fetchval(
        "INSERT INTO booking.trip_plans (source_system, source_id, sellable, supplier_id) VALUES ('cis', $1, true,"
        " $2::uuid) RETURNING id::text",
        SOURCE_ID,
        sup["supplier"],
    )
    request = await app_conn.fetchval(
        "INSERT INTO booking.supplier_requests (partner_id, proposal_ref, supplier_id, fingerprint, first_quote_id,"
        " due_at, answer_hours, next_reminder_at, created_by)"
        " VALUES ($1::uuid, 'crm-line:it-1383', $2::uuid, repeat('c', 64), $3::uuid, now() + interval '24 hours', 24,"
        " now() + interval '12 hours', 'b2b:it') RETURNING id::text",
        partner,
        sup["supplier"],
        quote,
    )
    return {**sup, "partner": partner, "quote": quote, "plan": plan, "request": request}


async def _item(conn: asyncpg.Connection, env: dict[str, str], no: int, **target: str | None) -> None:
    await conn.execute(
        "INSERT INTO booking.supplier_request_items (supplier_request_id, quote_id, line_no, line_ref, item_no,"
        " hotel_room_type_id, service_id, trip_plan_id, service_date, nights, quantity, pax, description)"
        " VALUES ($1::uuid, $2::uuid, 1, 'L1', $3, $4::uuid, $5::uuid, $6::uuid, current_date + 30, 1, 1, 3,"
        " 'Invented Kestrel tour: from a date, 3 travellers')",
        env["request"],
        env["quote"],
        no,
        target.get("room"),
        target.get("service"),
        target.get("plan"),
    )


async def test_registered_once_and_rerun_is_a_no_op(admin: asyncpg.Connection) -> None:
    await admin.execute("SET ROLE bk_owner")
    try:
        await admin.execute(MIGRATION.read_text(encoding="utf-8"))
    finally:
        await admin.execute("RESET ROLE")
    assert await admin.fetchval("SELECT count(*) FROM shared.schema_versions WHERE version = 'bk-085'") == 1


async def test_contract_file_without_a_directive() -> None:
    text = MIGRATION.read_text(encoding="utf-8")
    assert text.startswith("-- Migration bk-085")
    assert "-- migrate:" not in text


async def test_second_reminder_seeded_and_the_other_timings_unchanged(admin: asyncpg.Connection) -> None:
    rows = await admin.fetch(
        "SELECT p.param_key, p.value::text AS value, p.unit, a.actor <> p.created_by AS checked"
        " FROM booking.pricing_policy p"
        " JOIN booking.pricing_policy_events a ON a.policy_id = p.id AND a.event = 'approved'"
        " WHERE p.version_no = 1 AND p.param_key LIKE 'supplier_request_%'"
        " AND p.param_key NOT LIKE 'supplier_request_link_%' ORDER BY p.param_key"  # bk-096 link keys: own test
    )
    assert [(r["param_key"], r["value"], r["unit"], r["checked"]) for r in rows] == [
        ("supplier_request_answer_hours", "24", "hours", True),
        ("supplier_request_first_reminder_hours", "12", "hours", True),
        ("supplier_request_max_reminders", "6", None, True),
        ("supplier_request_reminder_every_hours", "8", "hours", True),
        ("supplier_request_second_reminder_hours", "20", "hours", True),
    ]


async def test_an_item_names_exactly_one_target(admin: asyncpg.Connection, app_conn: asyncpg.Connection) -> None:
    env = await _setup(admin, app_conn)
    await _item(app_conn, env, 1, plan=env["plan"])  # a hand-priced tour asks its operating DMC
    await _item(app_conn, env, 2, service=env["service"])  # bk-081 targets still allowed
    await _item(app_conn, env, 3, room=env["room"])
    for no, target in ((4, {"plan": env["plan"], "service": env["service"]}), (5, {})):
        with pytest.raises(ERRORS):
            await _item(app_conn, env, no, **target)
    rows = await admin.fetch(
        "SELECT item_no, trip_plan_id::text AS plan FROM booking.supplier_request_items"
        " WHERE supplier_request_id = $1::uuid ORDER BY item_no",
        env["request"],
    )
    assert [(r["item_no"], r["plan"]) for r in rows] == [(1, env["plan"]), (2, None), (3, None)]
    state = await app_conn.fetchval(
        "SELECT supplier_state FROM booking.v_supplier_request_lines WHERE quote_id = $1::uuid", env["quote"]
    )
    assert state == "waiting"
