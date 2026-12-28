"""AA-1381 end to end on a real PostgreSQL (role ``booking``): one tour priced through the "DMC package price" form and
approved by a second person, and a DMC added with Quick add (5 fields).

- The form's GET lists the group sizes in force, the currencies and no open draft; its Check writes nothing.
- A bad cell is refused with its form cell (``field``); the save creates the DMC's open package draft with the 7
  group-size rates, the single supplement and the child net; saving again replaces only that tour's rates in the same
  draft (no second contract, no duplicate rate); another currency than the draft's is refused on the Currency cell.
- The GET then prefills the form from the draft. The maker cannot publish it; the second person's publish switches the
  package on and the tour reads priced from the form's nets.
- Quick add: the DMC is pending with category dmc, its open package draft is in the currency with the payment terms
  on the draft; the form may price a tour of that pending DMC (its package waits, inactive).

Reuses the AA-973 / AA-974 / AA-1360 fixtures (``admin``, ``client``, ``plan``, ``rules``, ``dmc``). All names are
invented."""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

import asyncpg
import pytest

from app.catalog import price_readiness
from app.errors import Forbidden
from app.suppliers import service as suppliers
from tests.integration.test_aa1360_package_rates import Client, _links, _person, dmc  # noqa: F401 — fixture dmc
from tests.integration.test_bk020_b2b import (  # noqa: F401 — fixtures admin, client, plan are used by name
    CHECKER,
    MAKER,
    SOURCE_ID,
    TODAY,
    _ok,
    _staff,
    admin,
    client,
    plan,
)
from tests.integration.test_bk021_b2b import rules  # noqa: F401 — fixture used by name

FIXTURES = (admin, client, plan, rules, dmc)

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

NETS = (1500, 900, 800, 700, 650, 600, 550)


def _body(bands: list[dict[str, Any]], nets: tuple[Any, ...] = NETS, **over: Any) -> dict[str, Any]:
    body = {
        "tour_key": SOURCE_ID,
        "currency": "USD",
        "nets": [
            {"pax_min": b["pax_min"], "pax_max": b["pax_max"], "net": n} for b, n in zip(bands, nets, strict=True)
        ],
        "single_supplement": 250,
        "child_net": "400",
        "child_age_min": 2,
        "child_age_max": 11,
    }
    return {**body, **over}


async def _count(admin: asyncpg.Connection, sql: str, *args: Any) -> int:  # noqa: F811
    return int(await admin.fetchval(sql, *args))


async def test_one_tour_priced_through_the_form_with_one_approval(
    client: Client,
    admin: asyncpg.Connection,  # noqa: F811
    rules: dict[str, str],  # noqa: F811
    dmc: str,  # noqa: F811
) -> None:
    c, cis, _, _db = client
    plan_id = rules["plan"]
    url = f"/suppliers/{dmc}/package-price"

    # 1. The form: the group sizes in force, the currencies, no open draft yet, nothing to prefill.
    form = await _ok(await c.get(url, params={"tour_key": SOURCE_ID}, headers=_staff(cis, MAKER)))
    bands = form["bands"]
    assert [b["column"] for b in bands][4] == "Net 5-7 travellers" and bands[4]["field"] == "net:5-7"
    assert form["draft"] is None and form["values"] is None and "USD" in form["currencies"]
    assert form["tour"]["tour_key"] == SOURCE_ID and form["tour"]["title"] == "Hanoi 1D"
    missing = await c.get(url, params={"tour_key": "no-such-tour"}, headers=_staff(cis, MAKER))
    assert missing.status_code == 404

    # 2. Check writes nothing; a bad cell names its form cell.
    contracts = "SELECT count(*) FROM booking.supplier_contracts WHERE supplier_id = $1::uuid"
    check = await _ok(await c.post(url, params={"dry_run": "true"}, json=_body(bands), headers=_staff(cis, MAKER)))
    assert check["dry_run"] is True and check["rates"] == 9 and check["contract"]["created"] is True
    assert await _count(admin, contracts, dmc) == 0
    bad = await c.post(url, json=_body(bands, (1500, 900, 800, 700, "about 650", 600, 550)), headers=_staff(cis, MAKER))
    assert bad.status_code == 422 and bad.json()["detail"] == "package_price_invalid"
    assert [(e["column"], e["field"], e["code"]) for e in bad.json()["errors"]] == [
        ("Net 5-7 travellers", "net:5-7", "invalid_value")
    ]

    # 3. Save: the open package draft with 9 rates; again: the same draft, this tour's rates replaced.
    saved = await _ok(await c.post(url, json=_body(bands), headers=_staff(cis, MAKER)))
    draft = saved["contract"]["id"]
    assert saved["contract"]["title"] == f"Package prices {TODAY.year}" and saved["replaced"] == 0
    rates = "SELECT count(*) FROM booking.supplier_rates WHERE supplier_contract_id = $1::uuid"
    assert await _count(admin, rates, draft) == 9
    again = await _ok(await c.post(url, json=_body(bands, (1400, *NETS[1:])), headers=_staff(cis, MAKER)))
    assert again["contract"]["id"] == draft and again["contract"]["created"] is False and again["replaced"] == 9
    assert await _count(admin, contracts, dmc) == 1 and await _count(admin, rates, draft) == 9
    other = await c.post(url, json=_body(bands, currency="THB"), headers=_staff(cis, MAKER))
    assert other.status_code == 422 and other.json()["errors"][0]["field"] == "currency"

    # 4. The form now prefills from the draft.
    form = await _ok(await c.get(url, params={"tour_key": SOURCE_ID.upper()}, headers=_staff(cis, MAKER)))
    assert form["source"] == "draft" and form["draft"]["id"] == draft
    assert form["values"]["nets"][0] == {"pax_min": 1, "pax_max": 1, "net": "1400.00"}
    assert form["values"]["child_age_max"] == 11 and form["values"]["periods"] == 1

    # 5. The maker never publishes; the second person's publish is the one approval and the tour prices at once.
    pool = await _db.pool()
    async with pool.acquire() as conn, conn.transaction():
        with pytest.raises(Forbidden):
            await suppliers.update_contract(conn, _person(MAKER, "contracting"), draft, {"status": "published"})
    async with pool.acquire() as conn, conn.transaction():
        published = await suppliers.update_contract(
            conn,
            _person(CHECKER, "admin"),
            draft,
            {"status": "published", "acknowledge_checks": True, "no_tiers_reason": "No tiers in this test."},
        )
    assert published["packages"]["linked"] == 1
    package = await admin.fetchval(
        "SELECT id::text FROM booking.services WHERE supplier_id = $1::uuid AND service_type = 'package'", dmc
    )
    assert await _links(admin, plan_id) == [package]
    two = await admin.fetchrow(
        "SELECT net_amount, single_supplement_net_amount, child_net_amount FROM booking.trip_plan_prices"
        " WHERE trip_plan_id = $1::uuid AND channel = 'b2b' AND pax_min = 2",
        plan_id,
    )
    assert tuple(two) == (Decimal("900.00"), Decimal("250.00"), Decimal("400.00"))
    async with pool.acquire() as conn:
        report = await price_readiness.build(conn, on=TODAY)
    assert next(i for i in report["items"] if i["tour_key"] == SOURCE_ID)["status"] == "priced"
    form = await _ok(await c.get(url, params={"tour_key": SOURCE_ID}, headers=_staff(cis, MAKER)))
    assert form["draft"] is None and form["source"] == "published"  # a new save opens a new draft


