"""AA-1360 (bk-082) end to end on a real PostgreSQL (role ``booking``), the Done-when of the issue: a tour priced only
by its DMC package rate quotes and shows as Ready.

- A DMC's rate sheet with a ``Package`` sheet (adult twin share 900, single supplement 250, child 600, USD): the dry
  run lists the package (new service, no write), the import creates the package service in a draft and never links
  it (the tour quotes from its components exactly as before), a second person publishes it and the publish links it.
- The package wins over the tour's own components (the bk-020 plan: a room and a transfer in VND): a quote of the
  tour is one part routed to the DMC (the package service) at the DMC's nets only; never the components' nets added.
- 3 adults in the default mix pay one single supplement; children pay the DMC's child net.
- The component editor never lists or removes the package; emptied, the tour is priced by its package alone.
- The cost sheet stores package rows (adult net per band, the single supplement and child nets beside them); the
  readiness report says priced with nothing missing and the can-operate check is ready (no hotel night rule).
- A second DMC's draft never moves the tour off the first DMC's published package; an inactive package stays unlinked
  after its publish and a re-import never reactivates it; the generic service editor refuses to rename it; the
  approver's activation makes it ready but the tour keeps its chosen DMC (AA-1447) until staff choose the second DMC,
  and the tour then quotes from it.

Reuses the AA-973 / AA-974 fixtures (``admin``, ``client``, ``plan``, ``rules``). All names are invented."""

from __future__ import annotations

from collections.abc import AsyncIterator
from decimal import Decimal
from typing import Any

import asyncpg
import httpx
import pytest
import pytest_asyncio

from app.auth.staff import Staff
from app.catalog import cost_sheet, package_rates, price_readiness
from app.db import Database
from app.errors import Invalid
from app.suppliers import service as suppliers
from app.supply import rate_sheet, records
from tests.integration.test_bk020_b2b import (  # noqa: F401 — fixtures admin, client, plan are used by name
    CHECKER,
    DAY1,
    MAKER,
    SOURCE_ID,
    TODAY,
    VALID_FROM,
    VALID_TO,
    _insert,
    _m2m,
    _ok,
    _staff,
    admin,
    client,
    plan,
)
from tests.integration.test_bk021_b2b import rules  # noqa: F401 — fixture used by name
from tests.staff_tokens import LocalCis, LocalM2M

FIXTURES = (admin, client, plan, rules)

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

Client = tuple[httpx.AsyncClient, LocalCis, LocalM2M, Database]
DMC = "Lotus Lantern DMC 1360"
DMC_B = "Jade Gate DMC 1360"


def _person(sub: str, role: str) -> Staff:
    return Staff(sub, None, sub, role, True, "reviewer")


async def _dmc(admin: asyncpg.Connection, name: str) -> AsyncIterator[str]:  # noqa: F811
    supplier = await _insert(admin, "suppliers", company_name=name, categories=["dmc"], country_code="VN",
                             created_by=MAKER)  # fmt: skip
    try:
        yield supplier
    finally:
        async with admin.transaction():
            await admin.execute("SET LOCAL ROLE bk_owner")
            await admin.execute(
                "DELETE FROM booking.trip_plan_components WHERE service_id IN"
                " (SELECT id FROM booking.services WHERE supplier_id = $1::uuid)",
                supplier,
            )
            await admin.execute("DELETE FROM booking.audit_logs WHERE action = 'trip_plan.package_set'")
            for table in ("trip_plan_price_history", "trip_plan_prices"):  # the recompute's rows (the plan goes next)
                await admin.execute(
                    f"DELETE FROM booking.{table} WHERE trip_plan_id IN"  # noqa: S608 — test table names
                    " (SELECT id FROM booking.trip_plans WHERE source_id = $1)",
                    SOURCE_ID,
                )


@pytest_asyncio.fixture
async def dmc(admin: asyncpg.Connection, rules: dict[str, str]) -> AsyncIterator[str]:  # noqa: F811
    async for supplier in _dmc(admin, DMC):
        yield supplier


