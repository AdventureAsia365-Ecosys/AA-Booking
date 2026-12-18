"""AA-1362 (S306 B2B rehearsal finding) end to end over HTTP on a real PostgreSQL, as role ``booking``: Generate books
a tour sold at a hand price with its operating DMC (:mod:`app.ops.hand_tour_bookings`).

The agency asks for the AA-1383 hand-priced tour (an invented tour whose plan names an invented DMC), holds it, the DMC
confirms at a new net (the tour's first supplier cost), AA confirms the booking. Generate on the Suppliers tab then
makes exactly one pending booking for the whole tour, with that DMC, on the tour's start date, the party's pax and the
DMC's net; a second Generate makes nothing; the booking is confirmed by staff and becomes billable for that DMC. The
tour is never listed ``sold_before_split`` any more. Names, places and amounts are invented."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import asyncpg
import pytest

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

FINANCE = "it-1362-finance"  # bill.read, for the billable list the B2B desk no longer reads (AA-1432)


async def _accept_if_on_request(c: Any, cis: Any, booking: dict[str, Any]) -> None:
    for line in booking["lines"]:
        if line["status"] == "on_request":
            url = f"/b2b-desk/on-request/{booking['hold_id']}/lines/{line['line_ref']}/accept"
            await _ok(await c.post(url, headers=_staff(cis, SALES)))


async def test_generate_books_the_hand_priced_tour_with_its_operating_dmc(
    client: Client,  # noqa: F811
    admin: asyncpg.Connection,  # noqa: F811
    env: dict[str, Any],  # noqa: F811
) -> None:
    try:
        c, cis, m2m = client
        sales = _staff(cis, SALES)
        quote = await _ask(c, m2m, await _hand_priced_tour(c, cis, admin, env["dmc"]))
        body = {"quote_id": quote["quote_id"], "price_hash": quote["price_hash"], "proposal_ref": f"{NAME} {PHONE}",
                "proposal_version": 1}  # fmt: skip
        hold = await _ok(await c.post("/b2b/v1/holds", json=body, headers=_m2m(m2m, "it-1362-h1")), 201)
        code = await admin.fetchval("SELECT code FROM booking.supplier_requests")
        answer = {"outcome": "confirmed_new_net", "supplier_ref": "LOTUS-62", "new_net_amount": "1180.00",
                  "new_net_currency": "USD"}  # fmt: skip
        await _ok(await c.post(f"/b2b-desk/supplier-requests/{code}/answer", json=answer, headers=sales))
        confirm = {"price_hash": quote["price_hash"], "deposit_ref": "pay_1362"}
        booking = await _ok(
            await c.post(f"/b2b/v1/holds/{hold['hold_id']}/confirm", json=confirm, headers=_m2m(m2m, "it-1362-c1")), 201
        )
        await _accept_if_on_request(c, cis, booking)
        case_id = booking["booking_id"]
        gen = f"/trip-cases/{case_id}/supplier-bookings/generate"

        made = await _ok(await c.post(gen, headers=sales))
        assert made["created"] == 1
        [sb] = [i for i in made["items"] if i["live"]]
        assert (sb["supplier"]["id"], sb["status"], sb["quote_part_id"], sb["b2b_line"]) == (
            env["dmc"], "pending", None, None)  # fmt: skip
        assert sb["version_item_id"] and sb["service_date"] == "2027-02-01" and sb["pax"] == 3
        assert (Decimal(str(sb["net_amount"])), sb["net_currency"]) == (Decimal("1180.00"), "USD")
        assert sb["item_description"].startswith("Invented Lotus Valley 4D · whole tour")
        assert not [i for i in made["unbooked_items"] if i["skip_reason"] == "sold_before_split"]
        assert not [i for i in made["unbooked_items"] if i.get("bookable")]

        again = await _ok(await c.post(gen, headers=sales))
        assert again["created"] == 0 and len([i for i in again["items"] if i["live"]]) == 1

        # the DMC's booking is requested, confirmed and then billable for that DMC (the payout gate's input)
        await _ok(await c.post(f"/supplier-bookings/{sb['id']}/request", headers=sales))
        await _ok(await c.post(f"/supplier-bookings/{sb['id']}/confirm", json={"confirmation_ref": "LOTUS-62-B"},
                               headers=sales))  # fmt: skip
        # AA-1432: the B2B desk reads no supplier bills; finance (bill.read) checks the billable list.
        await admin.execute(
            "INSERT INTO booking.staff_users (cis_user_id, role, active, name) VALUES ($1, 'finance', true, $1)"
            " ON CONFLICT (cis_user_id) DO UPDATE SET role = 'finance', active = true",
            FINANCE,
        )
        params = {"supplier_id": env["dmc"], "case": case_id}
        assert (await c.get("/supplier-bills/billable", params=params, headers=sales)).status_code == 403
        billable = await _ok(await c.get("/supplier-bills/billable", params=params, headers=_staff(cis, FINANCE)))
        assert [i["id"] for i in billable["items"]] == [sb["id"]]
    finally:
        await clean_bookings(admin)  # the booking, its supplier booking and trip case go before the fixtures' purge
        await admin.execute("DELETE FROM booking.staff_users WHERE cis_user_id = $1", FINANCE)


async def test_the_desk_finds_a_request_by_its_code(
    client: Client,  # noqa: F811
    admin: asyncpg.Connection,  # noqa: F811
    env: dict[str, Any],  # noqa: F811
) -> None:
    """The Supplier requests tab's search box (``q``): the S306 rehearsal could not see its request among ~60 test
    rows on the first page; the code, a part of it in any case, or the supplier's name finds it, nothing else does."""
    c, cis, m2m = client
    sales = _staff(cis, SALES)
    await _ask(c, m2m, await _hand_priced_tour(c, cis, admin, env["dmc"]))
    code = await admin.fetchval("SELECT code FROM booking.supplier_requests")

    async def found(q: str) -> list[str]:
        params = {"status": "all", "include_test": "true", "q": q}
        return [r["code"] for r in (await _ok(await c.get("/b2b-desk/supplier-requests", params=params,
                                                          headers=sales)))["items"]]  # fmt: skip

    assert await found(code) == [code]
    assert await found(f" {code.lower()} ") == [code]
    assert await found("lotus dmc") == [code]
    assert await found("SR-999999") == []
    assert await found("%") == []  # a wildcard is taken literally
