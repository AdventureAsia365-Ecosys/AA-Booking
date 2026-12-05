"""AA-1383 (bk-085; owner meeting of 04/12/2026, decision D4a = A + C) end to end over HTTP on a real PostgreSQL, as
role ``booking``. Reuses the AA-1189 hand price fixtures (a tour with only a published price list version).

1. A CRM request (``request_suppliers``) for a tour priced by hand whose plan names an operating DMC creates exactly one
   supplier request, to that DMC, with one tour item (``trip_plan_id``, the party split); the line answers ``waiting``.
   A requote asking the same reuses it.
2. The guard: the agency's own references hold an invented traveller name, e-mail and phone; none of them reaches the
   supplier request rows, its items, the e-mail job or the e-mail itself (group size, party, dates, services only).
3. The same tour without a DMC asks nobody and tells the staff once (``supplier_request.no_supplier``).
4. The cadence: the reminder run reminds at hour 12 and hour 20 and flags the request overdue at hour 24 (the seeded
   Pricing > Policy values), then sends nothing more.
5. The price (review finding): the agency holds the hand-priced tour, its DMC confirms at a new net although the tour
   had no supplier cost on file; no final quote is made, the hold keeps the price the agency held, AA confirms at it.

Names, places and amounts are invented."""

from __future__ import annotations

import importlib.util
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import asyncpg
import httpx
import pytest
import pytest_asyncio

from app import mailer
from app.auth.e2e_staff import E2E_PRICING_MAKER_EMAIL
from app.auth.e2e_staff_bodies import SYNTHETIC_SUPPLY_MARK
from app.b2b import supplier_request_mail as srm
from app.b2b import supplier_requests as sr
from app.db import Database
from app.settings import Settings
from tests.integration.conftest import apply_migrations, make_sellable
from tests.integration.price_versions_helper import purge_price_versions
from tests.integration.test_bk019_b2b import (  # noqa: F401 — fixtures used by name
    ADMIN,
    CHECKER,
    MAKER,
    SALES,
    _ok,
    _staff,
    admin,
    client,
)
from tests.staff_tokens import CRM_CLIENT, LocalCis, LocalM2M

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

SOURCE = "e1000000-0000-4000-8000-000000001383"
TENANT = "e2000000-0000-4000-8000-000000001383"
# What an agency might type into its own references (proposal and line refs are free text): never sent to a supplier.
NAME, EMAIL, PHONE = "Marlow Quennell", "marlow.quennell@example.test", "+44 7700 900123"
TRAVELLER = (NAME, EMAIL, PHONE)
# CIS 401's columns of catalog.v_tenant_account_v1, stood in by a plain table (as test_aa1087_e2e_writers does).
TENANT_ACCOUNT_COLUMNS = (
    "tenant_id uuid, name text, account_status text, suspend_reason text, in_service boolean, kind text, "
    "is_pilot boolean, trade_book boolean, is_synthetic boolean"
)
Client = tuple[httpx.AsyncClient, LocalCis, LocalM2M]


async def _purge(conn: asyncpg.Connection) -> None:
    async with conn.transaction():
        await conn.execute("SET LOCAL ROLE bk_owner")
        await conn.execute("DELETE FROM booking.outbox WHERE event_type = 'line.supplier_status'")
        await conn.execute("DELETE FROM booking.notifications WHERE type LIKE 'supplier_request.%'")
        await conn.execute("DELETE FROM booking.job WHERE kind = ANY ($1::text[])", [sr.MAIL_KIND, sr.TICK_KIND])
        await conn.execute("DELETE FROM booking.outbox WHERE event_type = 'hold.final_quote'")
        await conn.execute("DELETE FROM booking.b2b_final_quotes")
        await conn.execute("DELETE FROM booking.b2b_hold_lines")
        await conn.execute("DELETE FROM booking.b2b_holds")
        await conn.execute("DELETE FROM booking.supplier_request_items")
        await conn.execute("DELETE FROM booking.supplier_requests")
        await conn.execute("DELETE FROM booking.b2b_quote_lines")
        await conn.execute("DELETE FROM booking.b2b_quotes")
        plans = [r["id"] for r in await conn.fetch("SELECT id FROM booking.trip_plans WHERE source_id = $1", SOURCE)]
        for table in ("trip_plan_price_history", "trip_plan_prices"):
            await conn.execute(f"DELETE FROM booking.{table} WHERE trip_plan_id = ANY($1::uuid[])", plans)  # noqa: S608
        await purge_price_versions(conn, plans)
        await conn.execute("DELETE FROM booking.trip_plans WHERE source_id = $1", SOURCE)
    await conn.execute("DELETE FROM catalog.v_tour WHERE source_id = $1", SOURCE)


