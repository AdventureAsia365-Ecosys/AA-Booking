"""AA-1379 + AA-1380 end to end on a real PostgreSQL (role ``booking``): the DMC package grid from download to a priced
tour, with one approval.

- The DMC's grid downloads prefilled with its tour (the tour key, the CIS title, "Hotels and services" today), the group
  sizes in force and the currency list.
- Filled, its Check lists the package (it goes live with the publish: the maker cannot activate) and writes nothing; a
  bad cell is named by grid row and column; the import makes one draft with the 7 group-size rates, the single
  supplement and the child net; importing the same file again replaces that draft (no second contract).
- The maker's own publish is refused (403 ``maker_checker``); the second person's publish activates the package (one
  ``service.activated`` row), links it to the tour and recomputes it: the tour reads priced from the package's nets.

Reuses the AA-973 / AA-974 / AA-1360 fixtures (``admin``, ``client``, ``plan``, ``rules``, ``dmc``). All names are
invented."""

from __future__ import annotations

import io
from decimal import Decimal
from typing import Any

import asyncpg
import pytest
from openpyxl import load_workbook

from app.auth.staff import Staff
from app.catalog import cost_sheet, price_readiness
from app.errors import Forbidden, Invalid
from app.suppliers import service as suppliers
from app.supply import rate_sheet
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
# A Booking custom role: supply.write without the approval capability supplier.activate (AA-1155 T5).
CUSTOM_MAKER = Staff(MAKER, None, MAKER, "contracting", True, "reviewer",
                     custom_permissions=frozenset({"supply.read", "supply.write"}))  # fmt: skip


def _filled(data: bytes, *, bad: bool = False) -> bytes:
    """The downloaded grid with the DMC's tour priced (and, ``bad``, a word in the 5-7 travellers column)."""
    wb = load_workbook(io.BytesIO(data))
    ws = wb["Package grid"]
    header = [c.value for c in ws[1]]
    row = next(r for r in ws.iter_rows(min_row=2) if r[0].value == SOURCE_ID)
    for i, net in enumerate(NETS):
        row[header.index("Net 1 traveller") + i].value = net
    row[header.index("Single supplement")].value = 250
    row[header.index("Child net")].value = 400
    row[header.index("Child age min")].value = 2
    row[header.index("Child age max")].value = 11
    if bad:
        row[header.index("Net 5-7 travellers")].value = "about 650"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


async def _count(admin: asyncpg.Connection, sql: str, *args: Any) -> int:  # noqa: F811
    return int(await admin.fetchval(sql, *args))


