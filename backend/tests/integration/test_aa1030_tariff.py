"""AA-1030 G3 on a real PostgreSQL, as role ``booking``: the agency tariff equals what ``POST /quotes`` charges.

Three invented agencies (standard, silver with a catalogue rate card, gold with a plan rate card) read their tariff of
one invented tour (the price matrix the cost sheet computes from the plan's components); every row of every tariff is
then quoted through the B2B API for the row's party and day, and the quote line's ``b2b_price``, discount and rate card
must be the tariff's. The agency read (``GET /b2b/v1/tariff``, JSON and CSV) is the staff read without the staff-only
fields, and two agencies on different tiers get different tariffs. A hand b2b row (never re-cut by the cost sheet)
over a supplier rate change is cut there, and a quote of a departure on either side answers its piece's price.
"""

from __future__ import annotations

import csv
import io
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime
from decimal import Decimal as D
from typing import Any

import asyncpg
import httpx
import pytest
import pytest_asyncio

from app.b2b import quotes
from tests.integration.conftest import make_sellable
from tests.integration.test_aa1030_tiers import TENANT_GOLD, TENANT_SILVER, _m2m, tiers_clean  # noqa: F401
from tests.integration.test_bk019_b2b import (  # noqa: F401 — fixtures used by name
    ADMIN,
    CHECKER,
    MAKER,
    PUBLISH,
    SALES,
    SOURCE_ID,
    _insert,
    _ok,
    _staff,
    admin,
    client,
    supply,
)
from tests.staff_tokens import CRM_CLIENT, LocalCis, LocalM2M

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

TENANT_STANDARD = "e2000000-0000-4000-8000-000000103003"
TODAY = datetime.now(UTC).date()
# The tariff starts a price window that is already open on the real day: 1 January 2027 until then, today after.
WINDOW_START = max(TODAY, date(2027, 1, 1)).isoformat()


@pytest_asyncio.fixture
async def matrix_clean(admin: asyncpg.Connection) -> AsyncIterator[None]:  # noqa: F811
    """The plan's matrix and its dated history (test_bk019_b2b's clean-up deletes the plan, which they reference)."""
    yield
    for table in ("trip_plan_price_history", "trip_plan_prices"):
        await admin.execute(
            f"DELETE FROM booking.{table} WHERE trip_plan_id IN"  # noqa: S608 — fixed table names
            " (SELECT id FROM booking.trip_plans WHERE source_id = $1)",
            SOURCE_ID,
        )


async def _card(c: httpx.AsyncClient, cis: LocalCis, body: dict[str, Any]) -> str:
    card = await _ok(await c.post("/pricing/partner-rate-cards", json=body, headers=_staff(cis, MAKER)), 201)
    await _ok(await c.post(f"/pricing/partner-rate-cards/{card['id']}/approve", headers=_staff(cis, CHECKER)))
    return str(card["id"])


async def _quote_row(
    c: httpx.AsyncClient, m2m: LocalM2M, tenant: str, plan_id: str, item: dict[str, Any], currency: str
) -> dict[str, Any]:
    line = {
        "line_ref": "plan",
        "component_id": f"tp:{plan_id}",
        "service_date": item["priced_for_date"],
        "pax": {"adult": item["priced_for_pax"]},
    }
    request = {"proposal_ref": f"TAR-{tenant[-4:]}", "proposal_version": 1, "currency": currency, "lines": [line]}
    return await _ok(await c.post("/b2b/v1/quotes", json=request, headers=_m2m(m2m, tenant)), 201)