@pytest_asyncio.fixture
async def dmc_b(admin: asyncpg.Connection, dmc: str) -> AsyncIterator[str]:  # noqa: F811
    async for supplier in _dmc(admin, DMC_B):
        yield supplier


def _workbook(adult: int = 900, title: str = "Lotus packages") -> bytes:
    key = SOURCE_ID.upper()  # tour keys match whatever their letter case
    return rate_sheet.build_workbook(
        {"Title": title, "Valid from": VALID_FROM.isoformat(), "Valid to": VALID_TO.isoformat(),
         "Currency": "USD"},
        service_rows={
            "Package": [
                (key, "All year", None, None, None, None, adult, None, None, None, None),
                (key, "All year", None, None, None, None, 250, None, "single supplement", None, None),
                (key, "All year", None, None, None, None, 600, None, "child", 2, 11),
            ]
        },
    )  # fmt: skip


async def _quote(c: httpx.AsyncClient, m2m: LocalM2M, ref: str, plan_id: str, pax: dict[str, int]) -> dict[str, Any]:
    line = {"line_ref": "tour", "component_id": f"tp:{plan_id}", "service_date": DAY1, "pax": pax}
    body = {"proposal_ref": ref, "proposal_version": 1, "currency": "USD", "lines": [line]}
    return await _ok(await c.post("/b2b/v1/quotes", json=body, headers=_m2m(m2m)), 201)


async def _parts(admin: asyncpg.Connection, quote_id: str) -> list[dict[str, Any]]:
    rows = await admin.fetch(
        "SELECT supplier_id::text AS supplier_id, service_id::text AS service_id, hotel_room_type_id, net_amount,"
        " net_currency, pax FROM booking.b2b_quote_line_parts WHERE quote_id = $1::uuid ORDER BY part_no",
        quote_id,
    )
    return [dict(r) for r in rows]


def _routes(parts: list[dict[str, Any]]) -> list[tuple[Any, ...]]:
    return [(p["supplier_id"], p["service_id"], p["hotel_room_type_id"]) for p in parts]


async def _links(admin: asyncpg.Connection, plan_id: str) -> list[str]:
    rows = await admin.fetch(
        "SELECT c.service_id::text FROM booking.trip_plan_components c JOIN booking.services s ON s.id = c.service_id"
        " WHERE c.trip_plan_id = $1::uuid AND s.service_type = 'package'",
        plan_id,
    )
    return [r[0] for r in rows]


async def _publish(db: Database, contract_id: str) -> None:
    pool = await db.pool()
    async with pool.acquire() as conn, conn.transaction():
        await suppliers.update_contract(
            conn,
            _person(CHECKER, "admin"),
            contract_id,
            {"status": "published", "acknowledge_checks": True, "no_tiers_reason": "No tiers in this test."},
        )


async def _net(admin: asyncpg.Connection, quote_id: str) -> Decimal:
    return await admin.fetchval("SELECT net_cost_usd FROM booking.b2b_quote_lines WHERE quote_id = $1::uuid", quote_id)