async def test_a_dmc_package_grid_prices_its_tour_with_one_approval(
    client: Client,
    admin: asyncpg.Connection,  # noqa: F811
    rules: dict[str, str],  # noqa: F811
    dmc: str,  # noqa: F811
) -> None:
    c, cis, _, db = client
    pool = await db.pool()
    plan_id = rules["plan"]
    await admin.execute("UPDATE booking.trip_plans SET supplier_id = $1::uuid WHERE id = $2::uuid", dmc, plan_id)

    # 1. The download: the DMC's tour prefilled, the group sizes in force, a currency list.
    res = await c.get(f"/suppliers/{dmc}/package-grid", headers=_staff(cis, MAKER))
    assert res.status_code == 200, res.text
    assert res.headers["content-disposition"].startswith('attachment; filename="aa-package-grid-sup-')
    wb = load_workbook(io.BytesIO(res.content))
    grid = [r for r in wb["Package grid"].iter_rows(values_only=True)]
    assert "Net 11+ travellers" in grid[0] and "Net 5-7 travellers" in grid[0]
    assert grid[1][:4] == (SOURCE_ID, None, "Hanoi 1D", "Hotels and services")
    contract = {r[0]: r[1] for r in wb["Contract"].iter_rows(values_only=True)}
    assert (contract["Valid from"], contract["Currency"]) == (cost_sheet.today().isoformat(), "USD")  # the UTC day
    assert "USD" in [r[0] for r in wb["Lists"].iter_rows(values_only=True)]

    # 2. Check: the package goes live with the publish; nothing is written. A bad cell names its row and column.
    data = _filled(res.content)
    contracts = "SELECT count(*) FROM booking.supplier_contracts WHERE supplier_id = $1::uuid"
    async with pool.acquire() as conn, conn.transaction():
        preview = await rate_sheet.import_sheet(conn, CUSTOM_MAKER, dmc, data, dry_run=True, filename="grid.xlsx")
    assert len(preview["rates"]) == 9 and preview["replaces_draft_id"] is None
    assert [
        (p["package_status"], p["activates_on_publish"], p["replaces_components"]) for p in preview["packages"]
    ] == [("inactive", True, True)]
    assert await _count(admin, contracts, dmc) == 0
    async with pool.acquire() as conn, conn.transaction():
        with pytest.raises(Invalid) as refused:
            await rate_sheet.import_sheet(conn, CUSTOM_MAKER, dmc, _filled(res.content, bad=True), dry_run=True)
    assert {(e["sheet"], e["row"], e["column"], e["code"]) for e in refused.value.extra["errors"]} == {
        ("Package grid", 2, "Net 5-7 travellers", "invalid_value")
    }

    # 3. Import: one draft, the 7 group sizes + single supplement + child net; again: the same draft, no duplicate.
    async with pool.acquire() as conn, conn.transaction():
        done = await rate_sheet.import_sheet(conn, CUSTOM_MAKER, dmc, data, dry_run=False, filename="grid.xlsx")
    draft = done["contract"]["id"]
    bands = await admin.fetch(
        "SELECT pax_type, pax_min, pax_max, net_amount FROM booking.supplier_rates"
        " WHERE supplier_contract_id = $1::uuid ORDER BY pax_type, pax_min NULLS FIRST",
        draft,
    )
    assert [tuple(r) for r in bands if r["pax_type"] == "adult"] == [
        ("adult", 1, 1, Decimal("1500.00")), ("adult", 2, 2, Decimal("900.00")), ("adult", 3, 3, Decimal("800.00")),
        ("adult", 4, 4, Decimal("700.00")), ("adult", 5, 7, Decimal("650.00")), ("adult", 8, 10, Decimal("600.00")),
        ("adult", 11, None, Decimal("550.00")),
    ]  # fmt: skip
    assert {r["pax_type"] for r in bands} == {"adult", "single_supplement", "child"}
    package, status = await admin.fetchrow(
        "SELECT id::text, status FROM booking.services WHERE supplier_id = $1::uuid AND service_type = 'package'", dmc
    )
    assert status == "inactive" and await _links(admin, plan_id) == []
    async with pool.acquire() as conn, conn.transaction():
        again = await rate_sheet.import_sheet(conn, CUSTOM_MAKER, dmc, data, dry_run=True)
    assert again["replaces_draft_id"] == draft
    async with pool.acquire() as conn, conn.transaction():
        redo = await rate_sheet.import_sheet(conn, CUSTOM_MAKER, dmc, data, dry_run=False, filename="grid.xlsx")
    assert redo["contract"]["id"] == draft and await _count(admin, contracts, dmc) == 1
    rates = "SELECT count(*) FROM booking.supplier_rates WHERE supplier_contract_id = $1::uuid"
    assert await _count(admin, rates, draft) == 9
    assert await _count(admin, "SELECT count(*) FROM booking.rate_sheet_imports WHERE supplier_id = $1::uuid", dmc) == 1
    replaced = "SELECT count(*) FROM booking.audit_logs WHERE action = 'supplier_contract.rates_replaced'"
    assert await _count(admin, replaced + " AND entity_id = $1::uuid", draft) == 1

    # 4. The maker never publishes its own draft; the second person's publish is the one approval.
    async with pool.acquire() as conn, conn.transaction():
        with pytest.raises(Forbidden) as own:
            await suppliers.update_contract(
                conn, _person(MAKER, "contracting"), draft, {"status": "published", "acknowledge_checks": True}
            )
    assert own.value.code == "forbidden"  # AA-1451: contracting approves nothing (permission before own entry)
    async with pool.acquire() as conn, conn.transaction():
        published = await suppliers.update_contract(
            conn,
            _person(CHECKER, "admin"),
            draft,
            {"status": "published", "acknowledge_checks": True, "no_tiers_reason": "No tiers in this test."},
        )
    assert published["packages"] == {"activated": 1, "linked": 1, "waiting": 0, "recomputed": 1}
    assert await admin.fetchval("SELECT status FROM booking.services WHERE id = $1::uuid", package) == "active"
    assert await _links(admin, plan_id) == [package]
    activated = await admin.fetch(
        "SELECT actor_ref, after FROM booking.audit_logs WHERE action = 'service.activated' AND entity_id = $1::uuid",
        package,
    )
    assert len(activated) == 1 and activated[0]["actor_ref"] == CHECKER
    assert '"with_contract"' in activated[0]["after"] and "owner_self_approved" not in activated[0]["after"]

    # 5. The tour is priced from the package at once (the publish recomputed it).
    two = await admin.fetchrow(
        "SELECT net_amount, single_supplement_net_amount, child_net_amount FROM booking.trip_plan_prices"
        " WHERE trip_plan_id = $1::uuid AND channel = 'b2b' AND pax_min = 2",
        plan_id,
    )
    assert tuple(two) == (Decimal("900.00"), Decimal("250.00"), Decimal("400.00"))
    async with pool.acquire() as conn:
        report = await price_readiness.build(conn, on=TODAY)
    item = next(i for i in report["items"] if i["tour_key"] == SOURCE_ID)
    assert (item["status"], item["components_without_rate"]) == ("priced", [])

    # 6. The publisher's review lists the package (no longer waiting).
    review = await _ok(await c.get(f"/contracts/{draft}/review", headers=_staff(cis, CHECKER)))
    assert [(p["tour_key"], p["status"], p["activates_on_publish"]) for p in review["packages"]] == [
        (SOURCE_ID, "active", False)
    ]