@pytest_asyncio.fixture
async def env(admin: asyncpg.Connection, migrated_admin_dsn: str, migrated_booking_dsn: str) -> Any:  # noqa: F811
    """bk-081 / bk-083 back first (an older file's re-run resets the outbox CHECKs; no re-run touches what bk-085
    adds), the invented tour, an invented DMC with a reservations address, and a pool for the job runs."""
    conn = await asyncpg.connect(migrated_admin_dsn)
    try:
        await apply_migrations(conn, only=[81, 83])
    finally:
        await conn.close()
    await _purge(admin)
    await admin.execute(
        "INSERT INTO catalog.v_tour (source_id, title, country, duration_days) VALUES ($1, 'Invented Lotus Valley 4D',"
        " 'Vietnam', 4)",
        SOURCE,
    )
    dmc = await admin.fetchval(
        "INSERT INTO booking.suppliers (company_name, categories, country_code, contact_email, created_by)"
        " VALUES ('Invented Lotus DMC', ARRAY['transport'], 'VN', 'res@lotus-dmc.test', $1) RETURNING id::text",
        MAKER,
    )
    db = Database(Settings(database_url=migrated_booking_dsn, db_ssl="disable", environment="test"))
    try:
        yield {"dmc": dmc, "pool": await db.pool()}
    finally:
        await db.close()
        await _purge(admin)


def _m2m(m2m: LocalM2M, key: str | None = None) -> dict[str, str]:
    headers = {"Authorization": f"Bearer {m2m.token()}", "X-AA-Tenant-Id": TENANT}
    return headers if key is None else {**headers, "Idempotency-Key": key}


async def _hand_priced_tour(
    c: httpx.AsyncClient,
    cis: LocalCis,
    admin: asyncpg.Connection,  # noqa: F811
    dmc: str | None,
) -> str:
    """The partner, the tour's commercial row (its operating DMC) and one published b2b row; returns the plan id."""
    boss, maker, checker = _staff(cis, ADMIN), _staff(cis, MAKER), _staff(cis, CHECKER)
    partner = {"tenant_id": TENANT, "agency_name": "Invented Egret Travel", "m2m_client_id": CRM_CLIENT}
    await _ok(await c.post("/b2b-partners", json=partner, headers=boss), 201)
    hint = {"amount": "500.00", "currency": "USD", "basis": "per_person"}
    commercial: dict[str, Any] = {"sellable": False, "supplier_id": dmc, "price_hint": hint}
    await _ok(await c.put(f"/catalog/trip-plans/{SOURCE}/commercial", json=commercial, headers=maker))
    window = {"travel_from": "2027-01-01", "travel_to": "2027-03-31"}
    draft = await _ok(await c.post(f"/catalog/trip-plans/{SOURCE}/price-versions", json={"copy_from": "none", **window},
                                   headers=maker), 201)  # fmt: skip
    row = {"channel": "b2b", "valid_from": "2027-01-01", "valid_to": "2027-03-31", "pax_min": 1, "pax_max": 6,
           "currency": "USD", "amount": "500.00"}  # fmt: skip
    body = {"label": "Invented 2027 list", **window, "items": [row]}
    await _ok(await c.put(f"/catalog/price-versions/{draft['id']}", json=body, headers=maker))
    sent = await _ok(
        await c.post(f"/catalog/price-versions/{draft['id']}/submit", json={"reason": "Owner list"}, headers=maker)
    )
    approve = {"diff_sha256": sent["diff_sha256"]}
    await _ok(await c.post(f"/catalog/price-versions/{draft['id']}/approve", json=approve, headers=checker))
    await make_sellable(admin, SOURCE)
    return await admin.fetchval("SELECT id::text FROM booking.trip_plans WHERE source_id = $1", SOURCE)


