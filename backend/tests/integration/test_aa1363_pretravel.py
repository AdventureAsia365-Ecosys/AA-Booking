"""AA-1363 (bk-094) on a real PostgreSQL, through a pool of role ``booking``: the pre-travel hard gates.

- ``bk_case_lifecycle``: a B2B case with an agency line still on the desk and a tour line with no components is blocked
  at ``pre_departure`` (``not_booked``), the job result and the staff notice name both lines; once the desk answers and
  the tour line's whole-tour booking is confirmed (booked by hand on the line's item), the case moves;
- ``on_trip``: a confirmed supplier booking of the travel window confirmed before ``start - supplier_reconfirm_days``
  blocks the trip (``not_reconfirmed``, the booking named) until staff reconfirm it; a reconfirmation on a booking that
  is not confirmed is 409 and a re-request clears it;
- the readiness of the case page names the blockers and the bookings to reconfirm;
- ``bk_open_lines_alert``: a trip starting within ``open_lines_alert_days`` with open lines gets one staff notice per
  ops day (a second run the same day writes nothing), a DRY RUN writes none, a trip with nothing open none, payloads
  are ids only.

The sold case is written in SQL the way the services write it; every name is invented."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import date, timedelta
from typing import Any

import asyncpg
import pytest
import pytest_asyncio

from app.auth.staff import Staff
from app.catalog import liveness
from app.errors import Conflict
from app.jobs.queue import Job
from app.jobs.worker import PermanentError
from app.ops import lifecycle as lc
from app.ops import open_lines_alert, pretravel
from tests.integration import ops

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

CLIENT = "it1363code"
TENANT = "e2000000-0000-4000-8000-000000013631"
SOURCE = "e1000000-0000-4000-8000-000000013631"
SALES = "it-682-1363"
STAFF = Staff(SALES, None, SALES, "sales", True, "reviewer")


async def _purge(admin: asyncpg.Connection) -> None:
    async with admin.transaction():
        await admin.execute("SET LOCAL ROLE bk_owner")
        await admin.execute("DELETE FROM booking.notifications WHERE type = $1", open_lines_alert.NOTIFICATION_TYPE)
        await admin.execute("DELETE FROM booking.job WHERE kind = $1", open_lines_alert.KIND)
        await admin.execute("DELETE FROM booking.supplier_bookings")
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


@pytest_asyncio.fixture(autouse=True)
async def _no_pilot_view(migrated_admin_dsn: str) -> AsyncIterator[None]:
    conn = await asyncpg.connect(migrated_admin_dsn)
    try:
        await ops.no_pilot_view(conn)
        liveness.reset_cache()
        yield
    finally:
        await conn.execute(ops.TENANT_ACCOUNT_DROP)
        liveness.reset_cache()
        await conn.close()


@pytest_asyncio.fixture
async def admin(migrated_admin_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    conn = await asyncpg.connect(migrated_admin_dsn)
    await _purge(conn)
    await ops.staff(conn, (SALES, "sales"))
    try:
        yield conn
    finally:
        await _purge(conn)
        await conn.close()


@pytest_asyncio.fixture
async def pool(admin: asyncpg.Connection, migrated_booking_dsn: str) -> AsyncIterator[asyncpg.Pool]:
    p = await asyncpg.create_pool(migrated_booking_dsn, min_size=1, max_size=3, server_settings={"timezone": "UTC"})
    try:
        yield p
    finally:
        await p.close()


async def _today(conn: asyncpg.Connection | asyncpg.Pool) -> date:
    return await conn.fetchval("SELECT (now() AT TIME ZONE 'Asia/Ho_Chi_Minh')::date")


async def _sold(admin: asyncpg.Connection, sup: dict[str, str], *, start: date, tag: str) -> dict[str, Any]:
    """A confirmed B2B case: line ``tour`` a tour with no components (confirmed), line ``room`` a room held on request
    (still on the desk); the approved version has one item per line (the tour's item names no room or service)."""
    plan = await admin.fetchval(
        "INSERT INTO booking.trip_plans (source_system, source_id, sellable) VALUES ('cis', $1, true)"
        " ON CONFLICT (source_system, source_id) DO UPDATE SET sellable = true RETURNING id::text",
        SOURCE,
    )
    partner = await admin.fetchval("SELECT id::text FROM booking.b2b_partners WHERE m2m_client_id = $1", CLIENT)
    partner = partner or await admin.fetchval(
        "INSERT INTO booking.b2b_partners (tenant_id, agency_name, m2m_client_id) VALUES ($1::uuid, 'Agency 1363', $2)"
        " RETURNING id::text",
        TENANT,
        CLIENT,
    )
    quote = await admin.fetchval(
        "INSERT INTO booking.b2b_quotes (partner_id, m2m_client_id, proposal_ref, proposal_version, currency,"
        " fx_rate_per_usd, fx_buffer_pct, fx_as_of, fx_source, pricing_rule_valid_from, margin_applied, card_fee_pct,"
        " rounding, priced_on, total_b2b_price, price_hash, valid_until)"
        " VALUES ($1::uuid, $2, $3, 1, 'USD', 1, 0, current_date, 'base', current_date, 0.2, 0, 'cent',"
        " current_date, 900, repeat('a', 64), now() + interval '7 days') RETURNING id::text",
        partner,
        CLIENT,
        f"P-1363-{tag}",
    )
    for no, ref, kind, component, unit in (
        (1, "tour", "trip_plan", f"tp:{plan}", "per_line"),
        (2, "room", "hotel_room", f"rt:{sup['room']}", "per_room_night"),
    ):
        await admin.execute(
            "INSERT INTO booking.b2b_quote_lines (quote_id, line_no, line_ref, component_id, component_kind,"
            " service_date, pax_adult, pax_child, pax_infant, rooms, unit, availability, b2b_price, net_cost_usd,"
            " supplier_rate_ids, agency_discount_pct) VALUES ($1::uuid, $2, $3, $4, $5, $6, 2, 0, 0, '[]', $7,"
            " 'available', 450, 300, ARRAY[gen_random_uuid()], 0)",
            quote,
            no,
            ref,
            component,
            kind,
            start,
            unit,
        )
    case = await ops.b2b_case(admin, tag=f"1363{tag}", start=start, days=2)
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
        " idempotency_key, status, expires_at) VALUES ($1::uuid, $2, $3::uuid, $4, 1, $5, 'active',"
        " now() + interval '1 day') RETURNING id::text",
        partner,
        CLIENT,
        quote,
        f"P-1363-{tag}",
        f"it-1363-{tag}-{uuid.uuid4().hex[:8]}",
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


async def _answer_desk(admin: asyncpg.Connection, hold: str) -> None:
    await admin.execute(
        "UPDATE booking.b2b_hold_lines SET status = 'confirmed', answered_at = now() WHERE hold_id = $1::uuid"
        " AND status = 'on_request'",
        hold,
    )


async def _book_tour(pool: asyncpg.Pool, sold: dict[str, Any], sup: dict[str, str]) -> dict[str, Any]:
    """Staff book the part-less tour line by hand on its item, then the DMC confirms it."""
    async with pool.acquire() as conn, conn.transaction():
        created = await pretravel.create_for_tour_line(
            conn, STAFF, sold["code"], {"version_item_id": sold["tour_item"], "supplier_id": sup["supplier"]}
        )
    assert created is not None and created["item_description"] == "Invented river tour · whole tour"
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE booking.supplier_bookings SET status = 'requested', requested_at = now() WHERE id = $1::uuid",
            created["id"],
        )
        await conn.execute(
            "UPDATE booking.supplier_bookings SET status = 'confirmed', confirmation_ref = 'RV-1', confirmed_at = now()"
            " WHERE id = $1::uuid",
            created["id"],
        )
    return created