async def test_the_tariff_is_what_a_quote_charges(
    client: tuple[httpx.AsyncClient, LocalCis, LocalM2M],  # noqa: F811
    admin: asyncpg.Connection,  # noqa: F811
    supply: dict[str, str],  # noqa: F811
    tiers_clean: None,  # noqa: F811
    matrix_clean: None,
) -> None:
    c, cis, m2m = client
    boss, sales, maker = _staff(cis, ADMIN), _staff(cis, SALES), _staff(cis, MAKER)

    agencies = {
        TENANT_STANDARD: ("Invented Kestrel Tours", "standard"),
        TENANT_SILVER: ("Invented Lotus Travel", "silver"),
        TENANT_GOLD: ("Invented Heron Journeys", "gold"),
    }
    ids: dict[str, str] = {}
    for tenant, (name, tier) in agencies.items():
        body = {"tenant_id": tenant, "agency_name": name, "m2m_client_id": CRM_CLIENT}
        ids[tenant] = (await _ok(await c.post("/b2b-partners", json=body, headers=boss), 201))["id"]
        await _ok(await c.patch(f"/pricing/partner-terms/{ids[tenant]}", json={"tier_code": tier}, headers=boss))

    commercial = {"sellable": False, "price_hint": {"amount": "150.00", "currency": "USD", "basis": "per_person"}}
    await _ok(await c.put(f"/catalog/trip-plans/{SOURCE_ID}/commercial", json=commercial, headers=maker))
    items = {
        "items": [{"day_no": 1, "hotel_room_type_id": supply["room"]}, {"day_no": 1, "service_id": supply["service"]}]
    }
    plan_id = (await _ok(await c.put(f"/catalog/trip-plans/{SOURCE_ID}/components", json=items, headers=maker)))[
        "trip_plan_id"
    ]
    await make_sellable(admin, SOURCE_ID)  # AA-1158 Q9: the price gate is tested in test_aa1158_approval_rules_api
    await _ok(await c.post(f"/catalog/trip-plans/{SOURCE_ID}/prices/recompute", headers=maker))

    # Contract rate cards: the silver agency 8 % on the whole catalogue, the gold agency 10 % on this tour.
    since = TODAY.isoformat()
    silver_card = await _card(
        c, cis, {"partner_id": ids[TENANT_SILVER], "source_id": None, "discount_pct": "0.08", "valid_from": since}
    )
    gold_card = await _card(
        c, cis, {"partner_id": ids[TENANT_GOLD], "source_id": SOURCE_ID, "discount_pct": "0.1", "valid_from": since}
    )
    expected = {
        TENANT_STANDARD: (D("0"), None),
        TENANT_SILVER: (D("0.08"), silver_card),
        TENANT_GOLD: (D("0.1"), gold_card),
    }

    url = "/pricing/partner-tariffs/{}"
    assert (await c.get(url.format(ids[TENANT_GOLD]), headers=_m2m(m2m, TENANT_GOLD))).status_code == 401
    tariffs: dict[str, dict[str, Any]] = {}
    for tenant in agencies:
        tariffs[tenant] = await _ok(await c.get(url.format(ids[tenant]), headers=sales))
    # The cost sheet's pax bands of the 2027 window (AA-1175: the seeded policy price_pax_bands, bk-066 v2), all
    # quotable (a room and a transfer with rates in force).
    standard = tariffs[TENANT_STANDARD]
    assert [(i["pax_min"], i["pax_max"]) for i in standard["items"]] == [
        (1, 1), (2, 2), (3, 3), (4, 4), (5, 7), (8, 10), (11, None)
    ]  # fmt: skip
    assert standard["unpriced"] == [] and standard["truncated"] is False
    # AA-1188 (1.12): the coverage line. AA-1356 (1.14, PR-33 R1): no band is on request because of its size.
    assert standard["tours_priced"] == 1 and standard["catalog_tours"] >= 1
    assert {i["availability"] for i in standard["items"]} == {"available"}
    assert standard["partner"]["tier_code"] == "standard" and standard["basis"] == "per_person_band_min_twin_share"

    # Every row of every tariff = the quote of that row's party on that day (price, discount, rate card).
    for tenant, tariff in tariffs.items():
        discount, card = expected[tenant]
        for item in tariff["items"]:
            assert item["priced_for_date"] == WINDOW_START
            assert D(item["agency_discount_pct"]) == discount and item["rate_card_id"] == card
            quote = await _quote_row(c, m2m, tenant, plan_id, item, "USD")
            if item["priced_for_pax"] % 2 == 0:
                assert quote["lines"][0]["b2b_price"] == item["price"], (tenant, item)
            else:
                # AA-1188 (1.12, D5): the row is the twin share; the quote's default mix puts the odd traveller in a
                # single, so it charges one single supplement more (within the per-person rounding).
                quoted = D(quote["lines"][0]["b2b_price"]["amount"])
                twin_plus_one = D(item["price"]["amount"]) + D(item["single_supplement_per_person"]["amount"])
                assert abs(quoted - twin_plus_one) <= D("0.01") * (item["priced_for_pax"] + 1), (tenant, item)
                assert D(item["single_supplement_per_person"]["amount"]) > 0
            # AA-1356 (1.14, PR-33 R1: AA tours are private, FIT): no band is on request because of its size.
            assert tariff["group_on_request_min_pax"] is None and item["availability"] == "available", item
            stored = await admin.fetchrow(
                "SELECT agency_discount_pct, rate_card_id::text AS card FROM booking.b2b_quote_lines"
                " WHERE quote_id = $1::uuid",
                quote["quote_id"],
            )
            assert (stored["agency_discount_pct"], stored["card"]) == (discount, card)
            party = item["priced_for_pax"]
            per_person = D(item["price_per_person"]["amount"])
            assert per_person * party >= D(item["price"]["amount"]) > (per_person - D("0.01")) * party

    # AA-1075 (bk-15): the child, infant and single prices of a row are quote answers too. This rule has no child or
    # infant price (a child pays like an adult, an infant is free); a single room costs one more room night each.
    pair = standard["items"][1]
    assert pair["priced_for_pax"] == 2
    assert pair["child_price_per_person"] == pair["price_per_person"]
    assert pair["infant_price"] == {"amount": "0.00", "currency": "USD"}
    singles = {
        "line_ref": "plan",
        "component_id": f"tp:{plan_id}",
        "service_date": pair["priced_for_date"],
        "pax": {"adult": 2},
        "rooms": [{"occupancy": "single", "count": 2}],
    }
    request = {"proposal_ref": "TAR-SGL", "proposal_version": 1, "currency": "USD", "lines": [singles]}
    single_quote = await _ok(await c.post("/b2b/v1/quotes", json=request, headers=_m2m(m2m, TENANT_STANDARD)), 201)
    single_pp = quotes.round_line(D(single_quote["lines"][0]["b2b_price"]["amount"]) / 2, "USD")
    supplement = D(pair["single_supplement_per_person"]["amount"])
    assert supplement > 0 and single_pp == D(pair["price_per_person"]["amount"]) + supplement

    # Two partners on different tiers: different tariffs, the bigger discount the lower price, row by row.
    prices = {t: [D(i["price"]["amount"]) for i in tariffs[t]["items"]] for t in agencies}
    assert all(
        s > v > g for s, v, g in zip(prices[TENANT_STANDARD], prices[TENANT_SILVER], prices[TENANT_GOLD], strict=True)
    )

    # A VND tariff is a VND quote too (lines rounded up to 1,000 VND).
    vnd = await _ok(await c.get(url.format(ids[TENANT_SILVER]), params={"currency": "VND"}, headers=sales))
    pair = vnd["items"][1]
    assert pair["price"]["currency"] == "VND" and D(pair["price"]["amount"]) % 1000 == 0
    quote = await _quote_row(c, m2m, TENANT_SILVER, plan_id, pair, "VND")
    assert quote["lines"][0]["b2b_price"] == pair["price"]
    assert (await c.get(url.format(ids[TENANT_SILVER]), params={"currency": "XXX"}, headers=sales)).status_code == 422

    # The agency's own read: the same rows without the staff-only fields; JSON and CSV.
    mine = await _ok(await c.get("/b2b/v1/tariff", headers=_m2m(m2m, TENANT_GOLD)))
    assert mine["tier_code"] == "gold" and "unpriced" not in mine and "partner" not in mine
    staff_gold = tariffs[TENANT_GOLD]["items"]
    assert mine["items"] == [{k: v for k, v in i.items() if k != "rate_card_id"} for i in staff_gold]
    one = await _ok(await c.get("/b2b/v1/tariff", params={"source_id": "no-such-tour"}, headers=_m2m(m2m, TENANT_GOLD)))
    assert one["items"] == []

    res = await c.get("/b2b/v1/tariff", params={"format": "csv"}, headers=_m2m(m2m, TENANT_SILVER))
    assert res.status_code == 200 and res.headers["content-type"].startswith("text/csv")
    assert 'filename="aa-tariff-invented-lotus-travel-usd-' in res.headers["content-disposition"]
    rows = list(csv.DictReader(io.StringIO(res.text)))
    assert [r["price_for_party"] for r in rows] == [i["price"]["amount"] for i in tariffs[TENANT_SILVER]["items"]]
    assert {r["tour_key"] for r in rows} == {SOURCE_ID} and rows[0]["title"] == "Hanoi 2D"
    assert rows[-1]["pax_max"] == "" and rows[0]["agency_discount_pct"] == "0.0800"
    staff_csv = await c.get(url.format(ids[TENANT_SILVER]), params={"format": "csv"}, headers=sales)
    assert staff_csv.text == res.text  # staff send the agency exactly the file it would download

    # A plan taken off sale leaves every tariff.
    await admin.execute("UPDATE booking.trip_plans SET sellable = false WHERE id = $1::uuid", plan_id)
    assert (await _ok(await c.get(url.format(ids[TENANT_GOLD]), headers=sales)))["items"] == []


