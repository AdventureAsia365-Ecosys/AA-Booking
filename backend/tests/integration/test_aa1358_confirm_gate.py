"""AA-1358 (Jira PR-33 step 3 to 4): AA confirms an agency booking only once every supplier of it confirmed, end to end
as role ``booking`` on PostgreSQL (the AA-973 fixtures and the AA-1357 supplier request environment).

The agency's confirm of a hold whose room supplier has not answered is 409 ``supplier_not_confirmed`` with the open line
(no supplier name, one audit row, no trip case); staff see the hold on the "Waiting for suppliers" list, record the
supplier's yes, and the confirm passes (the room then goes to the on-request desk, where accepting it is allowed). An
administrator may book and accept before the supplier answered, with a reason (the staff desk only). The bk-020 flow
covers a quote that never asked (staff ask the hold's suppliers).

Review fixes: a room the quote answered available but the hold held on request (its allotment was used up in between)
blocks the confirm until staff ask its supplier from the hold and the supplier says yes; a supplier booking confirmed
on the Suppliers tab answers its line even when no supplier request confirmed it (an administrator override).
"""

from __future__ import annotations

from collections.abc import AsyncIterator

import asyncpg
import httpx
import pytest
import pytest_asyncio

from app.db import Database
from tests.integration import ops
from tests.integration.test_aa1357_supplier_requests import requests_env  # noqa: F401 — fixture used by name
from tests.integration.test_bk020_b2b import (  # noqa: F401 — fixtures admin, client, plan are used by name
    ADMIN,
    DAY1,
    SALES,
    _hold_body,
    _m2m,
    _ok,
    _problem,
    _staff,
    admin,
    client,
    plan,
)
from tests.integration.test_bk022_b2b import _feed, _room
from tests.staff_tokens import LocalCis, LocalM2M

FIXTURES = (admin, client, plan, requests_env)  # the AA-973 and AA-1357 fixtures, used by name below

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

Client = tuple[httpx.AsyncClient, LocalCis, LocalM2M, Database]
REASON = "Supplier confirmed by phone, reference HN-1358"
# bk-047 outbox event types (test_aa1075_booking_ops NEW_EVENTS): a staff desk entry writes booking.created_by_aa.
BK047_EVENTS = ["booking.created_by_aa", "booking.line_reduced", "booking.fee_changed"]


@pytest_asyncio.fixture(autouse=True)
async def _desk_audit_cleanup(admin: asyncpg.Connection) -> AsyncIterator[None]:  # noqa: F811
    """The desk's line audit rows these tests write are removed afterwards: test_bk022_b2b reads every
    ``b2b_line.*`` row of the database (it runs after this file in one process). So are the outbox rows of the bk-047
    event types the desk entries write: test_bk001 / bk013 / bk016 / bk018 re-run every migration, and the older
    outbox CHECKs (before bk-047) refuse a ``booking.created_by_aa`` row."""
    yield
    async with admin.transaction():
        owner = await admin.fetchval("SELECT nspowner::regrole::text FROM pg_namespace WHERE nspname = 'booking'")
        await admin.execute(f'SET LOCAL ROLE "{owner}"')
        await admin.execute("DELETE FROM booking.audit_logs WHERE action LIKE 'b2b_line.%'")
        await admin.execute("DELETE FROM booking.outbox WHERE event_type = ANY($1::text[])", BK047_EVENTS)


