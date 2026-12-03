"""AA-1357 (bk-081) on a real PostgreSQL, as role ``booking`` where the app writes: registration and re-run no-op, the
four policy seeds, grants, and the database rules of supplier requests:

- a request starts open with no reminder; one answer (confirmed needs the supplier's ref, confirmed at a new net the
  net too, declined a code); an answered request may be cancelled (not a declined one); nothing moves back; what was
  asked and the answer are fixed; a closed request is not reminded;
- one live request per (partner, proposal_ref, supplier, fingerprint);
- items are append-only for role booking and name one target;
- the line view: declined > waiting (latest open due) > price_changed > confirmed > not_requested;
- the outbox takes line.supplier_status with a state and the quote it belongs to (and a due time only while
  waiting), never without them.

All names are invented."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from datetime import date
from pathlib import Path

import asyncpg
import pytest
import pytest_asyncio

from tests.integration import ops

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

MIGRATION = Path(__file__).resolve().parents[3] / "migrations" / "081_supplier_requests.sql"
TENANT = "e2000000-0000-4000-8000-000000001357"
CLIENT = "it1357schema"
STAFF = "it-1357-staff"
SEEDED = (
    "SELECT p.param_key, p.version_no, p.value::text AS value, p.unit, p.effective_from, e.actor AS approved_by"
    " FROM booking.pricing_policy p"
    " JOIN booking.pricing_policy_events e ON e.policy_id = p.id AND e.event = 'approved'"
    " WHERE p.created_by = 'seed:bk-081' ORDER BY p.param_key"
)
ERRORS = (asyncpg.CheckViolationError, asyncpg.UniqueViolationError, asyncpg.InsufficientPrivilegeError)
FP = "a" * 64


async def _purge(admin: asyncpg.Connection) -> None:
    async with admin.transaction():
        await admin.execute("SET LOCAL ROLE bk_owner")
        await admin.execute(
            "DELETE FROM booking.outbox WHERE event_type = 'line.supplier_status' AND partner_id IN"
            " (SELECT id FROM booking.b2b_partners WHERE m2m_client_id = $1)",
            CLIENT,
        )
        await admin.execute(
            "DELETE FROM booking.supplier_request_items WHERE supplier_request_id IN (SELECT r.id FROM"
            " booking.supplier_requests r JOIN booking.b2b_partners p ON p.id = r.partner_id"
            " WHERE p.m2m_client_id = $1)",
            CLIENT,
        )
        await admin.execute(
            "DELETE FROM booking.supplier_requests WHERE partner_id IN"
            " (SELECT id FROM booking.b2b_partners WHERE m2m_client_id = $1)",
            CLIENT,
        )
        await admin.execute("DELETE FROM booking.b2b_quotes WHERE m2m_client_id = $1", CLIENT)
        await admin.execute("DELETE FROM booking.b2b_partners WHERE m2m_client_id = $1", CLIENT)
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


async def _partner(admin: asyncpg.Connection) -> str:
    found = await admin.fetchval("SELECT id::text FROM booking.b2b_partners WHERE m2m_client_id = $1", CLIENT)
    return found or await admin.fetchval(
        "INSERT INTO booking.b2b_partners (tenant_id, agency_name, m2m_client_id) VALUES ($1::uuid, 'Agency 1357', $2)"
        " RETURNING id::text",
        TENANT,
        CLIENT,
    )


async def _quote(admin: asyncpg.Connection, ref: str = "crm-line:it-1357") -> str:
    return await admin.fetchval(
        "INSERT INTO booking.b2b_quotes (partner_id, m2m_client_id, proposal_ref, proposal_version, currency,"
        " fx_rate_per_usd, fx_buffer_pct, fx_as_of, fx_source, pricing_rule_valid_from, margin_applied, card_fee_pct,"
        " rounding, priced_on, total_b2b_price, price_hash, valid_until)"
        " VALUES ($1::uuid, $2, $3, 1, 'USD', 1, 0, current_date, 'base', current_date, 0.2, 0, 'cent', current_date,"
        " 900, repeat('a', 64), now() + interval '7 days') RETURNING id::text",
        await _partner(admin),
        CLIENT,
        ref,
    )


async def _request(conn: asyncpg.Connection, partner: str, supplier: str, quote: str, fp: str = FP) -> str:
    return await conn.fetchval(
        "INSERT INTO booking.supplier_requests (partner_id, proposal_ref, supplier_id, fingerprint, first_quote_id,"
        " due_at, answer_hours, next_reminder_at, created_by)"
        " VALUES ($1::uuid, 'crm-line:it-1357', $2::uuid, $3, $4::uuid, now() + interval '24 hours', 24,"
        " now() + interval '12 hours', 'b2b:it') RETURNING id::text",
        partner,
        supplier,
        fp,
        quote,
    )


async def _item(conn: asyncpg.Connection, request: str, quote: str, sup: dict[str, str], *, line: int = 1) -> None:
    await conn.execute(
        "INSERT INTO booking.supplier_request_items (supplier_request_id, quote_id, line_no, line_ref, item_no,"
        " part_nos, hotel_room_type_id, service_date, nights, quantity, pax, rooms, net_amount, net_currency,"
        " description) VALUES ($1::uuid, $2::uuid, $3, $4, (SELECT count(*) + 1 FROM booking.supplier_request_items"
        " WHERE supplier_request_id = $1::uuid AND quote_id = $2::uuid), '{1,2}', $5::uuid, current_date + 30, 2, 1,"
        " 2, '[{\"occupancy\": \"double\", \"count\": 1}]', 120, 'USD', 'Delta Hotel · Deluxe · Double ×1, 2 nights')",
        request,
        quote,
        line,
        f"L{line}",
        sup["room"],
    )


async def test_registered_once_and_rerun_is_a_no_op(admin: asyncpg.Connection) -> None:
    before = [tuple(r) for r in await admin.fetch(SEEDED)]
    await admin.execute("SET ROLE bk_owner")
    try:
        await admin.execute(MIGRATION.read_text(encoding="utf-8"))
    finally:
        await admin.execute("RESET ROLE")
    assert [tuple(r) for r in await admin.fetch(SEEDED)] == before
    assert await admin.fetchval("SELECT count(*) FROM shared.schema_versions WHERE version = 'bk-081'") == 1


async def test_contract_file_without_a_directive() -> None:
    text = MIGRATION.read_text(encoding="utf-8")
    assert text.startswith("-- Migration bk-081")
    assert "-- migrate:" not in text


async def test_policy_seeded_and_approved_by_another_actor(admin: asyncpg.Connection) -> None:
    rows = await admin.fetch(SEEDED)
    got = {r["param_key"]: (json.loads(r["value"]), r["unit"], r["version_no"]) for r in rows}
    assert got == {
        "supplier_request_answer_hours": (24, "hours", 1),
        "supplier_request_first_reminder_hours": (12, "hours", 1),
        "supplier_request_max_reminders": (6, None, 1),
        "supplier_request_reminder_every_hours": (8, "hours", 1),
    }
    assert all(r["effective_from"] == date(2026, 1, 1) and r["approved_by"] != "seed:bk-081" for r in rows)


async def test_grants_of_role_booking(admin: asyncpg.Connection) -> None:
    def privs(table: str) -> str:
        return (
            "SELECT array_agg(p ORDER BY p) FROM unnest(ARRAY['SELECT','INSERT','UPDATE','DELETE','TRUNCATE']) p"
            f" WHERE has_table_privilege('booking', '{table}', p)"
        )

    assert await admin.fetchval(privs("booking.supplier_requests")) == ["INSERT", "SELECT", "UPDATE"]
    assert await admin.fetchval(privs("booking.supplier_request_items")) == ["INSERT", "SELECT"]
    assert await admin.fetchval(privs("booking.v_supplier_request_lines")) == ["SELECT"]
    for column in ("supplier_state", "supplier_due_at", "quote_id"):
        assert await admin.fetchval("SELECT has_column_privilege('booking', 'booking.outbox', $1, 'INSERT')", column)


async def test_life_of_a_request(admin: asyncpg.Connection, app_conn: asyncpg.Connection) -> None:
    sup = await ops.supply(admin, "Delta")
    partner, quote = await _partner(admin), await _quote(admin)
    with pytest.raises(ERRORS):  # starts open
        await app_conn.execute(
            "INSERT INTO booking.supplier_requests (partner_id, proposal_ref, supplier_id, fingerprint,"
            " first_quote_id, status, due_at, answer_hours, created_by) VALUES ($1::uuid, 'r', $2::uuid, $3,"
            " $4::uuid, 'confirmed', now() + interval '1 day', 24, 'x')",
            partner,
            sup["supplier"],
            FP,
            quote,
        )
    req = await _request(app_conn, partner, sup["supplier"], quote)
    assert (await app_conn.fetchval("SELECT code FROM booking.supplier_requests WHERE id = $1::uuid", req)).startswith(
        "SR-"
    )
    with pytest.raises(ERRORS):  # one live request per partner, ref, supplier and fingerprint
        await _request(app_conn, partner, sup["supplier"], quote)
    await app_conn.execute(  # a reminder
        "UPDATE booking.supplier_requests SET reminder_count = 1, last_reminded_at = now(),"
        " next_reminder_at = now() + interval '8 hours' WHERE id = $1::uuid",
        req,
    )
    with pytest.raises(ERRORS):  # what was asked is fixed
        await app_conn.execute(
            "UPDATE booking.supplier_requests SET due_at = due_at + interval '1 day' WHERE id = $1::uuid", req
        )
    with pytest.raises(ERRORS):  # confirm needs the supplier's ref
        await app_conn.execute(
            "UPDATE booking.supplier_requests SET status = 'confirmed', answered_at = now(), answered_by = $2,"
            " next_reminder_at = NULL WHERE id = $1::uuid",
            req,
            STAFF,
        )
    with pytest.raises(ERRORS):  # a new net needs the net
        await app_conn.execute(
            "UPDATE booking.supplier_requests SET status = 'confirmed_new_net', answered_at = now(), answered_by = $2,"
            " supplier_ref = 'R1', next_reminder_at = NULL WHERE id = $1::uuid",
            req,
            STAFF,
        )
    await app_conn.execute(
        "UPDATE booking.supplier_requests SET status = 'confirmed_new_net', answered_at = now(), answered_by = $2,"
        " supplier_ref = 'R1', new_net_amount = 130, new_net_currency = 'USD', next_reminder_at = NULL"
        " WHERE id = $1::uuid",
        req,
        STAFF,
    )
    with pytest.raises(ERRORS):  # the answer is fixed
        await app_conn.execute("UPDATE booking.supplier_requests SET supplier_ref = 'R2' WHERE id = $1::uuid", req)
    with pytest.raises(ERRORS):  # never back to open
        await app_conn.execute("UPDATE booking.supplier_requests SET status = 'open' WHERE id = $1::uuid", req)
    with pytest.raises(ERRORS):  # an answered request is not reminded
        await app_conn.execute(
            "UPDATE booking.supplier_requests SET reminder_count = 2, last_reminded_at = now() WHERE id = $1::uuid",
            req,
        )
    await app_conn.execute(  # superseded by a newer quote: cancelled, the answer kept
        "UPDATE booking.supplier_requests SET status = 'cancelled', cancelled_at = now(), cancelled_by = 'b2b:it',"
        " cancel_reason = 'superseded' WHERE id = $1::uuid",
        req,
    )
    again = await _request(app_conn, partner, sup["supplier"], quote)  # no live one any more: allowed
    with pytest.raises(ERRORS):  # a decline needs a code from the list
        await app_conn.execute(
            "UPDATE booking.supplier_requests SET status = 'declined', answered_at = now(), answered_by = $2,"
            " decline_code = 'minimum_not_met', next_reminder_at = NULL WHERE id = $1::uuid",
            again,
            STAFF,
        )
    await app_conn.execute(
        "UPDATE booking.supplier_requests SET status = 'declined', answered_at = now(), answered_by = $2,"
        " decline_code = 'sold_out', next_reminder_at = NULL WHERE id = $1::uuid",
        again,
        STAFF,
    )
    with pytest.raises(ERRORS):  # a declined request stays declined
        await app_conn.execute(
            "UPDATE booking.supplier_requests SET status = 'cancelled', cancelled_at = now(), cancelled_by = 'x',"
            " cancel_reason = 'staff_withdrawn' WHERE id = $1::uuid",
            again,
        )
    with pytest.raises(ERRORS):  # no delete
        await app_conn.execute("DELETE FROM booking.supplier_requests WHERE id = $1::uuid", again)


async def test_items_and_the_line_view(admin: asyncpg.Connection, app_conn: asyncpg.Connection) -> None:
    sup, other = await ops.supply(admin, "Delta"), await ops.supply(admin, "Echo")
    partner, quote = await _partner(admin), await _quote(admin)
    first = await _request(app_conn, partner, sup["supplier"], quote)
    second = await _request(app_conn, partner, other["supplier"], quote, fp="b" * 64)
    await _item(app_conn, first, quote, sup, line=1)
    await _item(app_conn, second, quote, other, line=1)
    await _item(app_conn, second, quote, other, line=2)
    with pytest.raises(ERRORS):  # one target
        await app_conn.execute(
            "INSERT INTO booking.supplier_request_items (supplier_request_id, quote_id, line_no, line_ref, item_no,"
            " hotel_room_type_id, service_id, service_date, nights, quantity, pax, description) VALUES ($1::uuid,"
            " $2::uuid, 1, 'L1', 9, $3::uuid, $4::uuid, current_date, 1, 1, 1, 'x')",
            first,
            quote,
            sup["room"],
            sup["service"],
        )
    with pytest.raises(ERRORS):  # append-only
        await app_conn.execute(
            "UPDATE booking.supplier_request_items SET nights = 3 WHERE supplier_request_id = $1::uuid", first
        )

    async def states() -> dict[str, str]:
        rows = await app_conn.fetch(
            "SELECT line_ref, supplier_state FROM booking.v_supplier_request_lines WHERE quote_id = $1::uuid", quote
        )
        return {r["line_ref"]: r["supplier_state"] for r in rows}

    assert await states() == {"L1": "waiting", "L2": "waiting"}
    due = await app_conn.fetchval(
        "SELECT due_at FROM booking.v_supplier_request_lines WHERE quote_id = $1::uuid AND line_ref = 'L1'", quote
    )
    latest = "SELECT max(due_at) FROM booking.supplier_requests WHERE id = ANY($1::uuid[])"
    assert due == await app_conn.fetchval(latest, [first, second])
    await app_conn.execute(
        "UPDATE booking.supplier_requests SET status = 'confirmed', answered_at = now(), answered_by = $2,"
        " supplier_ref = 'C1', next_reminder_at = NULL WHERE id = $1::uuid",
        first,
        STAFF,
    )
    assert await states() == {"L1": "waiting", "L2": "waiting"}  # the other supplier still owes line 1
    await app_conn.execute(
        "UPDATE booking.supplier_requests SET status = 'confirmed_new_net', answered_at = now(), answered_by = $2,"
        " supplier_ref = 'C2', new_net_amount = 99, new_net_currency = 'USD', next_reminder_at = NULL"
        " WHERE id = $1::uuid",
        second,
        STAFF,
    )
    assert await states() == {"L1": "price_changed", "L2": "price_changed"}
    for req in (first, second):
        await app_conn.execute(
            "UPDATE booking.supplier_requests SET status = 'cancelled', cancelled_at = now(), cancelled_by = 'x',"
            " cancel_reason = 'quote_expired' WHERE id = $1::uuid",
            req,
        )
    assert await states() == {"L1": "not_requested", "L2": "not_requested"}


async def test_outbox_supplier_status(admin: asyncpg.Connection, app_conn: asyncpg.Connection) -> None:
    partner = await _partner(admin)
    insert = (
        "INSERT INTO booking.outbox (stream, event_type, partner_id, line_ref, supplier_state, supplier_due_at,"
        " quote_id) VALUES ('b2b', 'line.supplier_status', $1::uuid, $2, $3, $4, coalesce($5, gen_random_uuid()))"
    )
    await app_conn.execute(insert, partner, "L1", "waiting", await app_conn.fetchval("SELECT now()"), None)
    await app_conn.execute(insert, partner, "L1", "confirmed", None, None)
    with pytest.raises(ERRORS):  # the quote is required
        await app_conn.execute(
            "INSERT INTO booking.outbox (stream, event_type, partner_id, line_ref, supplier_state)"
            " VALUES ('b2b', 'line.supplier_status', $1::uuid, 'L1', 'confirmed')",
            partner,
        )
    with pytest.raises(ERRORS):  # nor does a quote ride on another event
        await app_conn.execute(
            "INSERT INTO booking.outbox (stream, event_type, partner_id, departure_id, quote_id)"
            " VALUES ('b2b', 'departure.updated', $1::uuid, gen_random_uuid(), gen_random_uuid())",
            partner,
        )
    with pytest.raises(ERRORS):  # a state is required
        await app_conn.execute(insert, partner, "L1", None, None, None)
    with pytest.raises(ERRORS):  # a line is required
        await app_conn.execute(insert, partner, None, "waiting", None, None)
    with pytest.raises(ERRORS):  # a due time only while waiting
        await app_conn.execute(insert, partner, "L1", "declined", await app_conn.fetchval("SELECT now()"), None)
    with pytest.raises(ERRORS):  # a state never rides on another event
        await app_conn.execute(
            "INSERT INTO booking.outbox (stream, event_type, partner_id, departure_id, supplier_state)"
            " VALUES ('b2b', 'departure.updated', $1::uuid, gen_random_uuid(), 'waiting')",
            partner,
        )
    await app_conn.execute(  # the control: the same departure event without supplier columns is fine
        "INSERT INTO booking.outbox (stream, event_type, partner_id, departure_id)"
        " VALUES ('b2b', 'departure.updated', $1::uuid, gen_random_uuid())",
        partner,
    )
    with pytest.raises(ERRORS):  # nor a due time (no state: the CHECK must not pass on NULL)
        await app_conn.execute(
            "INSERT INTO booking.outbox (stream, event_type, partner_id, departure_id, supplier_due_at)"
            " VALUES ('b2b', 'departure.updated', $1::uuid, gen_random_uuid(), now())",
            partner,
        )
