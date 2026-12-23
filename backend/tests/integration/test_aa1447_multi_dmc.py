"""AA-1447 (bk-103) end to end on a real PostgreSQL (role ``booking``): one tour run by two DMCs, each with its own
published package price, and AA choosing which DMC price an agency sees.

- The tour keeps its chosen DMC when the second DMC's package becomes ready (no silent switch).
- By default the agency sees only the chosen DMC: ``GET /products`` lists one option, a quote naming no DMC is priced
  by it, a quote naming the other DMC prices nothing (AA-1466: the line waits for a pick among the agency's own
  options) and the agency tariff holds the chosen DMC's rows only (the hidden DMC's price never reaches the agency
  API).
- "Show all" (staff, ``pricing.write``; a sales user is 403) lists both, the chosen one first as the default; a quote
  naming the second DMC is priced by its package; the tariff holds both DMCs' rows.
- An agency override wins for that agency only: another agency's override changes nothing here; this agency's own
  override "one DMC: the second" shows it the second DMC only (quote and tariff), the first one now hidden.
- The staff desk prices an entry for that agency the same way (its default, never a hidden DMC's ref).
- Every change is audited with before / after; removing the override restores the tour's choice.

Reuses the AA-1360 fixtures (two DMCs, a rate sheet package each). All names are invented."""

from __future__ import annotations

from collections.abc import AsyncIterator
from decimal import Decimal
from typing import Any

import asyncpg
import httpx
import pytest
import pytest_asyncio

from app.b2b import dmc_choice
from tests.integration.test_aa1360_package_rates import (  # noqa: F401 — fixtures used by name
    FIXTURES,
    MAKER,
    _links,
    _m2m,
    _ok,
    _parts,
    _person,
    _publish,
    _staff,
    _workbook,
    admin,
    client,
    dmc,
    dmc_b,
    plan,
    rules,
)
from tests.integration.test_bk020_b2b import ADMIN, DAY1, SALES, SOURCE_ID, _insert
from tests.staff_tokens import LocalCis, LocalM2M

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

Client = tuple[httpx.AsyncClient, LocalCis, LocalM2M, Any]
OTHER_TENANT = "e2000000-0000-4000-8000-000000001447"


@pytest_asyncio.fixture
async def two_dmcs(
    client: Client,  # noqa: F811
    admin: asyncpg.Connection,  # noqa: F811
    rules: dict[str, str],  # noqa: F811
    dmc: str,  # noqa: F811
    dmc_b: str,  # noqa: F811
) -> AsyncIterator[dict[str, Any]]:
    """Both DMCs' packages published (the first linked), and a second agency; cleans the AA-1447 rows after."""
    from app.supply import rate_sheet

    _, _, _, db = client
    pool = await db.pool()
    maker = _person(MAKER, "contracting")
    async with pool.acquire() as conn, conn.transaction():
        first = await rate_sheet.import_sheet(conn, maker, dmc, _workbook(adult=900), dry_run=False)
    await _publish(db, first["contract"]["id"])
    async with pool.acquire() as conn, conn.transaction():
        second = await rate_sheet.import_sheet(conn, maker, dmc_b, _workbook(adult=800, title="Jade"), dry_run=False)
    await _publish(db, second["contract"]["id"])
    packages = {
        r["supplier_id"]: r["id"]
        for r in await admin.fetch(
            "SELECT id::text, supplier_id::text FROM booking.services WHERE service_type = 'package'"
            " AND supplier_id = ANY($1::uuid[])",
            [dmc, dmc_b],
        )
    }
    other = await _insert(admin, "b2b_partners", tenant_id=OTHER_TENANT, agency_name="Agency 1447",
                          m2m_client_id="it1447otherclient")  # fmt: skip
    try:
        yield {"plan": rules["plan"], "a": dmc, "b": dmc_b, "packages": packages, "other": other,
               "partner": rules.get("partner") or await admin.fetchval(
                   "SELECT id::text FROM booking.b2b_partners WHERE id <> $1::uuid LIMIT 1", other)}  # fmt: skip
    finally:
        async with admin.transaction():
            await admin.execute("SET LOCAL ROLE bk_owner")
            await admin.execute("DELETE FROM booking.partner_dmc_display")
            await admin.execute(
                "DELETE FROM booking.audit_logs WHERE action LIKE 'partner_dmc_display.%'"
                " OR action = 'trip_plan.dmc_display_set'"
            )
            await admin.execute("UPDATE booking.trip_plans SET dmc_display = 'one' WHERE id = $1::uuid", rules["plan"])


