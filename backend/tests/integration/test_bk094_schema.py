"""AA-1363 (bk-094) on a real PostgreSQL: registration and re-run no-op, the two policy seeds, and the database rules
of the pre-travel gates, written the way the services write them (all names invented):

- ``booking.v_trip_case_supply_blockers`` names an agency line still on the desk (``desk_open``), a confirmed tour
  line with no components and no confirmed booking of its itinerary item (``tour_no_parts``), a waiting supplier
  booking and an approved item with no live booking;
- the supply state stays ``confirming`` while one of the two line kinds is open (its columns unchanged);
- the trip case guard refuses ``pre_departure`` and ``on_trip`` while the supply is not ready and names what blocks;
- the reconfirmation of a supplier booking: never on insert, only on a confirmed booking after its confirmation,
  never cleared by hand, cleared by a re-request."""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator
from datetime import date
from pathlib import Path
from typing import Any

import asyncpg
import pytest
import pytest_asyncio

from tests.integration import ops

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

MIGRATION = Path(__file__).resolve().parents[3] / "migrations" / "094_pretravel_gates.sql"
CLIENT = "it1363client"
TENANT = "e2000000-0000-4000-8000-000000001363"
SOURCE = "e1000000-0000-4000-8000-000000001363"
STAFF = "it-1363-ops"
SEEDED = (
    "SELECT p.param_key, p.version_no, p.value::text AS value, p.unit, p.effective_from, e.actor AS approved_by"
    " FROM booking.pricing_policy p"
    " JOIN booking.pricing_policy_events e ON e.policy_id = p.id AND e.event = 'approved'"
    " WHERE p.created_by = 'seed:bk-094' ORDER BY p.param_key"
)


async def _purge(admin: asyncpg.Connection) -> None:
    async with admin.transaction():
        await admin.execute("SET LOCAL ROLE bk_owner")
        await admin.execute(
            "DELETE FROM booking.b2b_hold_lines WHERE hold_id IN"
            " (SELECT h.id FROM booking.b2b_holds h WHERE h.m2m_client_id = $1)",
            CLIENT,
        )
        await admin.execute("DELETE FROM booking.b2b_holds WHERE m2m_client_id = $1", CLIENT)
        await admin.execute(
            "DELETE FROM booking.b2b_quote_lines WHERE quote_id IN"
            " (SELECT q.id FROM booking.b2b_quotes q WHERE q.m2m_client_id = $1)",
            CLIENT,
        )
        await admin.execute("DELETE FROM booking.b2b_quotes WHERE m2m_client_id = $1", CLIENT)
        await admin.execute("DELETE FROM booking.trip_plans WHERE source_id = $1", SOURCE)
        await admin.execute("DELETE FROM booking.b2b_partners WHERE m2m_client_id = $1", CLIENT)
    await ops.purge_ops(admin)


