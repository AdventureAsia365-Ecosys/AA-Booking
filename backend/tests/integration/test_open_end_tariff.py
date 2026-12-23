"""A sellable tour priced by DMC packages without an end date, on a real PostgreSQL (role ``booking``): the agency
tariff (all tours and one tour, JSON and CSV), the staff tariff, the products list and a quote all answer, with two DMC
price options of the same matrix row and an approved season on the plan's calendar. The computed price row is held as
``9999-12-31``; the day after it does not exist (``app.dates``).

Reuses the AA-1360 and AA-1447 fixtures (two DMCs, a rate sheet package each). All names are invented."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from datetime import timedelta
from decimal import Decimal

import asyncpg
import pytest
import pytest_asyncio

from app.b2b import dmc_choice, tariff
from app.catalog import cost_sheet
from app.dates import FOREVER
from app.supply import rate_sheet
from tests.integration.price_versions_helper import purge_price_versions
from tests.integration.test_aa1360_package_rates import (  # noqa: F401 — fixtures used by name
    CHECKER,
    MAKER,
    _m2m,
    _ok,
    _person,
    _publish,
    _staff,
    admin,
    client,
    dmc,
    dmc_b,
    plan,
    rules,
)
from tests.integration.test_aa1447_multi_dmc import Client, _options, _quote
from tests.integration.test_bk020_b2b import ADMIN, SOURCE_ID, TODAY, VALID_FROM

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

HIGH_FROM, HIGH_TO = TODAY + timedelta(days=60), TODAY + timedelta(days=90)  # half-open


def _open_ended_workbook(adult: int, title: str) -> bytes:
    """A package rate sheet whose contract and rates have no "Valid to"."""
    key = SOURCE_ID.upper()
    return rate_sheet.build_workbook(
        {"Title": title, "Valid from": VALID_FROM.isoformat(), "Currency": "USD"},
        service_rows={
            "Package": [
                (key, "All year", None, None, None, None, adult, None, None, None, None),
                (key, "All year", None, None, None, None, 250, None, "single supplement", None, None),
            ]
        },
    )


@pytest_asyncio.fixture
async def open_ended(
    client: Client,  # noqa: F811
    admin: asyncpg.Connection,  # noqa: F811
    rules: dict[str, str],  # noqa: F811
    dmc: str,  # noqa: F811
    dmc_b: str,  # noqa: F811
) -> AsyncIterator[dict[str, str]]:
    """Both DMCs' open-ended packages published, an approved high season on the plan's calendar, the plan's matrix
    computed from the packages; everything removed after."""
    _, _, _, db = client
    pool = await db.pool()
    plan_id = rules["plan"]
    for supplier, adult, title in ((dmc, 900, "Lotus open"), (dmc_b, 800, "Jade open")):
        async with pool.acquire() as conn, conn.transaction():
            done = await rate_sheet.import_sheet(
                conn, _person(MAKER, "admin"), supplier, _open_ended_workbook(adult, title), dry_run=False
            )
        await _publish(db, done["contract"]["id"])
    calendar = await admin.fetchval(
        "INSERT INTO booking.season_calendars (owner_kind, supplier_contract_id, name, created_by)"
        " VALUES ('supplier_contract', $1::uuid, 'Invented open calendar', $2) RETURNING id::text",
        done["contract"]["id"],
        MAKER,
    )
    await admin.execute(
        "INSERT INTO booking.season_ranges (calendar_id, kind, season_code, date_from, date_to, note, created_by,"
        " status, decided_by, decided_at)"
        " VALUES ($1::uuid, 'season', 'high', $2, $3, 'Invented demand', $4, 'approved', $5, now())",
        calendar,
        HIGH_FROM,
        HIGH_TO,
        MAKER,
        CHECKER,
    )
    await admin.execute(
        "UPDATE booking.trip_plans SET season_calendar_id = $2::uuid WHERE id = $1::uuid", plan_id, calendar
    )
    async with pool.acquire() as conn, conn.transaction():
        out = await cost_sheet.recompute_plan(conn, plan_id, await cost_sheet.load_pricing(conn, TODAY))
    assert out["reason"] is None and out["package"] is True
    try:
        yield {"plan": plan_id, "a": dmc, "b": dmc_b}
    finally:
        async with admin.transaction():
            await admin.execute("SET LOCAL ROLE bk_owner")
            await purge_price_versions(admin, [plan_id])
            await admin.execute("DELETE FROM booking.audit_logs WHERE action = 'trip_plan.dmc_display_set'")
            await admin.execute(
                "UPDATE booking.trip_plans SET dmc_display = 'one', season_calendar_id = NULL WHERE id = $1::uuid",
                plan_id,
            )
            await admin.execute("DELETE FROM booking.season_ranges WHERE calendar_id = $1::uuid", calendar)
            await admin.execute("DELETE FROM booking.season_calendars WHERE id = $1::uuid", calendar)


async def test_a_price_without_an_end_date_never_breaks_what_an_agency_reads(
    client: Client,  # noqa: F811
    admin: asyncpg.Connection,  # noqa: F811
    open_ended: dict[str, str],
) -> None:
    c, cis, m2m, _ = client
    plan_id = open_ended["plan"]
    refs = [dmc_choice.option_ref(plan_id, open_ended[k]) for k in ("a", "b")]
    assert await admin.fetchval(
        "SELECT max(valid_to) FROM booking.trip_plan_prices WHERE trip_plan_id = $1::uuid AND channel = 'b2b'", plan_id
    ) == FOREVER  # fmt: skip
    url = f"/pricing/tour-dmcs/{SOURCE_ID}"
    await _ok(await c.put(url, json={"dmc_display": "all"}, headers=_staff(cis, ADMIN)))

    # The whole tariff and the one of this tour hold the same rows of it: per DMC, before, in and after the season.
    whole = await _ok(await c.get("/b2b/v1/tariff", headers=_m2m(m2m)))
    one = await _ok(await c.get("/b2b/v1/tariff", params={"source_id": SOURCE_ID}, headers=_m2m(m2m)))
    rows = [i for i in whole["items"] if i["tour"]["source_id"] == SOURCE_ID]
    assert rows and rows == one["items"]
    day = timedelta(days=1)
    dates = [
        ("low", TODAY.isoformat(), (HIGH_FROM - day).isoformat()),
        ("high", HIGH_FROM.isoformat(), (HIGH_TO - day).isoformat()),
        ("low", HIGH_TO.isoformat(), None),  # AA-1477 (1.27): no end date = null, never 9999-12-31
    ]
    for ref in refs:
        for band in {i["pax_min"] for i in rows}:
            mine = [i for i in rows if i["price_option_ref"] == ref and i["pax_min"] == band]
            assert [(i["season"], i["valid_from"], i["valid_to"]) for i in mine] == dates
    csv = await c.get("/b2b/v1/tariff", params={"format": "csv"}, headers=_m2m(m2m))
    assert csv.status_code == 200 and "9999" not in csv.text and tariff.NO_END_DATE in csv.text  # AA-1477
    assert "9999" not in json.dumps(whole) and "9999" not in json.dumps(one)

    # The same tariff as staff read it (Pricing > Agency tiers), with nothing left unpriced; AA-1477: the staff JSON
    # keeps the stored date and says what it left out (nothing here).
    partner = await admin.fetchval("SELECT id::text FROM booking.b2b_partners LIMIT 1")
    staff = await _ok(await c.get(f"/pricing/partner-tariffs/{partner}", headers=_staff(cis, ADMIN)))
    assert [i for i in staff["items"] if i["tour"]["source_id"] == SOURCE_ID]
    assert [u for u in staff["unpriced"] if u["tour"]["source_id"] == SOURCE_ID] == []
    assert FOREVER.isoformat() in {i["valid_to"] for i in staff["items"] if i["tour"]["source_id"] == SOURCE_ID}
    assert (staff["skipped"], staff["skipped_plans"], whole["skipped"]) == (0, [], 0)

    # Products and a quote per DMC option.
    assert [o["price_option_ref"] for o in await _options(c, m2m)] == refs
    for ref, net in zip(refs, (Decimal("1800"), Decimal("1600")), strict=True):
        quote = await _ok(await _quote(c, m2m, f"OPEN-{net}", plan_id, ref), 201)
        stored = "SELECT net_cost_usd FROM booking.b2b_quote_lines WHERE quote_id = $1::uuid"
        assert await admin.fetchval(stored, quote["quote_id"]) == net

    # What staff read and export of the same price: the matrix, its history, the workbench, the readiness report, the
    # price workbook and the DMC's package form; then a version drafted over it, with its comparison to the matrix.
    head = _staff(cis, ADMIN)
    tour = f"/catalog/trip-plans/{SOURCE_ID}"
    matrix = await _ok(await c.get(f"{tour}/prices", headers=head))
    assert FOREVER.isoformat() in {i["valid_to"] for i in matrix["items"]}
    for path in (f"{tour}/prices/history", "/catalog/price-workbench", "/catalog/price-readiness",
                 "/catalog/price-import/template"):  # fmt: skip
        assert (await c.get(path, headers=head)).status_code == 200, path
    form = await c.get(f"/suppliers/{open_ended['a']}/package-price", params={"tour_key": SOURCE_ID}, headers=head)
    assert form.status_code == 200, form.text
    draft = await c.post(f"{tour}/price-versions", json={"copy_from": "none"}, headers=head)
    assert draft.status_code == 201, draft.text
    version = f"/catalog/price-versions/{draft.json()['id']}"
    first, last = TODAY.isoformat(), (TODAY + timedelta(days=200)).isoformat()
    row = {"channel": "b2b", "valid_from": first, "valid_to": last, "pax_min": 2, "pax_max": 2, "currency": "USD",
           "amount": "1500.00"}  # fmt: skip
    body = {"travel_from": first, "travel_to": last, "sale_to": FOREVER.isoformat(), "items": [row]}
    await _ok(await c.put(version, json=body, headers=head))
    sent = await _ok(await c.post(f"{version}/submit", json={"reason": "Invented reason"}, headers=head))
    assert sent["status"] == "pending"
    assert [(r["kind"], r["pax_min"], r["pax_max"]) for r in sent["diff"]["rows"]][:1] == [("changed", 2, 2)]
