"""AA-1383 (bk-088) end to end over HTTP on a real PostgreSQL, as role ``booking``: a supplier request ends with its
agency hold. Reuses the AA-1383 hand-priced tour fixtures (an invented tour whose plan names an invented DMC).

1. Released: the agency asks (``request_suppliers``), holds, the request e-mail reaches the DMC, the agency releases
   the hold: the request is ``cancelled`` (``hold_released``, the agency's M2M client as actor), one audit row, the
   withdrawn e-mail is queued, and the reminder run at hour 12 sends nothing.
2. Re-check, then expiry: a second quote of the same agency request (the client's new choice) reuses the request
   before the agency releases its first hold: the request stays open; the agency holds the new quote, that hold runs
   out and the expiry job cancels the request (``hold_expired``); no e-mail was ever sent, so the DMC hears nothing.
3. Booking cancelled: the DMC confirmed, AA confirmed the booking, the agency cancels it: the confirmed request is
   cancelled (``booking_cancelled``) and the staff are told to have the DMC release its space.

Names, places and amounts are invented."""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any

import asyncpg
import pytest

from app import mailer
from app.b2b import expiry
from app.b2b import supplier_request_hold_end as hold_end
from app.b2b import supplier_request_mail as srm
from app.b2b import supplier_requests as sr
from app.settings import Settings
from tests.integration.test_aa1383_supplier_requests import (  # noqa: F401 — fixtures used by name
    NAME,
    PHONE,
    Client,
    _ask,
    _hand_priced_tour,
    _m2m,
    env,
)
from tests.integration.test_bk019_b2b import SALES, _ok, _staff, admin, client  # noqa: F401
from tests.integration.test_bk020_b2b import _clean as clean_bookings

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

REF = f"{NAME} {PHONE}"
ROW = (
    "SELECT id::text AS id, code, status, cancel_reason, cancelled_by, next_reminder_at FROM booking.supplier_requests"
)


def _hold_body(quote: dict[str, Any], version: int = 1) -> dict[str, Any]:
    return {"quote_id": quote["quote_id"], "price_hash": quote["price_hash"], "proposal_ref": REF,
            "proposal_version": version}  # fmt: skip


async def _mail_sent(ctx: dict[str, Any], request_id: str) -> None:
    async def fake_send(message: mailer.Message) -> str:
        return "msg-1383"

    prod = Settings(database_url="postgresql://u@h/db", environment="prod", ses_from_address="noreply@aa.test")
    assert (await srm.run_mail(ctx["pool"], prod, fake_send, request_id, 0))["outcome"] == "sent"


async def test_a_released_hold_withdraws_its_request_and_tells_the_dmc(
    client: Client,  # noqa: F811
    admin: asyncpg.Connection,  # noqa: F811
    env: dict[str, Any],  # noqa: F811
) -> None:
    c, cis, m2m = client
    quote = await _ask(c, m2m, await _hand_priced_tour(c, cis, admin, env["dmc"]))
    hold = await _ok(await c.post("/b2b/v1/holds", json=_hold_body(quote), headers=_m2m(m2m, "it-1383-r1")), 201)
    [request] = await admin.fetch(ROW)
    await _mail_sent(env, request["id"])

    assert (await c.delete(f"/b2b/v1/holds/{hold['hold_id']}", headers=_m2m(m2m))).status_code == 204
    [after] = await admin.fetch(ROW)
    assert (after["status"], after["cancel_reason"], after["next_reminder_at"]) == ("cancelled", "hold_released", None)
    assert after["cancelled_by"].startswith("m2m:")
    audit = await admin.fetchrow(
        "SELECT actor_type, after FROM booking.audit_logs WHERE entity_id = $1::uuid AND action = $2",
        request["id"],
        "supplier_request.withdrawn",
    )
    assert audit["actor_type"] == "system"
    assert json.loads(audit["after"]) == {"status": "cancelled", "reason": "hold_released", "hold_id": hold["hold_id"]}
    rows = await admin.fetch(
        "SELECT payload::text AS payload FROM booking.job WHERE kind = $1 ORDER BY created_at, id", sr.MAIL_KIND
    )
    jobs = [json.loads(r["payload"]) for r in rows]
    assert jobs[-1] == {"request_id": request["id"], "reminder": 0, "notice": "withdrawn"}
    sent_at = await admin.fetchval("SELECT sent_at FROM booking.supplier_requests")
    assert await srm.run_tick(env["pool"], now=sent_at + timedelta(hours=12, minutes=1)) == {
        "reminded": 0,
        "overdue": 0,
    }
    # the withdrawn e-mail itself goes out once the job runs; the request keeps its own mail status
    sent: list[mailer.Message] = []

    async def fake_send(message: mailer.Message) -> str:
        sent.append(message)
        return "msg-w"

    prod = Settings(database_url="postgresql://u@h/db", environment="prod", ses_from_address="noreply@aa.test")
    out = await srm.run_mail(env["pool"], prod, fake_send, request["id"], 0, srm.WITHDRAWN)
    assert out["outcome"] == "sent" and sent[0].to == "res@lotus-dmc.test"
    assert sent[0].subject == f"Withdrawn: booking request {request['code']}"
    assert await admin.fetchval("SELECT mail_status FROM booking.supplier_requests") == "sent"