async def _status(conn: asyncpg.Connection, case_id: str) -> str:
    return await conn.fetchval("SELECT status FROM booking.trip_cases WHERE id = $1::uuid", case_id)


# ── pre_departure: open lines block and are named ───────────────────────────────────────────────────────────────


async def test_open_lines_block_pre_departure_until_closed(admin: asyncpg.Connection, pool: asyncpg.Pool) -> None:
    sup = await ops.supply(admin, "Nu")
    today = await _today(admin)
    sold = await _sold(admin, sup, start=today + timedelta(days=3), tag="pre")

    run = await lc.run_lifecycle(pool, mode="live", case_ids=[sold["case"]])
    assert run["moves"]["pre_departure"] == 0 and run["blocked"] == 1
    (blocked,) = run["blocked_cases"]
    assert blocked["target"] == "pre_departure" and blocked["reasons"] == ["not_booked"]
    assert {"desk_open room", "tour_no_parts tour"} <= set(blocked["blocking"])
    notice = await admin.fetchrow(
        "SELECT title, message FROM booking.notifications WHERE type = 'trip_case.gate_blocked'"
        " AND entity_id = $1::uuid",
        sold["case"],
    )
    assert "desk_open room" in notice["message"] and "tour_no_parts tour" in notice["message"]
    assert await _status(admin, sold["case"]) == "confirmed"

    async with pool.acquire() as conn:
        ready = await pretravel.readiness(conn, sold["code"])
    assert not ready["ready"] and {b["kind"] for b in ready["blockers"]} >= {"desk_open", "tour_no_parts"}
    assert any(b["text"] == "line room is still on the B2B desk" for b in ready["blockers"])

    await _answer_desk(admin, sold["hold"])
    await _book_tour(pool, sold, sup)
    async with pool.acquire() as conn, conn.transaction():  # one live booking per item: a second is refused
        with pytest.raises(Conflict):
            await pretravel.create_for_tour_line(
                conn, STAFF, sold["code"], {"version_item_id": sold["tour_item"], "supplier_id": sup["supplier"]}
            )
    run = await lc.run_lifecycle(pool, mode="live", case_ids=[sold["case"]])
    assert run["moves"]["pre_departure"] == 1 and run["blocked"] == 0
    assert await _status(admin, sold["case"]) == "pre_departure"


