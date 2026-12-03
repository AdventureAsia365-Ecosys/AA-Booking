"""AA-1256 end to end over HTTP on a real PostgreSQL, as role ``booking``: the staff price tools treat a tour quoted
from its published hand price version (no component, AA-1189 D3) like a tour priced from its components.

1. Price setup: before a version is published the tour shows ``add_components`` and bulk Make sellable skips it
   (``no_components``); once a version is published it shows ``hand_quotable`` and ``make_sellable``, the bulk action
   makes it sellable and it shows ``done``.
2. The workbook: Sellable = yes on that tour passes the dry run and the import; a Prices row with only a Net cost /
   person becomes a draft version row priced from the net by the b2b rule (net and margin kept).
3. Hold and confirm of a hand-priced quote line: the line is on request (no departure), the hold holds it, the confirm
   makes the B2B trip case with the line's item and cost row (``hand price version``, no supplier cost) and opens the
   line on the on-request desk; AA accepts it there and the line is confirmed.

Names and amounts are invented."""

from __future__ import annotations

import base64
import io
from collections.abc import AsyncIterator
from decimal import Decimal as D
from typing import Any

import asyncpg
import httpx
import pytest
import pytest_asyncio
from openpyxl import Workbook

from tests.integration import test_bk020_b2b as bk020
from tests.integration.conftest import make_sellable
from tests.integration.test_aa1189_hand_price_api import (  # noqa: F401 — fixtures used by name
    HAND_SOURCE,
    TENANT,
    _b2b_row,
    _m2m,
    _publish,
    _quote,
    hand_clean,
)
from tests.integration.test_bk019_b2b import (  # noqa: F401 — fixtures used by name
    ADMIN,
    MAKER,
    SALES,
    _ok,
    _staff,
    admin,
    client,
)
from tests.staff_tokens import CRM_CLIENT, LocalCis, LocalM2M

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

Client = tuple[httpx.AsyncClient, LocalCis, LocalM2M]
ROWS = [
    _b2b_row("2027-01-01", "2027-03-31", "500.00", 2, 2),
    _b2b_row("2027-01-01", "2027-03-31", "450.00", 3, 4, single_supplement_amount="100.00"),
]


@pytest_asyncio.fixture
async def booked_clean(admin: asyncpg.Connection, hand_clean: None) -> AsyncIterator[None]:  # noqa: F811
    """Holds, B2B cases and desk rows go before the hand price fixture purges the quotes and the plan."""
    await bk020._clean(admin)
    try:
        yield
    finally:
        await bk020._clean(admin)


async def _plan(c: httpx.AsyncClient, cis: LocalCis, admin: asyncpg.Connection) -> str:  # noqa: F811
    commercial = {"sellable": False, "price_hint": {"amount": "500.00", "currency": "USD", "basis": "per_person"}}
    await _ok(await c.put(f"/catalog/trip-plans/{HAND_SOURCE}/commercial", json=commercial, headers=_staff(cis, MAKER)))
    return await admin.fetchval("SELECT id::text FROM booking.trip_plans WHERE source_id = $1", HAND_SOURCE)


async def _row(c: httpx.AsyncClient, cis: LocalCis) -> dict[str, Any]:
    bench = await _ok(await c.get("/catalog/price-workbench", params={"q": HAND_SOURCE}, headers=_staff(cis, MAKER)))
    [row] = bench["items"]
    return row


async def _action(c: httpx.AsyncClient, cis: LocalCis, action: str) -> list[tuple[str, str | None]]:
    body = {"action": action, "tour_keys": [HAND_SOURCE]}
    out = await _ok(await c.post("/catalog/price-workbench/actions", json=body, headers=_staff(cis, MAKER)))
    return [(r["outcome"], r["reason"]) for r in out["results"]]


def _keyed(m2m: LocalM2M, key: str) -> dict[str, str]:
    return {**_m2m(m2m), "Idempotency-Key": key}


