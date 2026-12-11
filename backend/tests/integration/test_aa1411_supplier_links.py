"""AA-1411 (bk-096): the DMC's answer link end to end as role ``booking`` on PostgreSQL (the AA-973 fixtures and the
AA-1357 supplier request environment; all names invented).

The issue's Done-when on a held room whose supplier is asked:

1. the request e-mail carries a link; only the token's SHA-256 is stored; the page shows what is asked;
2. "Confirm" through the link takes the desk's path: the request is confirmed by ``supplier:link`` (audit actor type
   system), the line reads confirmed (the confirm gate passes), staff get one notification;
3. the same page sent twice writes once ("stale");
4. "Confirm with a new price" asks for the DMC's price hold (its contract states none), then re-prices the hold at
   once (the final quote, the agency's feed), keeping the hold no longer than the DMC holds its price;
5. a new net passed on never goes back to "as asked"; "Can't do it" declines and the decline alternatives answer;
6. a desk entry after the link answers wins and the audit history keeps every answer with the one it replaced;
7. an expired link, a withdrawn request and a booked one each show their kind page and write nothing;
8. (review) a yes with no reference typed never reads as the DMC's own reference; a declined request closes once the
   case moved on (quoted again, alternatives offered, the hold released): the old link and the desk change nothing.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import AsyncIterator
from decimal import Decimal
from typing import Any

import asyncpg
import httpx
import pytest
import pytest_asyncio

from app import audit, mailer
from app.b2b import supplier_request_links as links
from app.b2b import supplier_request_mail as srm
from app.b2b import supplier_requests as sr
from app.db import Database
from app.errors import Invalid
from app.settings import Settings
from tests.integration.conftest import apply_migrations
from tests.integration.test_aa1357_supplier_requests import requests_env  # noqa: F401 — fixture used by name
from tests.integration.test_aa1359_final_quote import _quote_and_hold
from tests.integration.test_bk020_b2b import (  # noqa: F401 — fixtures admin, client, plan are used by name
    SALES,
    _m2m,
    _ok,
    _staff,
    admin,
    client,
    plan,
)
from tests.integration.test_bk022_b2b import _feed, _room
from tests.staff_tokens import LocalCis, LocalM2M

FIXTURES = (admin, client, plan, requests_env)

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

Client = tuple[httpx.AsyncClient, LocalCis, LocalM2M, Database]
DESK = "/b2b-desk/supplier-requests"
BASE = "https://booking.example.test"
SETTINGS = Settings(
    database_url="postgresql://u@h/db", environment="dev", ses_from_address="noreply@example.test",
    staff_notify_email="staff@example.test", staff_admin_url=BASE,
)  # fmt: skip


@pytest_asyncio.fixture
async def links_env(
    migrated_admin_dsn: str, admin: asyncpg.Connection, requests_env: dict[str, str]
) -> AsyncIterator[dict[str, str]]:
    """bk-096 again after the AA-1357 environment re-ran bk-081 (whose guard keeps an answer fixed)."""
    conn = await asyncpg.connect(migrated_admin_dsn)
    try:
        await apply_migrations(conn, only=[96])
    finally:
        await conn.close()
    links.LIMITER.clear()
    yield requests_env


async def _request(admin: asyncpg.Connection, quote_id: str) -> dict[str, Any]:
    row = await admin.fetchrow(
        "SELECT r.id::text AS id, r.code, r.supplier_id::text AS supplier_id FROM booking.supplier_requests r"
        " JOIN booking.supplier_request_items i ON i.supplier_request_id = r.id WHERE i.quote_id = $1::uuid LIMIT 1",
        quote_id,
    )
    return dict(row)


async def _mailed_token(admin: asyncpg.Connection, pool: Any, request: dict[str, Any], reminder: int = 0) -> str:
    await admin.execute(
        "UPDATE booking.suppliers SET contact_email = 'res@heron-isle.test' WHERE id = $1::uuid", request["supplier_id"]
    )
    sent: list[mailer.Message] = []

    async def fake_send(message: mailer.Message) -> str:
        sent.append(message)
        return "msg-1411"

    out = await srm.run_mail(pool, SETTINGS, fake_send, request["id"], reminder)
    assert out["outcome"] == "sent"
    (message,) = sent
    found = re.search(re.escape(BASE) + r"/supplier-answer/([A-Za-z0-9_-]{43})", message.text)
    assert found and found.group(0) in message.html
    return found.group(1)


async def _audit(admin: asyncpg.Connection, request_id: str) -> list[dict[str, Any]]:
    rows = await admin.fetch(
        "SELECT actor_type, actor_ref, action, before, after FROM booking.audit_logs"
        " WHERE entity_type = 'supplier_request' AND entity_id = $1 AND action <> 'supplier_request.sent'"
        " ORDER BY created_at, id",
        request_id,
    )
    return [dict(r) for r in rows]


async def test_the_link_answers_take_the_desk_path(
    client: Client, admin: asyncpg.Connection, links_env: dict[str, str]
) -> None:
    c, cis, m2m, db = client
    pool = await db.pool()
    quote, hold = await _quote_and_hold(c, m2m, links_env, "L-1411")
    request = await _request(admin, quote["quote_id"])
    token = await _mailed_token(admin, pool, request)

    # 1. only the hash is stored; the page shows what is asked
    stored = await admin.fetchrow(
        "SELECT token_hash, mail_no, expires_at > now() + interval '13 days' AS long"
        " FROM booking.supplier_request_links WHERE supplier_request_id = $1::uuid",
        request["id"],
    )
    assert stored["token_hash"] == hashlib.sha256(token.encode()).hexdigest() and stored["mail_no"] == 0
    assert stored["long"] is True
    page = await links.view(pool, token)
    assert page["state"] == "open" and page["request"]["code"] == request["code"] and page["request"]["items"]
    assert page["needs_price_hold"] is True and page["answer"] is None

    # 2. confirm: the desk's path, actor supplier:link; the line is confirmed (the gate passes); staff are told
    saved = await links.answer(pool, token, {"choice": "confirm", "version": ""})
    assert saved["result"] == "saved" and saved["state"] == "answered" and saved["answer"]["via"] == "link"
    row = await admin.fetchrow(
        "SELECT status, answered_by, supplier_ref FROM booking.supplier_requests WHERE id = $1::uuid", request["id"]
    )
    assert dict(row) == {"status": "confirmed", "answered_by": "supplier:link", "supplier_ref": request["code"]}
    states = await admin.fetch(
        "SELECT supplier_state FROM booking.v_supplier_request_lines WHERE quote_id = $1::uuid", quote["quote_id"]
    )
    assert {r["supplier_state"] for r in states} == {"confirmed"}
    told = await admin.fetchval(
        "SELECT count(*) FROM booking.notifications WHERE type = 'supplier_request.link_answer' AND entity_id = $1",
        request["id"],
    )
    assert told == 1

    # 3. the same page again writes nothing
    stale = await links.answer(pool, token, {"choice": "decline", "version": ""})
    assert stale["result"] == "stale" and stale["answer"]["outcome"] == "confirmed"
    assert len(await _audit(admin, request["id"])) == 1

    # 4. a new price asks for the price hold, then re-prices the hold at once
    body = {"choice": "new_price", "new_net_amount": Decimal("1500000"), "new_net_currency": "VND",
            "version": saved["version"], "note": "Peak week"}  # fmt: skip
    with pytest.raises(Invalid):
        await links.answer(pool, token, body)
    priced = await links.answer(pool, token, {**body, "price_hold_hours": 48})
    assert priced["result"] == "saved" and priced["answer"]["price_hold_hours"] == 48
    final = (await _ok(await c.get(f"/b2b/v1/holds/{hold['hold_id']}", headers=_m2m(m2m))))["final_quote"]
    assert final["status"] == "applied" and final["direction"] == "higher"
    kept = await admin.fetchval(
        "SELECT terms_basis -> 'dmc' ->> 'source' FROM booking.b2b_final_quotes WHERE hold_id = $1::uuid",
        hold["hold_id"],
    )
    assert kept == "dmc_answer"
    feed = await _feed(c, m2m)
    assert [e["quote_id"] for e in feed["items"] if e["type"] == "hold.final_quote"] == [final["quote_id"]]

    # 5. passed on: no way back to "as asked"; "can't do it" declines and the alternatives answer
    assert priced["can_confirm_as_asked"] is False
    back = await links.answer(pool, token, {"choice": "confirm", "version": priced["version"]})
    assert back["result"] == "new_net_passed_on" and back["answer"]["outcome"] == "confirmed_new_net"
    declined = await links.answer(pool, token, {"choice": "decline", "decline_reason": "sold_out",
                                                "version": priced["version"]})  # fmt: skip
    assert declined["result"] == "saved" and declined["answer"]["decline_code"] == "sold_out"
    sales = _staff(cis, SALES)
    alternatives = await c.get(f"{DESK}/{request['code']}/alternatives", headers=sales)
    assert alternatives.status_code == 200, alternatives.text

    # 6. the desk answers after the link: the latest wins, the history keeps every answer
    desk = {"outcome": "confirmed", "supplier_ref": "HI-77", "note": "Phoned the supplier"}
    await _ok(await c.post(f"{DESK}/{request['code']}/answer", json=desk, headers=sales))
    detail = await _ok(await c.get(f"{DESK}/{request['code']}", headers=sales))
    assert (detail["status"], detail["answered_by"], detail["answer_note"]) == ("confirmed", SALES,
                                                                                "Phoned the supplier")  # fmt: skip
    history = await _audit(admin, request["id"])
    assert [(h["actor_type"], h["actor_ref"], h["action"]) for h in history] == [
        ("system", "supplier:link", "supplier_request.confirmed"),
        ("system", "supplier:link", "supplier_request.confirmed_new_net"),
        ("system", "supplier:link", "supplier_request.declined"),
        ("staff", SALES, "supplier_request.confirmed"),
    ]
    assert '"status": "declined"' in history[-1]["before"] and '"via": "desk"' in history[-1]["after"]
    page = await links.view(pool, token)
    assert page["answer"]["via"] == "desk" and page["answer"]["supplier_ref"] == "HI-77"


async def test_expired_withdrawn_and_booked_links_write_nothing(
    client: Client, admin: asyncpg.Connection, links_env: dict[str, str]
) -> None:
    c, cis, m2m, db = client
    pool = await db.pool()
    sales = _staff(cis, SALES)
    quote, hold = await _quote_and_hold(c, m2m, links_env, "L-1411-B")
    request = await _request(admin, quote["quote_id"])
    token = await _mailed_token(admin, pool, request, reminder=1)

    async with admin.transaction():
        owner = await admin.fetchval("SELECT nspowner::regrole::text FROM pg_namespace WHERE nspname = 'booking'")
        await admin.execute(f'SET LOCAL ROLE "{owner}"')
        await admin.execute(
            "UPDATE booking.supplier_request_links SET created_at = now() - interval '20 days',"
            " expires_at = now() - interval '1 minute' WHERE supplier_request_id = $1::uuid",
            request["id"],
        )
    expired = await links.answer(pool, token, {"choice": "confirm", "version": ""})
    assert expired["state"] == "expired" and expired["result"] is None
    assert (
        await admin.fetchval("SELECT status FROM booking.supplier_requests WHERE id = $1::uuid", request["id"])
        == "open"
    )

    # a fresh e-mail (the next reminder) carries a working link; the supplier confirms, the agency books
    fresh = await _mailed_token(admin, pool, request, reminder=2)
    assert (await links.answer(pool, fresh, {"choice": "confirm", "version": ""}))["result"] == "saved"
    held = await _ok(await c.get(f"/b2b/v1/holds/{hold['hold_id']}", headers=_m2m(m2m)))
    await _ok(
        await c.post(f"/b2b/v1/holds/{hold['hold_id']}/confirm", json={"price_hash": held["price_hash"]},
                     headers=_m2m(m2m, "l-1411-b-confirm")),
        201,
    )  # fmt: skip
    shown = await links.view(pool, fresh)
    locked = await links.answer(pool, fresh, {"choice": "decline", "version": shown["version"]})
    assert shown["state"] == "locked"
    assert locked["state"] == "locked" and locked["result"] is None
    refused = await c.post(f"{DESK}/{request['code']}/answer", json={"outcome": "declined", "decline_code": "other"},
                           headers=sales)  # fmt: skip
    assert refused.status_code == 409 and refused.json()["detail"] == "supplier_answer_locked"

    # a withdrawn request: the kind "closed" page
    quote2, _ = await _quote_and_hold(c, m2m, links_env, "L-1411-C")
    other = await _request(admin, quote2["quote_id"])
    token2 = await _mailed_token(admin, pool, other)
    await _ok(await c.post(f"{DESK}/{other['code']}/withdraw", headers=sales))
    closed = await links.view(pool, token2)
    assert closed["state"] == "closed" and closed["request"] == {
        "code": other["code"],
        "supplier_name": closed["request"]["supplier_name"],
    }
    assert (await links.answer(pool, token2, {"choice": "confirm", "version": ""}))["result"] is None
    unknown = await links.view(pool, links.new_token())
    assert unknown["state"] == "unknown" and unknown["request"] is None


async def _moved_on_closes(c: httpx.AsyncClient, sales: dict[str, str], pool: Any, token: str, code: str) -> None:
    """The old link shows the kind "closed" page and writes nothing; the desk's change is a friendly 409."""
    page = await links.view(pool, token)
    assert page["state"] == "closed" and page["answer"]["outcome"] == "declined"
    after = await links.answer(pool, token, {"choice": "confirm", "version": page["version"]})
    assert after["state"] == "closed" and after["answer"]["outcome"] == "declined"
    refused = await c.post(f"{DESK}/{code}/answer", json={"outcome": "confirmed", "supplier_ref": "LATE-1"},
                           headers=sales)  # fmt: skip
    assert refused.status_code == 409 and refused.json()["detail"] == "supplier_request_moved_on"


