"""AA-1382 without a database: the three item-by-item templates (rate sheet, supplier pack, tour price workbook) carry a
dropdown on every code column (counted per sheet, as staff see them in Excel), a Read me that opens with the "Advanced
file. Pilot FIT: use the Package grid" line, and the importers still read them (the Read me and Lists sheets are never
listed as not read). The rate sheet's Package sheet takes a tour SKU in its Tour key cell. Invented codes only."""

from __future__ import annotations

import io
from typing import Any

import asyncpg
import pytest
from openpyxl import Workbook, load_workbook

from app.catalog import price_import
from app.suppliers import pack_sheet, pack_template
from app.supply import rate_sheet, rate_sheet_package, template_lists, workbook_lists
from tests.unit.fakes import ScriptedConn

PACK_LISTS = {
    "Categories": ["hotel", "dmc"],
    "Service types": ["activity", "transfer"],
    "Units": ["person", "group"],
    "Meal plans": ["RO", "BB"],
    "Pax types": ["adult", "child", "infant"],
    "Country codes": ["VN", "TH"],
    "Country names": ["Vietnam", "Thailand"],
    "Payment basis": ["prepayment", "deposit_balance"],
    "Payment method": ["bank_transfer"],
    "Currencies": ["USD", "THB"],
    "Yes / no": ["yes", "no"],
}
PRICE_LISTS = {
    "Yes / no": ["yes", "no"],
    "Supplier codes": ["SUP-900001"],
    "Channels": ["b2b", "fixed_departure", "b2c_tailor_made"],
    "Price channels": ["b2b", "fixed_departure"],
    "Meal plans": ["RO", "BB", "HB", "FB", "AI"],
    "Selling currencies": ["USD"],
    "Supplier currencies": ["USD", "THB"],
    "Departure status": ["scheduled", "guaranteed"],
}


def _validations(data: bytes) -> dict[tuple[str, str], Any]:
    """``{(sheet, cells): validation}`` of every list validation."""
    wb = load_workbook(io.BytesIO(data))
    return {(ws.title, str(dv.sqref)): dv for ws in wb.worksheets for dv in ws.data_validations.dataValidation}


def _readme(data: bytes) -> list[str]:
    wb = load_workbook(io.BytesIO(data))
    assert wb.sheetnames[0] == "Read me"
    return [r[0] for r in wb["Read me"].iter_rows(values_only=True) if r and r[0]]


def test_the_rate_sheet_has_a_read_me_and_a_dropdown_on_every_code_column() -> None:
    data = rate_sheet.template(["USD", "THB"])
    assert workbook_lists.count(data) == {
        "Contract": 1, "Hotel": 1, "Transport": 1, "Guide": 1, "Entrance": 1, "Activity": 1, "Meal": 1, "Package": 1,
        "Hotel children": 2, "Inventory": 1,
    }  # fmt: skip
    found = _validations(data)
    assert found[("Contract", "B5")].formula1 == "='Lists'!$A$2:$A$3"  # the Currency value cell
    assert found[("Hotel", "F2:F1000")].errorStyle == "stop"  # Meal plan
    lists = load_workbook(io.BytesIO(data))["Lists"]
    header = [c.value for c in lists[1]]
    package_pax = [r[header.index("Package pax type")] for r in lists.iter_rows(min_row=2, values_only=True)]
    assert "single supplement" in package_pax
    assert _readme(data)[0] == workbook_lists.PILOT_LINE
    sheet = rate_sheet.parse(data)
    assert sheet.ignored_sheets == []  # Read me and Lists are the template's own
    assert {p.code for p in sheet.problems} == {"required", "no_rates"}


def test_a_rate_sheet_without_currencies_has_no_currency_dropdown_and_still_round_trips() -> None:
    data = rate_sheet.build_workbook(
        {"Title": "2027 rates", "Valid from": "2027-01-01", "Currency": "USD"},
        service_rows={"Package": [("inv-tour-1", None, None, None, None, None, 900)]},
    )
    assert "Contract" not in workbook_lists.count(data)
    sheet = rate_sheet.parse(data)
    assert sheet.problems == [] and sheet.ignored_sheets == []
    assert [(r.sheet, r.service_code) for r in sheet.rows] == [("Package", "INV-TOUR-1")]