async def test_quick_add_dmc_with_five_fields(
    client: Client,
    admin: asyncpg.Connection,  # noqa: F811
    rules: dict[str, str],  # noqa: F811
) -> None:
    c, cis, _, _db = client
    name = f"Invented Quick DMC {uuid.uuid4().hex[:8]}"
    body = {
        "company_name": name,
        "country_code": "vn",
        "contact_email": "sales@invented-dmc.example",
        "currency": "usd",
        "payment_terms": {"basis": "deposit_balance", "deposit_percent": 30, "due_days": 21},
    }
    options = await _ok(await c.get("/suppliers/quick-add/options", headers=_staff(cis, MAKER)))
    assert "USD" in options["currencies"] and "deposit_balance" in options["bases"]
    res = await c.post("/suppliers/quick-add", json=body, headers=_staff(cis, MAKER))
    out = await _ok(res, 201)
    supplier, contract = out["supplier"], out["contract"]
    assert (supplier["status"], supplier["categories"], supplier["country_code"]) == ("pending", ["dmc"], "VN")
    assert (contract["status"], contract["currency"].strip(), contract["title"]) == (
        "draft", "USD", f"Package prices {TODAY.year}",
    )  # fmt: skip
    terms = await admin.fetchrow(
        "SELECT deposit_pct, deposit_due_days, balance_due_days_before FROM booking.supplier_contract_terms"
        " WHERE supplier_contract_id = $1::uuid",
        contract["id"],
    )
    assert tuple(terms) == (Decimal("30.00"), 0, 21)
    again = await c.post("/suppliers/quick-add", json=body, headers=_staff(cis, MAKER))
    assert again.status_code == 409  # the same name in the same country
    bad = await c.post(
        "/suppliers/quick-add", json={**body, "company_name": name + " 2", "payment_terms": {"basis": "nope"}},
        headers=_staff(cis, MAKER),
    )  # fmt: skip
    assert bad.status_code == 422 and bad.json()["detail"] == "invalid_payment_terms"

    # The form prices a tour of the pending DMC into that draft; its package waits (inactive) for the approvals.
    url = f"/suppliers/{supplier['code']}/package-price"
    form = await _ok(await c.get(url, params={"tour_key": SOURCE_ID}, headers=_staff(cis, MAKER)))
    assert form["draft"]["id"] == contract["id"] and form["default_currency"] == "USD"
    saved = await _ok(await c.post(url, json=_body(form["bands"], currency=None), headers=_staff(cis, MAKER)))
    assert saved["contract"]["id"] == contract["id"] and saved["package"]["package_status"] == "inactive"
    try:
        assert await _count(admin, "SELECT count(*) FROM booking.supplier_rates WHERE supplier_contract_id = $1::uuid",
                            contract["id"]) == 9  # fmt: skip
    finally:
        async with admin.transaction():
            await admin.execute("SET LOCAL ROLE bk_owner")
            await admin.execute(
                "DELETE FROM booking.trip_plan_components WHERE service_id IN"
                " (SELECT id FROM booking.services WHERE supplier_id = $1::uuid)",
                supplier["id"],
            )
