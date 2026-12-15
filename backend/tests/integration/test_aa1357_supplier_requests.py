"""AA-1357 (bk-081): supplier requests before the agency quotes, end to end as role ``booking`` on PostgreSQL.

Reuses the AA-973 fixtures (a plan whose day 1 is a room and a transfer of one supplier, an active partner bound to the
CRM client). Proves the issue's Done-when on the API path the CRM uses:

1. a quote with ``request_suppliers`` creates one supplier request per supplier (the plan's parts and a hotel line of
   the same supplier in one request), each line answers ``waiting`` with the due time, before any hold exists; a quote
   without the flag asks nobody;
2. a requote asking the same reuses the request (no second e-mail); a requote asking something else supersedes it;
3. the e-mail job sends to the staff inbox outside prod; the reminder run raises a reminder and the overdue notice
   once each, and the next reminder waits for the policy interval;
4. the staff answer (confirm / new net / decline / withdraw) moves the line state and pushes ``line.supplier_status``
   to the agency feed.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import asyncpg
import httpx
import pytest
import pytest_asyncio

from app import mailer
from app.b2b import supplier_request_mail as srm
from app.b2b import supplier_requests as sr
from app.db import Database
from app.settings import Settings
from tests.integration.conftest import apply_migrations
from tests.integration.test_bk020_b2b import (  # noqa: F401 — fixtures admin, client, plan are used by name
    DAY1,
    SALES,
    _m2m,
    _ok,
    _plan_line,
    _staff,
    admin,
    client,
    plan,
)
from tests.staff_tokens import LocalCis, LocalM2M

FIXTURES = (admin, client, plan)  # the AA-973 fixtures, used by name below

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

Client = tuple[httpx.AsyncClient, LocalCis, LocalM2M, Database]
DESK = "/b2b-desk/supplier-requests"
KINDS = (sr.MAIL_KIND, sr.TICK_KIND)


@pytest_asyncio.fixture
async def requests_env(
    migrated_admin_dsn: str, admin: asyncpg.Connection, plan: dict[str, str]
) -> AsyncIterator[dict[str, str]]:
    """Put bk-081 and bk-083 back first (tests of bk-022 / bk-048 re-run those files, which put back the older outbox
    CHECKs); afterwards delete the outbox rows of line.supplier_status and hold.final_quote and the final quotes
    (AA-1359) (a later re-run of an older file would refuse them; a final quote row holds its hold)."""
    conn = await asyncpg.connect(migrated_admin_dsn)
    try:
        await apply_migrations(conn, only=[81, 83])
    finally:
        await conn.close()
    try:
        yield plan
    finally:
        async with admin.transaction():
            owner = await admin.fetchval("SELECT nspowner::regrole::text FROM pg_namespace WHERE nspname = 'booking'")
            await admin.execute(f'SET LOCAL ROLE "{owner}"')
            await admin.execute(
                "DELETE FROM booking.outbox WHERE event_type IN ('line.supplier_status', 'hold.final_quote')"
            )
            await admin.execute("DELETE FROM booking.notifications WHERE type LIKE 'supplier_request.%'")
            await admin.execute("DELETE FROM booking.b2b_final_quotes")
            await admin.execute("DELETE FROM booking.supplier_cancel_requests")  # AA-1416 (bk-098): reference requests
            await admin.execute("DELETE FROM booking.job WHERE kind = ANY ($1::text[])", list(KINDS))
            await admin.execute("DELETE FROM booking.supplier_request_items")
            await admin.execute("DELETE FROM booking.supplier_requests")


def _lines(env: dict[str, str], adult: int = 2) -> list[dict[str, Any]]:
    room = {
        "line_ref": "hotel",
        "component_id": f"rt:{env['room']}",
        "service_date": DAY1,
        "nights": 3,
        "pax": {"adult": adult},
        "rooms": [{"occupancy": "double", "count": 1}],
    }
    return [_plan_line("tour", env["plan"], None, adult=adult), room]


async def _ask(c: httpx.AsyncClient, m2m: LocalM2M, lines: list[dict[str, Any]], version: int = 1, **extra: Any):
    body = {"proposal_ref": "crm-line:1357", "proposal_version": version, "currency": "USD", "lines": lines, **extra}
    return await _ok(await c.post("/b2b/v1/quotes", json=body, headers=_m2m(m2m)), 201)


def _refused(response: httpx.Response, status: int, code: str) -> None:
    """A staff route refusal (app.errors body: ``detail`` = the code; validation: ``detail`` = the error list)."""
    assert response.status_code == status, response.text
    detail = response.json()["detail"]
    assert detail == code or (code == "validation" and isinstance(detail, list)), response.text


async def _requests(admin: asyncpg.Connection) -> list[dict[str, Any]]:
    rows = await admin.fetch(
        "SELECT id::text, code, status, cancel_reason FROM booking.supplier_requests ORDER BY code"
    )
    return [dict(r) for r in rows]


async def _mail_jobs(admin: asyncpg.Connection) -> list[Any]:
    return [
        r["payload"]
        for r in await admin.fetch("SELECT payload::text AS payload FROM booking.job WHERE kind = $1", sr.MAIL_KIND)
    ]


async def test_a_crm_request_asks_the_suppliers_before_any_hold(
    client: Client, admin: asyncpg.Connection, requests_env: dict[str, str]
) -> None:
    c, _, m2m, _ = client
    before = datetime.now(UTC)
    plain = await _ask(c, m2m, _lines(requests_env))
    assert all(line["supplier_request"] is None for line in plain["lines"])
    assert await _requests(admin) == []

    quote = await _ask(c, m2m, _lines(requests_env), request_suppliers=True)
    states = {line["line_ref"]: line["supplier_request"] for line in quote["lines"]}
    assert {line["line_ref"]: line["availability"] for line in quote["lines"]} == {
        "tour": "on_request",
        "hotel": "on_request",
    }
    assert {k: v["state"] for k, v in states.items()} == {"tour": "waiting", "hotel": "waiting"}
    due = datetime.fromisoformat(states["tour"]["due_at"])
    assert before + timedelta(hours=24) <= due <= datetime.now(UTC) + timedelta(hours=24)

    (request,) = await _requests(admin)  # one supplier: the plan's room and transfer and the hotel line
    assert request["status"] == "open" and request["code"].startswith("SR-")
    items = await admin.fetch(
        "SELECT line_ref, nights, quantity, description FROM booking.supplier_request_items"
        " WHERE quote_id = $1::uuid ORDER BY item_no",
        quote["quote_id"],
    )
    assert [(r["line_ref"], r["nights"]) for r in items] == [("tour", 1), ("tour", 1), ("hotel", 3)]
    assert "3 nights from" in items[2]["description"] and "Deluxe" in items[2]["description"]
    assert await admin.fetchval("SELECT count(*) FROM booking.b2b_holds") == 0
    assert len(await _mail_jobs(admin)) == 1
    audit = await admin.fetchval(
        "SELECT count(*) FROM booking.audit_logs WHERE action = 'supplier_request.sent' AND entity_id = $1::uuid",
        request["id"],
    )
    assert audit == 1

    # a sell-price-only requote asks the same: the request is reused, no second e-mail
    again = await _ask(c, m2m, _lines(requests_env), version=2, request_suppliers=True)
    assert {line["supplier_request"]["state"] for line in again["lines"]} == {"waiting"}
    assert [r["id"] for r in await _requests(admin)] == [request["id"]]
    assert len(await _mail_jobs(admin)) == 1

    # a requote for another party asks something else: the old request is superseded, a new one is sent
    await _ask(c, m2m, _lines(requests_env, adult=1), version=3, request_suppliers=True)
    old, new = await _requests(admin)
    assert (old["status"], old["cancel_reason"]) == ("cancelled", "superseded")
    assert new["status"] == "open"
    assert len(await _mail_jobs(admin)) == 2


async def test_mail_reminders_and_overdue(
    client: Client, admin: asyncpg.Connection, requests_env: dict[str, str]
) -> None:
    c, _, m2m, db = client
    await _ask(c, m2m, _lines(requests_env), request_suppliers=True)
    (request,) = await _requests(admin)
    pool = await db.pool()
    settings = Settings(
        database_url="postgresql://u@h/db", environment="dev", ses_from_address="noreply@example.test",
        staff_notify_email="staff@example.test",
    )  # fmt: skip
    sent: list[mailer.Message] = []

    async def fake_send(message: mailer.Message) -> str:
        sent.append(message)
        return "msg-1357"

    # the supplier has no address yet: not sent, the staff are told once
    out = await srm.run_mail(pool, settings, fake_send, request["id"], 0)
    assert out["outcome"] == "not_sent" and sent == []
    assert await admin.fetchval("SELECT mail_status FROM booking.supplier_requests") == "no_email"
    sid = await admin.fetchval("SELECT supplier_id::text FROM booking.supplier_requests")
    await admin.execute("UPDATE booking.suppliers SET contact_email = 'sales@red-river.test' WHERE id = $1::uuid", sid)
    out = await srm.run_mail(pool, settings, fake_send, request["id"], 0)
    assert out == {"outcome": "sent", "request": request["code"], "reminder": 0, "redirected": True}
    (message,) = sent
    assert message.to == "staff@example.test" and "sales@red-river.test" in message.text
    assert request["code"] in message.subject and "Deluxe" in message.text
    row = await admin.fetchrow("SELECT mail_status, sent_to, redirected, last_mail_ref FROM booking.supplier_requests")
    assert dict(row) == {
        "mail_status": "sent", "sent_to": "sales@red-river.test", "redirected": True, "last_mail_ref": "msg-1357"
    }  # fmt: skip

    # nothing is due yet
    assert await srm.run_tick(pool) == {"reminded": 0, "overdue": 0}
    # 25 hours later: first reminder (due at 12 h) and the overdue notice (due at 24 h), once each
    later = datetime.now(UTC) + timedelta(hours=25)
    assert await srm.run_tick(pool, later) == {"reminded": 1, "overdue": 1}
    assert await srm.run_tick(pool, later) == {"reminded": 0, "overdue": 0}
    types = await admin.fetch(
        "SELECT type FROM booking.notifications WHERE type LIKE 'supplier_request.%' ORDER BY type"
    )
    assert [r["type"] for r in types] == [
        "supplier_request.mail_failed",
        "supplier_request.overdue",
        "supplier_request.reminder",
    ]
    row = await admin.fetchrow("SELECT reminder_count, next_reminder_at FROM booking.supplier_requests")
    # AA-1383 (D4a = C): no automatic reminder at or after the due time; the overdue alert was the last step
    assert row["reminder_count"] == 1 and row["next_reminder_at"] is None
    assert any('"reminder": 1' in p for p in await _mail_jobs(admin))
    out = await srm.run_mail(pool, settings, fake_send, request["id"], 1)
    assert out["outcome"] == "sent" and sent[-1].subject.startswith("[dev] Reminder")

    # the hook queues a run only while something is due (no reminder left, the overdue alert already sent)
    assert await srm.TickSchedule()(pool) is None


async def test_staff_answers_move_the_line_and_reach_the_agency_feed(
    client: Client, admin: asyncpg.Connection, requests_env: dict[str, str]
) -> None:
    c, cis, m2m, _ = client
    sales = _staff(cis, SALES)
    await _ask(c, m2m, _lines(requests_env), request_suppliers=True)
    # a sell-price-only requote reuses the request: the events name the newest quote, the one the agency now holds
    newest = await _ask(c, m2m, _lines(requests_env), version=2, request_suppliers=True)
    (request,) = await _requests(admin)
    listed = await _ok(await c.get(f"{DESK}?status=open", headers=sales))
    assert [x["code"] for x in listed["items"]] == [request["code"]]
    detail = await _ok(await c.get(f"{DESK}/{request['code']}", headers=sales))
    assert len(detail["items"]) == 3 and detail["supplier_name"] == "Red River DMC"

    url = f"{DESK}/{request['code']}/answer"
    _refused(await c.post(url, json={"outcome": "confirmed"}, headers=sales), 422, "invalid_supplier_answer")
    body = {"outcome": "confirmed_new_net", "supplier_ref": "RR-77", "new_net_amount": "1100000.00",
            "new_net_currency": "vnd"}  # fmt: skip
    answered = await _ok(await c.post(url, json=body, headers=sales))
    assert answered == {"code": request["code"], "status": "confirmed_new_net", "events": 2, "final_quotes": 0,
                        "auto_accepted": 0}  # fmt: skip
    row = await admin.fetchrow("SELECT new_net_amount, new_net_currency, answered_by FROM booking.supplier_requests")
    assert (row["new_net_amount"], row["new_net_currency"], row["answered_by"]) == (Decimal("1100000.00"), "VND", SALES)

    feed = await _ok(await c.get("/b2b/v1/events", headers=_m2m(m2m)))
    status = [e for e in feed["items"] if e["type"] == "line.supplier_status"]
    assert {(e["line_ref"], e["supplier_state"], e["supplier_due_at"], e["quote_id"]) for e in status} == {
        ("tour", "price_changed", None, newest["quote_id"]),
        ("hotel", "price_changed", None, newest["quote_id"]),
    }

    withdrawn = await _ok(await c.post(f"{DESK}/{request['code']}/withdraw", headers=sales))
    assert withdrawn["status"] == "cancelled"
    states = await admin.fetch("SELECT line_ref, supplier_state FROM booking.v_supplier_request_lines")
    assert {r["supplier_state"] for r in states} == {"not_requested"}
    _refused(await c.post(f"{DESK}/{request['code']}/remind", headers=sales), 409, "supplier_request_closed")
    # AA-1411: an answered request may be answered again (the latest wins), a withdrawn one never
    again = await c.post(url, json={"outcome": "declined", "decline_code": "sold_out"}, headers=sales)
    _refused(again, 409, "supplier_request_closed")
    _refused(await c.get(f"{DESK}/SR-999999", headers=sales), 404, "supplier_request_not_found")


async def test_decline_and_remind_now(client: Client, admin: asyncpg.Connection, requests_env: dict[str, str]) -> None:
    c, cis, m2m, db = client
    sales = _staff(cis, SALES)
    await _ask(c, m2m, _lines(requests_env), request_suppliers=True)
    (request,) = await _requests(admin)
    await _ok(await c.post(f"{DESK}/{request['code']}/remind", headers=sales))
    assert await srm.run_tick(await db.pool()) == {"reminded": 1, "overdue": 0}
    declined = {"outcome": "declined", "decline_code": "sold_out"}
    await _ok(await c.post(f"{DESK}/{request['id']}/answer", json=declined, headers=sales))
    quote_id = await admin.fetchval("SELECT first_quote_id::text FROM booking.supplier_requests")
    async with (await db.pool()).acquire() as conn:
        states = await sr.line_states(conn, quote_id)
    assert {k: v["state"] for k, v in states.items()} == {"tour": "declined", "hotel": "declined"}
    _refused(await c.post(f"{DESK}/{request['code']}/withdraw", headers=sales), 409, "supplier_request_closed")
    _refused(await c.get(f"{DESK}?status=bogus", headers=sales), 422, "validation")
