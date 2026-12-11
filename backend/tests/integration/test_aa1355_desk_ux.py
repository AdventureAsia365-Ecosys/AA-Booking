"""B2B desk UX, phase 1 (the approval-UX advisory of 05/12/2026), end to end as role ``booking`` on PostgreSQL (the
AA-973 fixtures and the AA-1357 supplier request environment). All names are invented.

- **Auto-accept** (tech lead decision 2): a line still on the desk (here an administrator booked before the supplier
  answered) is accepted by the system the moment its supplier's yes is recorded (audit actor ``system``, the agency's
  feed gets ``line.confirmed``); its supplier booking may still decline it afterwards. A line accepted at the
  agency's confirm keeps the Suppliers tab usable: a pending / requested booking of it is cancelled by staff (the
  line stays confirmed, nothing new for the agency) and a later booking's decline still declines it.
- **Answer preview**: the price the drawer shows before saving equals the final quote the answer then applies.
- **Counts match lists, test data hidden**: every tile / tab badge of the desk header equals the length of the list
  it stands for; a synthetic agency's requests and a superseded request are left out of both until "Show test data".
- **Remind selected**: one call, a result per request; an answered one is skipped with its reason.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from decimal import Decimal
from typing import Any

import asyncpg
import httpx
import pytest
import pytest_asyncio

from app.catalog import liveness
from app.db import Database
from tests.integration import ops
from tests.integration.test_aa1357_supplier_requests import requests_env  # noqa: F401 — fixture used by name
from tests.integration.test_aa1359_final_quote import _quote_and_hold, _request_code
from tests.integration.test_bk020_b2b import (  # noqa: F401 — fixtures admin, client, plan are used by name
    ADMIN,
    SALES,
    TENANT,
    _hold_body,
    _m2m,
    _ok,
    _staff,
    admin,
    client,
    plan,
)
from tests.integration.test_bk022_b2b import _book, _feed, _room
from tests.staff_tokens import LocalCis, LocalM2M

FIXTURES = (admin, client, plan, requests_env)  # the AA-973 and AA-1357 fixtures, used by name below

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

Client = tuple[httpx.AsyncClient, LocalCis, LocalM2M, Database]
DESK = "/b2b-desk/supplier-requests"
REASON = "Supplier confirmed on the phone, reference KB-1355"
BK047_EVENTS = ["booking.created_by_aa", "booking.line_reduced", "booking.fee_changed"]
ACCOUNT_COLUMNS = (
    "tenant_id uuid, name text, account_status text, suspend_reason text, in_service boolean, kind text, "
    "is_pilot boolean, trade_book boolean, is_synthetic boolean"
)


@pytest_asyncio.fixture(autouse=True)
async def _cleanup(admin: asyncpg.Connection) -> AsyncIterator[None]:  # noqa: F811
    """test_bk022_b2b reads every ``b2b_line.*`` audit row and older migrations refuse the bk-047 outbox types (as
    test_aa1358_confirm_gate); the CIS account stand-in goes, so other modules see no view."""
    liveness.reset_cache()
    yield
    async with admin.transaction():
        owner = await admin.fetchval("SELECT nspowner::regrole::text FROM pg_namespace WHERE nspname = 'booking'")
        await admin.execute(f'SET LOCAL ROLE "{owner}"')
        await admin.execute("DELETE FROM booking.audit_logs WHERE action LIKE 'b2b_line.%'")
        await admin.execute("DELETE FROM booking.outbox WHERE event_type = ANY($1::text[])", BK047_EVENTS)
    await admin.execute("DROP TABLE IF EXISTS catalog.v_tenant_account_v1")
    liveness.reset_cache()


async def _account(admin: asyncpg.Connection, synthetic: bool) -> None:  # noqa: F811
    """The CIS account view (CIS 357 + 401 columns), stood in by a table, with the test agency's tenant."""
    await admin.execute("DROP TABLE IF EXISTS catalog.v_tenant_account_v1")
    await admin.execute(f"CREATE TABLE catalog.v_tenant_account_v1 ({ACCOUNT_COLUMNS})")
    await admin.execute("GRANT SELECT ON catalog.v_tenant_account_v1 TO booking")
    await admin.execute(
        "INSERT INTO catalog.v_tenant_account_v1 VALUES ($1::uuid, 'Kestrel Bay Travel', 'active', NULL, true,"
        " 'agency', false, true, $2)",
        TENANT,
        synthetic,
    )
    liveness.reset_cache()


