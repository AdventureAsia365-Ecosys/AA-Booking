"""AA-1359 (bk-083, Jira PR-33 rule R3): the final quote from the suppliers' confirmed nets, end to end as role
``booking`` on PostgreSQL (the AA-973 fixtures and the AA-1357 supplier request environment). All names are invented.

The issue's Done-when on the API path the CRM uses, after the business owner's decision D4b = C (04/12/2026): a held
room whose supplier confirms a higher net produces a final quote with a new hash that applies at once (the hold holds
it, the agency's feed gets hold.final_quote) and AA's confirm books at the final price, even when the agency presents
the provisional hash. A lower net applies the same way. A hold placed after the supplier answered is priced again at
the place; a withdrawn last request and the confirm backstop price the hold again too. There is no accept or decline
route. No free-cancel right (tech lead decision S305, superseding the same day's legal guard): whatever the rise,
the agency is told (the price it held at and the new one) and decides; the booking's cancel charges its policy fee,
no answer carries free_cancel and no final quote row sets it.

Data filter, DMC to agency (root data standards, B2B data filter policy): the supplier's name, code, contact and its
answer reference never reach an agency-facing payload (hold answer, feed, cancel answer).
"""

from __future__ import annotations

from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal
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


async def _no_supplier_data(admin: asyncpg.Connection, code: str, *payloads: Any) -> None:
    """DMC to agency filter: none of the answered request's supplier identity, contact or answer reference appears in
    what the agency reads (the fixture supplier carries invented values)."""
    row = await admin.fetchrow(
        "SELECT s.company_name, s.code, s.contact_email, s.contact_phone, r.supplier_ref"
        " FROM booking.supplier_requests r JOIN booking.suppliers s ON s.id = r.supplier_id WHERE r.code = $1",
        code,
    )
    secrets = [v for v in row.values() if isinstance(v, str) and len(v) >= 4]
    assert row["supplier_ref"] == "RR-1359" and row["company_name"] in secrets
    text = str(payloads)
    for value in secrets:
        assert value not in text, value
    assert "free_cancel" not in text  # 1.19: deprecated, never sent


