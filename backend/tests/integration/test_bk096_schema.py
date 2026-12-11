"""AA-1411 (bk-096) on a real PostgreSQL, as role ``booking`` where the app writes: registration and re-run no-op, a
contract file, and the database rules it adds (all names invented):

- ``booking.supplier_request_links``: a 64-hex hash, one row per request and e-mail, one row per hash, an end after
  its start, the answer count and time together; role ``booking`` inserts and updates the token and use columns only,
  never deletes; the rows go with their request;
- ``supplier_requests.answer_price_hold_hours`` (1-720, only on a new net) and ``answer_note`` (1-500, never on an
  open request);
- the replaced guard: an answered request may be answered again with a later time (confirmed -> new net -> declined
  -> confirmed), never in place, never back to open; a cancelled request's answer stays fixed;
- the three link parameters seeded and approved by a second actor."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio

from tests.integration import ops

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

MIGRATION = Path(__file__).resolve().parents[3] / "migrations" / "096_supplier_request_links.sql"
TENANT = "e2000000-0000-4000-8000-000000001096"
CLIENT = "itbk096schema"
ERRORS = (asyncpg.CheckViolationError, asyncpg.UniqueViolationError)
HASH_A, HASH_B = "a" * 64, "b" * 64


async def run_migration(conn: asyncpg.Connection) -> None:
    """bk-096 again: another module's replay of bk-081 or bk-087 brings an older body of the guard back."""
    await conn.execute("SET ROLE bk_owner")
    try:
        await conn.execute(MIGRATION.read_text(encoding="utf-8"))
    finally:
        await conn.execute("RESET ROLE")


async def _purge(admin: asyncpg.Connection) -> None:
    partners = "(SELECT id FROM booking.b2b_partners WHERE m2m_client_id = $1)"
    async with admin.transaction():
        await admin.execute("SET LOCAL ROLE bk_owner")
        await admin.execute(f"DELETE FROM booking.supplier_requests WHERE partner_id IN {partners}", CLIENT)  # noqa: S608
        await admin.execute("DELETE FROM booking.b2b_quotes WHERE m2m_client_id = $1", CLIENT)
        await admin.execute("DELETE FROM booking.b2b_partners WHERE m2m_client_id = $1", CLIENT)
    await ops.purge_ops(admin)


