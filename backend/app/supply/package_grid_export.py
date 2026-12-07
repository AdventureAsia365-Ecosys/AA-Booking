"""The per-DMC package grid workbook (AA-1379; ``GET /booking/suppliers/{ref}/package-grid``, ``supply.read``):
downloaded from Price setup for one DMC, filled, then imported like any rate sheet (Check, then Import as draft).

Sheets:

- ``Read me``: how to fill it, the group sizes in force, what the import does.
- ``Contract``: the rate sheet's Contract block, prefilled (Title ``Package prices <year>``, Valid from today, the
  currency) with a **currency dropdown** (``Lists``: USD, the currencies with an approved FX rate, the DMC's earlier
  contract currencies; default the DMC's newest contract currency, else USD).
- ``Package grid`` (:mod:`app.supply.rate_sheet_grid`): one row per tour **of this DMC**, prefilled with the tour key,
  the SKU (when CIS has one), the tour name and the price source today: the trip plans whose commercial supplier is
  the DMC, the tours of its package services and the plans with one of its services as a component, still in the
  catalog. One net per person column per group size of the pricing policy ``price_pax_bands`` in force (503
  ``policy_unavailable`` without it), the single supplement, the child net and ages; numbers and dates checked by Excel
  data validation (the import checks them again).
- ``Tour list``: every live tour (key, SKU, title, country), to add a tour not prefilled.
- ``Lists``: the currency codes.

Read-only columns are greyed (not protected, so a row can be added). Text cells never become formulas
(:func:`app.supply.rate_sheet._append`). The catalog read fails soft: without it the DMC's plans are listed by key.
"""

from __future__ import annotations

import io
from collections.abc import Sequence
from datetime import date
from typing import Any

import asyncpg
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from app.catalog import cost_sheet
from app.catalog.destinations import CATALOG_ERRORS
from app.pricing import pax_bands, policy_values
from app.suppliers import service as suppliers
from app.supply import rate_sheet, rate_sheet_grid

BASE_CURRENCY = "USD"  # technical-constant: the platform base currency, always offered
TOUR_LIST_MAX = 3000  # technical-constant: rows of the helper Tour list (845 live tours on Dev)
SPARE_ROWS = 200  # technical-constant: empty rows below the prefilled tours that keep the data validation
GREY = PatternFill("solid", fgColor="EEEEEE")

# The DMC's tours: its commercial plans, the tours of its package services, the plans using one of its services.
DMC_TOURS_SQL = """
WITH mine AS (
    SELECT p.id FROM booking.trip_plans p WHERE p.source_system = 'cis' AND p.supplier_id = $1::uuid
    UNION
    SELECT p.id FROM booking.trip_plans p
    JOIN booking.services s ON s.supplier_id = $1::uuid AND s.service_type = 'package' AND s.source_id = p.source_id
    WHERE p.source_system = 'cis'
    UNION
    SELECT c.trip_plan_id FROM booking.trip_plan_components c
    JOIN booking.services s ON s.id = c.service_id AND s.supplier_id = $1::uuid
)
SELECT p.source_id,
       (SELECT os.supplier_id::text FROM booking.trip_plan_components c
          JOIN booking.services os ON os.id = c.service_id AND os.service_type = 'package'
         WHERE c.trip_plan_id = p.id ORDER BY c.created_at LIMIT 1) AS package_supplier_id,
       (SELECT su.code FROM booking.trip_plan_components c
          JOIN booking.services os ON os.id = c.service_id AND os.service_type = 'package'
          JOIN booking.suppliers su ON su.id = os.supplier_id
         WHERE c.trip_plan_id = p.id ORDER BY c.created_at LIMIT 1) AS package_supplier_code,
       EXISTS (SELECT 1 FROM booking.trip_plan_components c LEFT JOIN booking.services os ON os.id = c.service_id
               WHERE c.trip_plan_id = p.id AND os.service_type IS DISTINCT FROM 'package') AS has_components
FROM mine m JOIN booking.trip_plans p ON p.id = m.id
ORDER BY p.source_id
LIMIT $2
"""
CATALOG_SQL = """
SELECT source_id, sku, title, country FROM catalog.v_tour
WHERE source_system = 'cis' AND ($1::text[] IS NULL OR source_id = ANY($1::text[]))
ORDER BY country NULLS LAST, title, source_id
LIMIT $2
"""
CURRENCIES_SQL = """
SELECT DISTINCT btrim(currency::text) AS code FROM booking.fx_rates
UNION
SELECT DISTINCT btrim(currency::text) FROM booking.supplier_contracts WHERE supplier_id = $1::uuid
"""
NEWEST_CURRENCY_SQL = """
SELECT btrim(currency::text) FROM booking.supplier_contracts WHERE supplier_id = $1::uuid
ORDER BY (status = 'published') DESC, valid_from DESC, created_at DESC LIMIT 1
"""
README_LINES = (
    "DMC package prices: one row per tour, the DMC's net price per person for the whole tour.",
    "1. Contract sheet: check the Title, Valid from (and Valid to when the prices end) and pick the Currency from the "
    "list. Every price of this file is in that currency.",
    "2. Package grid sheet: the DMC's tours are listed already. Fill only the tours this DMC sells; a row with no "
    "price is skipped. Do not change the Tour key. SKU, Tour name and Price source today are for reading only.",
    "3. Net columns: the net per person sharing a twin room, for a private tour of that many travellers ({bands}). "
    "Single supplement: the extra per traveller in a single room. Child net (with the ages it applies to): the net "
    "per child.",
    "4. Valid from / Valid to: empty = the contract's dates. Two rows of one tour must not overlap in dates (for a "
    "high and a low season, give each row its dates).",
    "5. To add a tour, copy its Tour key from the Tour list sheet into a new row.",
    "6. In Booking > Price setup > DMC package prices, choose the file and press Check (nothing is saved). Once it "
    "shows no problem, press Import as draft. Importing the same file again replaces that draft; nothing is "
    "duplicated.",
    "7. A second person publishes the draft contract (Suppliers > the DMC > Rates). The publish switches the new "
    "packages on and the tours price from them at once.",
    "Rows whose first cell starts with EXAMPLE are skipped. A text cannot start with =.",
)
SOURCE_TEXT = {
    "mine": "This DMC's package",
    "components": "Hotels and services",
    "none": "Not priced yet",
}