async def _ask(c: httpx.AsyncClient, m2m: LocalM2M, plan_id: str, version: int = 1) -> dict[str, Any]:
    line = {"line_ref": EMAIL, "component_id": f"tp:{plan_id}", "service_date": "2027-02-01",
            "pax": {"adult": 2, "child": 1}, "child_ages": [7]}  # fmt: skip
    body = {"proposal_ref": f"{NAME} {PHONE}", "proposal_version": version, "currency": "USD", "lines": [line],
            "request_suppliers": True}  # fmt: skip
    return await _ok(await c.post("/b2b/v1/quotes", json=body, headers=_m2m(m2m)), 201)


async def test_a_hand_priced_tour_asks_its_operating_dmc_once_and_never_names_the_traveller(
    client: Client,  # noqa: F811
    admin: asyncpg.Connection,  # noqa: F811
    env: dict[str, Any],
) -> None:
    c, cis, m2m = client
    plan_id = await _hand_priced_tour(c, cis, admin, env["dmc"])
    quote = await _ask(c, m2m, plan_id)
    [line] = quote["lines"]
    assert line["price_version_id"] and line["availability"] == "on_request"
    assert line["supplier_request"]["state"] == "waiting"

    [request] = await admin.fetch("SELECT * FROM booking.supplier_requests")
    assert (str(request["supplier_id"]), request["status"], request["answer_hours"]) == (env["dmc"], "open", 24)
    assert request["next_reminder_at"] == request["sent_at"] + timedelta(hours=12)
    [item] = await admin.fetch("SELECT * FROM booking.supplier_request_items")
    assert (str(item["trip_plan_id"]), item["hotel_room_type_id"], item["service_id"]) == (plan_id, None, None)
    assert (item["pax"], item["nights"], item["quantity"], item["net_amount"]) == (3, 1, 1, None)
    tour = "Invented Lotus Valley 4D: tour starting 01 Feb 2027, 3 travellers (2 adults, 1 child)"
    assert item["description"] == tour

    # the guard: nothing the agency typed reaches what a supplier is sent
    jobs = [r["payload"] for r in await admin.fetch("SELECT payload::text FROM booking.job WHERE kind = $1",
                                                    sr.MAIL_KIND)]  # fmt: skip
    assert [json.loads(p) for p in jobs] == [{"request_id": str(request["id"]), "reminder": 0}]
    sent: list[mailer.Message] = []

    async def fake_send(message: mailer.Message) -> str:
        sent.append(message)
        return "msg-1383"

    prod = Settings(database_url="postgresql://u@h/db", environment="prod", ses_from_address="noreply@aa.test")
    out = await srm.run_mail(env["pool"], prod, fake_send, str(request["id"]), 0)
    assert out["outcome"] == "sent"
    [message] = sent
    assert message.to == "res@lotus-dmc.test" and "3 travellers (2 adults, 1 child)" in message.text
    for text in (message.subject, message.text, message.html, item["description"]):
        assert not [ref for ref in (*TRAVELLER, NAME.split()[1]) if ref in text]

    # a requote asking the same reuses the request: still exactly one, one e-mail job
    await _ask(c, m2m, plan_id, version=2)
    assert await admin.fetchval("SELECT count(*) FROM booking.supplier_requests") == 1
    assert await admin.fetchval("SELECT count(*) FROM booking.job WHERE kind = $1", sr.MAIL_KIND) == 1


async def test_a_hand_priced_tour_without_a_dmc_tells_the_staff(
    client: Client,  # noqa: F811
    admin: asyncpg.Connection,  # noqa: F811
    env: dict[str, Any],
) -> None:
    c, cis, m2m = client
    plan_id = await _hand_priced_tour(c, cis, admin, None)
    quote = await _ask(c, m2m, plan_id)
    assert quote["lines"][0]["supplier_request"] is None
    assert await admin.fetchval("SELECT count(*) FROM booking.supplier_requests") == 0
    notes = await admin.fetch(
        "SELECT entity_type, entity_id::text AS entity_id, data FROM booking.notifications WHERE type = $1",
        sr.NO_SUPPLIER_TYPE,
    )
    assert [(n["entity_type"], n["entity_id"]) for n in notes] == [("trip_plan", plan_id)]
    assert not [ref for ref in TRAVELLER if ref in str(notes[0]["data"])]
    await _ask(c, m2m, plan_id, version=2)  # a new quote of the line: told again for that quote only
    assert await admin.fetchval("SELECT count(*) FROM booking.notifications WHERE type = $1", sr.NO_SUPPLIER_TYPE) == 2


