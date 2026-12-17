"""AA-1394 — the business-owner Today (``GET /booking/today/owner``) over HTTP on a real PostgreSQL, role ``booking``.

- The CIS ``is_business_owner`` marker (the CI stub of ``shared.v_staff_booking_grant``) decides: the business owner
  gets the page, the tech lead gets ``viewer: null`` unless he asks for the preview, a sales holder never gets it.
- The "Only you decide" band counts like My work (the same tile counter) and lists the bills by name with their
  amount; the terms drafts are the ones she did not edit last.
- The funnel's booked number equals the trip case list for its ``source`` / ``from`` / ``to`` filter; the sellable
  tours by country equal the price workbench's own filter.

- The tech lead's preview reads every queue as the business owner would (S314): his own pending price version, bill,
  bank account, terms draft and tier discount are there, band and list under it equal hers, nothing is written, and
  approving his own version is still 403 ``maker_checker``.

All names, subs and codes are invented."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, time
from typing import Any

import asyncpg
import httpx
import pytest
import pytest_asyncio

from app.auth import custom_roles
from app.db import Database
from app.main import create_app
from app.settings import Settings
from tests.integration import ops
from tests.staff_tokens import LocalCis

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

OWNER_SUB, LEAD_SUB = (f"c1394000-0000-4000-8000-00000000000{n}" for n in (1, 2))
OWNER, LEAD = f"cog:{OWNER_SUB}", f"cog:{LEAD_SUB}"
MAKER = "it-1394-maker"
TOTP = ["pwd", "otp", "mfa"]


async def _purge(admin: asyncpg.Connection) -> None:
    await ops.purge_ops(admin)
    await admin.execute("DELETE FROM shared.staff_booking_grant_stub WHERE cognito_sub LIKE 'c1394000-%'")
    custom_roles.forget()


@pytest_asyncio.fixture
async def admin(migrated_admin_dsn: str) -> AsyncIterator[asyncpg.Connection]:
    conn = await asyncpg.connect(migrated_admin_dsn)
    await _purge(conn)
    await ops.staff(conn, (MAKER, "contracting"))
    for sub, business_owner in ((OWNER_SUB, True), (LEAD_SUB, False)):
        await conn.execute(
            "INSERT INTO shared.staff_booking_grant_stub (cognito_sub, booking_role_code, is_owner, is_business_owner)"
            " VALUES ($1, NULL, $2, $3)",
            sub,
            not business_owner,
            business_owner,
        )
    try:
        yield conn
    finally:
        await _purge(conn)
        await conn.close()


@pytest_asyncio.fixture
async def http(
    admin: asyncpg.Connection, migrated_booking_dsn: str
) -> AsyncIterator[tuple[httpx.AsyncClient, LocalCis]]:
    settings = Settings(database_url=migrated_booking_dsn, db_ssl="disable", environment="test")
    db, cis = Database(settings), LocalCis()
    app = create_app(settings, db, cis.verifier())
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://booking/booking") as c:
            yield c, cis
    finally:
        await db.close()


def _admin(cis: LocalCis, sub: str) -> dict[str, str]:
    return {"Authorization": "Bearer " + cis.workforce.token(["booking-admin", "cis-admin"], sub=sub, amr=TOTP)}


async def _ok(r: httpx.Response) -> Any:
    assert r.status_code == 200, r.text
    return r.json()


async def test_only_the_business_owner_or_the_preview_gets_the_page(http: tuple[httpx.AsyncClient, LocalCis]) -> None:
    c, cis = http
    sales = {
        "Authorization": "Bearer " + cis.workforce.token(["booking-sales"], sub="c1394000-0000-4000-8000-0000000000ff")
    }
    for headers, params in ((sales, {}), (sales, {"preview": "true"}), (_admin(cis, LEAD_SUB), {})):
        body = await _ok(await c.get("/today/owner", params=params, headers=headers))
        assert body == {"contract": "owner_today.v1", "viewer": None, "as_of": body["as_of"]}
    lead = await _ok(await c.get("/today/owner", params={"preview": "true"}, headers=_admin(cis, LEAD_SUB)))
    assert lead["viewer"] == "preview" and lead["decide"]
    owner = await _ok(await c.get("/today/owner", headers=_admin(cis, OWNER_SUB)))
    assert owner["viewer"] == "business_owner"
    assert {"decide", "funnel", "sellable", "pilots", "month"} <= set(owner)


async def test_the_band_counts_like_my_work_and_names_the_bills(
    http: tuple[httpx.AsyncClient, LocalCis], admin: asyncpg.Connection
) -> None:
    c, cis = http
    headers = _admin(cis, OWNER_SUB)
    sup = await ops.supply(admin, "Kestrel")
    bill = await ops.bill(admin, sup["supplier"], by=MAKER, amount="1250.00", number="KE-1", tag="1394-a")

    body = await _ok(await c.get("/today/owner", headers=headers))
    band = {q["key"]: q for q in body["decide"]}
    work = await _ok(await c.get("/my-work/summary", headers=headers))
    tiles = {t["key"]: t for t in work["tiles"]}
    for key in ("supplier_bills_to_pay", "supplier_bills_to_approve", "supplier_bank_to_approve"):
        assert band[key]["count"] == tiles[key]["count"], key
    to_approve = band["supplier_bills_to_approve"]
    assert to_approve["href"] == "/billing?bill_status=received&approvable=me"
    mine = [i for i in to_approve["items"] if i["ref"] == bill["code"]]
    assert mine and mine[0]["kind"] == "bill_approve" and mine[0]["label"] == "it-682 Kestrel"
    assert mine[0]["amount"] == {"value": "1250.00", "currency": "USD", "usd": "1250.00"}
    listed = await _ok(
        await c.get("/supplier-bills", params={"status": "received", "approvable": "me"}, headers=headers)
    )
    assert listed["total"] == to_approve["count"]

    drafts = await admin.fetchval(
        "SELECT count(*)::int FROM booking.partner_terms_clause WHERE status = 'draft' AND updated_by <> $1", OWNER
    )
    assert band["terms_clauses_to_approve"]["count"] == drafts


async def test_funnel_and_sellable_numbers_match_their_lists(http: tuple[httpx.AsyncClient, LocalCis]) -> None:
    c, cis = http
    headers = _admin(cis, OWNER_SUB)
    body = await _ok(await c.get("/today/owner", headers=headers))
    funnel = body["funnel"]
    assert funnel["available"] and funnel["from"] == body["month"]["from"]
    cases = await _ok(
        await c.get(
            "/trip-cases",
            params={"source": "crm", "created_from": funnel["from"], "created_to": funnel["to"]},
            headers=headers,
        )
    )
    assert cases["total"] == funnel["booked"]
    sellable = body["sellable"]
    assert sellable["available"]
    for country in sellable["countries"]:
        got = await _ok(
            await c.get(
                "/catalog/price-workbench", params={"country": country["country"], "next_step": "done"}, headers=headers
            )
        )
        assert len(got["items"]) == country["sellable"], country["country"]


# ── the funnel's quotes and holds open the B2B desk lists (live check 09/12/2026) ──

AGENCY = "it-1394 Marigold Trails"
CLIENT = "it1394client"


async def _purge_agency(admin: asyncpg.Connection) -> None:
    async with admin.transaction():
        await admin.execute("SET LOCAL ROLE bk_owner")
        partners = "SELECT id FROM booking.b2b_partners WHERE agency_name LIKE 'it-1394%'"
        await admin.execute(f"DELETE FROM booking.b2b_holds WHERE partner_id IN ({partners})")  # noqa: S608
        await admin.execute(f"DELETE FROM booking.b2b_quotes WHERE partner_id IN ({partners})")  # noqa: S608
        await admin.execute("DELETE FROM booking.b2b_partners WHERE agency_name LIKE 'it-1394%'")


async def _quote_and_hold(admin: asyncpg.Connection, pid: str, tag: str, at: datetime, *, held: bool) -> None:
    """A quote (and a hold on it) created at ``at``, inside the funnel's month whatever today's time zone."""
    quote = await admin.fetchval(
        "INSERT INTO booking.b2b_quotes (partner_id, m2m_client_id, proposal_ref, proposal_version, currency,"
        " fx_rate_per_usd, fx_buffer_pct, fx_as_of, fx_source, pricing_rule_valid_from, margin_applied, card_fee_pct,"
        " rounding, priced_on, total_b2b_price, price_hash, valid_until, created_at)"
        " VALUES ($1::uuid, $2, $3, 1, 'USD', 1, 0, $5::timestamptz::date, 'test', $5::timestamptz::date, 0.2, 0,"
        " 'none', $5::timestamptz::date, 840.00, $4, $5::timestamptz + interval '2 days', $5::timestamptz)"
        " RETURNING id::text",
        pid,
        CLIENT,
        f"PR-1394-{tag}",
        "b" * 64,
        at,
    )
    if held:
        await admin.execute(
            "INSERT INTO booking.b2b_holds (partner_id, m2m_client_id, quote_id, proposal_ref, proposal_version,"
            " idempotency_key, status, expires_at, created_at) VALUES ($1::uuid, $2, $3::uuid, $4, 1, $5, 'active',"
            " $6::timestamptz + interval '2 days', $6::timestamptz)",
            pid,
            CLIENT,
            quote,
            f"PR-1394-{tag}",
            f"hold-1394-{tag}",
            at,
        )


async def test_funnel_quotes_and_holds_equal_the_desk_lists_they_open(
    http: tuple[httpx.AsyncClient, LocalCis], admin: asyncpg.Connection
) -> None:
    c, cis = http
    headers = _admin(cis, OWNER_SUB)
    await _purge_agency(admin)
    try:
        pid = await admin.fetchval(
            "INSERT INTO booking.b2b_partners (tenant_id, agency_name, status, billing_currency, m2m_client_id)"
            " VALUES (gen_random_uuid(), $1, 'active', 'USD', $2) RETURNING id::text",
            AGENCY,
            CLIENT,
        )
        month = (await _ok(await c.get("/today/owner", headers=headers)))["funnel"]
        at = datetime.combine(date.fromisoformat(month["from"]), time(12), tzinfo=UTC)
        await _quote_and_hold(admin, pid, "a", at, held=True)
        await _quote_and_hold(admin, pid, "b", at, held=False)

        funnel = (await _ok(await c.get("/today/owner", headers=headers)))["funnel"]
        assert funnel["quotes"] >= 2 and funnel["holds"] >= 1
        for what in ("quotes", "holds"):
            href = funnel[f"{what}_href"]
            assert href == f"/b2b-desk?tab={what}&from={funnel['from']}&to={funnel['to']}&test=1"
            params = {"from": funnel["from"], "to": funnel["to"], "include_test": "true", "limit": 200}
            listed = await _ok(await c.get(f"/b2b-desk/{what}", params=params, headers=headers))
            assert listed["total"] == funnel[what], what
            mine = [i for i in listed["items"] if i["agency_name"] == AGENCY]
            assert len(mine) == (2 if what == "quotes" else 1), what
        quotes = await _ok(
            await c.get("/b2b-desk/quotes", params={"from": funnel["from"], "to": funnel["to"]}, headers=headers)
        )
        assert {i["proposal_ref"]: i["held"] for i in quotes["items"] if i["agency_name"] == AGENCY} == {
            "PR-1394-a": True,
            "PR-1394-b": False,
        }
        assert "margin_applied" not in quotes["items"][0]
        bad = await c.get("/b2b-desk/holds", params={"from": funnel["to"], "to": funnel["from"]}, headers=headers)
        assert bad.status_code == 422
    finally:
        await _purge_agency(admin)


async def test_served_numbers_equal_the_workbench_served_filter(http: tuple[httpx.AsyncClient, LocalCis]) -> None:
    c, cis = http
    headers = _admin(cis, OWNER_SUB)
    sellable = (await _ok(await c.get("/today/owner", headers=headers)))["sellable"]
    assert sellable["available"]
    total = await _ok(await c.get("/catalog/price-workbench", params={"served": "true"}, headers=headers))
    assert len(total["items"]) == sellable["served"]
    assert sellable["served_href"] == "/pricing/workbench?served=true"
    for country in sellable["countries"]:
        got = await _ok(
            await c.get(
                "/catalog/price-workbench", params={"country": country["country"], "served": "true"}, headers=headers
            )
        )
        assert len(got["items"]) == country["served"], country["country"]


# ── tour price versions, and the preview as the business owner (S314 live demo) ──

TOUR = "1394a000-0000-4000-8000-00000000000a"
TOUR_TITLE = "Invented Lantern Ridge"


async def _purge_versions(admin: asyncpg.Connection) -> None:
    async with admin.transaction():
        await admin.execute("SET LOCAL ROLE bk_owner")
        plans = "SELECT id FROM booking.trip_plans WHERE source_id = $1"
        versions = f"SELECT id FROM booking.price_list_versions WHERE trip_plan_id IN ({plans})"  # noqa: S608
        for table in ("price_list_version_rows", "price_list_versions"):
            await admin.execute(f"ALTER TABLE booking.{table} DISABLE TRIGGER USER")
        await admin.execute(f"DELETE FROM booking.trip_plan_prices WHERE trip_plan_id IN ({plans})", TOUR)  # noqa: S608
        await admin.execute(f"DELETE FROM booking.price_list_version_rows WHERE version_id IN ({versions})", TOUR)  # noqa: S608
        await admin.execute(f"DELETE FROM booking.price_list_versions WHERE trip_plan_id IN ({plans})", TOUR)  # noqa: S608
        for table in ("price_list_version_rows", "price_list_versions"):
            await admin.execute(f"ALTER TABLE booking.{table} ENABLE TRIGGER USER")
        await admin.execute("DELETE FROM booking.trip_plans WHERE source_id = $1", TOUR)
        await admin.execute("DELETE FROM booking.partner_tier_discounts WHERE created_by = $1", LEAD)
    await admin.execute("DELETE FROM catalog.v_tour WHERE source_id = $1", TOUR)


async def _pending_version(c: httpx.AsyncClient, headers: dict[str, str]) -> dict[str, Any]:
    """A first price of the tour, drafted and submitted by the caller over the API."""
    year = date.today().year + 2
    window = {"travel_from": f"{year}-04-01", "travel_to": f"{year}-10-31"}
    made = await c.post(
        f"/catalog/trip-plans/{TOUR}/price-versions", json={"copy_from": "none", **window}, headers=headers
    )
    assert made.status_code == 201, made.text
    row = {
        "channel": "b2b",
        "valid_from": window["travel_from"],
        "valid_to": window["travel_to"],
        "pax_min": 2,
        "pax_max": 2,
        "currency": "USD",
        "amount": "950.00",
    }
    path = f"/catalog/price-versions/{made.json()['id']}"
    await _ok(await c.put(path, json={**window, "label": "First prices", "items": [row]}, headers=headers))
    return await _ok(await c.post(f"{path}/submit", json={"reason": "First price of the tour"}, headers=headers))


async def _work_of_the_lead(admin: asyncpg.Connection) -> None:
    """One waiting item of each other queue, made by the tech lead."""
    sup = await ops.supply(admin, "Heron")
    await ops.bill(admin, sup["supplier"], by=LEAD, amount="310.00", number="HE-1", tag="1394-lead")
    await admin.execute(
        "INSERT INTO booking.supplier_bank_account (supplier_id, bank_name, bank_country, currency, account_last4,"
        " ciphertext, wrapped_key, kms_key_id, reason, entered_by)"
        " VALUES ($1::uuid, 'Invented Bank', 'VN', 'VND', '4321', $2, $3, 'arn:test:key/it-1394', 'New account', $4)",
        sup["supplier"],
        b"\x01" * 48,
        b"\x02" * 184,
        LEAD,
    )
    tier = await admin.fetchval("SELECT code FROM booking.partner_tiers ORDER BY code LIMIT 1")
    await admin.execute(
        "INSERT INTO booking.partner_tier_discounts (tier_code, discount_pct, valid_from, created_by)"
        " VALUES ($1, 0.04, current_date + 700, $2)",
        tier,
        LEAD,
    )


async def test_the_leads_own_work_waits_in_her_band_and_in_his_preview(
    http: tuple[httpx.AsyncClient, LocalCis], admin: asyncpg.Connection
) -> None:
    c, cis = http
    hers, his = _admin(cis, OWNER_SUB), _admin(cis, LEAD_SUB)
    await _purge_versions(admin)
    try:
        await admin.execute(
            "INSERT INTO catalog.v_tour (source_id, title, country, duration_days) VALUES ($1, $2, 'Vietnam', 3)",
            TOUR,
            TOUR_TITLE,
        )
        await admin.execute("INSERT INTO booking.trip_plans (source_id, sellable) VALUES ($1, false)", TOUR)
        await _ok(await c.get("/my-work/summary", headers=hers))  # her first sign-in: her staff row
        version = await _pending_version(c, his)
        await _work_of_the_lead(admin)

        # her band: the version first, by tour title, equal to the tile and to the list it opens
        band = {q["key"]: q for q in (await _ok(await c.get("/today/owner", headers=hers)))["decide"]}
        queue = band["price_versions_to_approve"]
        assert next(iter(band)) == "price_versions_to_approve"
        assert queue["href"] == "/pricing/workbench?pending_versions=me"
        pending = {"status": "pending", "approvable": "me"}
        listed = await _ok(await c.get("/catalog/price-versions", params=pending, headers=hers))
        assert queue["count"] == len(listed["items"]) >= 1
        [row] = [i for i in queue["items"] if i["ref"] == version["id"]]
        assert row["label"] == TOUR_TITLE and row["version"] == version["version_no"]
        assert row["href"] == f"/pricing/workbench?tour={TOUR}&tab=versions&version={version['id']}"
        change = row["price_change"]
        assert (change["added"], change["up"], change["down"], change["removed"]) == (1, 0, 0, 0)
        assert (change["before"], change["after"], change["currency"]) == (None, "950.00", "USD")
        assert change["travel_to"] == version["travel_to"]

        # his preview: every queue of the band, count and rows, is hers
        audit_count = "SELECT count(*) FROM booking.audit_logs"
        audit_rows = await admin.fetchval(audit_count)
        lead = await _ok(await c.get("/today/owner", params={"preview": "true"}, headers=his))
        assert lead["viewer"] == "preview"
        preview = {q["key"]: q for q in lead["decide"]}
        assert list(preview) == list(band)
        for key, q in band.items():
            assert preview[key]["count"] == q["count"], key
            assert [i["id"] for i in preview[key]["items"]] == [i["id"] for i in q["items"]], key
        for key in (
            "price_versions_to_approve",
            "supplier_bills_to_approve",
            "supplier_bank_to_approve",
            "agency_prices_to_approve",
        ):
            assert preview[key]["count"] >= 1, key
        assert preview["price_versions_to_approve"]["href"] == "/pricing/workbench?pending_versions=all"

        # the ordinary list under the band: her tiles; without the preview his own (his work left out)
        def counts(body: dict[str, Any]) -> dict[str, Any]:
            return {t["key"]: (t["available"], t["count"]) for t in body["tiles"]}

        own = counts(await _ok(await c.get("/my-work/summary", headers=his)))
        preview = await _ok(await c.get("/my-work/summary", params={"preview": "true"}, headers=his))
        assert preview["viewer"] == "preview"  # the page shows these queues as hers only with this mark
        under = counts(preview)
        assert await admin.fetchval(audit_count) == audit_rows  # read only: no audit row, his or hers
        assert under == counts(await _ok(await c.get("/my-work/summary", headers=hers)))
        assert own["price_versions_to_approve"][1] == under["price_versions_to_approve"][1] - 1
        assert own["supplier_bills_to_approve"][1] == under["supplier_bills_to_approve"][1] - 1
        # nobody else gets her queues by asking
        sales = {
            "Authorization": "Bearer "
            + cis.workforce.token(["booking-sales"], sub="c1394000-0000-4000-8000-0000000000ff")
        }
        plain = counts(await _ok(await c.get("/my-work/summary", headers=sales)))
        assert counts(await _ok(await c.get("/my-work/summary", params={"preview": "true"}, headers=sales))) == plain

        # no new right: approving his own version is refused, preview or not
        sha = {"diff_sha256": version["diff_sha256"]}
        path = f"/catalog/price-versions/{version['id']}/approve"
        for params in ({}, {"preview": "true"}):
            own_approve = await c.post(path, json=sha, params=params, headers=his)
            assert own_approve.status_code == 403 and own_approve.json()["detail"] == "maker_checker"
        status = "SELECT status FROM booking.price_list_versions WHERE id = $1::uuid"
        assert await admin.fetchval(status, version["id"]) == "pending"
    finally:
        await ops.purge_ops(admin)
        await _purge_versions(admin)