async def test_a_hand_row_over_a_rate_change_is_cut_there(
    client: tuple[httpx.AsyncClient, LocalCis, LocalM2M],  # noqa: F811
    admin: asyncpg.Connection,  # noqa: F811
    supply: dict[str, str],  # noqa: F811
    tiers_clean: None,  # noqa: F811
    matrix_clean: None,
) -> None:
    c, cis, m2m = client
    boss, sales, maker = _staff(cis, ADMIN), _staff(cis, SALES), _staff(cis, MAKER)
    body = {"tenant_id": TENANT_STANDARD, "agency_name": "Invented Kestrel Tours", "m2m_client_id": CRM_CLIENT}
    partner = (await _ok(await c.post("/b2b-partners", json=body, headers=boss), 201))["id"]
    commercial = {"sellable": False, "price_hint": {"amount": "150.00", "currency": "USD", "basis": "per_person"}}
    await _ok(await c.put(f"/catalog/trip-plans/{SOURCE_ID}/commercial", json=commercial, headers=maker))
    items = {
        "items": [{"day_no": 1, "hotel_room_type_id": supply["room"]}, {"day_no": 1, "service_id": supply["service"]}]
    }
    plan_id = (await _ok(await c.put(f"/catalog/trip-plans/{SOURCE_ID}/components", json=items, headers=maker)))[
        "trip_plan_id"
    ]
    await make_sellable(admin, SOURCE_ID)  # AA-1158 Q9: the price gate is tested in test_aa1158_approval_rules_api
    # A second published contract: the room at 1,500,000 VND a night from 1 June 2027 (the newest rate wins).
    supplier = await admin.fetchval("SELECT supplier_id::text FROM booking.hotels WHERE id = (SELECT hotel_id FROM"
                                    " booking.hotel_room_types WHERE id = $1::uuid)", supply["room"])  # fmt: skip
    summer = await _insert(
        admin, "supplier_contracts", supplier_id=supplier, title="Invented summer 2027", valid_from=date(2027, 6, 1),
        valid_to=date(2027, 12, 31), currency="VND", created_by=MAKER,
    )  # fmt: skip
    await _insert(
        admin, "supplier_rates", supplier_contract_id=summer, valid_from=date(2027, 6, 1),
        valid_to=date(2027, 12, 31), hotel_room_type_id=supply["room"], unit="room_night", net_amount=1_500_000,
        currency="VND", created_by=MAKER,
    )  # fmt: skip
    await admin.execute(PUBLISH, summer, CHECKER)
    # A hand b2b row (not computed) for two travellers over the whole year, set by staff before the rate changed.
    await admin.execute(
        "INSERT INTO booking.trip_plan_prices (trip_plan_id, position, channel, season, peak, valid_from, valid_to,"
        " pax_min, pax_max, currency, amount, overridden, computed, created_by)"
        " VALUES ($1::uuid, 1, 'b2b', 'Invented hand season', false, $2, $3, 2, 2, 'USD', 120, false, false, $4)",
        plan_id,
        date(2027, 1, 1),
        date(2027, 12, 31),
        MAKER,
    )

    tariff = await _ok(await c.get(f"/pricing/partner-tariffs/{partner}", headers=sales))
    got = [(i["valid_from"], i["valid_to"], i["priced_for_date"], i["season"]) for i in tariff["items"]]
    assert got == [
        (WINDOW_START, "2027-05-31", WINDOW_START, "Invented hand season"),
        ("2027-06-01", "2027-12-31", "2027-06-01", "Invented hand season"),
    ]
    winter, summer_item = tariff["items"]
    assert D(summer_item["price"]["amount"]) > D(winter["price"]["amount"]) and tariff["unpriced"] == []
    # A departure anywhere in a piece is quoted at that piece's price (March and July, not only the first days).
    for item, day in ((winter, "2027-03-17"), (summer_item, "2027-07-15")):
        quote = await _quote_row(c, m2m, TENANT_STANDARD, plan_id, {**item, "priced_for_date": day}, "USD")
        assert quote["lines"][0]["b2b_price"] == item["price"], (day, item)
    rows = list(csv.DictReader(io.StringIO((await c.get(f"/pricing/partner-tariffs/{partner}",
                                                        params={"format": "csv"}, headers=sales)).text)))  # fmt: skip
    assert [(r["valid_from"], r["valid_to"], r["price_for_party"]) for r in rows] == [
        (WINDOW_START, "2027-05-31", winter["price"]["amount"]),
        ("2027-06-01", "2027-12-31", summer_item["price"]["amount"]),
    ]