async def test_a_dmc_net_for_an_unpriced_hand_tour_never_re_prices_the_agency(
    client: Client,  # noqa: F811
    admin: asyncpg.Connection,  # noqa: F811
    env: dict[str, Any],
) -> None:
    """The tour is priced by hand (1,500 USD for three travellers) with no supplier cost on file; the DMC confirms at a
    1,200 USD net. That net is the tour's first one, already inside the hand price: no final quote, the agency keeps
    the price it held (no margin-loaded jump, no free-cancel right), and the DMC's net stays on the request."""
    c, cis, m2m = client
    quote = await _ask(c, m2m, await _hand_priced_tour(c, cis, admin, env["dmc"]))
    [line] = quote["lines"]
    price = line["b2b_price"]["amount"]
    hold_body = {"quote_id": quote["quote_id"], "price_hash": quote["price_hash"], "proposal_ref": f"{NAME} {PHONE}",
                 "proposal_version": 1}  # fmt: skip
    hold = await _ok(await c.post("/b2b/v1/holds", json=hold_body, headers=_m2m(m2m, "it-1383-hold")), 201)
    code = await admin.fetchval("SELECT code FROM booking.supplier_requests")
    body = {"outcome": "confirmed_new_net", "supplier_ref": "LOTUS-77", "new_net_amount": "1200.00",
            "new_net_currency": "USD"}  # fmt: skip
    answer = await _ok(await c.post(f"/b2b-desk/supplier-requests/{code}/answer", json=body,
                                    headers=_staff(cis, SALES)))  # fmt: skip
    assert (answer["status"], answer["final_quotes"]) == ("confirmed_new_net", 0)
    held = await _ok(await c.get(f"/b2b/v1/holds/{hold['hold_id']}", headers=_m2m(m2m)))
    assert held["final_quote"] is None and held["price_hash"] == quote["price_hash"]
    assert held["lines"][0]["b2b_price"]["amount"] == price
    assert await admin.fetchval("SELECT count(*) FROM booking.b2b_final_quotes") == 0
    kept = await admin.fetchrow("SELECT new_net_amount, new_net_currency FROM booking.supplier_requests")
    assert (str(kept["new_net_amount"]), kept["new_net_currency"]) == ("1200.00", "USD")


async def test_reminded_at_hours_12_and_20_then_flagged_overdue(
    client: Client,  # noqa: F811
    admin: asyncpg.Connection,  # noqa: F811
    env: dict[str, Any],
) -> None:
    c, cis, m2m = client
    await _ask(c, m2m, await _hand_priced_tour(c, cis, admin, env["dmc"]))
    sent_at = await admin.fetchval("SELECT sent_at FROM booking.supplier_requests")
    pool = env["pool"]

    async def at(hours: float) -> dict[str, int]:
        return await srm.run_tick(pool, sent_at + timedelta(hours=hours))

    async def state() -> tuple[int, Any, Any]:
        row = await admin.fetchrow(
            "SELECT reminder_count, next_reminder_at, overdue_notified_at FROM booking.supplier_requests"
        )
        return row["reminder_count"], row["next_reminder_at"], row["overdue_notified_at"]

    assert await at(11.9) == {"reminded": 0, "overdue": 0}
    assert await at(12.01) == {"reminded": 1, "overdue": 0}
    assert (await state())[:2] == (1, sent_at + timedelta(hours=20))
    assert await at(19.9) == {"reminded": 0, "overdue": 0}
    assert await at(20.01) == {"reminded": 1, "overdue": 0}
    assert (await state())[:2] == (2, None)  # the next would fall after the due time: none
    assert await at(23.9) == {"reminded": 0, "overdue": 0}
    assert await at(24.01) == {"reminded": 0, "overdue": 1}
    assert (await state())[2] is not None
    assert await at(40) == {"reminded": 0, "overdue": 0}  # nothing after the overdue alert
    rows = await admin.fetch(
        "SELECT type, data ->> 'reminder_key' AS key FROM booking.notifications WHERE type LIKE 'supplier_request.%'"
        " AND type <> 'supplier_request.mail_failed' ORDER BY created_at, key"
    )
    assert [(r["type"], r["key"]) for r in rows] == [
        (srm.REMINDER_TYPE, "reminder:1"),
        (srm.REMINDER_TYPE, "reminder:2"),
        (srm.OVERDUE_TYPE, "overdue"),
    ]
    reminders = await admin.fetch(
        "SELECT payload::text FROM booking.job WHERE kind = $1 ORDER BY (payload ->> 'reminder')::int", sr.MAIL_KIND
    )
    assert [json.loads(r["payload"])["reminder"] for r in reminders] == [0, 1, 2]


