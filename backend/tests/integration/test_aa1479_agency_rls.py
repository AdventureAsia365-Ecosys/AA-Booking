"""AA-1479 (needs bk-111): the database refuses another agency's rows even when Booking's own filter is missing.

**Planted fault**: every ``partner_id = $n`` / ``tenant_id = $n`` filter is cut out of every statement the API runs, as
if each route had forgotten it. Agency B (SYNTHETIC, the AA-1476 seed) then calls the B2B routes with agency A's ids:
each answer is still 404, its lists still hold its own rows only, and nothing of A's changes. The control test runs the
same fault without the agency scope (the binding before AA-1479) and does read A's hold, so the fault is real and row
level security is what stops it.

An agency's own cancel, through the real route, still ends the unpaid invoice of its booking: the policies must
let through what a B2B request writes, not only refuse the other agency.

Shared stock is still counted over every agency on an agency connection, and the back office still sees every agency.
All names are invented.
"""

from __future__ import annotations

import re
from typing import Any

import asyncpg
import pytest

from app.agency_billing import booking_invoices, invoices
from app.b2b import access, departures
from app.b2b.access import TenantBoundPool
from app.pg_connection import StableSavepointConnection
from tests.integration.test_aa1476_agency_isolation import (
    NUMBER_A,
    NUMBER_B,
    REASON,
    TENANT_B,
    Client,
    _as_b,
    _snapshot,
    two_agencies,
)
from tests.integration.test_bk020_b2b import TENANT, _m2m, _ok, _problem, admin, client, plan
from tests.integration.test_bk021_b2b import rules

FIXTURES = (admin, client, plan, rules, two_agencies)

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

FILTER = re.compile(r"\b(?:\w+\.)?(?:partner_id|party_tenant_id|tenant_id)\s*=\s*(\$\d+)(?:::uuid)?")
OLD_BIND_SQL = "SELECT set_config('app.agency_scope', '', false), set_config('app.tenant_id', $1, false)"


@pytest.fixture
def no_filters(
    two_agencies: dict[str, Any],  # noqa: F811 — the seed is written before the fault is planted
    monkeypatch: pytest.MonkeyPatch,
) -> list[str]:
    """Cut every agency filter out of the API's SQL; the list collects the statements that lost one."""
    cut: list[str] = []
    original = StableSavepointConnection._execute  # noqa: SLF001

    async def faulty(self: Any, query: str, *args: Any, **kw: Any) -> Any:
        broken = FILTER.sub(r"(\1::uuid IS NOT NULL)", query)
        if broken != query:
            cut.append(broken)
        return await original(self, broken, *args, **kw)

    monkeypatch.setattr(StableSavepointConnection, "_execute", faulty)
    return cut


async def test_with_every_filter_gone_agency_b_still_reads_nothing_of_a(
    client: Client,  # noqa: F811
    two_agencies: dict[str, Any],  # noqa: F811
    no_filters: list[str],
) -> None:
    c, _, m2m, _ = client
    booking, open_id = two_agencies["booking"], two_agencies["open_hold"]["hold_id"]
    booking_id, code = booking["booking_id"], booking["trip_case_code"]
    for path in (
        f"/b2b/v1/holds/{open_id}",
        f"/b2b/v1/holds/{booking['hold_id']}",
        f"/b2b/v1/bookings/{booking_id}/confirmation",
        f"/b2b/v1/bookings/{code}/confirmation?format=html",
        f"/b2b/v1/bookings/{booking_id}/vouchers",
    ):
        before = len(no_filters)
        _problem(await c.get(path, headers=_as_b(m2m)), 404, "not_found")
        assert len(no_filters) > before, f"{path}: no filter was cut, the fault proves nothing"
    _problem(await c.get(f"/b2b/v1/invoices/{NUMBER_A}", headers=_as_b(m2m)), 404, "invoice_not_found")
    page = await _ok(await c.get("/b2b/v1/invoices", headers=_as_b(m2m)))
    assert [i["number"] for i in page["items"]] == [NUMBER_B]
    assert (await _ok(await c.get("/b2b/v1/events?limit=100", headers=_as_b(m2m))))["items"] == []
    # A still reads its own with the same broken SQL.
    assert (await c.get(f"/b2b/v1/holds/{open_id}", headers=_m2m(m2m))).status_code == 200
    assert (await _ok(await c.get("/b2b/v1/events?limit=100", headers=_m2m(m2m))))["items"]