async def test_a_re_check_keeps_the_request_until_the_new_hold_runs_out(
    client: Client,  # noqa: F811
    admin: asyncpg.Connection,  # noqa: F811
    env: dict[str, Any],  # noqa: F811
) -> None:
    c, cis, m2m = client
    plan_id = await _hand_priced_tour(c, cis, admin, env["dmc"])
    first = await _ask(c, m2m, plan_id)
    hold = await _ok(await c.post("/b2b/v1/holds", json=_hold_body(first), headers=_m2m(m2m, "it-1383-k1")), 201)
    second = await _ask(c, m2m, plan_id)  # the client's new choice, priced while the first hold still stands
    assert (await c.delete(f"/b2b/v1/holds/{hold['hold_id']}", headers=_m2m(m2m))).status_code == 204
    [kept] = await admin.fetch(ROW)
    assert kept["status"] == "open"  # the new quote still needs it

    again = await _ok(await c.post("/b2b/v1/holds", json=_hold_body(second), headers=_m2m(m2m, "it-1383-k2")), 201)
    # runs out at once: placed right after the quote it holds (both in the past), ended a moment later
    await admin.execute(
        "UPDATE booking.b2b_holds h SET created_at = q.created_at + interval '1 millisecond',"
        " expires_at = q.created_at + interval '2 milliseconds' FROM booking.b2b_quotes q"
        " WHERE h.id = $1::uuid AND q.id = h.quote_id",
        again["hold_id"],
    )
    assert await expiry.expire_due(env["pool"]) == 1
    [ended] = await admin.fetch(ROW)
    assert (ended["status"], ended["cancel_reason"], ended["cancelled_by"]) == (
        "cancelled",
        "hold_expired",
        "system:bk_b2b_hold_expire",
    )
    payloads = [r["payload"] for r in await admin.fetch(
        "SELECT payload::text AS payload FROM booking.job WHERE kind = $1", sr.MAIL_KIND)]  # fmt: skip
    assert not [p for p in payloads if "withdrawn" in p]  # the request e-mail never left: nothing to withdraw
    # a hold of the same request that is still live keeps a request it shares
    assert await hold_end.withdraw_for_hold(admin, hold["hold_id"], reason="hold_released", actor_type="system",
                                            actor_ref="system:it") == []  # fmt: skip


async def test_a_cancelled_booking_withdraws_the_confirmed_request_and_tells_the_staff(
    client: Client,  # noqa: F811
    admin: asyncpg.Connection,  # noqa: F811
    env: dict[str, Any],  # noqa: F811
) -> None:
    try:
        c, cis, m2m = client
        quote = await _ask(c, m2m, await _hand_priced_tour(c, cis, admin, env["dmc"]))
        hold = await _ok(await c.post("/b2b/v1/holds", json=_hold_body(quote), headers=_m2m(m2m, "it-1383-b1")), 201)
        [request] = await admin.fetch(ROW)
        answer = {"outcome": "confirmed", "supplier_ref": "LOTUS-88"}
        await _ok(await c.post(f"/b2b-desk/supplier-requests/{request['code']}/answer", json=answer,
                               headers=_staff(cis, SALES)))  # fmt: skip
        confirm = {"price_hash": quote["price_hash"], "deposit_ref": "pay_1383"}
        booking = await _ok(
            await c.post(f"/b2b/v1/holds/{hold['hold_id']}/confirm", json=confirm, headers=_m2m(m2m, "it-1383-c1")), 201
        )
        await _ok(
            await c.post(f"/b2b/v1/bookings/{booking['booking_id']}/cancel", json={"reason_code": "client_cancelled"},
                         headers=_m2m(m2m, "it-1383-x1"))
        )  # fmt: skip
        [ended] = await admin.fetch(ROW)
        assert (ended["status"], ended["cancel_reason"]) == ("cancelled", "booking_cancelled")
        note = await admin.fetchrow(
            "SELECT title, data FROM booking.notifications WHERE type = $1", hold_end.HOLD_ENDED_TYPE
        )
        assert request["code"] in note["title"] and json.loads(note["data"])["reason"] == "booking_cancelled"
    finally:
        await clean_bookings(admin)  # the booking, its cancellation and trip case go before the fixtures' purge
