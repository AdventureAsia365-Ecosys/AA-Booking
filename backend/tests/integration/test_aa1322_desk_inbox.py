"""AA-1322: the B2B desk inbox end to end as role ``booking`` on PostgreSQL (the AA-973 fixtures and the AA-1357
supplier request environment). All names are invented.

- An agency's quote that asks a supplier is a "Quote requested" row (chase the supplier) with the request code; its
  hold, moved to end within ``b2b_desk_hold_ends_soon_hours``, is a "Hold ends soon" row (chase the suppliers).
- The supplier confirms a higher net: the request row goes, the hold's final quote is a "Price changed" row (the
  provisional and final totals), and the hold is kept 48 hours, so it no longer ends soon.
- A staff desk booking an administrator booked before its supplier answered is an "Agency confirmed" row (accept or
  decline the line); once its supplier booking is generated (pending) the line is answered on the Suppliers tab and
  the supplier booking is a row of its own (send it).
- Every SQL of the inbox runs for an administrator (draft invoices, payments to approve, desk price approvals, the
  gate's live-hold count) and the rows are ordered by how long the agency has waited; a hold row says whether the
  Waiting for suppliers tab lists it (``on_gate``).
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import asyncpg
import httpx
import pytest

from app.db import Database
from tests.integration import ops
from tests.integration.test_aa1357_supplier_requests import requests_env  # noqa: F401 — fixture used by name
from tests.integration.test_aa1359_final_quote import _answer_new_net, _as_owner, _quote_and_hold, _request_code
from tests.integration.test_bk020_b2b import (  # noqa: F401 — fixtures admin, client, plan are used by name
    ADMIN,
    SALES,
    _ok,
    _staff,
    admin,
    client,
    plan,
)
from tests.integration.test_bk022_b2b import _room
from tests.staff_tokens import LocalCis, LocalM2M

FIXTURES = (admin, client, plan, requests_env)  # the AA-973 and AA-1357 fixtures, used by name below

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

Client = tuple[httpx.AsyncClient, LocalCis, LocalM2M, Database]
INBOX = "/b2b-desk/inbox"
REASON = "Supplier confirmed on the phone, reference KB-1322"


def _by_key(page: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {row["key"]: row for row in page["items"]}


async def test_a_quote_waiting_for_its_supplier_then_a_price_change(
    client: Client,
    admin: asyncpg.Connection,  # noqa: F811
    requests_env: dict[str, str],  # noqa: F811
) -> None:
    c, cis, m2m, _ = client
    sales = _staff(cis, SALES)
    quote, hold = await _quote_and_hold(c, m2m, requests_env, "INBOX-1322")
    code = await _request_code(admin, quote["quote_id"])

    page = await _ok(await c.get(INBOX, headers=sales))
    row = _by_key(page)[f"request:{code}"]
    assert (row["kind"], row["action"], row["proposal_ref"]) == ("quote_requested", "chase_supplier", "INBOX-1322")
    assert row["request_code"] == code and row["waiting_since"] and row["due_at"] and row["title"]
    assert page["billing"] is False and page["hold_ends_soon_hours"] == 24 and page["unavailable"] == []
    assert f"ends:{hold['hold_id']}" not in _by_key(page)  # 48 hours left: not yet ending soon

    await _as_owner(admin, "UPDATE booking.b2b_holds SET expires_at = now() + interval '3 hours' WHERE id = $1::uuid",
                    hold["hold_id"])  # fmt: skip
    ending = _by_key(await _ok(await c.get(INBOX, headers=sales)))[f"ends:{hold['hold_id']}"]
    assert (ending["kind"], ending["action"]) == ("hold_ends_soon", "chase_suppliers_hold")
    assert ending["hold_id"] == hold["hold_id"] and ending["due_at"]
    assert ending["on_gate"] is True and ending["hold_ends_soon"] is True  # its room waits on request

    # The room was priced at 1,000,000 VND a night; the supplier confirms 1,500,000 (+50 %).
    assert (await _answer_new_net(c, cis, code, "1500000.00"))["final_quotes"] == 1
    after = await _ok(await c.get(INBOX, headers=sales))
    rows = _by_key(after)
    assert f"request:{code}" not in rows
    assert f"ends:{hold['hold_id']}" not in rows  # the final quote kept the hold 48 hours
    price = rows[f"price:{hold['hold_id']}"]
    assert (price["kind"], price["action"]) == ("price_changed", "follow_up_price")
    assert price["on_gate"] is True and price["hold_ends_soon"] is False and after["truncated"] is False
    assert (
        Decimal(price["amount"]["value"])
        > Decimal(price["amount"]["before"])
        == Decimal(quote["total_b2b_price"]["amount"])
    )
    assert after["counts"]["price_changed"] == sum(1 for r in after["items"] if r["kind"] == "price_changed")


async def test_an_agency_booking_on_the_desk_then_its_supplier_booking(
    client: Client,
    admin: asyncpg.Connection,  # noqa: F811
    requests_env: dict[str, str],  # noqa: F811
) -> None:
    c, cis, _, _ = client
    boss, sales = _staff(cis, ADMIN), _staff(cis, SALES)
    entry = {"partner_id": requests_env["partner"], "agency_ref": "AG-1322", "currency": "USD",
             "lines": [_room(requests_env["room"])], "supplier_override_reason": REASON}  # fmt: skip
    try:
        booked = await _ok(await c.post("/b2b-desk/entries", json=entry,
                                        headers={**boss, "Idempotency-Key": "desk-1322-1"}), 201)  # fmt: skip
        hold_id, case = booked["hold_id"], booked["trip_case"]
        page = await _ok(await c.get(INBOX, headers=boss))
        line = _by_key(page)[f"line:{hold_id}:room"]
        assert (line["kind"], line["action"]) == ("agency_confirmed", "answer_line")
        assert line["case_code"] == case["code"] and line["service_date_passed"] is False
        assert page["billing"] is True  # an administrator also reads the draft invoices and payments (no row here)
        waits = [r["waiting_since"] for r in page["items"] if r["waiting_since"]]
        assert waits == sorted(waits)

        [sb] = (await _ok(await c.post(f"/trip-cases/{case['id']}/supplier-bookings/generate", headers=sales)))["items"]
        rows = _by_key(await _ok(await c.get(INBOX, headers=sales)))
        assert rows[f"line:{hold_id}:room"]["action"] == "answer_on_suppliers_tab"
        send = rows[f"supplier-booking:{sb['code']}"]
        assert (send["kind"], send["action"], send["case_code"]) == (
            "agency_confirmed",
            "send_supplier_booking",
            case["code"],
        )
        assert send["detail"] and send["title"]
        await _ok(await c.post(f"/supplier-bookings/{sb['id']}/request", headers=sales))
        assert f"supplier-booking:{sb['code']}" not in _by_key(await _ok(await c.get(INBOX, headers=sales)))
    finally:
        await ops.purge_ops(admin)