async def test_a_tour_priced_by_its_dmc_package_quotes_and_is_ready(
    client: Client,
    admin: asyncpg.Connection,  # noqa: F811
    rules: dict[str, str],  # noqa: F811
    dmc: str,
    dmc_b: str,
) -> None:
    c, cis, m2m, db = client
    pool = await db.pool()
    data = _workbook()
    plan_id = rules["plan"]
    before = _routes(await _parts(admin, (await _quote(c, m2m, "PKG-0", plan_id, {"adult": 2}))["quote_id"]))
    assert before and dmc not in {r[0] for r in before}

    # 1. The dry run lists the package and writes nothing; the import links it; a second person publishes.
    async with pool.acquire() as conn, conn.transaction():
        # AA-1451: an admin maker, so the package starts active (a contracting import waits for the publish).
        preview = await rate_sheet.import_sheet(conn, _person(MAKER, "admin"), dmc, data, dry_run=True)
    assert preview["packages"] == [
        {"tour_key": SOURCE_ID, "title": "Hanoi 1D", "package_new": True, "package_status": "active",
         "activates_on_publish": False, "replaces_supplier_id": None, "joins_supplier_id": None,
         "replaces_components": True, "rates": 3}
    ]  # fmt: skip
    assert {r["pax_type"] for r in preview["rates"]} == {None, "single_supplement", "child"}
    assert await admin.fetchval("SELECT count(*) FROM booking.services WHERE supplier_id = $1::uuid", dmc) == 0
    async with pool.acquire() as conn, conn.transaction():
        done = await rate_sheet.import_sheet(conn, _person(MAKER, "admin"), dmc, data, dry_run=False)
    assert done["imported"] == 3
    package, title = await admin.fetchrow(
        "SELECT id::text, title FROM booking.services WHERE supplier_id = $1::uuid AND service_type = 'package'", dmc
    )
    assert package is not None and title == "Package: Hanoi 1D"  # S303: named after the tour title
    assert await admin.fetchval("SELECT count(*) FROM booking.outbox WHERE entity_id = $1::uuid", package) == 0
    # A draft never changes how the live tour prices: no package link, the same quote parts as before the import.
    assert await _links(admin, plan_id) == []
    draft = await _quote(c, m2m, "PKG-1", plan_id, {"adult": 2})
    assert _routes(await _parts(admin, draft["quote_id"])) == before
    await _publish(db, done["contract"]["id"])
    assert await _links(admin, plan_id) == [package]

    # 2. The package wins over the tour's components: one part to the DMC, the DMC's nets only.
    quote = await _quote(c, m2m, "PKG-2", plan_id, {"adult": 2})
    kind = "SELECT component_kind FROM booking.b2b_quote_lines WHERE quote_id = $1::uuid"
    assert await admin.fetchval(kind, quote["quote_id"]) == "trip_plan"
    parts = await _parts(admin, quote["quote_id"])
    assert parts == [
        {"supplier_id": dmc, "service_id": package, "hotel_room_type_id": None, "net_amount": Decimal("1800.00"),
         "net_currency": "USD", "pax": 2}
    ]  # fmt: skip
    assert await _net(admin, quote["quote_id"]) == Decimal("1800.0000")

    # 3. An odd party pays one single supplement; a child pays the DMC's child net.
    odd = await _quote(c, m2m, "PKG-3", plan_id, {"adult": 3})
    assert await _net(admin, odd["quote_id"]) == Decimal("2950.0000")
    family = await _quote(c, m2m, "PKG-4", plan_id, {"adult": 2, "child": 2})
    assert await _net(admin, family["quote_id"]) == Decimal("3000.0000")  # 2 x 900 + 2 x 600, all sharing

    # 4. The component editor never lists or removes the package; emptied, the package alone prices the tour.
    maker = _staff(cis, MAKER)
    listed = await _ok(await c.get(f"/catalog/trip-plans/{SOURCE_ID}/components", headers=maker))
    assert {i["kind"] for i in listed["items"]} == {"hotel_room", "transfer"}
    await _ok(await c.put(f"/catalog/trip-plans/{SOURCE_ID}/components", json={"items": []}, headers=maker))
    assert await admin.fetchval(
        "SELECT count(*) FROM booking.trip_plan_components WHERE trip_plan_id = $1::uuid", plan_id
    ) == 1  # fmt: skip
    alone = await _quote(c, m2m, "PKG-5", plan_id, {"adult": 2})
    assert [p["service_id"] for p in await _parts(admin, alone["quote_id"])] == [package]

    # 5. The cost sheet's package rows, the readiness report and the can-operate check.
    async with pool.acquire() as conn, conn.transaction():
        out = await cost_sheet.recompute_plan(conn, plan_id, await cost_sheet.load_pricing(conn, TODAY))
    assert out["reason"] is None and out["package"] is True
    two = await admin.fetchrow(
        "SELECT net_amount, single_supplement_net_amount, child_net_amount FROM booking.trip_plan_prices"
        " WHERE trip_plan_id = $1::uuid AND channel = 'b2b' AND pax_min = 2",
        plan_id,
    )
    assert tuple(two) == (Decimal("900.00"), Decimal("250.00"), Decimal("600.00"))
    async with pool.acquire() as conn:
        report = await price_readiness.build(conn, on=TODAY)
    item = next(i for i in report["items"] if i["tour_key"] == SOURCE_ID)
    assert (item["status"], item["reason"], item["components_without_rate"]) == ("priced", None, [])
    assert item["operable"]["status"] == "ready"

    # 6. A second DMC's draft never moves the tour off the first DMC's published package.
    maker, checker = _person(MAKER, "admin"), _person(CHECKER, "admin")  # AA-1451: an admin maker, active packages
    data_b = _workbook(adult=800, title="Jade packages")
    async with pool.acquire() as conn, conn.transaction():
        draft_b = await rate_sheet.import_sheet(conn, maker, dmc_b, data_b, dry_run=False)
    package_b = await admin.fetchval(
        "SELECT id::text FROM booking.services WHERE supplier_id = $1::uuid AND service_type = 'package'", dmc_b
    )
    assert await _links(admin, plan_id) == [package]
    kept = await _quote(c, m2m, "PKG-6", plan_id, {"adult": 2})
    assert [p["supplier_id"] for p in await _parts(admin, kept["quote_id"])] == [dmc]

    # 7. An inactive package stays unlinked after its publish; a re-import never reactivates it; the generic editor
    #    refuses to rename it but keeps its notes editable.
    async with pool.acquire() as conn, conn.transaction():
        await records.set_status(conn, records.SERVICE, checker, package_b, "inactive", "checking the DMC")
    await _publish(db, draft_b["contract"]["id"])
    assert await _links(admin, plan_id) == [package]
    async with pool.acquire() as conn, conn.transaction():
        again = await rate_sheet.import_sheet(conn, maker, dmc_b, data_b, dry_run=True)
    # AA-1447: the first DMC's package is still ready, so the second one joins the tour instead of replacing it.
    assert [(p["package_status"], p["replaces_supplier_id"], p["joins_supplier_id"]) for p in again["packages"]] == [
        ("inactive", None, dmc)
    ]
    async with pool.acquire() as conn, conn.transaction():
        await rate_sheet.import_sheet(conn, maker, dmc_b, _workbook(adult=810, title="Jade packages 2"), dry_run=False)
    status = "SELECT status FROM booking.services WHERE id = $1::uuid"
    assert await admin.fetchval(status, package_b) == "inactive"
    async with pool.acquire() as conn, conn.transaction():
        with pytest.raises(Invalid) as refused:
            await records.update_record(conn, records.SERVICE, checker, package_b, {"title": "Renamed package"})
    assert refused.value.code == "package_managed_by_rate_sheet"
    async with pool.acquire() as conn, conn.transaction():
        noted = await records.update_record(conn, records.SERVICE, checker, package_b, {"internal_notes": "checked"})
    assert noted["changed"] == ["internal_notes"]

    # 8. The approver's activation makes the second DMC's package ready, but the tour keeps its chosen DMC (AA-1447:
    #    the tour now has two DMCs); staff choosing the second DMC moves the tour to it, and it quotes from it.
    async with pool.acquire() as conn, conn.transaction():
        await records.set_status(conn, records.SERVICE, checker, package_b, "active")
    assert await _links(admin, plan_id) == [package]
    async with pool.acquire() as conn, conn.transaction():
        assert await package_rates.choose(conn, checker, package_b) is True
    assert await _links(admin, plan_id) == [package_b]
    moved = await _quote(c, m2m, "PKG-8", plan_id, {"adult": 2})
    assert [(p["supplier_id"], p["net_amount"]) for p in await _parts(admin, moved["quote_id"])] == [
        (dmc_b, Decimal("1600.00"))
    ]