async def test_a_room_item_is_not_booked_as_a_tour_line(admin: asyncpg.Connection, pool: asyncpg.Pool) -> None:
    sup = await ops.supply(admin, "Xi")
    sold = await _sold(admin, sup, start=ops.START, tag="room")
    room_item = await admin.fetchval(
        "SELECT i.id::text FROM booking.trip_case_version_itinerary i JOIN booking.trip_case_versions v"
        " ON v.id = i.trip_case_version_id WHERE v.trip_case_id = $1::uuid AND i.position = 2",
        sold["case"],
    )
    async with pool.acquire() as conn, conn.transaction():
        assert (
            await pretravel.create_for_tour_line(
                conn, STAFF, sold["code"], {"version_item_id": room_item, "supplier_id": sup["supplier"]}
            )
            is None
        )


# ── on_trip: the supply again and the reconfirmation ────────────────────────────────────────────────────────────


async def test_on_trip_needs_the_reconfirmation(admin: asyncpg.Connection, pool: asyncpg.Pool) -> None:
    sup = await ops.supply(admin, "Omicron")
    today = await _today(admin)
    sold = await _sold(admin, sup, start=today, tag="trip")
    await _answer_desk(admin, sold["hold"])
    booking = await _book_tour(pool, sold, sup)
    # Confirmed ten days before travel, never reconfirmed (T-7 with the seeded supplier_reconfirm_days).
    await admin.execute(
        "UPDATE booking.supplier_bookings SET confirmed_at = now() - interval '10 days' WHERE id = $1::uuid",
        booking["id"],
    )
    run = await lc.run_lifecycle(pool, mode="live", case_ids=[sold["case"]])
    assert run["moves"]["pre_departure"] == 1 and run["moves"]["on_trip"] == 0
    (blocked,) = run["blocked_cases"]
    assert blocked["target"] == "on_trip" and blocked["reasons"] == ["not_reconfirmed"]
    assert blocked["unreconfirmed"] == [booking["code"]]
    assert await _status(admin, sold["case"]) == "pre_departure"
    async with pool.acquire() as conn:
        ready = await pretravel.readiness(conn, sold["code"])
    assert ready["ready"] and ready["reconfirm"]["open"]
    assert ready["reconfirm"]["missing"] == [{"id": booking["id"], "code": booking["code"]}]
    assert ready["reconfirm"]["days"] == 7 and ready["reconfirm"]["from_date"] == today - timedelta(days=7)

    async with pool.acquire() as conn, conn.transaction():
        out = await pretravel.reconfirm(conn, STAFF, booking["id"])
    assert out["reconfirmed_at"] is not None and out["reconfirmed_by"] == SALES
    assert await admin.fetchval(
        "SELECT count(*) FROM booking.audit_logs WHERE entity_id = $1::uuid"
        " AND action = 'supplier_booking.reconfirmed'",
        booking["id"],
    ) == 1  # fmt: skip
    run = await lc.run_lifecycle(pool, mode="live", case_ids=[sold["case"]])
    assert run["moves"]["on_trip"] == 1 and run["blocked"] == 0
    assert await _status(admin, sold["case"]) == "on_trip"


