"""AA-1355 (bk-087, root ADR 0024 slice "DMC commercial rules") on a real PostgreSQL, as role ``booking`` where the app
writes: registration and re-run no-op, a contract file, and the database rules it adds:

- five nullable DMC rule columns on ``supplier_contract_terms`` with their bounds (answer hours and price hold 1-720,
  surcharge notice 0-365 days, surcharge free cancel above 0 to 100 %), written on a draft, fixed once the contract is
  published (the bk-060 guard);
- ``supplier_requests.terms_basis``: a JSON object or NULL, fixed after the insert (the replaced bk-081 guard), while
  the rest of the guard still works (an answer, a reminder count that never goes down);
- the two AA defaults seeded and approved by a second actor: ``b2b_auto_accept_full_confirm`` true and
  ``b2b_hold_after_price_change_hours`` 48.

All names are invented."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio

from tests.integration import ops

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

MIGRATION = Path(__file__).resolve().parents[3] / "migrations" / "087_dmc_commercial_rules.sql"
TENANT = "e2000000-0000-4000-8000-000000001087"
CLIENT = "itbk087schema"
MAKER, CHECKER = "it-bk087-maker", "it-bk087-checker"
ERRORS = (asyncpg.CheckViolationError, asyncpg.ObjectNotInPrerequisiteStateError)
BASIS = {"contract_id": None, "rules": {"request_answer_hours": {"value": 24, "source": "default"}}}


async def _purge(admin: asyncpg.Connection) -> None:
    suppliers = "SELECT id FROM booking.suppliers WHERE company_name LIKE 'it-682 Bk087%'"
    contracts = f"SELECT id FROM booking.supplier_contracts WHERE supplier_id IN ({suppliers})"  # noqa: S608
    partners = "(SELECT id FROM booking.b2b_partners WHERE m2m_client_id = $1)"
    async with admin.transaction():
        await admin.execute("SET LOCAL ROLE bk_owner")
        await admin.execute(
            "DELETE FROM booking.supplier_request_items WHERE supplier_request_id IN (SELECT id FROM"
            f" booking.supplier_requests WHERE partner_id IN {partners})",  # noqa: S608 — constant fragment
            CLIENT,
        )
        await admin.execute(f"DELETE FROM booking.supplier_requests WHERE partner_id IN {partners}", CLIENT)  # noqa: S608
        await admin.execute("DELETE FROM booking.b2b_quotes WHERE m2m_client_id = $1", CLIENT)
        await admin.execute("DELETE FROM booking.b2b_partners WHERE m2m_client_id = $1", CLIENT)
        # A published contract's terms are fixed (bk-060): the cleanup steps past that guard, in this transaction only.
        await admin.execute("ALTER TABLE booking.supplier_contract_terms DISABLE TRIGGER supplier_contract_terms_guard")
        await admin.execute(f"DELETE FROM booking.supplier_contract_terms WHERE supplier_contract_id IN ({contracts})")  # noqa: S608
        await admin.execute("ALTER TABLE booking.supplier_contract_terms ENABLE TRIGGER supplier_contract_terms_guard")
        await admin.execute(f"DELETE FROM booking.supplier_contracts WHERE supplier_id IN ({suppliers})")  # noqa: S608
    await ops.purge_ops(admin)


@pytest_asyncio.fixture
async def admin(migrated_admin_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    conn = await asyncpg.connect(migrated_admin_dsn)
    await _purge(conn)
    for staff_id, role in ((MAKER, "contracting"), (CHECKER, "admin")):
        await conn.execute(
            "INSERT INTO booking.staff_users (cis_user_id, role, active, name) VALUES ($1, $2, true, $1)"
            " ON CONFLICT (cis_user_id) DO NOTHING",
            staff_id,
            role,
        )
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


async def _contract(conn: asyncpg.Connection, supplier: str, title: str) -> str:
    return await conn.fetchval(
        "INSERT INTO booking.supplier_contracts (supplier_id, title, valid_from, currency, status, created_by)"
        " VALUES ($1::uuid, $2, DATE '2027-01-01', 'USD', 'draft', $3) RETURNING id::text",
        supplier,
        title,
        MAKER,
    )


async def _publish(conn: asyncpg.Connection, contract: str) -> None:
    await conn.execute(
        "UPDATE booking.supplier_contracts SET status = 'published', published_by = $2, published_at = now()"
        " WHERE id = $1::uuid",
        contract,
        CHECKER,
    )


async def _set_rules(conn: asyncpg.Connection, contract: str, **rules: object) -> None:
    cols = ", ".join(rules)
    marks = ", ".join(f"${i}" for i in range(3, len(rules) + 3))
    sets = ", ".join(f"{c} = EXCLUDED.{c}" for c in rules)
    await conn.execute(
        f"INSERT INTO booking.supplier_contract_terms (supplier_contract_id, created_by, {cols})"  # noqa: S608
        f" VALUES ($1::uuid, $2, {marks}) ON CONFLICT (supplier_contract_id) DO UPDATE SET {sets}",
        contract,
        MAKER,
        *rules.values(),
    )


async def _request(admin: asyncpg.Connection, app_conn: asyncpg.Connection, basis: object) -> str:
    sup = await ops.supply(admin, "Bk087 Heron")
    partner = await admin.fetchval(
        "INSERT INTO booking.b2b_partners (tenant_id, agency_name, m2m_client_id) VALUES ($1::uuid, 'Agency 1087', $2)"
        " RETURNING id::text",
        TENANT,
        CLIENT,
    )
    quote = await admin.fetchval(
        "INSERT INTO booking.b2b_quotes (partner_id, m2m_client_id, proposal_ref, proposal_version, currency,"
        " fx_rate_per_usd, fx_buffer_pct, fx_as_of, fx_source, pricing_rule_valid_from, margin_applied, card_fee_pct,"
        " rounding, priced_on, total_b2b_price, price_hash, valid_until)"
        " VALUES ($1::uuid, $2, 'crm-line:it-1087', 1, 'USD', 1, 0, current_date, 'base', current_date, 0.2, 0,"
        " 'cent', current_date, 900, repeat('a', 64), now() + interval '7 days') RETURNING id::text",
        partner,
        CLIENT,
    )
    return await app_conn.fetchval(
        "INSERT INTO booking.supplier_requests (partner_id, proposal_ref, supplier_id, fingerprint, first_quote_id,"
        " due_at, answer_hours, next_reminder_at, created_by, terms_basis)"
        " VALUES ($1::uuid, 'crm-line:it-1087', $2::uuid, repeat('c', 64), $3::uuid, now() + interval '24 hours', 24,"
        " now() + interval '12 hours', 'b2b:it', $4::jsonb) RETURNING id::text",
        partner,
        sup["supplier"],
        quote,
        None if basis is None else json.dumps(basis),
    )


async def test_registered_once_and_rerun_is_a_no_op(admin: asyncpg.Connection) -> None:
    before = await admin.fetchval("SELECT count(*) FROM pg_catalog.pg_constraint")
    await admin.execute("SET ROLE bk_owner")
    try:
        await admin.execute(MIGRATION.read_text(encoding="utf-8"))
    finally:
        await admin.execute("RESET ROLE")
    assert await admin.fetchval("SELECT count(*) FROM pg_catalog.pg_constraint") == before
    assert await admin.fetchval("SELECT count(*) FROM shared.schema_versions WHERE version = 'bk-087'") == 1


async def test_contract_file_without_a_directive() -> None:
    text = MIGRATION.read_text(encoding="utf-8")
    assert text.startswith("-- Migration bk-087")
    assert "-- migrate:" not in text


async def test_two_defaults_seeded_and_approved_by_a_second_actor(admin: asyncpg.Connection) -> None:
    rows = await admin.fetch(
        "SELECT p.param_key, p.value::text AS value, p.unit, a.actor <> p.created_by AS checked"
        " FROM booking.pricing_policy p"
        " JOIN booking.pricing_policy_events a ON a.policy_id = p.id AND a.event = 'approved'"
        " WHERE p.version_no = 1 AND p.created_by = 'seed:bk-087' ORDER BY p.param_key"
    )
    assert [(r["param_key"], r["value"], r["unit"], r["checked"]) for r in rows] == [
        ("b2b_auto_accept_full_confirm", "true", None, True),
        ("b2b_hold_after_price_change_hours", "48", "hours", True),
    ]


async def test_dmc_rules_bounds_on_a_draft(admin: asyncpg.Connection, app_conn: asyncpg.Connection) -> None:
    sup = await ops.supply(admin, "Bk087 Kestrel")
    contract = await _contract(admin, sup["supplier"], "Kestrel 2027")
    await _set_rules(
        app_conn,
        contract,
        request_answer_hours=48,
        auto_accept_full_confirm=False,
        price_hold_hours=72,
        surcharge_notice_days=14,
        surcharge_free_cancel_pct=10,
    )
    row = await admin.fetchrow(
        "SELECT request_answer_hours, auto_accept_full_confirm, price_hold_hours, surcharge_notice_days,"
        " surcharge_free_cancel_pct::text AS pct FROM booking.supplier_contract_terms"
        " WHERE supplier_contract_id = $1::uuid",
        contract,
    )
    assert tuple(row) == (48, False, 72, 14, "10.00")
    for bad in (
        {"request_answer_hours": 0},
        {"request_answer_hours": 721},
        {"price_hold_hours": 0},
        {"surcharge_notice_days": 366},
        {"surcharge_notice_days": -1},
        {"surcharge_free_cancel_pct": 0},
        {"surcharge_free_cancel_pct": 100.5},
    ):
        with pytest.raises(ERRORS):
            await _set_rules(app_conn, contract, **bad)
    await _set_rules(app_conn, contract, request_answer_hours=None, price_hold_hours=None)  # NULL = the AA default


async def test_published_contract_rules_are_fixed(admin: asyncpg.Connection, app_conn: asyncpg.Connection) -> None:
    sup = await ops.supply(admin, "Bk087 Plover")
    contract = await _contract(admin, sup["supplier"], "Plover 2027")
    await _set_rules(app_conn, contract, price_hold_hours=48)
    await _publish(admin, contract)
    with pytest.raises(ERRORS):
        await _set_rules(app_conn, contract, price_hold_hours=24)


async def test_terms_basis_is_an_object_and_fixed(admin: asyncpg.Connection, app_conn: asyncpg.Connection) -> None:
    with pytest.raises(asyncpg.CheckViolationError):
        await _request(admin, app_conn, ["not", "an", "object"])
    await _purge(admin)
    request = await _request(admin, app_conn, BASIS)
    stored = await admin.fetchval(
        "SELECT terms_basis::text FROM booking.supplier_requests WHERE id = $1::uuid", request
    )
    assert json.loads(stored) == BASIS
    with pytest.raises(asyncpg.CheckViolationError, match="what a supplier request asked is fixed"):
        await app_conn.execute(
            "UPDATE booking.supplier_requests SET terms_basis = '{}'::jsonb WHERE id = $1::uuid", request
        )
    # The rest of the bk-081 guard still holds: a reminder counts up, never down, and an answer never changes in place
    # (bk-087's guard, which this module's re-run restores: "fixed"; bk-096's, AA-1411: only as a later answer).
    await app_conn.execute(
        "UPDATE booking.supplier_requests SET reminder_count = 1, last_reminded_at = now() WHERE id = $1::uuid", request
    )
    with pytest.raises(asyncpg.CheckViolationError, match="never goes down"):
        await app_conn.execute(
            "UPDATE booking.supplier_requests SET reminder_count = 0, last_reminded_at = NULL WHERE id = $1::uuid",
            request,
        )
    await app_conn.execute(
        "UPDATE booking.supplier_requests SET status = 'declined', answered_at = now(), answered_by = 'it-staff',"
        " decline_code = 'sold_out', next_reminder_at = NULL WHERE id = $1::uuid",
        request,
    )
    fixed = "answer of a supplier request is fixed|later than the one it replaces"
    with pytest.raises(asyncpg.CheckViolationError, match=fixed):
        await app_conn.execute(
            "UPDATE booking.supplier_requests SET decline_code = 'other' WHERE id = $1::uuid", request
        )


async def test_a_request_without_a_basis_is_still_allowed(
    admin: asyncpg.Connection, app_conn: asyncpg.Connection
) -> None:
    request = await _request(admin, app_conn, None)
    stored = await admin.fetchval("SELECT terms_basis FROM booking.supplier_requests WHERE id = $1::uuid", request)
    assert stored is None