@pytest_asyncio.fixture
async def admin(migrated_admin_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    conn = await asyncpg.connect(migrated_admin_dsn)
    await _purge(conn)
    await ops.staff(conn, (STAFF, "contracting"))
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


async def _sold(admin: asyncpg.Connection, sup: dict[str, str], *, start: date) -> dict[str, Any]:
    """A confirmed B2B case: line 1 a tour with no components (confirmed), line 2 a room held on request (still on the
    desk); the approved version has one item per line (the tour's item names no room or service)."""
    plan = await admin.fetchval(
        "INSERT INTO booking.trip_plans (source_system, source_id, sellable) VALUES ('cis', $1, true)"
        " RETURNING id::text",
        SOURCE,
    )
    partner = await admin.fetchval(
        "INSERT INTO booking.b2b_partners (tenant_id, agency_name, m2m_client_id) VALUES ($1::uuid, 'Agency 1363', $2)"
        " RETURNING id::text",
        TENANT,
        CLIENT,
    )
    quote = await admin.fetchval(
        "INSERT INTO booking.b2b_quotes (partner_id, m2m_client_id, proposal_ref, proposal_version, currency,"
        " fx_rate_per_usd, fx_buffer_pct, fx_as_of, fx_source, pricing_rule_valid_from, margin_applied, card_fee_pct,"
        " rounding, priced_on, total_b2b_price, price_hash, valid_until)"
        " VALUES ($1::uuid, $2, 'P-1363', 1, 'USD', 1, 0, current_date, 'base', current_date, 0.2, 0, 'cent',"
        " current_date, 900, repeat('a', 64), now() + interval '7 days') RETURNING id::text",
        partner,
        CLIENT,
    )
    for no, ref, kind, component, unit in (
        (1, "tour", "trip_plan", f"tp:{plan}", "per_line"),
        (2, "room", "hotel_room", f"rt:{sup['room']}", "per_room_night"),
    ):
        await admin.execute(
            "INSERT INTO booking.b2b_quote_lines (quote_id, line_no, line_ref, component_id, component_kind,"
            " service_date, pax_adult, pax_child, pax_infant, rooms, unit, availability, b2b_price, net_cost_usd,"
            " supplier_rate_ids, agency_discount_pct)"
            " VALUES ($1::uuid, $2, $3, $4, $5, $6, 2, 0, 0, '[]', $7, 'available', 450, 300,"
            " ARRAY[gen_random_uuid()], 0)",
            quote,
            no,
            ref,
            component,
            kind,
            start,
            unit,
        )
    case = await ops.b2b_case(admin, tag="1363", start=start)
    version = await admin.fetchval(
        "INSERT INTO booking.trip_case_versions (trip_case_id, version_number, total_price, currency)"
        " VALUES ($1::uuid, 1, 900, 'USD') RETURNING id::text",
        case["id"],
    )
    tour_item = await admin.fetchval(
        "INSERT INTO booking.trip_case_version_itinerary (trip_case_version_id, position, title, day_from, day_to)"
        " VALUES ($1::uuid, 1, 'Invented river tour', 1, 2) RETURNING id::text",
        version,
    )
    await admin.execute(
        "INSERT INTO booking.trip_case_version_itinerary (trip_case_version_id, position, title, day_from, day_to,"
        " hotel_room_type_id) VALUES ($1::uuid, 2, 'Invented lodge night', 1, 2, $2::uuid)",
        version,
        sup["room"],
    )
    await admin.execute(
        "UPDATE booking.trip_case_versions SET is_approved = true, approved_at = now() WHERE id = $1::uuid", version
    )
    hold = await admin.fetchval(
        "INSERT INTO booking.b2b_holds (partner_id, m2m_client_id, quote_id, proposal_ref, proposal_version,"
        " idempotency_key, status, expires_at) VALUES ($1::uuid, $2, $3::uuid, 'P-1363', 1, $4, 'active',"
        " now() + interval '1 day') RETURNING id::text",
        partner,
        CLIENT,
        quote,
        f"it-1363-{uuid.uuid4().hex[:8]}",
    )
    for no, ref, held in ((1, "tour", "available"), (2, "room", "on_request")):
        await admin.execute(
            "INSERT INTO booking.b2b_hold_lines (hold_id, line_no, line_ref, seats, held_as, status)"
            " VALUES ($1::uuid, $2, $3, 2, $4, $4)",
            hold,
            no,
            ref,
            held,
        )
    await admin.execute(
        "UPDATE booking.b2b_holds SET status = 'confirmed', confirmed_at = now(), trip_case_id = $2::uuid"
        " WHERE id = $1::uuid",
        hold,
        case["id"],
    )
    await admin.execute(
        "UPDATE booking.b2b_hold_lines SET status = 'confirmed' WHERE hold_id = $1::uuid AND held_as = 'available'",
        hold,
    )
    return {"case": case["id"], "code": case["code"], "hold": hold, "tour_item": tour_item}


async def _blockers(conn: asyncpg.Connection, case_id: str) -> set[tuple[str, str]]:
    rows = await conn.fetch(
        "SELECT kind, ref FROM booking.v_trip_case_supply_blockers WHERE trip_case_id = $1::uuid", case_id
    )
    return {(r["kind"], r["ref"]) for r in rows}


async def _state(conn: asyncpg.Connection, case_id: str) -> str:
    return await conn.fetchval(
        "SELECT state FROM booking.v_trip_case_supply_state WHERE trip_case_id = $1::uuid", case_id
    )


async def _move(conn: asyncpg.Connection, case_id: str, target: str) -> None:
    async with conn.transaction():
        await conn.execute(
            "SELECT set_config('booking.actor', '', true), set_config('booking.status_note', 'it', true)"
        )
        await conn.execute("UPDATE booking.trip_cases SET status = $2 WHERE id = $1::uuid", case_id, target)


async def _booking(conn: asyncpg.Connection, case_id: str, item: str, sup: dict[str, str]) -> str:
    return await conn.fetchval(
        "INSERT INTO booking.supplier_bookings (trip_case_id, version_item_id, supplier_id, item_description,"
        " created_by) VALUES ($1::uuid, $2::uuid, $3::uuid, 'Invented whole tour', $4) RETURNING id::text",
        case_id,
        item,
        sup["supplier"],
        STAFF,
    )


async def _confirm(conn: asyncpg.Connection, booking: str) -> None:
    await conn.execute(
        "UPDATE booking.supplier_bookings SET status = 'requested', requested_at = now() WHERE id = $1::uuid", booking
    )
    await conn.execute(
        "UPDATE booking.supplier_bookings SET status = 'confirmed', confirmation_ref = 'R1', confirmed_at = now()"
        " WHERE id = $1::uuid",
        booking,
    )


# ── Registration and seed ───────────────────────────────────────────────────────────────────────────────────────


async def test_registered_once_and_rerun_is_a_no_op(admin: asyncpg.Connection) -> None:
    before = [tuple(r) for r in await admin.fetch(SEEDED)]
    await admin.execute("SET ROLE bk_owner")
    try:
        await admin.execute(MIGRATION.read_text(encoding="utf-8"))
    finally:
        await admin.execute("RESET ROLE")
    assert [tuple(r) for r in await admin.fetch(SEEDED)] == before
    assert await admin.fetchval("SELECT count(*) FROM shared.schema_versions WHERE version = 'bk-094'") == 1


async def test_contract_file_without_a_directive() -> None:
    text = MIGRATION.read_text(encoding="utf-8")
    assert text.startswith("-- Migration bk-094")
    assert "-- migrate:" not in text


async def test_the_two_day_counts_are_seeded_and_approved_by_another_actor(admin: asyncpg.Connection) -> None:
    rows = await admin.fetch(SEEDED)
    got = {r["param_key"]: (json.loads(r["value"]), r["unit"], r["version_no"]) for r in rows}
    assert got == {"open_lines_alert_days": (14, "days", 1), "supplier_reconfirm_days": (7, "days", 1)}
    assert all(r["effective_from"] == date(2026, 1, 1) for r in rows)
    assert all(r["approved_by"] != "seed:bk-094" for r in rows)


async def test_the_app_reads_the_new_view_and_writes_the_new_columns(admin: asyncpg.Connection) -> None:
    assert await admin.fetchval(
        "SELECT has_table_privilege('booking', 'booking.v_trip_case_supply_blockers', 'SELECT')"
    )
    assert not await admin.fetchval(
        "SELECT has_table_privilege('booking', 'booking.v_trip_case_supply_blockers', 'INSERT')"
    )
    for column in ("reconfirmed_at", "reconfirmed_by"):
        assert await admin.fetchval(
            "SELECT has_column_privilege('booking', 'booking.supplier_bookings', $1, 'UPDATE')", column
        )


# ── Open lines and the travel gates ─────────────────────────────────────────────────────────────────────────────


async def test_open_lines_block_pre_departure_and_are_named(
    admin: asyncpg.Connection, app_conn: asyncpg.Connection
) -> None:
    sup = await ops.supply(admin, "Kappa")
    sold = await _sold(admin, sup, start=ops.START)
    assert await _blockers(app_conn, sold["case"]) >= {("desk_open", "room"), ("tour_no_parts", "tour")}
    assert ("item_not_booked", "2") in await _blockers(app_conn, sold["case"])
    assert await _state(app_conn, sold["case"]) == "confirming"
    with pytest.raises(asyncpg.CheckViolationError) as refused:
        await _move(app_conn, sold["case"], "pre_departure")
    assert "desk_open room" in str(refused.value) and "tour_no_parts tour" in str(refused.value)

    # The desk accepts the room line; the tour's DMC confirms its whole-tour booking of the tour's item.
    await admin.execute(
        "UPDATE booking.b2b_hold_lines SET status = 'confirmed', answered_at = now() WHERE hold_id = $1::uuid"
        " AND line_no = 2",
        sold["hold"],
    )
    booking = await _booking(app_conn, sold["case"], sold["tour_item"], sup)
    assert ("booking_waiting", await app_conn.fetchval(
        "SELECT code FROM booking.supplier_bookings WHERE id = $1::uuid", booking
    )) in await _blockers(app_conn, sold["case"])  # fmt: skip
    assert ("tour_no_parts", "tour") in await _blockers(app_conn, sold["case"])  # a waiting booking is not enough
    await _confirm(app_conn, booking)
    assert await _blockers(app_conn, sold["case"]) == set()
    assert await _state(app_conn, sold["case"]) == "booked"
    await _move(app_conn, sold["case"], "pre_departure")
    assert await app_conn.fetchval("SELECT status FROM booking.trip_cases WHERE id = $1::uuid", sold["case"]) == (
        "pre_departure"
    )


async def test_on_trip_re_checks_the_supply(admin: asyncpg.Connection, app_conn: asyncpg.Connection) -> None:
    sup = await ops.supply(admin, "Lambda")
    today = await admin.fetchval("SELECT current_date")
    sold = await _sold(admin, sup, start=today)
    await admin.execute(
        "UPDATE booking.b2b_hold_lines SET status = 'confirmed', answered_at = now() WHERE hold_id = $1::uuid",
        sold["hold"],
    )
    booking = await _booking(app_conn, sold["case"], sold["tour_item"], sup)
    await _confirm(app_conn, booking)
    await _move(app_conn, sold["case"], "pre_departure")
    # After pre_departure the booking changes with the supplier again: on_trip waits for its new confirmation.
    await app_conn.execute(
        "UPDATE booking.supplier_bookings SET status = 'requested', requested_at = now(), confirmation_ref = NULL,"
        " confirmed_at = NULL, confirmed_by = NULL WHERE id = $1::uuid",
        booking,
    )
    with pytest.raises(asyncpg.CheckViolationError) as refused:
        await _move(app_conn, sold["case"], "on_trip")
    assert "on_trip needs every line" in str(refused.value) and "booking_waiting" in str(refused.value)
    await app_conn.execute(
        "UPDATE booking.supplier_bookings SET status = 'confirmed', confirmation_ref = 'R2', confirmed_at = now()"
        " WHERE id = $1::uuid",
        booking,
    )
    await _move(app_conn, sold["case"], "on_trip")


async def test_a_case_with_nothing_to_book_keeps_none(admin: asyncpg.Connection, app_conn: asyncpg.Connection) -> None:
    case = await ops.b2b_case(admin, tag="1363none", start=ops.START)
    assert await _state(app_conn, case["id"]) == "none"
    await _move(app_conn, case["id"], "pre_departure")


# ── Reconfirmation ──────────────────────────────────────────────────────────────────────────────────────────────


async def test_reconfirmation_rules(admin: asyncpg.Connection, app_conn: asyncpg.Connection) -> None:
    sup = await ops.supply(admin, "Mu")
    sold = await _sold(admin, sup, start=ops.START)
    with pytest.raises(asyncpg.CheckViolationError):
        await app_conn.execute(
            "INSERT INTO booking.supplier_bookings (trip_case_id, supplier_id, item_description, created_by,"
            " reconfirmed_at, reconfirmed_by) VALUES ($1::uuid, $2::uuid, 'Extra', $3, now(), $3)",
            sold["case"],
            sup["supplier"],
            STAFF,
        )
    booking = await _booking(app_conn, sold["case"], sold["tour_item"], sup)
    reconfirm = (
        "UPDATE booking.supplier_bookings SET reconfirmed_at = now() + make_interval(secs => $2),"
        " reconfirmed_by = $3 WHERE id = $1::uuid"
    )
    with pytest.raises(asyncpg.CheckViolationError):  # pending: nothing to reconfirm yet
        await app_conn.execute(reconfirm, booking, 0, STAFF)
    await _confirm(app_conn, booking)
    with pytest.raises(asyncpg.CheckViolationError):  # before its confirmation
        await app_conn.execute(reconfirm, booking, -3600, STAFF)
    with pytest.raises(asyncpg.CheckViolationError):  # both or neither
        await app_conn.execute(
            "UPDATE booking.supplier_bookings SET reconfirmed_at = now() WHERE id = $1::uuid", booking
        )
    await app_conn.execute(reconfirm, booking, 1, STAFF)
    await app_conn.execute(reconfirm, booking, 2, STAFF)  # reconfirmed again later: allowed
    with pytest.raises(asyncpg.CheckViolationError):  # never cleared by hand
        await app_conn.execute(
            "UPDATE booking.supplier_bookings SET reconfirmed_at = NULL, reconfirmed_by = NULL WHERE id = $1::uuid",
            booking,
        )
    await app_conn.execute(
        "UPDATE booking.supplier_bookings SET status = 'requested', requested_at = now(), confirmation_ref = NULL,"
        " confirmed_at = NULL, confirmed_by = NULL WHERE id = $1::uuid",
        booking,
    )
    row = await app_conn.fetchrow(
        "SELECT reconfirmed_at, reconfirmed_by FROM booking.supplier_bookings WHERE id = $1::uuid", booking
    )
    assert (row["reconfirmed_at"], row["reconfirmed_by"]) == (None, None)