def _workbook(sheets: dict[str, list[list[Any]]]) -> str:
    wb = Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        for row in rows:
            ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return base64.b64encode(buf.getvalue()).decode()


async def test_price_setup_and_the_workbook_take_a_hand_priced_tour(
    client: Client,  # noqa: F811
    admin: asyncpg.Connection,  # noqa: F811
    hand_clean: None,  # noqa: F811
) -> None:
    c, cis, _ = client
    maker = _staff(cis, MAKER)
    plan_id = await _plan(c, cis, admin)

    # 1. No published version yet: nothing prices it, the component step is the next one, bulk sell refuses it.
    row = await _row(c, cis)
    assert (row["hand_quotable"], row["next_step"]) == (False, "add_components")
    assert await _action(c, cis, "make_sellable") == [("skipped", "no_components")]

    # Published: the agency quote prices it from the version, so the workbench says so and bulk sell takes it.
    await _publish(c, cis, HAND_SOURCE, ROWS)
    row = await _row(c, cis)
    assert (row["status"], row["hand_quotable"], row["next_step"]) == ("hand_priced", True, "make_sellable")
    assert row["checks"]["price"] == {"ok": True, "kind": "hand"} and row["components"] == 0
    assert await _action(c, cis, "make_sellable") == [("done", None)]
    assert (await _row(c, cis))["next_step"] == "done"
    assert await _action(c, cis, "make_not_sellable") == [("done", None)]

    # 2. The workbook: Sellable = yes passes; a Prices row with only a net cost becomes a draft row priced from it.
    data = _workbook(
        {
            "Tours": [["Tour key", "Sellable"], [HAND_SOURCE, "yes"]],
            "Prices": [
                ["Tour key", "Valid from", "Valid to", "Pax min", "Pax max", "Net cost / person"],
                [HAND_SOURCE, "2027-01-01", "2027-03-31", 5, 7, "300"],
            ],
        }
    )
    body = {"data_base64": data, "filename": "hand.xlsx"}
    dry = await _ok(await c.post("/catalog/price-import", params={"dry_run": "true"}, json=body, headers=maker))
    [tour] = dry["tours"]
    assert (tour["sellable_before"], tour["sellable_after"], tour["status_after"]) == (False, True, "hand_priced")
    done = await _ok(await c.post("/catalog/price-import", json=body, headers=maker))
    [draft] = done["price_drafts"]
    assert draft["unchanged"] is False
    assert await admin.fetchval("SELECT sellable FROM booking.trip_plans WHERE id = $1::uuid", plan_id) is True
    net_row = await admin.fetchrow(
        "SELECT amount, net_amount, net_currency::text AS net_currency, effective_margin, overridden"
        " FROM booking.price_list_version_rows WHERE version_id = $1::uuid",
        draft["version_id"],
    )
    assert (net_row["net_amount"], net_row["net_currency"].strip(), net_row["overridden"]) == (D("300"), "USD", False)
    assert net_row["amount"] > net_row["net_amount"] and net_row["effective_margin"] > 0
    again = await _ok(await c.post("/catalog/price-import", json=body, headers=maker))
    assert again["price_drafts"][0]["unchanged"] is True  # the same file: the open draft, nothing new