async def export(conn: asyncpg.Connection, supplier_ref: str) -> tuple[bytes, str]:
    """The workbook and its file name."""
    supplier = await suppliers.resolve_supplier(conn, supplier_ref)
    today = cost_sheet.today()
    policy = await policy_values.require_staff(conn, await policy_values.today_utc(conn), pax_bands.KEY)
    cap = await rate_sheet.max_rows(conn)
    plans = [dict(r) for r in await conn.fetch(DMC_TOURS_SQL, supplier["id"], cap)]
    catalog = await _catalog(conn, [p["source_id"] for p in plans])
    if catalog is not None:  # the catalog read: only tours still in it (none left out when it cannot be read)
        plans = [p for p in plans if p["source_id"] in catalog]
    tour_list = await _catalog(conn, None) or {}
    codes, currency = await currency_choices(conn, supplier["id"])
    data = build_workbook(
        bands=policy.pax_bands,
        contract={"Title": draft_title(today), "Valid from": today, "Currency": currency},
        tours=[_tour_row(p, (catalog or {}).get(p["source_id"]), supplier["id"]) for p in plans],
        tour_list=list(tour_list.values()),
        currencies=codes,
    )
    return data, f"aa-package-grid-{supplier['code'].lower()}.xlsx"


def draft_title(today: date) -> str:
    """The title of a DMC's package draft (the grid's Contract sheet, the one-tour form's new draft)."""
    return f"Package prices {today.year}"


async def currency_choices(conn: asyncpg.Connection, supplier_id: str) -> tuple[list[str], str]:
    """The currencies a DMC's package prices may be in (USD first, then the currencies with an approved FX rate and the
    DMC's earlier contract currencies) and the default (its newest contract's currency, else USD)."""
    codes = sorted({r["code"] for r in await conn.fetch(CURRENCIES_SQL, supplier_id)} - {BASE_CURRENCY})
    return [BASE_CURRENCY, *codes], await conn.fetchval(NEWEST_CURRENCY_SQL, supplier_id) or BASE_CURRENCY


async def _catalog(conn: asyncpg.Connection, keys: list[str] | None) -> dict[str, dict[str, Any]] | None:
    """``{tour key: {key, sku, title, country}}`` from the CIS catalog (``keys`` None = every live tour); None when the
    catalog cannot be read (a savepoint keeps the request alive)."""
    if keys == []:
        return {}
    try:
        async with conn.transaction():
            rows = await conn.fetch(CATALOG_SQL, keys, TOUR_LIST_MAX)
    except CATALOG_ERRORS:
        return None
    return {r["source_id"]: dict(r) for r in rows}


def _tour_row(plan: dict[str, Any], tour: dict[str, Any] | None, supplier_id: str) -> tuple[Any, ...]:
    if plan["package_supplier_id"] == supplier_id:
        source = SOURCE_TEXT["mine"]
    elif plan["package_supplier_id"]:
        source = f"Package of {plan['package_supplier_code']}"
    else:
        source = SOURCE_TEXT["components" if plan["has_components"] else "none"]
    tour = tour or {}
    return plan["source_id"], tour.get("sku"), tour.get("title"), source


