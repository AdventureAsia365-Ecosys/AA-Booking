"""AA-1359 (bk-083, Jira PR-33 rule R3): the final quote from the suppliers' confirmed nets, end to end as role
``booking`` on PostgreSQL (the AA-973 fixtures and the AA-1357 supplier request environment). All names are invented.

The issue's Done-when on the API path the CRM uses: a held room whose supplier confirms a higher net produces a final
quote with a new hash; AA's confirm is refused until the agency accepts it, then books at the final price. Also: a
lower net applies at once (the hold answers the final hash), a decline releases the hold at no charge and cancels the
supplier request, and a hold placed after the supplier answered is priced again at the place.
"""

from __future__ import annotations

from decimal import ROUND_CEILING, Decimal
from typing import Any

import asyncpg
import httpx
import pytest

from app.db import Database
from tests.integration.test_aa1357_supplier_requests import requests_env  # noqa: F401 — fixture used by name
from tests.integration.test_bk020_b2b import (  # noqa: F401 — fixtures admin, client, plan are used by name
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


async def _quote_and_hold(c: httpx.AsyncClient, m2m: LocalM2M, env: dict[str, str], ref: str) -> tuple[dict, dict]:
    body = {"proposal_ref": ref, "proposal_version": 1, "currency": "USD", "lines": [_room(env["room"])],
            "request_suppliers": True}  # fmt: skip
    quote = await _ok(await c.post("/b2b/v1/quotes", json=body, headers=_m2m(m2m)), 201)
    assert quote["lines"][0]["supplier_request"]["state"] == "waiting"
    placed = await c.post("/b2b/v1/holds", json=_hold_body(quote, ref), headers=_m2m(m2m, f"{ref}-hold-key"))
    hold = await _ok(placed, 201)
    assert hold["final_quote"] is None
    return quote, hold


async def _request_code(admin: asyncpg.Connection, quote_id: str) -> str:
    return await admin.fetchval(
        "SELECT r.code FROM booking.supplier_requests r JOIN booking.supplier_request_items i"
        " ON i.supplier_request_id = r.id WHERE i.quote_id = $1::uuid",
        quote_id,
    )


async def _answer_new_net(c: httpx.AsyncClient, cis: LocalCis, code: str, amount: str) -> dict[str, Any]:
    body = {"outcome": "confirmed_new_net", "supplier_ref": "RR-1359", "new_net_amount": amount,
            "new_net_currency": "VND"}  # fmt: skip
    return await _ok(await c.post(f"/b2b-desk/supplier-requests/{code}/answer", json=body, headers=_staff(cis, SALES)))


def _price(hold: dict[str, Any]) -> Decimal:
    return Decimal(hold["lines"][0]["b2b_price"]["amount"])


async def test_a_higher_net_needs_the_agency_before_aa_confirms(
    client: Client, admin: asyncpg.Connection, requests_env: dict[str, str]
) -> None:
    c, cis, m2m, _ = client
    quote, hold = await _quote_and_hold(c, m2m, requests_env, "R3-UP")
    provisional = Decimal(quote["total_b2b_price"]["amount"])
    code = await _request_code(admin, quote["quote_id"])
    # The room was priced at 1,000,000 VND a night; the supplier confirms 1,500,000 (+50 %).
    answered = await _answer_new_net(c, cis, code, "1500000.00")
    assert answered["final_quotes"] == 1

    url = f"/b2b/v1/holds/{hold['hold_id']}"
    held = await _ok(await c.get(url, headers=_m2m(m2m)))
    final = held["final_quote"]
    assert final["status"] == "awaiting_acceptance" and final["direction"] == "higher"
    assert final["provisional_quote_id"] == quote["quote_id"] and final["quote_id"] != quote["quote_id"]
    assert final["price_hash"] != quote["price_hash"]
    final_total = Decimal(final["total_b2b_price"]["amount"])
    assert final_total == (provisional * Decimal("1.5")).quantize(Decimal("0.01"), ROUND_CEILING)  # rounded up
    assert held["price_hash"] == quote["price_hash"]  # the hold still holds the provisional quote
    assert "net" not in str(final).replace("_b2b", "")  # never a net to the agency

    confirm_url = f"{url}/confirm"
    refused = _problem(
        await c.post(confirm_url, json={"price_hash": quote["price_hash"]}, headers=_m2m(m2m, "r3-up-confirm")),
        409,
        "final_quote_not_accepted",
    )
    assert refused["price_hash"] == final["price_hash"]
    wrong = await c.post(f"{url}/final-quote/accept", json={"price_hash": quote["price_hash"]}, headers=_m2m(m2m))
    _problem(wrong, 409, "price_changed")

    accepted = await _ok(
        await c.post(f"{url}/final-quote/accept", json={"price_hash": final["price_hash"]}, headers=_m2m(m2m))
    )
    assert accepted["final_quote"]["status"] == "accepted" and accepted["final_quote"]["decided_at"]
    assert accepted["price_hash"] == final["price_hash"] and _price(accepted) == final_total
    again = await c.post(f"{url}/final-quote/accept", json={"price_hash": final["price_hash"]}, headers=_m2m(m2m))
    assert (await _ok(again))["final_quote"]["status"] == "accepted"  # a repeat answers the hold again

    booking = await _ok(
        await c.post(confirm_url, json={"price_hash": final["price_hash"]}, headers=_m2m(m2m, "r3-up-confirm")), 201
    )
    total = await admin.fetchval(
        "SELECT v.total_price FROM booking.trip_case_versions v WHERE v.trip_case_id = $1::uuid",
        booking["booking_id"],
    )
    assert Decimal(total) == final_total
    feed = await _feed(c, m2m)
    finals = [(e["final_status"], e["quote_id"]) for e in feed["items"] if e["type"] == "hold.final_quote"]
    assert finals == [("awaiting_acceptance", final["quote_id"]), ("accepted", final["quote_id"])]


async def test_a_lower_net_applies_at_once(
    client: Client, admin: asyncpg.Connection, requests_env: dict[str, str]
) -> None:
    c, cis, m2m, _ = client
    quote, hold = await _quote_and_hold(c, m2m, requests_env, "R3-DOWN")
    await _answer_new_net(c, cis, await _request_code(admin, quote["quote_id"]), "800000.00")
    url = f"/b2b/v1/holds/{hold['hold_id']}"
    held = await _ok(await c.get(url, headers=_m2m(m2m)))
    assert held["final_quote"]["status"] == "applied" and held["final_quote"]["direction"] == "lower"
    assert held["price_hash"] == held["final_quote"]["price_hash"] != quote["price_hash"]
    assert _price(held) < Decimal(quote["total_b2b_price"]["amount"])
    stale = await c.post(f"{url}/confirm", json={"price_hash": quote["price_hash"]}, headers=_m2m(m2m, "r3-dn-confirm"))
    assert _problem(stale, 409, "price_changed")["price_hash"] == held["price_hash"]
    _problem(await c.post(f"{url}/final-quote/decline", headers=_m2m(m2m)), 409, "final_quote_not_pending")
    # A replay of the place answers the same hold (it now holds the final quote of that provisional quote).
    replay = await c.post("/b2b/v1/holds", json=_hold_body(quote, "R3-DOWN"), headers=_m2m(m2m, "R3-DOWN-hold-key"))
    assert (await _ok(replay, 201))["hold_id"] == hold["hold_id"]
    booked = await c.post(f"{url}/confirm", json={"price_hash": held["price_hash"]}, headers=_m2m(m2m, "r3-dn-confirm"))
    await _ok(booked, 201)
    # The supplier booking later made from the sold parts carries the confirmed net (the line's net follows it).
    net = await admin.fetchval(
        "SELECT net_cost_usd FROM booking.b2b_quote_lines WHERE quote_id = $1::uuid", held["final_quote"]["quote_id"]
    )
    assert Decimal(net) == Decimal("32.0000")  # 800,000 VND at 25,000 VND / USD


async def test_a_declined_final_price_releases_the_hold_at_no_charge(
    client: Client, admin: asyncpg.Connection, requests_env: dict[str, str]
) -> None:
    c, cis, m2m, _ = client
    quote, hold = await _quote_and_hold(c, m2m, requests_env, "R3-NO")
    code = await _request_code(admin, quote["quote_id"])
    await _answer_new_net(c, cis, code, "1200000.00")
    url = f"/b2b/v1/holds/{hold['hold_id']}"
    declined = await _ok(await c.post(f"{url}/final-quote/decline", headers=_m2m(m2m)))
    assert declined["status"] == "released" and declined["final_quote"]["status"] == "declined"
    request = await admin.fetchrow("SELECT status, cancel_reason FROM booking.supplier_requests WHERE code = $1", code)
    assert (request["status"], request["cancel_reason"]) == ("cancelled", "agency_declined")
    told = await admin.fetchval("SELECT count(*) FROM booking.notifications WHERE type = 'final_quote.declined'")
    assert told == 1
    gone = await c.post(f"{url}/confirm", json={"price_hash": quote["price_hash"]}, headers=_m2m(m2m, "r3-no-confirm"))
    _problem(gone, 410, "hold_expired")
    assert await admin.fetchval("SELECT count(*) FROM booking.trip_cases WHERE source_id = 'R3-NO'") == 0


async def test_a_hold_placed_after_the_answer_is_priced_again_at_once(
    client: Client, admin: asyncpg.Connection, requests_env: dict[str, str]
) -> None:
    c, cis, m2m, _ = client
    body = {"proposal_ref": "R3-LATE", "proposal_version": 1, "currency": "USD", "lines": [_room(requests_env["room"])],
            "request_suppliers": True}  # fmt: skip
    quote = await _ok(await c.post("/b2b/v1/quotes", json=body, headers=_m2m(m2m)), 201)
    answered = await _answer_new_net(c, cis, await _request_code(admin, quote["quote_id"]), "1100000.00")
    assert answered["final_quotes"] == 0  # no hold yet: nothing to price again
    hold = await _ok(
        await c.post("/b2b/v1/holds", json=_hold_body(quote, "R3-LATE"), headers=_m2m(m2m, "R3-LATE-hold-key")), 201
    )
    assert hold["final_quote"]["status"] == "awaiting_acceptance"
    gate = await _ok(await c.get("/b2b-desk/supplier-gate?blocked=false", headers=_staff(cis, SALES)))
    [item] = [i for i in gate["items"] if i["hold_id"] == hold["hold_id"]]
    assert item["ready"] is False and item["final_quote"]["status"] == "awaiting_acceptance"
    assert Decimal(item["final_quote"]["final_total"]) > Decimal(item["final_quote"]["provisional_total"])


async def _second_open_request(admin: asyncpg.Connection, quote_id: str) -> str:
    """A second supplier request on the same room line, still open (another supplier asked for the same night): a copy
    of the line's request with its own fingerprint, inserted as the schema owner. Returns its code."""
    async with admin.transaction():
        owner = await admin.fetchval("SELECT nspowner::regrole::text FROM pg_namespace WHERE nspname = 'booking'")
        await admin.execute(f'SET LOCAL ROLE "{owner}"')
        first = await admin.fetchval(
            "SELECT r.id FROM booking.supplier_requests r JOIN booking.supplier_request_items i"
            " ON i.supplier_request_id = r.id WHERE i.quote_id = $1::uuid",
            quote_id,
        )
        second = await admin.fetchrow(
            "INSERT INTO booking.supplier_requests (partner_id, proposal_ref, supplier_id, fingerprint, first_quote_id,"
            " due_at, answer_hours, created_by)"
            " SELECT partner_id, proposal_ref, supplier_id, repeat('b', 64), first_quote_id, due_at, answer_hours,"
            " 'test:aa1359' FROM booking.supplier_requests WHERE id = $1 RETURNING id, code",
            first,
        )
        await admin.execute(
            "INSERT INTO booking.supplier_request_items (supplier_request_id, quote_id, line_no, line_ref, item_no,"
            " part_nos, hotel_room_type_id, service_id, service_date, nights, quantity, pax, rooms, description)"
            " SELECT $2, quote_id, line_no, line_ref, item_no, '{}', hotel_room_type_id, service_id, service_date,"
            " nights, quantity, pax, rooms, description FROM booking.supplier_request_items"
            " WHERE supplier_request_id = $1",
            first,
            second["id"],
        )
    return second["code"]


async def test_a_withdrawn_last_request_prices_the_hold_again(
    client: Client, admin: asyncpg.Connection, requests_env: dict[str, str]
) -> None:
    """Two suppliers asked for one line: A confirms a higher net while B is still open (no final quote yet); staff
    then withdraw B. The withdraw prices the hold again, so the agency must accept before AA confirms."""
    c, cis, m2m, _ = client
    quote, hold = await _quote_and_hold(c, m2m, requests_env, "R3-WD")
    second = await _second_open_request(admin, quote["quote_id"])
    answered = await _answer_new_net(c, cis, await _request_code_of(admin, quote["quote_id"], second), "1500000.00")
    assert answered["final_quotes"] == 0  # B is still open: the line still waits
    withdrawn = await c.post(f"/b2b-desk/supplier-requests/{second}/withdraw", headers=_staff(cis, SALES))
    assert (await _ok(withdrawn))["status"] == "cancelled"
    url = f"/b2b/v1/holds/{hold['hold_id']}"
    held = await _ok(await c.get(url, headers=_m2m(m2m)))
    assert held["final_quote"]["status"] == "awaiting_acceptance" and held["final_quote"]["direction"] == "higher"
    refused = await c.post(
        f"{url}/confirm", json={"price_hash": quote["price_hash"]}, headers=_m2m(m2m, "r3-wd-confirm")
    )
    _problem(refused, 409, "final_quote_not_accepted")


async def test_the_confirm_prices_the_hold_when_nothing_else_did(
    client: Client, admin: asyncpg.Connection, requests_env: dict[str, str]
) -> None:
    """The backstop: B is cancelled without any settle (a superseded request), so the hold was never priced again.
    The agency's confirm at the provisional price is refused, and the final quote it made stays for the agency."""
    c, cis, m2m, _ = client
    quote, hold = await _quote_and_hold(c, m2m, requests_env, "R3-BS")
    second = await _second_open_request(admin, quote["quote_id"])
    await _answer_new_net(c, cis, await _request_code_of(admin, quote["quote_id"], second), "1500000.00")
    async with admin.transaction():
        owner = await admin.fetchval("SELECT nspowner::regrole::text FROM pg_namespace WHERE nspname = 'booking'")
        await admin.execute(f'SET LOCAL ROLE "{owner}"')
        await admin.execute(
            "UPDATE booking.supplier_requests SET status = 'cancelled', cancelled_at = now(), cancelled_by = 'test',"
            " cancel_reason = 'superseded', next_reminder_at = NULL WHERE code = $1",
            second,
        )
    url = f"/b2b/v1/holds/{hold['hold_id']}"
    assert (await _ok(await c.get(url, headers=_m2m(m2m))))["final_quote"] is None  # nothing priced it yet
    refused = await c.post(
        f"{url}/confirm", json={"price_hash": quote["price_hash"]}, headers=_m2m(m2m, "r3-bs-confirm")
    )
    final_hash = _problem(refused, 409, "final_quote_not_accepted")["price_hash"]
    held = await _ok(await c.get(url, headers=_m2m(m2m)))
    assert held["final_quote"]["status"] == "awaiting_acceptance" and held["final_quote"]["price_hash"] == final_hash
    accepted = await c.post(f"{url}/final-quote/accept", json={"price_hash": final_hash}, headers=_m2m(m2m))
    assert (await _ok(accepted))["price_hash"] == final_hash
    booked = await c.post(f"{url}/confirm", json={"price_hash": final_hash}, headers=_m2m(m2m, "r3-bs-confirm"))
    await _ok(booked, 201)
    assert await admin.fetchval("SELECT count(*) FROM booking.b2b_final_quotes WHERE hold_id = $1::uuid",
                                hold["hold_id"]) == 1  # fmt: skip


async def _request_code_of(admin: asyncpg.Connection, quote_id: str, other: str) -> str:
    """The line's first request (the one the quote asked), not ``other``."""
    return await admin.fetchval(
        "SELECT r.code FROM booking.supplier_requests r JOIN booking.supplier_request_items i"
        " ON i.supplier_request_id = r.id WHERE i.quote_id = $1::uuid AND r.code <> $2",
        quote_id,
        other,
    )