def test_the_supplier_pack_has_dropdowns_and_the_pilot_line() -> None:
    data = pack_template.build_workbook(PACK_LISTS)
    assert workbook_lists.count(data) == {
        "Supplier": 4, "Hotels & room types": 2, "Services": 3, "Rates": 3, "Terms": 1,
    }  # fmt: skip
    found = _validations(data)
    styles = {k[0] + ":" + v.errorTitle: v.errorStyle for k, v in found.items()}
    assert styles["Supplier:Categories"] == "warning"  # comma separated categories still type in
    assert styles["Supplier:Payment basis"] == "stop"
    assert styles["Rates:Currency"] == "stop"
    assert _readme(data)[0] == workbook_lists.PILOT_LINE
    assert load_workbook(io.BytesIO(data)).sheetnames[-1] == pack_sheet.LISTS
    assert pack_sheet.parse(data).ignored_sheets == []


def test_the_price_workbook_has_dropdowns_and_the_pilot_line() -> None:
    data = price_import.template(lists=PRICE_LISTS)
    assert workbook_lists.count(data) == {"Tours": 3, "Components": 1, "Prices": 4, "Departures": 2, "Room boards": 1}
    assert _readme(data)[0] == workbook_lists.PILOT_LINE
    assert price_import.parse(data).ignored_sheets == []  # Lists is the template's own
    plain = price_import.template()  # no lists given: no Lists sheet, no dropdown (as before)
    assert workbook_lists.count(plain) == {} and "Lists" not in load_workbook(io.BytesIO(plain)).sheetnames


def test_an_empty_list_or_a_missing_column_gets_no_dropdown() -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Rates"
    ws.append(["Currency", "Net"])
    refs = workbook_lists.write_lists(wb, {"Currencies": [], "Meal plans": ["BB"]})
    assert refs == {"Meal plans": "'Lists'!$B$2:$B$2"}
    plan = {"Rates": {"Currency": ("Currencies", True), "Meal plan": ("Meal plans", True)}, "Absent": {}}
    assert workbook_lists.apply(wb, plan, refs) == 0


@pytest.mark.asyncio
async def test_the_lists_come_from_the_database() -> None:
    conn = ScriptedConn()
    conn.on("FROM booking.fx_rates", [{"code": "THB"}, {"code": "USD"}, {"code": None}])
    conn.on("FROM booking.suppliers WHERE status = 'active'", [{"code": "SUP-900001"}])
    assert await template_lists.supplier_currencies(conn) == ["USD", "THB"]
    lists = await template_lists.price_workbook_lists(conn, price_import.CHANNELS)
    assert lists["Supplier codes"] == ["SUP-900001"] and lists["Selling currencies"] == ["USD"]
    assert lists["Price channels"] == list(price_import.CHANNELS)
    assert set(template_lists.rate_sheet_lists(["USD"])) == set(template_lists.RATE_SHEET_LISTS)


@pytest.mark.asyncio
async def test_a_package_row_may_name_the_tour_by_its_sku() -> None:
    conn = ScriptedConn()
    conn.on("upper(btrim(sku))", [{"sku": "VN-12", "source_id": "inv-key-12"}, {"sku": "DUP", "source_id": "a"},
                                     {"sku": "DUP", "source_id": "b"}])  # fmt: skip
    plan = {"key": "INV-KEY-12", "plan_id": "p1", "source_id": "inv-key-12", "service_id": None, "service_status": None,
            "waiting": False, "linked_supplier_id": None, "has_components": False}  # fmt: skip
    conn.on("FROM booking.trip_plans p", lambda _sid, keys: [plan] if "INV-KEY-12" in keys else [])
    found = await rate_sheet_package.targets(conn, "sup-1", {"VN-12", "DUP"})
    assert set(found) == {"VN-12", "INV-KEY-12"} and found["VN-12"]["tour_key"] == "inv-key-12"
    assert rate_sheet_package.target(found, "DUP")[1][1] == "unknown_tour"  # a SKU of two tours names no tour


@pytest.mark.asyncio
async def test_the_sku_lookup_fails_soft_without_the_catalog() -> None:
    conn = ScriptedConn().on("upper(btrim(sku))", asyncpg.UndefinedTableError("no catalog"))
    assert await rate_sheet_package.by_sku(conn, {"VN-12"}) == {}
    assert await rate_sheet_package.by_sku(conn, set()) == {}


@pytest.mark.parametrize("route", ["/booking/rate-sheets/template", "/booking/supplier-packs/template"])
def test_the_template_routes_serve_dropdowns(route: str) -> None:
    from tests.unit.test_aa1029_sync_and_rate_sheet import _client

    with _client() as client:
        res = client.get(route)
    assert res.status_code == 200
    assert workbook_lists.count(res.content)