def _line(plan_id: str, dmc_ref: str | None) -> dict[str, Any]:
    line: dict[str, Any] = {"line_ref": "tour", "component_id": f"tp:{plan_id}", "service_date": DAY1,
                            "pax": {"adult": 2}}  # fmt: skip
    if dmc_ref is not None:
        line["price_option_ref"] = dmc_ref
    return line


async def _quote(c: httpx.AsyncClient, m2m: LocalM2M, ref: str, plan_id: str, dmc_ref: str | None) -> httpx.Response:
    body = {"proposal_ref": ref, "proposal_version": 1, "currency": "USD", "lines": [_line(plan_id, dmc_ref)]}
    return await c.post("/b2b/v1/quotes", json=body, headers=_m2m(m2m))


async def _options(c: httpx.AsyncClient, m2m: LocalM2M) -> list[dict[str, Any]]:
    page = await _ok(await c.get("/b2b/v1/products", headers=_m2m(m2m)))
    (item,) = [i for i in page["items"] if i["tour"]["source_id"] == SOURCE_ID]
    return item["price_options"]


async def _tariff_refs(c: httpx.AsyncClient, m2m: LocalM2M) -> set[str | None]:
    tariff = await _ok(await c.get("/b2b/v1/tariff", headers=_m2m(m2m)))
    return {i["price_option_ref"] for i in tariff["items"] if i["tour"]["source_id"] == SOURCE_ID}


async def _withdrawn(c: httpx.AsyncClient, m2m: LocalM2M, ref: str, plan_id: str, dmc_ref: str,
                     offered: list[str]) -> None:  # fmt: skip
    """AA-1466: a quote naming a DMC price the agency is not offered prices nothing and lists only its own options."""
    quote = await _ok(await _quote(c, m2m, ref, plan_id, dmc_ref), 201)
    assert quote["lines"] == []
    (line,) = quote["lines_to_repick"]
    assert [o["price_option_ref"] for o in line["price_options"]] == offered


async def _supplier_of(c: httpx.AsyncClient, m2m: LocalM2M, conn: asyncpg.Connection, ref: str, plan_id: str,
                       dmc_ref: str | None) -> tuple[str, Decimal]:  # fmt: skip
    quote = await _ok(await _quote(c, m2m, ref, plan_id, dmc_ref), 201)
    (part,) = await _parts(conn, quote["quote_id"])
    (line,) = quote["lines"]
    assert "price_option_ref" in line and not any("dmc" in k for k in line)  # never the DMC identity
    return part["supplier_id"], part["net_amount"]