async def test_no_reference_and_a_declined_request_whose_case_moved_on(
    client: Client, admin: asyncpg.Connection, links_env: dict[str, str]
) -> None:
    c, cis, m2m, db = client
    pool = await db.pool()
    sales = _staff(cis, SALES)

    # a yes with no reference: the request code stands in, never shown as the DMC's reference
    quote, _ = await _quote_and_hold(c, m2m, links_env, "L-1411-D")
    request = await _request(admin, quote["quote_id"])
    token = await _mailed_token(admin, pool, request)
    saved = await links.answer(pool, token, {"choice": "confirm", "version": ""})
    assert saved["result"] == "saved" and saved["answer"]["supplier_ref"] is None
    detail = await _ok(await c.get(f"{DESK}/{request['code']}", headers=sales))
    assert detail["status"] == "confirmed" and detail["supplier_ref"] is None
    async with pool.acquire() as conn:
        assert (await sr.find(conn, request["code"]))["supplier_ref"] is None
        assert await conn.fetchval(
            "SELECT NULLIF(supplier_ref, code) IS NULL AS hidden FROM booking.supplier_requests WHERE id = $1::uuid",
            request["id"],
        )

    # the DMC declines, then the agency quotes the proposal again (asking the same supplier anew)
    declined = await links.answer(pool, token, {"choice": "decline", "version": saved["version"]})
    assert declined["result"] == "saved" and declined["state"] == "answered"
    again = {"proposal_ref": "L-1411-D", "proposal_version": 2, "currency": "USD", "lines": [_room(links_env["room"])],
             "request_suppliers": True}  # fmt: skip
    await _ok(await c.post("/b2b/v1/quotes", json=again, headers=_m2m(m2m)), 201)
    fresh = await admin.fetchval(
        "SELECT count(*) FROM booking.supplier_requests WHERE proposal_ref = 'L-1411-D' AND status = 'open'"
    )
    assert fresh == 1
    await _moved_on_closes(c, sales, pool, token, request["code"])

    # staff offered the agency alternatives after a decline
    quote_e, _ = await _quote_and_hold(c, m2m, links_env, "L-1411-E")
    other = await _request(admin, quote_e["quote_id"])
    token_e = await _mailed_token(admin, pool, other)
    assert (await links.answer(pool, token_e, {"choice": "decline", "version": ""}))["result"] == "saved"
    assert (await links.view(pool, token_e))["state"] == "answered"
    async with admin.transaction():
        owner = await admin.fetchval("SELECT nspowner::regrole::text FROM pg_namespace WHERE nspname = 'booking'")
        await admin.execute(f'SET LOCAL ROLE "{owner}"')
        await audit.record(
            admin, actor_type="staff", actor_ref=SALES, action="supplier_request.alternatives_offered",
            entity_type="supplier_request", entity_id=other["id"], after={"component_ids": ["x"]},
        )  # fmt: skip
    await _moved_on_closes(c, sales, pool, token_e, other["code"])

    # the agency released its hold after the decline
    quote_f, hold_f = await _quote_and_hold(c, m2m, links_env, "L-1411-F")
    third = await _request(admin, quote_f["quote_id"])
    token_f = await _mailed_token(admin, pool, third)
    assert (await links.answer(pool, token_f, {"choice": "decline", "version": ""}))["result"] == "saved"
    assert (await c.delete(f"/b2b/v1/holds/{hold_f['hold_id']}", headers=_m2m(m2m))).status_code == 204
    await _moved_on_closes(c, sales, pool, token_f, third["code"])