async def test_hold_and_confirm_of_a_hand_priced_line(
    client: Client,  # noqa: F811
    admin: asyncpg.Connection,  # noqa: F811
    booked_clean: None,
) -> None:
    c, cis, m2m = client
    partner = {"tenant_id": TENANT, "agency_name": "Invented Egret Travel", "m2m_client_id": CRM_CLIENT}
    await _ok(await c.post("/b2b-partners", json=partner, headers=_staff(cis, ADMIN)), 201)
    plan_id = await _plan(c, cis, admin)
    await _publish(c, cis, HAND_SOURCE, ROWS)
    await make_sellable(admin, HAND_SOURCE)
    version_id = await admin.fetchval(
        "SELECT id::text FROM booking.price_list_versions WHERE trip_plan_id = $1::uuid AND status = 'published'",
        plan_id,
    )
    line = {"line_ref": "tour", "component_id": f"tp:{plan_id}", "service_date": "2027-02-01", "pax": {"adult": 3}}
    quote = await _ok(await _quote(c, m2m, [line]), 201)
    [priced] = quote["lines"]
    assert priced["b2b_price"] == {"amount": "1450.00", "currency": "USD"}  # 3 x 450 + one single room 100
    assert (priced["price_version_id"], priced["availability"]) == (version_id, "on_request")

    hold_body = {
        "quote_id": quote["quote_id"],
        "price_hash": quote["price_hash"],
        "proposal_ref": "PRO-1189",  # the ref _quote sends
        "proposal_version": 1,
    }
    hold = await _ok(await c.post("/b2b/v1/holds", json=hold_body, headers=_keyed(m2m, "key-1256-hold")), 201)
    assert hold["status"] == "active"
    assert [(x["line_ref"], x["line_status"]) for x in hold["lines"]] == [("tour", "on_request")]

    confirm = {"price_hash": quote["price_hash"], "deposit_ref": "pay_1256"}
    url = f"/b2b/v1/holds/{hold['hold_id']}/confirm"
    booking = await _ok(await c.post(url, json=confirm, headers=_keyed(m2m, "key-1256-conf")), 201)
    assert booking["lines"] == [{"line_ref": "tour", "status": "on_request"}]
    again = await _ok(await c.post(url, json=confirm, headers=_keyed(m2m, "key-1256-conf-2")), 201)
    assert again == booking
    got = await _ok(await c.get(f"/b2b/v1/holds/{hold['hold_id']}", headers=_m2m(m2m)))
    assert got["status"] == "confirmed" and got["lines"][0]["b2b_price"] == priced["b2b_price"]

    # The B2B case: one item for the tour, its cost row says the price came from a hand price version (no supplier).
    case = await admin.fetchrow(
        "SELECT status, channel, source_id, currency FROM booking.trip_cases WHERE id = $1::uuid",
        booking["booking_id"],
    )
    assert tuple(case) == ("confirmed", "b2b", "PRO-1189", "USD")
    item = await admin.fetchrow(
        "SELECT i.source_tour_id, k.net_amount, k.supplier_note, k.supplier_rate_id"
        " FROM booking.trip_case_version_itinerary i"
        " JOIN booking.trip_case_versions v ON v.id = i.trip_case_version_id"
        " JOIN booking.version_item_costs k ON k.version_item_id = i.id"
        " WHERE v.trip_case_id = $1::uuid",
        booking["booking_id"],
    )
    assert item["source_tour_id"] == HAND_SOURCE and item["net_amount"] == D("0")
    assert "hand price version" in item["supplier_note"] and item["supplier_rate_id"] is None

    # The on-request desk: AA checks with the supplier, then accepts; the line is confirmed.
    sales = _staff(cis, SALES)
    desk = await _ok(await c.get("/b2b-desk/on-request", headers=sales))
    assert [i["line_ref"] for i in desk["items"] if i["hold_id"] == hold["hold_id"]] == ["tour"]
    # AA-1358: a hand-priced tour has no parts, so Booking asks no supplier; accepting it without a supplier booking is
    # an administrator's call with a reason (sales: 409).
    accept_url = f"/b2b-desk/on-request/{hold['hold_id']}/lines/tour/accept"
    blocked = await c.post(accept_url, headers=sales)
    assert blocked.status_code == 409 and blocked.json()["supplier_state"] == "nothing_to_ask", blocked.text
    reason = {"override_reason": "The DMC confirmed the hand-priced tour by e-mail"}
    await _ok(await c.post(accept_url, json=reason, headers=_staff(cis, ADMIN)))
    status = await admin.fetchval(
        "SELECT status FROM booking.b2b_hold_lines WHERE hold_id = $1::uuid AND line_ref = 'tour'", hold["hold_id"]
    )
    assert status == "confirmed"