async def test_a_supplier_yes_accepts_a_line_waiting_on_the_desk(
    client: Client,
    admin: asyncpg.Connection,  # noqa: F811
    requests_env: dict[str, str],  # noqa: F811
) -> None:
    c, cis, m2m, _ = client
    boss, sales = _staff(cis, ADMIN), _staff(cis, SALES)
    entry = {"partner_id": requests_env["partner"], "agency_ref": "AG-1355", "currency": "USD",
             "lines": [_room(requests_env["room"])], "supplier_override_reason": REASON}  # fmt: skip
    try:
        booked = await _ok(await c.post("/b2b-desk/entries", json=entry,
                                        headers={**boss, "Idempotency-Key": "desk-1355-1"}), 201)  # fmt: skip
        hold_id = booked["hold_id"]
        page = await _ok(await c.get("/b2b-desk/on-request", headers=sales))
        assert [i["line_ref"] for i in page["items"] if i["hold_id"] == hold_id] == ["room"]
        listed = await _ok(await c.get(DESK, headers=sales))
        [request] = [r for r in listed["items"] if r["proposal_ref"] == "AG-1355"]
        # What is asked, on the row: the room, its date, the party; no need to open the request.
        assert request["first_item"] and request["item_count"] == 1 and request["party_size"] == 2
        assert request["start_date"] and request["nights"] == 1 and request["test_data"] is False

        yes = {"outcome": "confirmed", "supplier_ref": "KB-1"}
        answered = await _ok(await c.post(f"{DESK}/{request['code']}/answer", json=yes, headers=sales))
        assert answered["auto_accepted"] == 1
        done = await _ok(await c.get("/b2b-desk/on-request?state=answered", headers=sales))
        [line] = [i for i in done["items"] if i["hold_id"] == hold_id]
        assert line["status"] == "confirmed" and line["auto_accepted"] is True and line["answered_by"] is None
        actor = await admin.fetchrow(
            "SELECT actor_type, actor_ref, after->>'auto_rule' AS rule FROM booking.audit_logs"
            " WHERE action = 'b2b_line.accepted' AND entity_id = $1::uuid",
            booked["trip_case"]["id"],
        )
        assert (actor["actor_type"], actor["actor_ref"]) == ("system", "system:supplier_confirmation")
        # AA-1405: the decision's row carries the rule marker (Decided by rules on Today), written in the same answer
        assert actor["rule"] == "supplier_full_confirm"
        feed = await _feed(c, m2m)
        assert ("line.confirmed", "room") in [(e["type"], e["line_ref"]) for e in feed["items"]]

        # The supplier's later no to the booking itself still declines the line (only a system accept reopens).
        case_id = booked["trip_case"]["id"]
        [sb] = (await _ok(await c.post(f"/trip-cases/{case_id}/supplier-bookings/generate", headers=sales)))["items"]
        await _ok(await c.post(f"/supplier-bookings/{sb['id']}/request", headers=sales))
        out = await _ok(await c.post(f"/supplier-bookings/{sb['id']}/decline", json={"decline_code": "sold_out"},
                                     headers=sales))  # fmt: skip
        assert out["b2b_line"]["status"] == "declined"
    finally:
        await ops.purge_ops(admin)