async def test_a_room_waits_for_its_supplier_before_aa_confirms(
    client: Client, admin: asyncpg.Connection, requests_env: dict[str, str]
) -> None:
    """AA-1358 (PR-33 step 3 to 4): the room's supplier is asked at the quote; AA's confirm is refused with the open
    line until the supplier confirms."""
    c, cis, m2m, _ = client
    sales = _staff(cis, SALES)
    body = {"proposal_ref": "B3-4", "proposal_version": 1, "currency": "USD", "lines": [_room(requests_env["room"])],
            "request_suppliers": True}  # fmt: skip
    quote = await _ok(await c.post("/b2b/v1/quotes", json=body, headers=_m2m(m2m)), 201)
    assert quote["lines"][0]["supplier_request"]["state"] == "waiting"
    hold = await _ok(await c.post("/b2b/v1/holds", json=_hold_body(quote, "B3-4"), headers=_m2m(m2m, "b3-4-hold")), 201)
    url = f"/b2b/v1/holds/{hold['hold_id']}/confirm"
    confirm = {"price_hash": quote["price_hash"]}
    refused = _problem(await c.post(url, json=confirm, headers=_m2m(m2m, "b3-4-conf")), 409, "supplier_not_confirmed")
    [line] = refused["lines"]
    assert line["line_ref"] == "room" and line["supplier_state"] == "waiting" and line["due_at"]
    assert "Red River" not in str(refused)  # never a supplier name to the agency
    audits = await admin.fetchval(
        "SELECT count(*) FROM booking.audit_logs WHERE action = 'b2b_hold.confirm_refused' AND entity_id = $1::uuid",
        hold["hold_id"],
    )
    assert audits == 1
    assert await admin.fetchval("SELECT count(*) FROM booking.trip_cases WHERE source_id = 'B3-4'") == 0

    # Staff see the hold waiting, with its request.
    gate = await _ok(await c.get("/b2b-desk/supplier-gate", headers=sales))
    [item] = [i for i in gate["items"] if i["hold_id"] == hold["hold_id"]]
    assert item["ready"] is False and item["lines"][0]["basis"] == "supplier"
    # S303 polish: the line and the hold read as the hotel room and its dates, not as ids.
    assert item["lines"][0]["title"] == "Hanoi Emerald · Deluxe" and item["title"] == "Hanoi Emerald · Deluxe"
    assert item["lines"][0]["service_date"] == item["start_date"] == DAY1 and item["lines"][0]["days"] is None
    assert item["end_date"] == DAY1
    [request] = item["lines"][0]["requests"]
    assert request["supplier_name"] == "Red River DMC" and request["status"] == "open"
    answer = {"outcome": "confirmed", "supplier_ref": "RR-77"}
    await _ok(await c.post(f"/b2b-desk/supplier-requests/{request['code']}/answer", json=answer, headers=sales))

    booking = await _ok(await c.post(url, json=confirm, headers=_m2m(m2m, "b3-4-conf")), 201)
    # B2B desk UX (tech lead decision 2): its supplier said yes, so the confirm accepts the room by itself; it never
    # waits on the on-request desk for a second click (it is listed as answered, by the system).
    assert booking["lines"] == [{"line_ref": "room", "status": "confirmed"}]
    page = await _ok(await c.get("/b2b-desk/on-request", headers=sales))
    assert [i["line_ref"] for i in page["items"] if i["hold_id"] == hold["hold_id"]] == []
    answered = await _ok(await c.get("/b2b-desk/on-request?state=answered", headers=sales))
    [line] = [i for i in answered["items"] if i["hold_id"] == hold["hold_id"]]
    assert line["status"] == "confirmed" and line["auto_accepted"] is True and line["answered_by"] is None
    line_url = f"/b2b-desk/on-request/{hold['hold_id']}/lines/room/accept"
    accepted = await _ok(await c.post(line_url, headers=sales))  # the same answer again: unchanged
    assert accepted["status"] == "confirmed" and accepted["answered_at"] == line["answered_at"]
    feed = await _feed(c, m2m)
    types = [(e["type"], e["line_ref"]) for e in feed["items"]]
    assert types.index(("line.supplier_status", "room")) < types.index(("line.confirmed", "room"))


async def test_desk_accept_without_the_suppliers_yes_is_an_administrator_override(
    client: Client, admin: asyncpg.Connection, requests_env: dict[str, str]
) -> None:
    """A booking an administrator entered before the supplier answered (staff desk, override reason): the room waits
    on the desk; sales cannot accept it (409), the administrator can, with a reason kept in the audit log."""
    c, cis, m2m, _ = client
    boss, sales = _staff(cis, ADMIN), _staff(cis, SALES)
    entry = {"partner_id": requests_env["partner"], "agency_ref": "AG-1358", "currency": "USD",
             "lines": [_room(requests_env["room"])]}  # fmt: skip
    short = await c.post("/b2b-desk/entries", json={**entry, "supplier_override_reason": "too short"},
                         headers={**boss, "Idempotency-Key": "desk-1358-0"})  # fmt: skip
    assert short.status_code == 422, short.text
    refused = await c.post("/b2b-desk/entries", json=entry, headers={**boss, "Idempotency-Key": "desk-1358-1"})
    assert refused.status_code == 409 and refused.json()["detail"] == "supplier_not_confirmed", refused.text
    by_sales = await c.post("/b2b-desk/entries", json={**entry, "supplier_override_reason": REASON},
                            headers={**sales, "Idempotency-Key": "desk-1358-2"})  # fmt: skip
    assert by_sales.status_code == 403, by_sales.text
    booked = await _ok(await c.post("/b2b-desk/entries", json={**entry, "supplier_override_reason": REASON},
                                    headers={**boss, "Idempotency-Key": "desk-1358-3"}), 201)  # fmt: skip
    assert booked["status"] == "booked"
    line_url = f"/b2b-desk/on-request/{booked['hold_id']}/lines/room/accept"
    blocked = await c.post(line_url, headers=sales)
    assert blocked.status_code == 409 and blocked.json()["supplier_state"] == "waiting", blocked.text
    accepted = await _ok(await c.post(line_url, json={"override_reason": REASON}, headers=boss))
    assert accepted["status"] == "confirmed"
    actions = await admin.fetch(
        "SELECT action, after->>'reason' AS reason, after->>'supplier_override' AS line_reason FROM booking.audit_logs"
        " WHERE (action = 'b2b_hold.supplier_gate_overridden' AND entity_id = $1::uuid)"
        " OR (action = 'b2b_line.accepted' AND entity_id = $2::uuid) ORDER BY action",
        booked["hold_id"],
        booked["trip_case"]["id"],
    )
    assert [(a["action"], a["reason"] or a["line_reason"]) for a in actions] == [  # one row each (key order)
        ("b2b_hold.supplier_gate_overridden", REASON),
        ("b2b_line.accepted", REASON),
    ]


