"""AA-1355 (S308; Jira PR-35 item 1, root ADR 0024 Note S308) end to end on a real PostgreSQL (role ``booking``): AA
sells FIT only and runs a tour for any party, so one traveller is always quoted and priced.

A DMC prices the tour by its package from 2 travellers only (2-4: 900, 5+: 700 per person sharing; single supplement
250; USD), the way a DMC states its own minimum. Then:

- a quote of **1 adult** answers 201 (never 422 "no package rate ... for 1 travellers"): the smallest group size's
  net per person (900) plus one single supplement (250, the traveller is alone in a room) = 1,150 net. No price is
  invented: both numbers are the DMC's;
- the stored line notes it for AA's desk (``price_note.party``: minimum 2, basis ``rate_band``), and the agency's
  answer never carries it (no supplier term crosses the B2B data filter);
- a party the bands hold (3 adults) prices exactly as before and carries no note;
- the agency tariff has a 1-traveller row (the recomputed cost sheet prices the policy's band 1 from the DMC's
  smallest group size), so the CRM shows a per-person price for one traveller.

Reuses the AA-1360 fixtures (``admin``, ``client``, ``rules``, ``dmc``). All names are invented."""

from __future__ import annotations

import json
from decimal import Decimal

import asyncpg
import pytest

from app.catalog import cost_sheet
from app.supply import rate_sheet
from tests.integration.test_aa1360_package_rates import (  # noqa: F401 — fixtures used by name
    MAKER,
    SOURCE_ID,
    TODAY,
    VALID_FROM,
    VALID_TO,
    Client,
    _net,
    _person,
    _publish,
    _quote,
    admin,
    client,
    dmc,
    plan,
    rules,
)

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

FIXTURES = (admin, client, plan, rules, dmc)


def _from_two() -> bytes:
    key = SOURCE_ID.upper()
    return rate_sheet.build_workbook(
        {"Title": "Lotus packages from 2", "Valid from": VALID_FROM.isoformat(), "Valid to": VALID_TO.isoformat(),
         "Currency": "USD"},
        service_rows={
            "Package": [
                (key, "All year", None, None, 2, 4, 900, None, None, None, None),
                (key, "All year", None, None, 5, None, 700, None, None, None, None),
                (key, "All year", None, None, None, None, 250, None, "single supplement", None, None),
            ]
        },
    )  # fmt: skip


async def _note(admin: asyncpg.Connection, quote_id: str) -> dict | None:  # noqa: F811
    raw = await admin.fetchval("SELECT price_note FROM booking.b2b_quote_lines WHERE quote_id = $1::uuid", quote_id)
    return json.loads(raw) if raw else None


async def test_one_traveller_is_quoted_from_the_dmc_smallest_group_size(
    client: Client,  # noqa: F811
    admin: asyncpg.Connection,  # noqa: F811
    rules: dict[str, str],  # noqa: F811
    dmc: str,  # noqa: F811
) -> None:
    c, _cis, m2m, db = client
    pool = await db.pool()
    plan_id = rules["plan"]
    async with pool.acquire() as conn, conn.transaction():
        done = await rate_sheet.import_sheet(conn, _person(MAKER, "contracting"), dmc, _from_two(), dry_run=False)
    await _publish(db, done["contract"]["id"])

    # 1 adult: the 2-4 net per person + one single supplement, priced (201) and noted for AA's desk.
    solo = await _quote(c, m2m, "FIT-1", plan_id, {"adult": 1})
    assert await _net(admin, solo["quote_id"]) == Decimal("1150.0000")
    assert Decimal(solo["total_b2b_price"]["amount"]) > Decimal("1150")  # sold above the DMC's net, never the net
    assert (await _note(admin, solo["quote_id"]))["party"] == {
        "code": "below_supplier_min_party", "min_party": 2, "basis": ["rate_band"]
    }  # fmt: skip
    assert "below_supplier_min_party" not in json.dumps(solo) and "min_party" not in json.dumps(solo)
    assert solo["lines"][0]["availability"] in {"available", "on_request"}  # data decides, never the party size

    # A party the bands hold prices as before (3 adults: 3 x 900 + one single supplement) and carries no note.
    three = await _quote(c, m2m, "FIT-3", plan_id, {"adult": 3})
    assert await _net(admin, three["quote_id"]) == Decimal("2950.0000")
    assert "party" not in (await _note(admin, three["quote_id"]) or {})

    # The cost sheet prices the policy's 1-traveller band from the DMC's smallest group size (the tariff row).
    async with pool.acquire() as conn, conn.transaction():
        out = await cost_sheet.recompute_plan(conn, plan_id, await cost_sheet.load_pricing(conn, TODAY))
    assert out["reason"] is None
    one = await admin.fetchrow(
        "SELECT net_amount, single_supplement_net_amount FROM booking.trip_plan_prices"
        " WHERE trip_plan_id = $1::uuid AND channel = 'b2b' AND pax_min = 1 ORDER BY valid_from LIMIT 1",
        plan_id,
    )
    assert one is not None and tuple(one) == (Decimal("900.00"), Decimal("250.00"))
