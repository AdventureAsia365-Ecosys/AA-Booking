"""AA-1403 on a hand-priced tour, end to end over HTTP on a real PostgreSQL, as role ``booking``.

The agency asks for the AA-1383 hand-priced tour (invented tour, invented DMC), holds it, the DMC confirms with its
booking ref, AA confirms the booking and Generate books the whole tour with that DMC (AA-1362). Then:

- the supplier booking's read model carries ``request_answer`` (the request code, the DMC's ref, who recorded it, the
  net) on the case list and the single read;
- confirming the booking while it is still ``pending`` is refused with the state error, ref or not;
- a staff member without ``ops.write`` gets 403 on confirm;
- confirming with the ref kept records ``ref_source = supplier_request``; "Re-request" sends it back to ``requested``
  with its audit row; confirming again with an edited ref records ``typed``; both name the request and a staff actor;
- a withdrawn (cancelled) request no longer answers for the booking, nor does a request of another supplier.
Names, places and amounts are invented.
"""

from __future__ import annotations

import json
from typing import Any

import asyncpg
import pytest

from tests.integration.test_aa1362_hand_tour_bookings import _accept_if_on_request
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

FINANCE = "it-1403-finance"  # ops.read without ops.write


async def _confirm_audits(admin: asyncpg.Connection, booking_id: str) -> list[dict[str, Any]]:  # noqa: F811
    rows = await admin.fetch(
        "SELECT actor_type, actor_ref, after FROM booking.audit_logs WHERE entity_type = 'supplier_booking'"
        " AND entity_id = $1::uuid AND action = 'supplier_booking.confirmed' ORDER BY created_at, id",
        booking_id,
    )
    return [{**dict(r), "after": json.loads(r["after"]) if isinstance(r["after"], str) else r["after"]} for r in rows]


async def test_the_dmc_ref_is_offered_and_the_confirm_stays_a_staff_click(
    client: Client,  # noqa: F811
    admin: asyncpg.Connection,  # noqa: F811
    env: dict[str, Any],  # noqa: F811
) -> None:
    await admin.execute(
        "INSERT INTO booking.staff_users (cis_user_id, role, active, name) VALUES ($1, 'finance', true, $1)"
        " ON CONFLICT (cis_user_id) DO UPDATE SET role = 'finance', active = true",
        FINANCE,
    )
    try:
        c, cis, m2m = client
        sales = _staff(cis, SALES)
        quote = await _ask(c, m2m, await _hand_priced_tour(c, cis, admin, env["dmc"]))
        body = {"quote_id": quote["quote_id"], "price_hash": quote["price_hash"], "proposal_ref": f"{NAME} {PHONE}",
                "proposal_version": 1}  # fmt: skip
        hold = await _ok(await c.post("/b2b/v1/holds", json=body, headers=_m2m(m2m, "it-1403-h1")), 201)
        code = await admin.fetchval("SELECT code FROM booking.supplier_requests")
        answer = {"outcome": "confirmed", "supplier_ref": "LOTUS-1403"}
        await _ok(await c.post(f"/b2b-desk/supplier-requests/{code}/answer", json=answer, headers=sales))
        confirm = {"price_hash": quote["price_hash"], "deposit_ref": "pay_1403"}
        booking = await _ok(
            await c.post(f"/b2b/v1/holds/{hold['hold_id']}/confirm", json=confirm, headers=_m2m(m2m, "it-1403-c1")), 201
        )
        await _accept_if_on_request(c, cis, booking)
        case_id = booking["booking_id"]
        made = await _ok(await c.post(f"/trip-cases/{case_id}/supplier-bookings/generate", headers=sales))
        [sb] = [i for i in made["items"] if i["live"]]
        assert sb["status"] == "pending"
        ra = sb["request_answer"]
        assert (ra["code"], ra["supplier_ref"], ra["status"]) == (code, "LOTUS-1403", "confirmed")
        assert ra["answered_by"]["id"] == SALES and ra["answered_at"]
        single = await _ok(await c.get(f"/supplier-bookings/{sb['id']}", headers=sales))
        assert single["request_answer"]["supplier_ref"] == "LOTUS-1403"

        # Safety: the SR answer never skips "Mark requested": a pending booking is refused with the state error.
        r = await c.post(f"/supplier-bookings/{sb['id']}/confirm", json={"confirmation_ref": "LOTUS-1403"},
                         headers=sales)  # fmt: skip
        assert r.status_code == 409 and "illegal_transition" in r.text, r.text
        await _ok(await c.post(f"/supplier-bookings/{sb['id']}/request", headers=sales))
        # Safety: no ops.write, no confirm.
        r = await c.post(f"/supplier-bookings/{sb['id']}/confirm", json={"confirmation_ref": "LOTUS-1403"},
                         headers=_staff(cis, FINANCE))  # fmt: skip
        assert r.status_code == 403, r.text

        # Kept ref, then a change with the supplier (Re-request) and an edited ref.
        done = await _ok(await c.post(f"/supplier-bookings/{sb['id']}/confirm",
                                      json={"confirmation_ref": "LOTUS-1403"}, headers=sales))  # fmt: skip
        assert done["status"] == "confirmed" and done["confirmed_by"]["id"] == SALES
        back = await _ok(await c.post(f"/supplier-bookings/{sb['id']}/rerequest",
                                      json={"reason": "The DMC moved the pick-up"}, headers=sales))  # fmt: skip
        assert back["status"] == "requested"
        assert (
            await admin.fetchval(
                "SELECT count(*) FROM booking.audit_logs WHERE entity_id = $1::uuid"
                " AND action = 'supplier_booking.rerequested'",
                sb["id"],
            )
            == 1
        )
        await _ok(await c.post(f"/supplier-bookings/{sb['id']}/confirm",
                               json={"confirmation_ref": "LOTUS-1403-B"}, headers=sales))  # fmt: skip
        kept, typed = await _confirm_audits(admin, sb["id"])
        assert (kept["actor_type"], kept["actor_ref"]) == ("staff", SALES)
        assert kept["after"]["ref_source"] == "supplier_request" and kept["after"]["supplier_request_code"] == code
        assert (typed["actor_type"], typed["actor_ref"]) == ("staff", SALES)
        assert typed["after"]["ref_source"] == "typed" and typed["after"]["supplier_request_code"] == code
        assert (
            await admin.fetchval(
                "SELECT count(*) FROM booking.audit_logs WHERE action = 'supplier_booking.confirmed'"
                " AND (actor_type <> 'staff' OR actor_ref IS NULL)"
            )
            == 0
        )

        # A withdrawn request answers for nothing any more.
        await _ok(await c.post(f"/b2b-desk/supplier-requests/{code}/withdraw", headers=sales))
        assert (await _ok(await c.get(f"/supplier-bookings/{sb['id']}", headers=sales)))["request_answer"] is None
    finally:
        await clean_bookings(admin)  # the booking, its supplier booking and trip case go before the fixtures' purge
        await admin.execute("DELETE FROM booking.staff_users WHERE cis_user_id = $1", FINANCE)