async def test_a_line_accepted_at_the_agency_confirm_keeps_its_supplier_bookings_cancellable(
    client: Client,
    admin: asyncpg.Connection,  # noqa: F811
    requests_env: dict[str, str],  # noqa: F811
) -> None:
    c, cis, m2m, _ = client
    sales = _staff(cis, SALES)
    try:
        # The suppliers said yes before the agency confirmed: the confirm itself accepts the line (no staff member).
        booking = await _book(c, m2m, "UX-SB", [_room(requests_env["room"])], admin)
        case_id, hold_id = booking["booking_id"], booking["hold_id"]
        done = await _ok(await c.get("/b2b-desk/on-request?state=answered", headers=sales))
        [line] = [i for i in done["items"] if i["hold_id"] == hold_id]
        assert line["status"] == "confirmed" and line["auto_accepted"] is True

        generate = f"/trip-cases/{case_id}/supplier-bookings/generate"
        [sb] = (await _ok(await c.post(generate, headers=sales)))["items"]
        assert sb["b2b_line"] == {"hold_id": hold_id, "line_ref": "room", "status": "confirmed"}
        await _ok(await c.post(f"/supplier-bookings/{sb['id']}/request", headers=sales))
        # A wrong or duplicate booking is withdrawn; the agency was told yes and hears nothing new.
        gone = await _ok(await c.post(f"/supplier-bookings/{sb['id']}/cancel", json={"reason": "duplicate booking"},
                                      headers=sales))  # fmt: skip
        assert gone["status"] == "cancelled" and gone["b2b_line"]["status"] == "confirmed"
        feed = (await _feed(c, m2m))["items"]
        types = [(e["type"], e.get("line_ref")) for e in feed if e.get("booking_id") == case_id]
        assert ("line.declined", "room") not in types

        # The next booking of the line, declined by its supplier, still declines the line for the agency.
        page = await _ok(await c.post(generate, headers=sales))
        [again] = [i for i in page["items"] if i["status"] == "pending"]
        await _ok(await c.post(f"/supplier-bookings/{again['id']}/request", headers=sales))
        out = await _ok(await c.post(f"/supplier-bookings/{again['id']}/decline", json={"decline_code": "sold_out"},
                                     headers=sales))  # fmt: skip
        assert out["b2b_line"]["status"] == "declined"
        feed = await _feed(c, m2m)
        assert ("line.declined", "room") in [(e["type"], e.get("line_ref")) for e in feed["items"]]
    finally:
        await ops.purge_ops(admin)


async def test_the_preview_is_the_price_the_answer_applies(
    client: Client,
    admin: asyncpg.Connection,  # noqa: F811
    requests_env: dict[str, str],  # noqa: F811
) -> None:
    c, cis, m2m, _ = client
    sales = _staff(cis, SALES)
    quote, hold = await _quote_and_hold(c, m2m, requests_env, "UX-PREVIEW")
    code = await _request_code(admin, quote["quote_id"])
    body = {"new_net_amount": "1500000.00", "new_net_currency": "VND"}
    preview = await _ok(await c.get(f"{DESK}/{code}/preview", params=body, headers=sales))
    [shown] = preview["quotes"]
    assert shown["hold_id"] == hold["hold_id"] and shown["direction"] == "higher"
    assert Decimal(shown["current_total"]) == Decimal(quote["total_b2b_price"]["amount"])
    as_asked = await _ok(await c.get(f"{DESK}/{code}/preview", headers=sales))
    assert as_asked["quotes"][0]["new_total"] == as_asked["quotes"][0]["current_total"]
    assert await admin.fetchval("SELECT count(*) FROM booking.b2b_final_quotes") == 0  # a dry run

    answer = {"outcome": "confirmed_new_net", "supplier_ref": "KB-2", **body}
    await _ok(await c.post(f"{DESK}/{code}/answer", json=answer, headers=sales))
    final = await admin.fetchval(
        "SELECT final_total FROM booking.b2b_final_quotes WHERE hold_id = $1::uuid", hold["hold_id"]
    )
    assert Decimal(final) == Decimal(shown["new_total"])
    closed = await c.get(f"{DESK}/{code}/preview", params=body, headers=sales)
    assert closed.status_code == 409 and closed.json()["detail"] == "supplier_request_closed"


async def _ask(c: httpx.AsyncClient, m2m: LocalM2M, env: dict[str, str], ref: str) -> dict[str, Any]:
    body = {"proposal_ref": ref, "proposal_version": 1, "currency": "USD", "lines": [_room(env["room"])],
            "request_suppliers": True}  # fmt: skip
    return await _ok(await c.post("/b2b/v1/quotes", json=body, headers=_m2m(m2m)), 201)


async def _overdue(admin: asyncpg.Connection, ref: str) -> None:  # noqa: F811
    """Move a request's due time into the past (the bk-081 guard keeps it fixed: off for this one update)."""
    async with admin.transaction():
        owner = await admin.fetchval("SELECT nspowner::regrole::text FROM pg_namespace WHERE nspname = 'booking'")
        await admin.execute(f'SET LOCAL ROLE "{owner}"')
        await admin.execute("ALTER TABLE booking.supplier_requests DISABLE TRIGGER supplier_requests_guard")
        await admin.execute(
            "UPDATE booking.supplier_requests SET sent_at = now() - interval '30 hours',"
            " due_at = now() - interval '1 hour' WHERE proposal_ref = $1",
            ref,
        )
        await admin.execute("ALTER TABLE booking.supplier_requests ENABLE TRIGGER supplier_requests_guard")