async def test_a_room_held_on_request_after_the_quote_said_available_waits_for_its_supplier(
    client: Client, admin: asyncpg.Connection, requests_env: dict[str, str]
) -> None:
    """Review fix: the quote answered the room ``available`` (an allotment had a room left, simulated by writing the
    stored answer), the hold re-checks the allotment and holds it ``on_request``. The quote never asked its supplier;
    the confirm is refused (``not_requested``), staff ask the hold's suppliers, the supplier says yes, the confirm
    passes."""
    c, cis, m2m, _ = client
    sales = _staff(cis, SALES)
    body = {"proposal_ref": "B3-5", "proposal_version": 1, "currency": "USD", "lines": [_room(requests_env["room"])]}
    # The quote answered the room "available" (an allotment of the pricing DMC had a room left), so it asked nobody:
    # simulated by a quote that asks nobody and its stored answer written as available.
    quote = await _ok(await c.post("/b2b/v1/quotes", json=body, headers=_m2m(m2m)), 201)
    await admin.execute(
        "UPDATE booking.b2b_quote_lines SET availability = 'available' WHERE quote_id = $1::uuid", quote["quote_id"]
    )
    hold = await _ok(await c.post("/b2b/v1/holds", json=_hold_body(quote, "B3-5"), headers=_m2m(m2m, "b3-5-hold")), 201)
    assert [x["line_status"] for x in hold["lines"]] == ["on_request"]  # no allotment covers it at the hold
    url = f"/b2b/v1/holds/{hold['hold_id']}/confirm"
    confirm = {"price_hash": quote["price_hash"]}
    refused = _problem(await c.post(url, json=confirm, headers=_m2m(m2m, "b3-5-conf")), 409, "supplier_not_confirmed")
    assert refused["lines"] == [{"line_ref": "room", "supplier_state": "not_requested", "due_at": None}]

    gate = await _ok(await c.get("/b2b-desk/supplier-gate", headers=sales))
    [item] = [i for i in gate["items"] if i["hold_id"] == hold["hold_id"]]
    assert [(x["basis"], x["blocking"], x["requests"]) for x in item["lines"]] == [("supplier", True, [])]
    asked = await _ok(await c.post(f"/b2b-desk/supplier-gate/{hold['hold_id']}/ask", headers=sales))
    [request] = asked["lines"][0]["requests"]
    assert asked["lines"][0]["supplier_state"] == "waiting" and request["supplier_name"] == "Red River DMC"
    answer = {"outcome": "confirmed", "supplier_ref": "RR-78"}
    await _ok(await c.post(f"/b2b-desk/supplier-requests/{request['code']}/answer", json=answer, headers=sales))
    booking = await _ok(await c.post(url, json=confirm, headers=_m2m(m2m, "b3-5-conf")), 201)
    assert booking["lines"] == [{"line_ref": "room", "status": "confirmed"}]  # desk UX: accepted on the supplier's yes


async def test_a_supplier_booking_confirm_answers_a_line_no_request_confirmed(
    client: Client, admin: asyncpg.Connection, requests_env: dict[str, str]
) -> None:
    """Review fix: an administrator booked before the supplier answered (override); staff then book the room with the
    supplier on the Suppliers tab and record its confirmation: the line is accepted (no supplier gate on that path)."""
    c, cis, m2m, _ = client
    boss, sales = _staff(cis, ADMIN), _staff(cis, SALES)
    entry = {"partner_id": requests_env["partner"], "agency_ref": "AG-1358-SB", "currency": "USD",
             "lines": [_room(requests_env["room"])], "supplier_override_reason": REASON}  # fmt: skip
    try:
        booked = await _ok(await c.post("/b2b-desk/entries", json=entry,
                                        headers={**boss, "Idempotency-Key": "desk-1358-sb"}), 201)  # fmt: skip
        case_id = booked["trip_case"]["id"]
        made = await _ok(await c.post(f"/trip-cases/{case_id}/supplier-bookings/generate", headers=sales))
        [sb] = made["items"]
        assert sb["b2b_line"] == {"hold_id": booked["hold_id"], "line_ref": "room", "status": "on_request"}
        await _ok(await c.post(f"/supplier-bookings/{sb['id']}/request", headers=sales))
        done = await _ok(await c.post(f"/supplier-bookings/{sb['id']}/confirm", json={"confirmation_ref": "RR-SB-1"},
                                      headers=sales))  # fmt: skip
        assert done["status"] == "confirmed" and done["b2b_line"]["status"] == "confirmed"
    finally:
        await ops.purge_ops(admin)
