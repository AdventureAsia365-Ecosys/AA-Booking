"""AA-1356 (Jira PR-33 rule R1: AA tours are private, FIT) on a real PostgreSQL, through the HTTP API as role
``booking``. Reuses the AA-973 fixtures (a sellable plan, an active partner).

- A quote for 10 travellers is available / on request by data only: on request without a departure (like 2), and
  available on a departure with seats that confirms by itself (the retired ``group_on_request_min_pax`` forced 9+ on
  request; its seeded row is still in the table and is ignored).
- The fixed departures switch ``b2b_fixed_departures_offered`` (bk-080) off: ``GET /products`` answers
  ``has_fixed_departures`` false, ``GET /departures`` lists none, a quote line naming a departure is 422 ``invalid``;
  the staff departure list still shows it. Back on, everything answers as before.
- Pricing > Policy lists none of the retired parameters and lists the switch.

Dates are relative to today. Names and places are invented."""

from __future__ import annotations

from collections.abc import AsyncIterator

import asyncpg
import httpx
import pytest
import pytest_asyncio

from app.db import Database
from tests.integration.conftest import set_departures_offered
from tests.integration.test_bk020_b2b import (  # noqa: F401 — fixtures admin, client, plan are used by name
    ADMIN,
    DAY1,
    MAKER,
    SOURCE_ID,
    _departure,
    _m2m,
    _ok,
    _plan_line,
    _problem,
    _quote,
    _staff,
    admin,
    client,
    plan,
)
from tests.staff_tokens import LocalCis, LocalM2M

FIXTURES = (admin, client, plan)

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

Client = tuple[httpx.AsyncClient, LocalCis, LocalM2M, Database]
# S305: bk-083 seeds final_quote_free_cancel_increase_pct, retired the same day (no free-cancel right).
RETIRED = (
    "group_on_request_min_pax",
    "foc_one_per_pax",
    "group_deposit_pct",
    "group_deposit_days",
    "final_quote_free_cancel_increase_pct",
)


@pytest_asyncio.fixture
async def switch(admin: asyncpg.Connection) -> AsyncIterator[asyncpg.Connection]:
    """Leaves the switch on (the state every other integration test runs with, conftest)."""
    try:
        yield admin
    finally:
        await set_departures_offered(admin, True)


async def test_ten_travellers_are_available_or_on_request_by_data_only(
    client: Client, admin: asyncpg.Connection, plan: dict[str, str]
) -> None:
    c, cis, m2m, _ = client
    retired_row = await admin.fetchval(
        "SELECT count(*) FROM booking.pricing_policy WHERE param_key = 'group_on_request_min_pax'"
    )
    assert retired_row >= 1  # the history row stays; the code ignores it
    dep = await _departure(c, cis, DAY1, 20, auto_confirm=True)
    lines = [
        _plan_line("two-free", plan["plan"], None, adult=2),
        _plan_line("ten-free", plan["plan"], None, adult=10),
        _plan_line("ten-dep", plan["plan"], dep["id"], adult=10),
    ]
    quote = await _ok(await _quote(c, m2m, "FIT-1", lines), 201)
    got = {line["line_ref"]: line["availability"] for line in quote["lines"]}
    assert got == {"two-free": "on_request", "ten-free": "on_request", "ten-dep": "available"}


async def test_the_switch_off_hides_fixed_departures_from_agencies(
    client: Client, switch: asyncpg.Connection, plan: dict[str, str]
) -> None:
    c, cis, m2m, _ = client
    dep = await _departure(c, cis, DAY1, 8, auto_confirm=True)
    products = await _ok(await c.get("/b2b/v1/products", headers=_m2m(m2m, scope="booking.b2b/read")))
    mine = [p for p in products["items"] if p["tour"]["source_id"] == SOURCE_ID]
    assert [p["has_fixed_departures"] for p in mine] == [True]

    await set_departures_offered(switch, False)
    products = await _ok(await c.get("/b2b/v1/products", headers=_m2m(m2m, scope="booking.b2b/read")))
    mine = [p for p in products["items"] if p["tour"]["source_id"] == SOURCE_ID]
    assert [p["has_fixed_departures"] for p in mine] == [False]
    listed = await _ok(
        await c.get(
            f"/b2b/v1/departures?source_system=cis&source_id={SOURCE_ID}",
            headers=_m2m(m2m, scope="booking.b2b/read"),
        )
    )
    assert listed == {"items": []}
    refused = _problem(await _quote(c, m2m, "FIT-2", [_plan_line("dep", plan["plan"], dep["id"])]), 422, "invalid")
    assert "fixed departures are not offered" in refused["message"]
    free = await _ok(await _quote(c, m2m, "FIT-3", [_plan_line("free", plan["plan"], None, adult=10)]), 201)
    assert free["lines"][0]["availability"] == "on_request"
    staff = await _ok(await c.get(f"/catalog/trip-plans/{SOURCE_ID}/departures", headers=_staff(cis, MAKER)))
    assert dep["id"] in str(staff)  # the departure stays for staff (dormant, not removed)

    await set_departures_offered(switch, True)
    listed = await _ok(
        await c.get(
            f"/b2b/v1/departures?source_system=cis&source_id={SOURCE_ID}",
            headers=_m2m(m2m, scope="booking.b2b/read"),
        )
    )
    assert [d["departure_id"] for d in listed["items"]] == [dep["id"]]


async def test_pricing_policy_lists_no_retired_parameter(client: Client) -> None:
    c, cis, _, _ = client
    listing = await _ok(await c.get("/pricing/policy", headers=_staff(cis, ADMIN)))
    keys = {item["key"] for item in listing["items"]}
    assert not keys & set(RETIRED)
    switch = next(item for item in listing["items"] if item["key"] == "b2b_fixed_departures_offered")
    assert switch["section"] == "departures" and switch["current"]["value"] is True  # on for the integration tests
    bands = next(item for item in listing["items"] if item["key"] == "price_pax_bands")
    assert bands["label"] == "Per-person price for N travellers (private tour)"