def build_workbook(
    *,
    bands: Sequence[pax_bands.Band],
    contract: dict[str, Any] | None = None,
    tours: Sequence[tuple[Any, ...]] = (),
    tour_list: Sequence[dict[str, Any]] = (),
    currencies: Sequence[str] = (BASE_CURRENCY,),
    rows: Sequence[Sequence[Any]] = (),
) -> bytes:
    """The package grid workbook (also used by tests: ``rows`` are full grid rows in :func:`rate_sheet_grid.columns`
    order, written after the prefilled ``tours``)."""
    wb = Workbook()
    readme = wb.active
    readme.title = rate_sheet_grid.README
    for line in README_LINES:
        readme.append([line.format(bands=pax_bands.describe(bands))])
    readme.column_dimensions["A"].width = 140
    _contract_sheet(wb, contract or {}, len(currencies))
    grid = wb.create_sheet(rate_sheet_grid.SHEET)
    header = rate_sheet_grid.columns(bands)
    grid.append(list(header))
    for c in grid[1]:
        c.font = Font(bold=True)
    for tour in tours:
        rate_sheet._append(grid, list(tour))
    for row in rows:
        rate_sheet._append(grid, list(row))
    _style_grid(grid, header, len(tours) + len(rows) + SPARE_ROWS)
    _tour_list(wb, tour_list)
    lists = wb.create_sheet(rate_sheet_grid.LISTS)
    lists.append(["Currency"])
    for code in currencies:
        lists.append([code])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _contract_sheet(wb: Workbook, values: dict[str, Any], currencies: int) -> None:
    ws = wb.create_sheet(rate_sheet.CONTRACT_SHEET)
    for n, (label, hint) in enumerate(rate_sheet.CONTRACT_HELP, start=1):
        value = values.get(label)
        rate_sheet._append(ws, [label, value.isoformat() if isinstance(value, date) else value, hint])
        if label == "Currency":
            pick = DataValidation(type="list", formula1=f"={rate_sheet_grid.LISTS}!$A$2:$A${currencies + 1}")
            pick.error, pick.errorTitle = "Pick a currency from the list", "Currency"
            ws.add_data_validation(pick)
            pick.add(f"B{n}")
    ws.column_dimensions["A"].width = 22
    ws.column_dimensions["B"].width = 30
    ws.column_dimensions["C"].width = 60


def _style_grid(ws: Any, header: Sequence[str], last: int) -> None:
    """Grey read-only columns, frozen keys, widths and the number / date checks of the editable columns."""
    ws.freeze_panes = "E2"
    money = DataValidation(type="decimal", operator="greaterThanOrEqual", formula1="0", allow_blank=True)
    money.error = "A zero or positive number"
    ages = DataValidation(type="whole", operator="between", formula1="0", formula2="17", allow_blank=True)
    ages.error = "A whole number from 0 to 17"
    days = DataValidation(type="date", operator="greaterThan", formula1="36526", allow_blank=True)  # after 2000-01-01
    days.error = "A date (YYYY-MM-DD)"
    for check in (money, ages, days):
        ws.add_data_validation(check)
    for i, name in enumerate(header, start=1):
        col = get_column_letter(i)
        ws.column_dimensions[col].width = 14 if i > 4 else (36 if name == "Tour name" else 18)
        span = f"{col}2:{col}{last}"
        if name in rate_sheet_grid.INFO_COLUMNS:
            for (cell,) in ws.iter_rows(min_row=1, max_row=ws.max_row, min_col=i, max_col=i):
                cell.fill = GREY
        elif name in (rate_sheet_grid.CHILD_MIN, rate_sheet_grid.CHILD_MAX):
            ages.add(span)
        elif name in ("Valid from", "Valid to"):
            days.add(span)
        elif name in (rate_sheet_grid.SINGLE, rate_sheet_grid.CHILD) or rate_sheet_grid.header_band(name):
            money.add(span)


def _tour_list(wb: Workbook, tours: Sequence[dict[str, Any]]) -> None:
    ws = wb.create_sheet(rate_sheet_grid.TOUR_LIST)
    ws.append(["Tour key", "SKU", "Tour name", "Country"])
    for c in ws[1]:
        c.font = Font(bold=True)
    for t in tours:
        rate_sheet._append(ws, [t.get("source_id"), t.get("sku"), t.get("title"), t.get("country")])
    ws.freeze_panes = "A2"
    for col, width in (("A", 26), ("B", 14), ("C", 60), ("D", 16)):
        ws.column_dimensions[col].width = width
