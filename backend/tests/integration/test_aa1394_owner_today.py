"""AA-1394 — the business-owner Today (``GET /booking/today/owner``) over HTTP on a real PostgreSQL, role ``booking``.

- The CIS ``is_business_owner`` marker (the CI stub of ``shared.v_staff_booking_grant``) decides: the business owner
  gets the page, the tech lead gets ``viewer: null`` unless he asks for the preview, a sales holder never gets it.
- The "Only you decide" band counts like My work (the same tile counter) and lists the bills by name with their
  amount; the terms drafts are the ones she did not edit last.
- The funnel's booked number equals the trip case list for its ``source`` / ``from`` / ``to`` filter; the sellable
  tours by country equal the price workbench's own filter.

All names, subs and codes are invented."""

from __future__ import annotations

from collections.abc import AsyncIterator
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
OWNER = f"cog:{OWNER_SUB}"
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