async def test_a_higher_net_applies_at_once_and_aa_confirms_at_it(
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
    assert final["status"] == "applied" and final["direction"] == "higher"
    assert final["provisional_quote_id"] == quote["quote_id"] and final["quote_id"] != quote["quote_id"]
    assert final["price_hash"] != quote["price_hash"]
    final_total = Decimal(final["total_b2b_price"]["amount"])
    assert final_total == (provisional * Decimal("1.5")).quantize(Decimal("0.01"), ROUND_CEILING)  # rounded up
    [line] = final["lines"]
    assert Decimal(line["provisional_b2b_price"]["amount"]) == provisional  # the price the agency saw before
    assert Decimal(line["b2b_price"]["amount"]) == final_total
    assert held["price_hash"] == final["price_hash"] and _price(held) == final_total  # the hold holds it at once
    # S305: +50 % after the hold gives no right: the agency reads the price it held at and the change, and decides.
    assert final["stage"] == "after_hold" and "free_cancel" not in final and "free_cancel_above_pct" not in final
    assert Decimal(final["held_total"]["amount"]) == provisional and Decimal(final["increase_pct"]) >= 50
    row = await admin.fetchrow(
        "SELECT free_cancel, free_cancel_above_pct FROM booking.b2b_final_quotes WHERE hold_id = $1::uuid",
        hold["hold_id"],
    )
    assert (row["free_cancel"], row["free_cancel_above_pct"]) == (False, None)  # bk-083 columns unused
    granted = await admin.fetchval(
        "SELECT count(*) FROM booking.audit_logs WHERE action LIKE '%free_cancel%' AND entity_id = $1",
        hold["hold_id"],
    )
    assert granted == 0
    assert "net" not in str(final).replace("_b2b", "")  # never a net to the agency
    for gone in ("accept", "decline"):  # no agency acceptance step (D4b = C)
        missing = await c.post(f"{url}/final-quote/{gone}", json={"price_hash": final["price_hash"]},
                               headers=_m2m(m2m))  # fmt: skip
        assert missing.status_code in (404, 405)

    # AA-1355 (ADR 0024 7d, contract 1.20): the provisional hash after a rise is 409 final_quote_changed with the final
    # quote in the body (a rise is never confirmed unseen); the agency confirms with the hash it now holds.
    stale = await c.post(f"{url}/confirm", json={"price_hash": quote["price_hash"]}, headers=_m2m(m2m, "r3-up-stale"))
    refused = _problem(stale, 409, "final_quote_changed")
    assert refused["price_hash"] == final["price_hash"] and refused["final_quote"]["quote_id"] == final["quote_id"]
    assert refused["final_quote"]["hold_kept_until"] == final["hold_kept_until"]
    booking = await _ok(
        await c.post(f"{url}/confirm", json={"price_hash": final["price_hash"]}, headers=_m2m(m2m, "r3-up-confirm")),
        201,
    )
    total = await admin.fetchval(
        "SELECT v.total_price FROM booking.trip_case_versions v WHERE v.trip_case_id = $1::uuid",
        booking["booking_id"],
    )
    assert Decimal(total) == final_total
    cancel_url = f"/b2b/v1/bookings/{booking['booking_id']}/cancel"
    reason = {"reason_code": "client_cancelled"}
    dry = await _ok(await c.post(f"{cancel_url}?dry_run=true", json=reason, headers=_m2m(m2m, "r3-up-cancel-dry")))
    # The normal policy and fees apply (no zero-fee path): fee + refundable = the final total, at the policy's fee %.
    assert set(dry["fee_basis"]) == {"policy_id", "days_before_departure", "fee_pct"}
    fee, back = Decimal(dry["fee"]["amount"]), Decimal(dry["refundable_b2b_amount"]["amount"])
    assert fee + back == final_total
    assert fee == (final_total * Decimal(dry["fee_basis"]["fee_pct"]) / 100).quantize(Decimal("0.01"), ROUND_HALF_UP)
    feed = await _feed(c, m2m)
    finals = [(e["final_status"], e["quote_id"]) for e in feed["items"] if e["type"] == "hold.final_quote"]
    assert finals == [("applied", final["quote_id"])]
    await _no_supplier_data(admin, code, held, feed, dry, booking)


async def test_a_lower_net_applies_at_once(
    client: Client, admin: asyncpg.Connection, requests_env: dict[str, str]
) -> None:
    c, cis, m2m, _ = client
    quote, hold = await _quote_and_hold(c, m2m, requests_env, "R3-DOWN")
    await _answer_new_net(c, cis, await _request_code(admin, quote["quote_id"]), "800000.00")
    url = f"/b2b/v1/holds/{hold['hold_id']}"
    held = await _ok(await c.get(url, headers=_m2m(m2m)))
    assert held["final_quote"]["status"] == "applied" and held["final_quote"]["direction"] == "lower"
    assert "free_cancel" not in held["final_quote"]
    assert held["price_hash"] == held["final_quote"]["price_hash"] != quote["price_hash"]
    assert _price(held) < Decimal(quote["total_b2b_price"]["amount"])
    other = await c.post(f"{url}/confirm", json={"price_hash": "f" * 64}, headers=_m2m(m2m, "r3-dn-other"))
    assert _problem(other, 409, "price_changed")["price_hash"] == held["price_hash"]  # an unknown hash is refused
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
    assert hold["final_quote"]["status"] == "applied" and hold["price_hash"] == hold["final_quote"]["price_hash"]
    # Made as the hold was placed: the price the agency holds at (+10 %, nothing judged).
    assert hold["final_quote"]["stage"] == "at_hold" and "free_cancel" not in hold["final_quote"]
    assert hold["final_quote"]["held_total"] == hold["final_quote"]["total_b2b_price"]
    assert hold["final_quote"]["increase_pct"] is None
    gate = await _ok(await c.get("/b2b-desk/supplier-gate?blocked=false", headers=_staff(cis, SALES)))
    [item] = [i for i in gate["items"] if i["hold_id"] == hold["hold_id"]]
    assert item["ready"] is True and item["final_quote"]["status"] == "applied"
    assert Decimal(item["final_quote"]["final_total"]) > Decimal(item["final_quote"]["provisional_total"])


async def test_a_small_rise_after_the_hold_is_reported_the_same_way(
    client: Client, admin: asyncpg.Connection, requests_env: dict[str, str]
) -> None:
    """+5 % after the hold: the price applies and the agency is told, exactly like +50 % (S305: no threshold)."""
    c, cis, m2m, _ = client
    quote, hold = await _quote_and_hold(c, m2m, requests_env, "R3-SMALL")
    await _answer_new_net(c, cis, await _request_code(admin, quote["quote_id"]), "1050000.00")
    final = (await _ok(await c.get(f"/b2b/v1/holds/{hold['hold_id']}", headers=_m2m(m2m))))["final_quote"]
    assert (final["stage"], final["direction"]) == ("after_hold", "higher") and "free_cancel" not in final
    assert 0 < Decimal(final["increase_pct"]) <= 8
    row = await admin.fetchrow(
        "SELECT free_cancel, free_cancel_above_pct FROM booking.b2b_final_quotes WHERE hold_id = $1::uuid",
        hold["hold_id"],
    )
    assert (row["free_cancel"], row["free_cancel_above_pct"]) == (False, None)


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
    then withdraw B. The withdraw prices the hold again at once (the agency is told)."""
    c, cis, m2m, _ = client
    quote, hold = await _quote_and_hold(c, m2m, requests_env, "R3-WD")
    second = await _second_open_request(admin, quote["quote_id"])
    answered = await _answer_new_net(c, cis, await _request_code_of(admin, quote["quote_id"], second), "1500000.00")
    assert answered["final_quotes"] == 0  # B is still open: the line still waits
    withdrawn = await c.post(f"/b2b-desk/supplier-requests/{second}/withdraw", headers=_staff(cis, SALES))
    assert (await _ok(withdrawn))["status"] == "cancelled"
    url = f"/b2b/v1/holds/{hold['hold_id']}"
    held = await _ok(await c.get(url, headers=_m2m(m2m)))
    assert held["final_quote"]["status"] == "applied" and held["final_quote"]["direction"] == "higher"
    assert held["price_hash"] == held["final_quote"]["price_hash"]


async def test_the_confirm_prices_the_hold_when_nothing_else_did(
    client: Client, admin: asyncpg.Connection, requests_env: dict[str, str]
) -> None:
    """The backstop: B is cancelled without any settle (a superseded request), so the hold was never priced again.
    The agency's confirm prices it first and books at the final price, never the provisional one."""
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
    stale = await c.post(f"{url}/confirm", json={"price_hash": quote["price_hash"]}, headers=_m2m(m2m, "r3-bs-stale"))
    # AA-1355 (ADR 0024 7d): the backstop's rise is kept (its own transaction) and the stale hash is refused.
    refused = _problem(stale, 409, "final_quote_changed")
    held = await _ok(await c.get(url, headers=_m2m(m2m)))
    final = held["final_quote"]
    assert refused["price_hash"] == held["price_hash"] == final["price_hash"]
    booked = await c.post(f"{url}/confirm", json={"price_hash": held["price_hash"]}, headers=_m2m(m2m, "r3-bs-confirm"))
    booking = await _ok(booked, 201)
    assert final["status"] == "applied" and final["direction"] == "higher"
    total = await admin.fetchval(
        "SELECT v.total_price FROM booking.trip_case_versions v WHERE v.trip_case_id = $1::uuid",
        booking["booking_id"],
    )
    assert Decimal(total) == Decimal(final["total_b2b_price"]["amount"]) > Decimal(quote["total_b2b_price"]["amount"])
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


async def _as_owner(admin: asyncpg.Connection, sql: str, *args: Any) -> None:
    async with admin.transaction():
        owner = await admin.fetchval("SELECT nspowner::regrole::text FROM pg_namespace WHERE nspname = 'booking'")
        await admin.execute(f'SET LOCAL ROLE "{owner}"')
        await admin.execute(sql, *args)


async def _priced_once(c: httpx.AsyncClient, m2m: LocalM2M, admin: asyncpg.Connection, hold: dict, final_total: Decimal,
                       booking_id: str) -> None:  # fmt: skip
    """Exactly one final quote, one hold.final_quote event, the hold still at that final price and the booking at it."""
    assert await admin.fetchval("SELECT count(*) FROM booking.b2b_final_quotes WHERE hold_id = $1::uuid",
                                hold["hold_id"]) == 1  # fmt: skip
    events = await admin.fetchval(
        "SELECT count(*) FROM booking.outbox WHERE event_type = 'hold.final_quote' AND hold_id = $1::uuid",
        hold["hold_id"],
    )
    assert events == 1
    held = await _ok(await c.get(f"/b2b/v1/holds/{hold['hold_id']}", headers=_m2m(m2m)))
    assert Decimal(held["final_quote"]["total_b2b_price"]["amount"]) == final_total == _price(held)
    total = await admin.fetchval(
        "SELECT v.total_price FROM booking.trip_case_versions v WHERE v.trip_case_id = $1::uuid", booking_id
    )
    assert Decimal(total) == final_total


async def test_a_final_quote_is_never_priced_again_from_its_own_copied_nets(
    client: Client, admin: asyncpg.Connection, requests_env: dict[str, str]
) -> None:
    """Review finding: the copied request items of the final quote are scaled and rounded per item, so with several
    items their sum can miss the supplier's new net by a cent. The confirm backstop must not take that cent for a new
    supplier answer and price the hold a second time (the agency is booked at the final price AA reported)."""
    c, cis, m2m, _ = client
    quote, hold = await _quote_and_hold(c, m2m, requests_env, "R3-ONCE")
    await _answer_new_net(c, cis, await _request_code(admin, quote["quote_id"]), "1234567.00")
    url = f"/b2b/v1/holds/{hold['hold_id']}"
    held = await _ok(await c.get(url, headers=_m2m(m2m)))
    final_total = Decimal(held["final_quote"]["total_b2b_price"]["amount"])
    # The rounding residue of a multi-item request, made explicit on the final quote's copied item.
    await _as_owner(admin, "UPDATE booking.supplier_request_items SET net_amount = net_amount - 0.01"
                           " WHERE quote_id = $1::uuid", held["final_quote"]["quote_id"])  # fmt: skip
    # AA-1355: after a rise the agency confirms with the final hash it holds (the provisional one is 409).
    booked = await c.post(f"{url}/confirm", json={"price_hash": held["price_hash"]}, headers=_m2m(m2m, "r3-once-cf"))
    booking = await _ok(booked, 201)
    await _priced_once(c, m2m, admin, hold, final_total, booking["booking_id"])


async def test_a_request_priced_at_zero_is_priced_again_only_once(
    client: Client, admin: asyncpg.Connection, requests_env: dict[str, str]
) -> None:
    """Review finding: a request whose items carry no net keeps no net on the final quote's copies, so pricing the
    final quote again would add the whole new net a second time. A refused confirm and then a good one leave one final
    quote and book at its total."""
    c, cis, m2m, _ = client
    quote, hold = await _quote_and_hold(c, m2m, requests_env, "R3-ZERO")
    await _as_owner(admin, "UPDATE booking.supplier_request_items SET net_amount = NULL, net_currency = NULL"
                           " WHERE quote_id = $1::uuid", quote["quote_id"])  # fmt: skip
    await _answer_new_net(c, cis, await _request_code(admin, quote["quote_id"]), "500000.00")
    url = f"/b2b/v1/holds/{hold['hold_id']}"
    held = await _ok(await c.get(url, headers=_m2m(m2m)))
    final_total = Decimal(held["final_quote"]["total_b2b_price"]["amount"])
    refused = await c.post(f"{url}/confirm", json={"price_hash": "e" * 64}, headers=_m2m(m2m, "r3-zero-refused"))
    _problem(refused, 409, "price_changed")
    booked = await c.post(f"{url}/confirm", json={"price_hash": held["price_hash"]}, headers=_m2m(m2m, "r3-zero-cf"))
    booking = await _ok(booked, 201)
    await _priced_once(c, m2m, admin, hold, final_total, booking["booking_id"])