@pytest_asyncio.fixture
async def admin(migrated_admin_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    conn = await asyncpg.connect(migrated_admin_dsn)
    await run_migration(conn)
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


async def _request(admin: asyncpg.Connection, app_conn: asyncpg.Connection, fingerprint: str = "c") -> str:
    sup = await ops.supply(admin, f"Bk096 Egret {fingerprint}")
    partner = await admin.fetchval(
        "INSERT INTO booking.b2b_partners (tenant_id, agency_name, m2m_client_id) VALUES ($1::uuid, 'Agency 1096', $2)"
        " RETURNING id::text",
        TENANT,
        CLIENT,
    )
    quote = await admin.fetchval(
        "INSERT INTO booking.b2b_quotes (partner_id, m2m_client_id, proposal_ref, proposal_version, currency,"
        " fx_rate_per_usd, fx_buffer_pct, fx_as_of, fx_source, pricing_rule_valid_from, margin_applied, card_fee_pct,"
        " rounding, priced_on, total_b2b_price, price_hash, valid_until)"
        " VALUES ($1::uuid, $2, 'crm-line:it-1096', 1, 'USD', 1, 0, current_date, 'base', current_date, 0.2, 0,"
        " 'cent', current_date, 900, repeat($3, 64), now() + interval '7 days') RETURNING id::text",
        partner,
        CLIENT,
        fingerprint,
    )
    return await app_conn.fetchval(
        "INSERT INTO booking.supplier_requests (partner_id, proposal_ref, supplier_id, fingerprint, first_quote_id,"
        " due_at, answer_hours, next_reminder_at, created_by)"
        " VALUES ($1::uuid, 'crm-line:it-1096', $2::uuid, repeat($4, 64), $3::uuid, now() + interval '24 hours', 24,"
        " now() + interval '12 hours', 'b2b:it') RETURNING id::text",
        partner,
        sup["supplier"],
        quote,
        fingerprint,
    )


async def _answer(conn: asyncpg.Connection, request: str, status: str, **extra: object) -> None:
    values = {"supplier_ref": None, "new_net_amount": None, "new_net_currency": None, "decline_code": None,
              "answer_price_hold_hours": None, "answer_note": None, **extra}  # fmt: skip
    await conn.execute(
        "UPDATE booking.supplier_requests SET status = $2, answered_at = clock_timestamp(),"
        " answered_by = 'supplier:link', supplier_ref = $3, new_net_amount = $4, new_net_currency = $5,"
        " decline_code = $6, answer_price_hold_hours = $7, answer_note = $8, next_reminder_at = NULL"
        " WHERE id = $1::uuid",
        request,
        status,
        *values.values(),
    )


async def test_registered_once_and_rerun_is_a_no_op(admin: asyncpg.Connection) -> None:
    before = await admin.fetchval("SELECT count(*) FROM pg_catalog.pg_constraint")
    await run_migration(admin)
    assert await admin.fetchval("SELECT count(*) FROM pg_catalog.pg_constraint") == before
    assert await admin.fetchval("SELECT count(*) FROM shared.schema_versions WHERE version = 'bk-096'") == 1


async def test_contract_file_without_a_directive() -> None:
    text = MIGRATION.read_text(encoding="utf-8")
    assert text.startswith("-- Migration bk-096")
    assert "-- migrate:" not in text


async def test_three_parameters_seeded_and_approved_by_a_second_actor(admin: asyncpg.Connection) -> None:
    rows = await admin.fetch(
        "SELECT p.param_key, p.value::text AS value, p.unit, a.actor <> p.created_by AS checked"
        " FROM booking.pricing_policy p"
        " JOIN booking.pricing_policy_events a ON a.policy_id = p.id AND a.event = 'approved'"
        " WHERE p.version_no = 1 AND p.created_by = 'seed:bk-096' ORDER BY p.param_key"
    )
    assert [(r["param_key"], r["value"], r["unit"], r["checked"]) for r in rows] == [
        ("supplier_request_link_answers", "true", None, True),
        ("supplier_request_link_per_minute", "20", None, True),
        ("supplier_request_link_valid_days", "14", "days", True),
    ]


async def test_link_rows_and_grants(admin: asyncpg.Connection, app_conn: asyncpg.Connection) -> None:
    request = await _request(admin, app_conn)
    insert = (
        "INSERT INTO booking.supplier_request_links (supplier_request_id, mail_no, token_hash, expires_at)"
        " VALUES ($1::uuid, $2, $3, now() + $4::text::interval) RETURNING id::text"
    )
    link = await app_conn.fetchval(insert, request, 0, HASH_A, "14 days")
    for mail_no, digest, ends in ((0, HASH_B, "1 day"), (1, HASH_A, "1 day"), (1, "XYZ", "1 day"),
                                  (101, HASH_B, "1 day"), (1, HASH_B, "-1 day")):  # fmt: skip
        with pytest.raises(ERRORS):
            await app_conn.fetchval(insert, request, mail_no, digest, ends)
    # A mail job retried before the e-mail left replaces its own row's hash; the use columns move together.
    await app_conn.execute(
        "UPDATE booking.supplier_request_links SET token_hash = $2, created_at = now(),"
        " expires_at = now() + interval '14 days', opened_at = now() WHERE id = $1::uuid",
        link,
        HASH_B,
    )
    with pytest.raises(asyncpg.CheckViolationError):
        await app_conn.execute("UPDATE booking.supplier_request_links SET answer_count = 1 WHERE id = $1::uuid", link)
    await app_conn.execute(
        "UPDATE booking.supplier_request_links SET answer_count = 1, answered_at = now() WHERE id = $1::uuid", link
    )
    with pytest.raises(asyncpg.InsufficientPrivilegeError):
        await app_conn.execute(
            "UPDATE booking.supplier_request_links SET supplier_request_id = $2::uuid WHERE id = $1::uuid",
            link,
            request,
        )
    with pytest.raises(asyncpg.InsufficientPrivilegeError):
        await app_conn.execute("DELETE FROM booking.supplier_request_links WHERE id = $1::uuid", link)
    # The rows go with their request (the owner's purge, never the app).
    async with admin.transaction():
        await admin.execute("SET LOCAL ROLE bk_owner")
        await admin.execute("DELETE FROM booking.supplier_requests WHERE id = $1::uuid", request)
    assert await admin.fetchval("SELECT count(*) FROM booking.supplier_request_links WHERE id = $1::uuid", link) == 0


async def test_an_answer_changes_only_as_a_later_answer(
    admin: asyncpg.Connection, app_conn: asyncpg.Connection
) -> None:
    request = await _request(admin, app_conn)
    with pytest.raises(asyncpg.CheckViolationError):  # no note on an open request
        await app_conn.execute(
            "UPDATE booking.supplier_requests SET answer_note = 'early' WHERE id = $1::uuid", request
        )
    await _answer(app_conn, request, "confirmed", supplier_ref="EG-1", answer_note="All set")
    with pytest.raises(asyncpg.CheckViolationError):  # hold hours only with a new net
        await _answer(app_conn, request, "confirmed", supplier_ref="EG-1", answer_price_hold_hours=48)
    await _answer(app_conn, request, "confirmed_new_net", supplier_ref="EG-1", new_net_amount=812,
                  new_net_currency="USD", answer_price_hold_hours=48)  # fmt: skip
    for hours in (0, 721):
        with pytest.raises(asyncpg.CheckViolationError):
            await _answer(app_conn, request, "confirmed_new_net", supplier_ref="EG-1", new_net_amount=812,
                          new_net_currency="USD", answer_price_hold_hours=hours)  # fmt: skip
    await _answer(app_conn, request, "declined", decline_code="sold_out")
    await _answer(app_conn, request, "confirmed", supplier_ref="EG-2")
    row = await admin.fetchrow(
        "SELECT status, supplier_ref, new_net_amount, decline_code, answer_price_hold_hours, answer_note"
        " FROM booking.supplier_requests WHERE id = $1::uuid",
        request,
    )
    assert tuple(row) == ("confirmed", "EG-2", None, None, None, None)
    with pytest.raises(asyncpg.CheckViolationError, match="later than the one it replaces"):
        await app_conn.execute(
            "UPDATE booking.supplier_requests SET supplier_ref = 'EG-3' WHERE id = $1::uuid", request
        )
    with pytest.raises(asyncpg.CheckViolationError, match="cannot move from confirmed to open"):
        await app_conn.execute(
            "UPDATE booking.supplier_requests SET status = 'open', answered_at = NULL, answered_by = NULL,"
            " supplier_ref = NULL WHERE id = $1::uuid",
            request,
        )


async def test_a_cancelled_answer_stays_fixed(admin: asyncpg.Connection, app_conn: asyncpg.Connection) -> None:
    request = await _request(admin, app_conn, "d")
    await _answer(app_conn, request, "confirmed", supplier_ref="EG-9")
    await app_conn.execute(
        "UPDATE booking.supplier_requests SET status = 'cancelled', cancelled_at = now(), cancelled_by = 'it',"
        " cancel_reason = 'staff_withdrawn' WHERE id = $1::uuid",
        request,
    )
    with pytest.raises(asyncpg.CheckViolationError, match="cannot move from cancelled to confirmed"):
        await _answer(app_conn, request, "confirmed", supplier_ref="EG-10")
    with pytest.raises(asyncpg.CheckViolationError, match="answer of a supplier request is fixed"):
        await app_conn.execute(
            "UPDATE booking.supplier_requests SET supplier_ref = 'EG-11', answered_at = clock_timestamp()"
            " WHERE id = $1::uuid",
            request,
        )
