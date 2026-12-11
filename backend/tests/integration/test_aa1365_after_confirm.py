"""AA-1365 (bk-095) end to end on PostgreSQL, as role ``booking`` through the API (the AA-973 and AA-1357 fixtures; all
names invented): changes after AA confirmed an agency booking.

- The staff cancel dry run shows the agency fee, each supplier's fee from its contract tiers and AA's net.
- An agency's own cancellation policy wins over the tour's and the default (quote, confirm lock, ``/terms``).
- An amendment for new dates prices the booking again and asks its supplier under its own key (the booking's own
  request is kept); it applies only once the supplier said yes, then the hold holds a new final quote (the agency is
  told), the trip case moves and the booking's earlier request is superseded. A withdrawn amendment and a cancelled
  booking end the amendment's requests.
- After a supplier declines, the desk lists same-class alternatives and records the ones offered to the agency.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import asyncpg
import httpx
import pytest
import pytest_asyncio

from app.db import Database
from tests.integration.test_aa1357_supplier_requests import requests_env  # noqa: F401 — fixture used by name
from tests.integration.test_bk020_b2b import (  # noqa: F401 — fixtures admin, client, plan are used by name
    ADMIN,
    CHECKER,
    DAY1,
    DAY1_DATE,
    MAKER,
    TENANT,
    TODAY,
    _hold_body,
    _insert,
    _m2m,
    _ok,
    _staff,
    _suppliers_yes,
    admin,
    client,
    plan,
)
from tests.integration.test_bk022_b2b import _feed, _room
from tests.staff_tokens import LocalCis, LocalM2M

FIXTURES = (admin, client, plan, requests_env)
pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

Client = tuple[httpx.AsyncClient, LocalCis, LocalM2M, Database]
MIGRATION = Path(__file__).resolve().parents[3] / "migrations" / "095_after_confirm_changes.sql"
# Red River DMC's contract tiers in this module: 60+ days 0 %, 20-59 days 40 %, 0-19 days 100 %.
SUPPLIER_TIERS = [{"min_days": 60, "fee_pct": 0}, {"min_days": 20, "fee_pct": 40}, {"min_days": 0, "fee_pct": 100}]


async def _owner(conn: asyncpg.Connection) -> None:
    owner = await conn.fetchval("SELECT nspowner::regrole::text FROM pg_namespace WHERE nspname = 'booking'")
    await conn.execute(f'SET LOCAL ROLE "{owner}"')


@pytest_asyncio.fixture
async def env(
    migrated_admin_dsn: str, admin: asyncpg.Connection, requests_env: dict[str, str]
) -> AsyncIterator[dict[str, str]]:
    """bk-095 first (another module's replay of bk-021 brings its old scope index back); afterwards the amendments and
    the agency policies go before the AA-973 clean-up deletes holds, quotes and partners."""
    conn = await asyncpg.connect(migrated_admin_dsn)
    try:
        await conn.execute("SET ROLE bk_owner")
        await conn.execute(MIGRATION.read_text(encoding="utf-8"))
    finally:
        await conn.close()
    try:
        yield requests_env
    finally:
        async with admin.transaction():
            await _owner(admin)
            await admin.execute("DELETE FROM booking.b2b_amendments")
            agency = "SELECT id FROM booking.cancellation_policies WHERE party_tenant_id IS NOT NULL"
            await admin.execute(f"UPDATE booking.b2b_holds SET cancellation_policy_id = NULL"
                                f" WHERE cancellation_policy_id IN ({agency})")  # fmt: skip
            await admin.execute("DELETE FROM booking.cancellation_policies WHERE party_tenant_id IS NOT NULL")
            await admin.execute("DELETE FROM booking.notifications WHERE type = 'b2b_booking.amended'")
            await admin.execute("ALTER TABLE booking.supplier_contract_terms DISABLE TRIGGER USER")
            await admin.execute("DELETE FROM booking.supplier_contract_terms")
            await admin.execute("ALTER TABLE booking.supplier_contract_terms ENABLE TRIGGER USER")


async def _tiers(admin: asyncpg.Connection) -> None:
    """The fixture contract's cancellation tiers (written past the publish guard: test data only)."""
    async with admin.transaction():
        await _owner(admin)
        await admin.execute("ALTER TABLE booking.supplier_contract_terms DISABLE TRIGGER USER")
        await admin.execute(
            "INSERT INTO booking.supplier_contract_terms (supplier_contract_id, cancellation_tiers, created_by)"
            " SELECT id, $1::jsonb, 'it-1365' FROM booking.supplier_contracts WHERE title = 'Contract 973'",
            json.dumps(SUPPLIER_TIERS),
        )
        await admin.execute("ALTER TABLE booking.supplier_contract_terms ENABLE TRIGGER USER")


async def _book(c: httpx.AsyncClient, m2m: LocalM2M, admin: asyncpg.Connection, env: dict[str, str], ref: str):
    """A room asked of its supplier, held, the supplier's yes, confirmed: (quote, hold, booking)."""
    body = {"proposal_ref": ref, "proposal_version": 1, "currency": "USD", "lines": [_room(env["room"])],
            "request_suppliers": True}  # fmt: skip
    quote = await _ok(await c.post("/b2b/v1/quotes", json=body, headers=_m2m(m2m)), 201)
    hold = await _ok(await c.post("/b2b/v1/holds", json=_hold_body(quote, ref), headers=_m2m(m2m, f"{ref}-h")), 201)
    assert await _suppliers_yes(admin, hold["hold_id"]) == 1
    confirm = {"price_hash": quote["price_hash"]}
    url = f"/b2b/v1/holds/{hold['hold_id']}/confirm"
    booking = await _ok(await c.post(url, json=confirm, headers=_m2m(m2m, f"{ref}-c")), 201)
    return quote, hold, booking


def _key(tag: str) -> dict[str, str]:
    return {"Idempotency-Key": f"it-1365-{tag}-{uuid.uuid4().hex[:8]}"}


async def test_the_cancel_dry_run_shows_the_agency_fee_the_supplier_fee_and_aa_net(
    client: Client, admin: asyncpg.Connection, env: dict[str, str]
) -> None:
    c, cis, m2m, _ = client
    await _tiers(admin)
    _, _, booking = await _book(c, m2m, admin, env, "AM-CANCEL")
    url = f"/b2b-desk/bookings/{booking['booking_id']}/cancel?dry_run=true"
    dry = await _ok(await c.post(url, json={"reason_code": "client_cancelled"},
                                 headers=_staff(cis, ADMIN) | _key("dry")))  # fmt: skip
    view = dry["aa_view"]
    assert view["agency_fee"] == dry["fee"] and view["policy_scope"] == "default"
    [fee] = view["supplier_fees"]
    # The room night (1,000,000 VND = 40 USD, asked at its USD net), 30 days before: the 20-day tier, 40 % = 16 USD.
    assert (fee["source"], fee["basis"], fee["days_before"], fee["fee_pct"]) == (
        "supplier_request", "contract_tiers", (DAY1_DATE - TODAY).days, "40.00")  # fmt: skip
    assert fee["fee"] == {"amount": "16.00", "currency": "USD"} and fee["fee_usd"] == "16.00"
    assert view["complete"]
    assert Decimal(view["aa_net_usd"]) == Decimal(view["agency_fee_usd"]) - Decimal("16.00")
    assert await admin.fetchval("SELECT count(*) FROM booking.b2b_cancellations") == 0  # a dry run writes nothing
    agency_url = f"/b2b/v1/bookings/{booking['booking_id']}/cancel?dry_run=true"
    reason = {"reason_code": "client_cancelled"}
    agency = await _ok(await c.post(agency_url, json=reason, headers=_m2m(m2m, "it-1365-agency-dry")))
    assert "aa_view" not in agency and "supplier" not in json.dumps(agency)  # never a supplier fee to the agency


async def test_the_agency_policy_wins_over_the_tour_and_the_default(
    client: Client, admin: asyncpg.Connection, env: dict[str, str]
) -> None:
    c, cis, m2m, _ = client
    body = {"title": "Agency 973 own terms", "agency_tenant_id": TENANT, "valid_from": TODAY.isoformat(),
            "tiers": [{"min_days": 0, "fee_pct": 10}]}  # fmt: skip
    made = await _ok(await c.post("/pricing/cancellation-policies", json=body, headers=_staff(cis, MAKER)), 201)
    assert (made["scope"], made["agency_tenant_id"], made["agency_name"]) == ("agency", TENANT, "Agency 973")
    later = (TODAY + timedelta(1)).isoformat()
    both = {**body, "source_id": "e1000000-0000-4000-8000-000000000973", "valid_from": later}
    refused = await c.post("/pricing/cancellation-policies", json=both, headers=_staff(cis, MAKER))
    assert refused.status_code == 422 and refused.json()["detail"] == "agency_policy_is_agency_wide"
    await _ok(await c.post(f"/pricing/cancellation-policies/{made['id']}/approve", headers=_staff(cis, CHECKER)))
    mine = f"/pricing/cancellation-policies?agency_tenant_id={TENANT}"
    listed = await _ok(await c.get(mine, headers=_staff(cis, MAKER)))
    assert [p["id"] for p in listed["items"]] == [made["id"]]

    terms = await _ok(await c.get("/b2b/v1/terms", headers=_m2m(m2m)))
    assert terms["cancellation_policy"]["policy_id"] == made["id"]
    quote, _, booking = await _book(c, m2m, admin, env, "AM-POLICY")
    assert quote["cancellation_policy"]["policy_id"] == made["id"]
    url = f"/b2b-desk/bookings/{booking['booking_id']}/cancel?dry_run=true"
    dry = await _ok(await c.post(url, json={"reason_code": "client_cancelled"}, headers=_staff(cis, ADMIN) | _key("p")))
    assert dry["fee_basis"] == {**dry["fee_basis"], "policy_id": made["id"], "fee_pct": "10.00"}
    assert dry["aa_view"]["policy_scope"] == "agency"


async def _amend(c: httpx.AsyncClient, cis: LocalCis, booking: dict[str, Any], **body: Any) -> httpx.Response:
    url = f"/b2b-desk/bookings/{booking['booking_id']}/amendments"
    return await c.post(url, json={"reason_code": "client_request", **body}, headers=_staff(cis, ADMIN))


async def test_an_amendment_for_new_dates_asks_the_supplier_and_yields_a_new_final_quote(
    client: Client, admin: asyncpg.Connection, env: dict[str, str]
) -> None:
    c, cis, m2m, _ = client
    quote, hold, booking = await _book(c, m2m, admin, env, "AM-DATES")
    new_start = DAY1_DATE + timedelta(days=7)
    quotes_before = await admin.fetchval("SELECT count(*) FROM booking.b2b_quotes")
    preview = await _ok(await c.post(f"/b2b-desk/bookings/{booking['booking_id']}/amendments?dry_run=true",
                                     json={"reason_code": "client_request", "start_date": new_start.isoformat()},
                                     headers=_staff(cis, ADMIN)))  # fmt: skip
    assert preview["dry_run"] and preview["new_start_date"] == new_start.isoformat()
    assert await admin.fetchval("SELECT count(*) FROM booking.b2b_quotes") == quotes_before  # nothing kept

    made = await _ok(await _amend(c, cis, booking, start_date=new_start.isoformat(), note="Client moved a week"))
    assert made["status"] == "waiting_suppliers" and made["request_ref"] == "AM-DATES~amend-1"
    assert [(x["line_ref"], x["supplier_state"], x["blocking"]) for x in made["lines"]] == [("room", "waiting", True)]
    again = await _amend(c, cis, booking, start_date=(new_start + timedelta(1)).isoformat())
    assert again.status_code == 409 and again.json()["detail"] == "amendment_waiting"
    apply_url = f"/b2b-desk/bookings/{booking['booking_id']}/amendments/{made['code']}/apply"
    early = await c.post(apply_url, headers=_staff(cis, ADMIN))
    assert early.status_code == 409 and early.json()["detail"] == "supplier_not_confirmed"
    rows = await admin.fetch("SELECT code, proposal_ref, status FROM booking.supplier_requests ORDER BY code")
    assert [(r["proposal_ref"], r["status"]) for r in rows] == [("AM-DATES", "confirmed"), ("AM-DATES~amend-1", "open")]

    # The supplier confirms the new dates at a higher net (1,200,000 VND a night).
    answer = {"outcome": "confirmed_new_net", "supplier_ref": "RR-1365", "new_net_amount": "1200000.00",
              "new_net_currency": "VND"}  # fmt: skip
    await _ok(await c.post(f"/b2b-desk/supplier-requests/{rows[1]['code']}/answer", json=answer,
                           headers=_staff(cis, ADMIN)))  # fmt: skip
    done = await _ok(await c.post(apply_url, headers=_staff(cis, ADMIN)))
    assert done["status"] == "applied" and done["lines"] is None
    assert Decimal(done["final_total"]["amount"]) > Decimal(done["quoted_total"]["amount"])

    row = await admin.fetchrow("SELECT * FROM booking.b2b_amendments WHERE code = $1", made["code"])
    held = await admin.fetchrow("SELECT quote_id FROM booking.b2b_holds WHERE id = $1::uuid", hold["hold_id"])
    assert held["quote_id"] == row["final_quote_id"] != row["amend_quote_id"]  # re-priced from the new net
    assert str(row["old_quote_id"]) == quote["quote_id"]  # the old quote is kept
    case = await admin.fetchrow("SELECT start_date FROM booking.trip_cases WHERE id = $1::uuid", booking["booking_id"])
    assert case["start_date"] == new_start
    final = await admin.fetchrow(
        "SELECT * FROM booking.b2b_final_quotes WHERE final_quote_id = $1", row["final_quote_id"]
    )
    assert str(final["provisional_quote_id"]) == quote["quote_id"] and final["stage"] == "after_hold"
    assert final["direction"] == "higher"
    agency = await _ok(await c.get(f"/b2b/v1/holds/{hold['hold_id']}", headers=_m2m(m2m)))
    assert agency["final_quote"]["quote_id"] == str(row["final_quote_id"])
    assert agency["quote_id"] == str(row["final_quote_id"])
    assert Decimal(agency["final_quote"]["total_b2b_price"]["amount"]) == row["final_total"]
    feed = await _feed(c, m2m)
    assert ("applied", str(row["final_quote_id"])) in [
        (e["final_status"], e["quote_id"]) for e in feed["items"] if e["type"] == "hold.final_quote"
    ]
    states = {r["proposal_ref"]: (r["status"], r["cancel_reason"]) for r in await admin.fetch(
        "SELECT proposal_ref, status, cancel_reason FROM booking.supplier_requests")}  # fmt: skip
    assert states == {"AM-DATES": ("cancelled", "superseded"), "AM-DATES~amend-1": ("confirmed_new_net", None)}
    assert "RR-1365" not in json.dumps(agency) and "Red River" not in json.dumps(feed)  # DMC to agency filter


async def test_a_withdrawn_or_cancelled_amendment_ends_its_requests(
    client: Client, admin: asyncpg.Connection, env: dict[str, str]
) -> None:
    c, cis, m2m, _ = client
    _, _, booking = await _book(c, m2m, admin, env, "AM-PARTY")
    first = await _ok(await _amend(c, cis, booking, party={"adult": 3}))
    assert first["new_party"] == {"adults": 3, "children": 0, "infants": 0}
    url = f"/b2b-desk/bookings/{booking['booking_id']}/amendments/{first['code']}/withdraw"
    assert (await _ok(await c.post(url, headers=_staff(cis, ADMIN))))["status"] == "withdrawn"
    second = await _ok(await _amend(c, cis, booking, start_date=(DAY1_DATE + timedelta(3)).isoformat()))
    cancel = f"/b2b/v1/bookings/{booking['booking_id']}/cancel"
    await _ok(await c.post(cancel, json={"reason_code": "client_cancelled"}, headers=_m2m(m2m, "it-1365-cancel")))
    listed = await _ok(await c.get(f"/b2b-desk/bookings/{booking['booking_id']}/amendments",
                                   headers=_staff(cis, ADMIN)))  # fmt: skip
    assert {a["code"]: a["status"] for a in listed["items"]} == {
        first["code"]: "withdrawn",
        second["code"]: "withdrawn",
    }
    reasons = {r["proposal_ref"]: r["cancel_reason"] for r in await admin.fetch(
        "SELECT proposal_ref, cancel_reason FROM booking.supplier_requests")}  # fmt: skip
    assert reasons["AM-PARTY~amend-1"] == "staff_withdrawn" and reasons["AM-PARTY~amend-2"] == "booking_cancelled"
    nothing = await _amend(c, cis, booking, start_date=DAY1)
    assert nothing.status_code == 409 and nothing.json()["detail"] == "booking_not_amendable"  # cancelled


async def _amend_and_apply(
    c: httpx.AsyncClient, cis: LocalCis, admin: asyncpg.Connection, booking: dict[str, Any], start: date, tag: str
) -> dict[str, Any]:
    """An amendment for ``start``, its supplier's yes, applied."""
    made = await _ok(await _amend(c, cis, booking, start_date=start.isoformat()))
    key = made["request_ref"]
    code = await admin.fetchval("SELECT code FROM booking.supplier_requests WHERE proposal_ref = $1", key)
    answer = {"outcome": "confirmed", "supplier_ref": f"RR-{tag}"}
    await _ok(await c.post(f"/b2b-desk/supplier-requests/{code}/answer", json=answer, headers=_staff(cis, ADMIN)))
    url = f"/b2b-desk/bookings/{booking['booking_id']}/amendments/{made['code']}/apply"
    return await _ok(await c.post(url, headers=_staff(cis, ADMIN)))


async def _requests(admin: asyncpg.Connection) -> dict[str, tuple[str, str | None]]:
    rows = await admin.fetch("SELECT proposal_ref, status, cancel_reason FROM booking.supplier_requests")
    return {r["proposal_ref"]: (r["status"], r["cancel_reason"]) for r in rows}


async def test_an_amendment_after_generate_cancels_the_requested_bookings_and_moves_the_case_back(
    client: Client, admin: asyncpg.Connection, env: dict[str, str]
) -> None:
    """The reviewed path: supplier bookings asked after Generate (case supplier_confirming), then an amendment."""
    c, cis, m2m, _ = client
    _, _, booking = await _book(c, m2m, admin, env, "AM-GEN")
    case_id = booking["booking_id"]
    made = await _ok(await c.post(f"/trip-cases/{case_id}/supplier-bookings/generate", headers=_staff(cis, ADMIN)))
    [sb] = made["items"]
    await _ok(await c.post(f"/supplier-bookings/{sb['id']}/request", headers=_staff(cis, ADMIN)))
    status = "SELECT status FROM booking.trip_cases WHERE id = $1::uuid"
    assert await admin.fetchval(status, case_id) == "supplier_confirming"

    done = await _amend_and_apply(c, cis, admin, booking, DAY1_DATE + timedelta(days=5), "GEN")
    assert done["status"] == "applied"
    assert await admin.fetchval(status, case_id) == "confirmed"  # nothing live any more
    row = await admin.fetchrow("SELECT status, updated_by FROM booking.supplier_bookings WHERE id = $1::uuid", sb["id"])
    assert (row["status"], row["updated_by"]) == ("cancelled", ADMIN)
    audited = await admin.fetchval(
        "SELECT count(*) FROM booking.audit_logs WHERE action = 'supplier_booking.cancelled' AND entity_id = $1::uuid",
        sb["id"],
    )
    assert audited == 1
    superseded = await admin.fetchval(
        "SELECT count(*) FROM booking.audit_logs a JOIN booking.supplier_requests r ON r.id = a.entity_id"
        " WHERE a.action = 'supplier_request.superseded' AND a.after->>'reason' = 'superseded'"
        " AND r.proposal_ref = 'AM-GEN'"
    )
    assert superseded == 1  # the booking's own request, audited on the request


async def test_a_second_amendment_and_a_cancel_end_the_earlier_amendment_requests(
    client: Client, admin: asyncpg.Connection, env: dict[str, str]
) -> None:
    c, cis, m2m, _ = client
    _, _, booking = await _book(c, m2m, admin, env, "AM-TWICE")
    await _amend_and_apply(c, cis, admin, booking, DAY1_DATE + timedelta(days=4), "T1")
    assert await _requests(admin) == {"AM-TWICE": ("cancelled", "superseded"),
                                      "AM-TWICE~amend-1": ("confirmed", None)}  # fmt: skip
    await _amend_and_apply(c, cis, admin, booking, DAY1_DATE + timedelta(days=8), "T2")
    # The first amendment's requests were for dates the booking no longer has.
    assert await _requests(admin) == {"AM-TWICE": ("cancelled", "superseded"),
                                      "AM-TWICE~amend-1": ("cancelled", "superseded"),
                                      "AM-TWICE~amend-2": ("confirmed", None)}  # fmt: skip
    cancel = f"/b2b/v1/bookings/{booking['booking_id']}/cancel"
    await _ok(await c.post(cancel, json={"reason_code": "client_cancelled"}, headers=_m2m(m2m, "it-1365-twice")))
    # The applied amendment's requests are the booking's: the cancel withdraws them.
    assert (await _requests(admin))["AM-TWICE~amend-2"] == ("cancelled", "booking_cancelled")


async def test_a_declined_room_lists_same_class_alternatives_to_offer(
    client: Client, admin: asyncpg.Connection, env: dict[str, str]
) -> None:
    c, cis, m2m, _ = client
    place = str(uuid.uuid4())
    other = await _insert(admin, "suppliers", company_name="Jade Coast DMC", categories=["hotel"], country_code="VN",
                          created_by=MAKER)  # fmt: skip
    contract = await _insert(admin, "supplier_contracts", supplier_id=other, title="Contract 1365",
                             valid_from=TODAY - timedelta(30), valid_to=TODAY + timedelta(365), currency="VND",
                             created_by=MAKER)  # fmt: skip
    hotel = await _insert(admin, "hotels", supplier_id=other, name="Willow Bay Hotel", star_rating=4,
                          destination_id=place, created_by=MAKER)  # fmt: skip
    room = await _insert(admin, "hotel_room_types", hotel_id=hotel, name="Superior", max_occupancy=2, created_by=MAKER)
    await _insert(admin, "supplier_rates", supplier_contract_id=contract, valid_from=TODAY - timedelta(30),
                  valid_to=TODAY + timedelta(365), hotel_room_type_id=room, unit="room_night", net_amount=900_000,
                  currency="VND", created_by=MAKER)  # fmt: skip
    await admin.execute("UPDATE booking.supplier_contracts SET status = 'published', published_by = $2,"
                        " published_at = now() WHERE id = $1::uuid", contract, CHECKER)  # fmt: skip
    await admin.execute(
        "UPDATE booking.hotels SET star_rating = 4, destination_id = $1::uuid WHERE name = 'Hanoi Emerald'", place
    )
    body = {"proposal_ref": "AM-ALT", "proposal_version": 1, "currency": "USD", "lines": [_room(env["room"])],
            "request_suppliers": True}  # fmt: skip
    quote = await _ok(await c.post("/b2b/v1/quotes", json=body, headers=_m2m(m2m)), 201)
    code = await admin.fetchval(
        "SELECT r.code FROM booking.supplier_requests r JOIN booking.supplier_request_items i"
        " ON i.supplier_request_id = r.id WHERE i.quote_id = $1::uuid", quote["quote_id"]
    )  # fmt: skip
    early = await c.get(f"/b2b-desk/supplier-requests/{code}/alternatives", headers=_staff(cis, ADMIN))
    assert early.status_code == 409 and early.json()["detail"] == "not_declined"
    decline = {"outcome": "declined", "decline_code": "sold_out"}
    await _ok(await c.post(f"/b2b-desk/supplier-requests/{code}/answer", json=decline, headers=_staff(cis, ADMIN)))
    found = await _ok(await c.get(f"/b2b-desk/supplier-requests/{code}/alternatives", headers=_staff(cis, ADMIN)))
    [item] = found["items"]
    assert item["kind"] == "hotel_room"
    assert [(x["component_id"], x["title"], x["has_rate"]) for x in item["candidates"]] == [
        (f"rt:{room}", "Willow Bay Hotel - Superior", True)
    ]
    assert item["candidates"][0]["net"] == {"amount": "900000.00", "currency": "VND"}
    offered = await _ok(await c.post(f"/b2b-desk/supplier-requests/{code}/alternatives/offer",
                                     json={"component_ids": [f"rt:{room}"]}, headers=_staff(cis, ADMIN)))  # fmt: skip
    assert f"rt:{room}" in offered["text"] and "900000" not in offered["text"] and "Jade Coast" not in offered["text"]
    bad = await c.post(f"/b2b-desk/supplier-requests/{code}/alternatives/offer",
                       json={"component_ids": [f"rt:{env['room']}"]}, headers=_staff(cis, ADMIN))  # fmt: skip
    assert bad.status_code == 422 and bad.json()["detail"] == "not_an_alternative"
    audited = await admin.fetchval(
        "SELECT count(*) FROM booking.audit_logs WHERE action = 'supplier_request.alternatives_offered'"
    )
    assert audited == 1