def _proof_script() -> Any:
    path = Path(__file__).resolve().parents[2] / "scripts" / "supplier_request_cadence_proof.py"
    spec = importlib.util.spec_from_file_location("supplier_request_cadence_proof", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def test_the_dev_cadence_proof_script_passes_against_the_real_reminder_run(
    client: Client,  # noqa: F811
    admin: asyncpg.Connection,  # noqa: F811
    env: dict[str, Any],
) -> None:
    """The live step's script (backdated synthetic requests, then the worker's reminder run) on a real database: the
    reminder run here stands in for the Dev worker."""
    proof = _proof_script()
    c, cis, m2m = client
    await _ask(c, m2m, await _hand_priced_tour(c, cis, admin, env["dmc"]))
    # the request of this quote is not due yet: the reminder run below touches only the three backdated ones
    # Another test may have left its own stand-in with older columns (no is_synthetic): replace it.
    await admin.execute("DROP TABLE IF EXISTS catalog.v_tenant_account_v1")
    await admin.execute(f"CREATE TABLE catalog.v_tenant_account_v1 ({TENANT_ACCOUNT_COLUMNS})")
    await admin.execute("GRANT SELECT ON catalog.v_tenant_account_v1 TO booking")
    await admin.execute("INSERT INTO catalog.v_tenant_account_v1 (tenant_id, is_synthetic) VALUES ($1, true)", TENANT)
    await admin.execute(
        "INSERT INTO booking.staff_users (cis_user_id, role, active, name, email) VALUES ('it-1383-e2e', 'contracting',"
        " true, 'it-1383-e2e', $1) ON CONFLICT (cis_user_id) DO UPDATE SET email = EXCLUDED.email",
        E2E_PRICING_MAKER_EMAIL,
    )
    synthetic = await admin.fetchval(
        "INSERT INTO booking.suppliers (company_name, categories, country_code, created_by)"
        " VALUES ($1 || ' Lotus DMC', ARRAY['transport'], 'VN', 'it-1383-e2e') RETURNING id::text",
        SYNTHETIC_SUPPLY_MARK,
    )
    try:
        async with env["pool"].acquire() as conn:
            plan, used = await proof._setup(conn, SimpleNamespace(partner_id=None, supplier_id=None), datetime.now(UTC))
            assert used["supplier"] == synthetic and (used["answer"], used["first"], used["second"]) == (24, 12, 20)
            assert await srm.run_tick(env["pool"]) == {"reminded": 2, "overdue": 1}  # the Dev worker's run
            seen = {n: dict(await conn.fetchrow(proof.READ_SQL, r["id"])) for n, r in plan.items()}
            checks = proof._checks(plan, seen)
            assert all(checks.values()), checks
            assert [seen[n]["notes"] for n in "ABC"] == [["reminder:1"], ["reminder:2"], ["overdue"]]
            await conn.execute(proof.WITHDRAW_SQL, [r["id"] for r in plan.values()], proof.ACTOR)
        statuses = await admin.fetch("SELECT DISTINCT status FROM booking.supplier_requests WHERE created_by = $1",
                                     proof.ACTOR)  # fmt: skip
        assert [r["status"] for r in statuses] == ["cancelled"]
    finally:
        await admin.execute("DROP TABLE IF EXISTS catalog.v_tenant_account_v1")
        await _purge(admin)
        await admin.execute("DELETE FROM booking.suppliers WHERE id = $1::uuid", synthetic)
        await admin.execute("DELETE FROM booking.staff_users WHERE cis_user_id = 'it-1383-e2e'")