async def test_only_a_confirmed_booking_is_reconfirmed(admin: asyncpg.Connection, pool: asyncpg.Pool) -> None:
    sup = await ops.supply(admin, "Pi")
    sold = await _sold(admin, sup, start=ops.START, tag="rc")
    async with pool.acquire() as conn, conn.transaction():
        created = await pretravel.create_for_tour_line(
            conn, STAFF, sold["code"], {"version_item_id": sold["tour_item"], "supplier_id": sup["supplier"]}
        )
    async with pool.acquire() as conn, conn.transaction():
        with pytest.raises(Conflict) as refused:
            await pretravel.reconfirm(conn, STAFF, created["id"])
    assert refused.value.code == "not_confirmed"


# ── The daily alert of open lines ───────────────────────────────────────────────────────────────────────────────


def _job(payload: dict[str, Any]) -> Job:
    return Job(id=str(uuid.uuid4()), kind=open_lines_alert.KIND, payload=payload, attempt=1, max_attempts=3)


async def test_the_alert_names_open_lines_once_per_day(admin: asyncpg.Connection, pool: asyncpg.Pool) -> None:
    sup = await ops.supply(admin, "Rho")
    today = await _today(admin)
    near = await _sold(admin, sup, start=today + timedelta(days=5), tag="near")
    far = await ops.b2b_case(admin, tag="1363far", start=today + timedelta(days=40))
    clear = await ops.b2b_case(admin, tag="1363clear", start=today + timedelta(days=2))
    scope = [near["case"], far["id"], clear["id"]]

    dry = await open_lines_alert.handle(pool, _job({"trigger": "manual", "case_ids": scope}))
    assert dry["mode"] == "dry_run" and dry["notified"] == 0 and dry["window_days"] == 14
    assert dry["cases"] == [{"code": near["code"], "start_date": (today + timedelta(days=5)).isoformat(), "open": 3}]
    assert dry["cases_checked"] == 2  # the trip 40 days out is outside the window; the clear trip has nothing open

    live = await open_lines_alert.handle(pool, _job({"trigger": "manual", "dry_run": False, "case_ids": scope}))
    assert live["notified"] == 1 and live["cases_with_open_lines"] == 1
    again = await open_lines_alert.handle(pool, _job({"trigger": "manual", "dry_run": False, "case_ids": scope}))
    assert again["notified"] == 0  # once per trip and ops day
    row = await admin.fetchrow(
        "SELECT title, message, data, recipient_ref FROM booking.notifications"
        " WHERE type = $1 AND entity_id = $2::uuid",
        open_lines_alert.NOTIFICATION_TYPE,
        near["case"],
    )
    assert row["title"] == f"{near['code']}: 3 open line(s), travel in 5 days" and row["recipient_ref"] is None
    assert "line room is still on the B2B desk" in row["message"]
    assert "tour line tour has no confirmed supplier booking" in row["message"]
    assert f"open_lines:{today.isoformat()}" in row["data"]


async def test_the_alert_payload_is_ids_only(pool: asyncpg.Pool) -> None:
    with pytest.raises(PermanentError):
        await open_lines_alert.handle(pool, _job({"case_ids": ["TC-000001"]}))
    with pytest.raises(PermanentError):
        await open_lines_alert.handle(pool, _job({"case_ids": []}))


async def test_staff_queue_one_run_per_minute(admin: asyncpg.Connection, pool: asyncpg.Pool) -> None:
    async with pool.acquire() as conn, conn.transaction():
        first = await open_lines_alert.enqueue_now(conn, STAFF, dry_run=True)
    async with pool.acquire() as conn, conn.transaction():
        second = await open_lines_alert.enqueue_now(conn, STAFF, dry_run=True)
    assert first["job_id"] and second["job_id"] in (None, first["job_id"])
    payload = await admin.fetchval("SELECT payload::text FROM booking.job WHERE id = $1::uuid", first["job_id"])
    assert payload == '{"dry_run": true, "trigger": "manual"}'