async def test_aa_chooses_which_dmc_price_each_agency_sees(
    client: Client,  # noqa: F811
    admin: asyncpg.Connection,  # noqa: F811
    two_dmcs: dict[str, Any],
) -> None:
    c, cis, m2m, _ = client
    plan_id, a, b = two_dmcs["plan"], two_dmcs["a"], two_dmcs["b"]
    ref_a, ref_b = dmc_choice.option_ref(plan_id, a), dmc_choice.option_ref(plan_id, b)

    # 1. The second DMC's ready package joins the tour; the first stays its chosen DMC.
    assert await _links(admin, plan_id) == [two_dmcs["packages"][a]]

    # 2. Default: only the chosen DMC; the other DMC's price never reaches the agency.
    assert await _options(c, m2m) == [{"price_option_ref": ref_a, "default": True}]
    assert await _supplier_of(c, m2m, admin, "AA1447-1", plan_id, None) == (a, Decimal("1800.00"))
    # AA-1466 (1.26): a hidden DMC's ref is not priced: the line waits for a pick among the agency's own options.
    await _withdrawn(c, m2m, "AA1447-2", plan_id, ref_b, [ref_a])
    assert await _tariff_refs(c, m2m) == {ref_a}

    # 3. Show all (pricing.write only): both, the chosen DMC first as the default; the agency may pick the second.
    url = f"/pricing/tour-dmcs/{SOURCE_ID}"
    sales = await c.put(url, json={"dmc_display": "all"}, headers=_staff(cis, SALES))
    assert sales.status_code == 403
    view = await _ok(await c.put(url, json={"dmc_display": "all"}, headers=_staff(cis, ADMIN)))
    assert (view["dmc_display"], view["chosen_supplier_id"]) == ("all", a)
    assert [(d["supplier_id"], d["chosen"]) for d in view["dmcs"]] == [(a, True), (b, False)]
    assert [(o["price_option_ref"], o["default"]) for o in await _options(c, m2m)] == [(ref_a, True), (ref_b, False)]
    assert await _supplier_of(c, m2m, admin, "AA1447-3", plan_id, ref_b) == (b, Decimal("1600.00"))
    assert await _tariff_refs(c, m2m) == {ref_a, ref_b}

    # 4. Another agency's override changes nothing for this agency.
    other = {"partner_id": two_dmcs["other"], "source_id": SOURCE_ID, "dmc_display": "one"}
    await _ok(await c.put("/pricing/partner-dmc-display", json=other, headers=_staff(cis, ADMIN)))
    assert len(await _options(c, m2m)) == 2

    # 5. This agency's override "one DMC: the second" wins for it: the first DMC is now hidden from it.
    mine = {"partner_id": two_dmcs["partner"], "source_id": SOURCE_ID, "dmc_display": "one", "supplier_id": b,
            "note": "Invented reason: the agency books with the second DMC"}  # fmt: skip
    saved = await _ok(await c.put("/pricing/partner-dmc-display", json=mine, headers=_staff(cis, ADMIN)))
    assert await _options(c, m2m) == [{"price_option_ref": ref_b, "default": True}]
    assert await _supplier_of(c, m2m, admin, "AA1447-4", plan_id, None) == (b, Decimal("1600.00"))
    await _withdrawn(c, m2m, "AA1447-5", plan_id, ref_a, [ref_b])
    tariff = await _ok(await c.get("/b2b/v1/tariff", headers=_m2m(m2m)))
    rows = [i for i in tariff["items"] if i["tour"]["source_id"] == SOURCE_ID]
    assert rows and {i["price_option_ref"] for i in rows} == {ref_b}
    assert all(i["rrp_per_person"] is None for i in rows)  # the matrix RRP is the chosen DMC's: never shown here
    # 5b. The staff desk books for this agency at the agency's own DMC price, never the hidden one's (desk holds,
    # bookings and invoices reach the agency API too): no ref = the agency's default, the hidden DMC's ref is 422.
    desk = {"partner_id": two_dmcs["partner"], "currency": "USD"}
    hidden_desk = await c.post(
        "/b2b-desk/entries", json={**desk, "agency_ref": "AA1447-D1", "lines": [_line(plan_id, ref_a)]},
        headers={**_staff(cis, ADMIN), "Idempotency-Key": "aa1447-desk-1"},
    )  # fmt: skip
    assert hidden_desk.status_code == 422 and hidden_desk.json()["error"] == "invalid"
    first_step = {**desk, "agency_ref": "AA1447-D2", "lines": [_line(plan_id, None)]}
    # the entry's first step (ask its suppliers): the quote the booking is entered from
    asked = await _ok(await c.post("/b2b-desk/entries/ask-suppliers", json=first_step, headers=_staff(cis, ADMIN)))
    (desk_part,) = await _parts(admin, asked["quote_id"])
    assert (desk_part["supplier_id"], desk_part["net_amount"]) == (b, Decimal("1600.00"))
    listed = await _ok(
        await c.get("/pricing/partner-dmc-display", params={"partner_id": two_dmcs["partner"]},
                    headers=_staff(cis, ADMIN))
    )  # fmt: skip
    assert [(i["source_id"], i["dmc_display"], i["supplier_id"]) for i in listed["items"]] == [(SOURCE_ID, "one", b)]

    # 6. Audited before / after; removing the override restores the tour's choice for this agency.
    audited = await admin.fetch(
        "SELECT action, before::text AS before, after::text AS after FROM booking.audit_logs"
        " WHERE action LIKE 'partner_dmc_display.%' OR action = 'trip_plan.dmc_display_set'"
    )
    assert {r["action"] for r in audited} == {"trip_plan.dmc_display_set", "partner_dmc_display.set"}
    tour_row = next(r for r in audited if r["action"] == "trip_plan.dmc_display_set")
    assert '"one"' in tour_row["before"] and '"all"' in tour_row["after"]  # who, when, before / after
    await _ok(await c.delete(f"/pricing/partner-dmc-display/{saved['id']}", headers=_staff(cis, ADMIN)))
    assert [(o["price_option_ref"], o["default"]) for o in await _options(c, m2m)] == [(ref_a, True), (ref_b, False)]
    removed = await admin.fetchval(
        "SELECT count(*) FROM booking.audit_logs WHERE action = 'partner_dmc_display.removed'"
    )
    assert removed == 1

    # 7. Staff choose the second DMC as the tour's chosen DMC: it becomes the default and the tour's price source.
    chosen = await _ok(await c.put(url, json={"dmc_display": "one", "supplier_id": b}, headers=_staff(cis, ADMIN)))
    assert chosen["chosen_supplier_id"] == b
    assert await _links(admin, plan_id) == [two_dmcs["packages"][b]]
    assert await _options(c, m2m) == [{"price_option_ref": ref_b, "default": True}]