async def _lengths(c: httpx.AsyncClient, staff: dict[str, str], test: bool) -> dict[str, int]:
    q = "include_test=true" if test else "include_test=false"
    out = {}
    for state in ("open", "overdue", "answered", "all"):
        out[state] = len((await _ok(await c.get(f"{DESK}?status={state}&{q}", headers=staff)))["items"])
    out["gate"] = len((await _ok(await c.get(f"/b2b-desk/supplier-gate?{q}", headers=staff)))["items"])
    out["on_request"] = (await _ok(await c.get(f"/b2b-desk/on-request?{q}", headers=staff)))["total"]
    return out


async def _badges(c: httpx.AsyncClient, staff: dict[str, str], test: bool) -> dict[str, int]:
    q = "include_test=true" if test else "include_test=false"
    s = await _ok(await c.get(f"/b2b-desk/summary?{q}", headers=staff))
    return {**s["supplier_requests"], "gate": s["supplier_gate"]["waiting"], "on_request": s["on_request"]["open"]}


async def test_tiles_badges_and_lists_agree_and_test_data_is_hidden(
    client: Client,
    admin: asyncpg.Connection,  # noqa: F811
    requests_env: dict[str, str],  # noqa: F811
) -> None:
    c, cis, m2m, _ = client
    sales = _staff(cis, SALES)
    first = await _ask(c, m2m, requests_env, "UX-COUNT-1")
    await _ask(c, m2m, requests_env, "UX-COUNT-2")
    await c.post("/b2b/v1/holds", json=_hold_body(first, "UX-COUNT-1"), headers=_m2m(m2m, "ux-count-1-hold"))
    await _overdue(admin, "UX-COUNT-2")
    for test in (False, True):
        assert await _badges(c, sales, test) == await _lengths(c, sales, test)
    real = await _lengths(c, sales, False)
    assert (real["open"], real["overdue"], real["gate"]) == (2, 1, 1)

    # The agency becomes a synthetic (test) agency in CIS: its rows leave every list and count, until shown.
    await _account(admin, synthetic=True)
    hidden = await _lengths(c, sales, False)
    assert (hidden["open"], hidden["overdue"], hidden["gate"]) == (0, 0, 0)
    assert await _badges(c, sales, False) == hidden
    shown = await _lengths(c, sales, True)
    assert (shown["open"], shown["gate"]) == (2, 1) and await _badges(c, sales, True) == shown
    rows = (await _ok(await c.get(f"{DESK}?include_test=true", headers=sales)))["items"]
    assert {r["test_data"] for r in rows} == {True}

    # A request a requote superseded is noise too: hidden from "All" and its count, back with test data.
    await _account(admin, synthetic=False)
    await admin.execute(
        "UPDATE booking.supplier_requests SET status = 'cancelled', cancelled_at = now(), cancelled_by = 'it-1355',"
        " cancel_reason = 'superseded', next_reminder_at = NULL WHERE proposal_ref = 'UX-COUNT-2'"
    )
    after = await _lengths(c, sales, False)
    assert after["all"] == 1 and (await _lengths(c, sales, True))["all"] == 2
    assert await _badges(c, sales, False) == after


async def test_remind_selected_gives_a_result_per_request(
    client: Client,
    admin: asyncpg.Connection,  # noqa: F811
    requests_env: dict[str, str],  # noqa: F811
) -> None:
    c, cis, m2m, _ = client
    sales = _staff(cis, SALES)
    one = await _request_code(admin, (await _ask(c, m2m, requests_env, "UX-REMIND-1"))["quote_id"])
    two = await _request_code(admin, (await _ask(c, m2m, requests_env, "UX-REMIND-2"))["quote_id"])
    yes = {"outcome": "confirmed", "supplier_ref": "KB-3"}
    await _ok(await c.post(f"{DESK}/{two}/answer", json=yes, headers=sales))
    out = await _ok(await c.post(f"{DESK}/remind", json={"refs": [one, two]}, headers=sales))
    assert (out["reminded"], out["skipped"]) == (1, 1)
    assert [(r["code"], r["outcome"], r["reason"]) for r in out["results"]] == [
        (one, "reminded", None),
        (None, "skipped", "closed"),
    ]
    due = await admin.fetchval("SELECT next_reminder_at <= now() FROM booking.supplier_requests WHERE code = $1", one)
    assert due is True