async def test_a_tariff_currency_without_an_approved_fx_rate_is_the_callers_choice(
    client: tuple[httpx.AsyncClient, LocalCis, LocalM2M],  # noqa: F811
    admin: asyncpg.Connection,  # noqa: F811
    supply: dict[str, str],  # noqa: F811
    tiers_clean: None,  # noqa: F811
    matrix_clean: None,
) -> None:
    """S270 (AA-1029 / AA-1030 follow-up): an agency asking AUD with no approved AUD rate gets 422 ``invalid`` (pick
    another currency), never 503 ``unavailable``; EUR with an approved rate prices; POST /quotes keeps its 503 for
    both a quote currency and a supplier cost currency without a rate, and the tariff leaves a cost gap's rows
    unpriced (AA's data problem), never 422."""
    c, cis, m2m = client
    boss, sales, maker = _staff(cis, ADMIN), _staff(cis, SALES), _staff(cis, MAKER)
    body = {"tenant_id": TENANT_STANDARD, "agency_name": "Invented Kestrel Tours", "m2m_client_id": CRM_CLIENT}
    partner = (await _ok(await c.post("/b2b-partners", json=body, headers=boss), 201))["id"]
    commercial = {"sellable": False, "price_hint": {"amount": "150.00", "currency": "USD", "basis": "per_person"}}
    await _ok(await c.put(f"/catalog/trip-plans/{SOURCE_ID}/commercial", json=commercial, headers=maker))
    items = {
        "items": [{"day_no": 1, "hotel_room_type_id": supply["room"]}, {"day_no": 1, "service_id": supply["service"]}]
    }
    plan_id = (await _ok(await c.put(f"/catalog/trip-plans/{SOURCE_ID}/components", json=items, headers=maker)))[
        "trip_plan_id"
    ]
    await make_sellable(admin, SOURCE_ID)  # AA-1158 Q9: the price gate is tested in test_aa1158_approval_rules_api
    await _ok(await c.post(f"/catalog/trip-plans/{SOURCE_ID}/prices/recompute", headers=maker))
    eur = await _insert(
        admin, "fx_rates", currency="EUR", rate_per_usd=D("0.92"), buffer_pct=0, as_of=date(2026, 1, 1),
        source="synthetic", created_by=MAKER,
    )  # fmt: skip
    await admin.execute(
        "INSERT INTO booking.policy_approvals (entity_type, fx_rate_id, approved_by) VALUES ('fx_rate', $1::uuid, $2)",
        eur,
        CHECKER,
    )
    agency = _m2m(m2m, TENANT_STANDARD)
    staff_url = f"/pricing/partner-tariffs/{partner}"

    # AUD: a quote currency with no approved rate. Agency read and CSV: 422 invalid; the staff read: 422 too.
    for params in ({"currency": "AUD"}, {"currency": "AUD", "format": "csv"}):
        res = await c.get("/b2b/v1/tariff", params=params, headers=agency)
        assert res.status_code == 422, res.text
        assert res.json() == {
            "error": "invalid",
            "message": "no approved FX rate for AUD today; AA prices this tariff in USD, EUR, VND",
        }
    staff = await c.get(staff_url, params={"currency": "AUD"}, headers=sales)
    assert staff.status_code == 422 and staff.json()["detail"] == "invalid_currency"

    # EUR: an approved rate in force, so the tariff prices in EUR and equals a EUR quote.
    tariff = await _ok(await c.get("/b2b/v1/tariff", params={"currency": "EUR"}, headers=agency))
    assert tariff["currency"] == "EUR" and tariff["fx"]["quote_currency"] == "EUR" and tariff["items"]
    item = tariff["items"][1]
    quote = await _quote_row(c, m2m, TENANT_STANDARD, plan_id, item, "EUR")
    assert quote["lines"][0]["b2b_price"] == item["price"]

    # POST /quotes is unchanged: AUD without a rate is still 503 unavailable.
    line = {
        "line_ref": "plan",
        "component_id": f"tp:{plan_id}",
        "service_date": item["priced_for_date"],
        "pax": {"adult": item["priced_for_pax"]},
    }
    request = {"proposal_ref": "TAR-AUD", "proposal_version": 1, "currency": "AUD", "lines": [line]}
    res = await c.post("/b2b/v1/quotes", json=request, headers=agency)
    assert res.status_code == 503 and res.json()["error"] == "unavailable"

    # A supplier cost currency (VND) without a rate: AA's data problem. The USD tariff still answers 200 with the
    # rows left out (staff see why); a quote needing VND answers 503 unavailable; nothing becomes 422.
    await admin.execute("DELETE FROM booking.fx_rates WHERE currency = 'VND'")
    gap = await _ok(await c.get(staff_url, headers=sales))
    assert gap["items"] == [] and gap["unpriced"] and all("VND" in u["reason"] for u in gap["unpriced"])
    assert (await _ok(await c.get("/b2b/v1/tariff", headers=agency)))["items"] == []
    request = {"proposal_ref": "TAR-VND", "proposal_version": 1, "currency": "USD", "lines": [line]}
    res = await c.post("/b2b/v1/quotes", json=request, headers=agency)
    assert res.status_code == 503 and res.json()["error"] == "unavailable"