async def test_with_every_filter_gone_agency_b_still_changes_nothing_of_a(
    client: Client,  # noqa: F811
    admin: asyncpg.Connection,  # noqa: F811
    two_agencies: dict[str, Any],  # noqa: F811
    no_filters: list[str],
) -> None:
    c, _, m2m, _ = client
    booking_id, open_id = two_agencies["booking"]["booking_id"], two_agencies["open_hold"]["hold_id"]
    before = await _snapshot(admin, two_agencies)
    _problem(await c.delete(f"/b2b/v1/holds/{open_id}", headers=_as_b(m2m)), 404, "not_found")
    for path, body in (
        (f"/b2b/v1/holds/{open_id}/extend", {"reason": "client_recheck"}),
        (f"/b2b/v1/holds/{open_id}/confirm", {"price_hash": two_agencies["quote2"]["price_hash"]}),
        (f"/b2b/v1/bookings/{booking_id}/cancel", REASON),
        (f"/b2b/v1/bookings/{booking_id}/lines/tour/reduce", {"adult": 1, "reason_code": "client_cancelled"}),
    ):
        _problem(await c.post(path, json=body, headers=_as_b(m2m, f"f-{path[-12:]}")), 404, "not_found")
    assert no_filters
    assert await _snapshot(admin, two_agencies) == before


async def test_the_planted_fault_leaks_without_the_agency_scope(
    client: Client,  # noqa: F811
    two_agencies: dict[str, Any],  # noqa: F811
    no_filters: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(access, "BIND_SQL", OLD_BIND_SQL)
    c, _, m2m, _ = client
    open_id = two_agencies["open_hold"]["hold_id"]
    leaked = await _ok(await c.get(f"/b2b/v1/holds/{open_id}", headers=_as_b(m2m)))
    assert leaked["hold_id"] == open_id


@pytest.mark.parametrize("draft", [False, True], ids=["issued", "draft"])
async def test_an_agencys_own_cancel_ends_the_unpaid_invoice_of_its_booking(
    client: Client,  # noqa: F811
    admin: asyncpg.Connection,  # noqa: F811
    migrated_booking_dsn: str,
    two_agencies: dict[str, Any],  # noqa: F811
    draft: bool,
) -> None:
    """Confirm (the seed, through the route), the invoice job, then the agency's cancel through the route: the issued
    invoice is void with its lines. ``draft``: finance voided the first one, so the job left a draft: it is deleted."""
    c, _, m2m, _ = client
    booking = two_agencies["booking"]
    mine = "SELECT id::text AS id, status FROM booking.agency_invoice WHERE source_hold_id = $1::uuid ORDER BY status"
    await admin.execute("UPDATE booking.billing_entity SET is_default = true WHERE code = 'ITGX76'")
    async with asyncpg.create_pool(migrated_booking_dsn, min_size=1, max_size=1) as pool:
        await booking_invoices.run(pool, hold_id=booking["hold_id"], actor="job:it1479")
        [first] = await admin.fetch(mine, booking["hold_id"])
        if draft:
            async with pool.acquire() as conn:
                await invoices.void(conn, first["id"], "wrong amount", "it-1479-fin")
            await booking_invoices.run(pool, hold_id=booking["hold_id"], actor="job:it1479")
    before = [r["status"] for r in await admin.fetch(mine, booking["hold_id"])]
    assert before == (["draft", "void"] if draft else ["issued"])

    url = f"/b2b/v1/bookings/{booking['booking_id']}/cancel"
    await _ok(await c.post(url, json=REASON, headers=_m2m(m2m, "it1479-own-cancel")))
    assert [tuple(r) for r in await admin.fetch(mine, booking["hold_id"])] == [(first["id"], "void")]
    lines = await admin.fetch(
        "SELECT l.voided FROM booking.agency_invoice_line l WHERE l.source_hold_id = $1::uuid", booking["hold_id"]
    )
    assert lines and all(r["voided"] for r in lines)
    # The monthly invoices of both agencies are as they were.
    monthly = "SELECT number, status FROM booking.agency_invoice WHERE source_hold_id IS NULL ORDER BY number"
    assert [tuple(r) for r in await admin.fetch(monthly)] == [(NUMBER_A, "issued"), (NUMBER_B, "issued")]


async def test_shared_seats_and_the_back_office_still_count_every_agency(
    migrated_booking_dsn: str,
    admin: asyncpg.Connection,  # noqa: F811
    two_agencies: dict[str, Any],  # noqa: F811
) -> None:
    dep = await admin.fetchval(
        "SELECT departure_id::text FROM booking.b2b_hold_lines WHERE hold_id = $1::uuid",
        two_agencies["booking"]["hold_id"],
    )
    async with asyncpg.create_pool(migrated_booking_dsn, min_size=1, max_size=1) as pool:
        async with pool.acquire() as conn:
            every = await departures.usage(conn, [dep])
        async with TenantBoundPool(pool, TENANT_B).acquire() as conn:
            assert await conn.fetchval("SELECT count(*) AS n FROM booking.b2b_holds") == 0
            assert await departures.usage(conn, [dep]) == every and every[dep][0] and every[dep][1]
        # The same physical connection, back in the pool: the back office reads both agencies again.
        async with pool.acquire() as conn:
            keys = await conn.fetch("SELECT DISTINCT party_tenant_id::text AS t FROM booking.agency_invoice")
            assert {TENANT, TENANT_B} <= {r["t"] for r in keys}
