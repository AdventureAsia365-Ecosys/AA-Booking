"""The blank supplier pack template (AA-1187 step 2; :mod:`app.suppliers.pack_sheet` reads it back): a Read me sheet,
the five data sheets with their labels or headers and no example data, and a Lists sheet of the live codes
(``GET /booking/supplier-packs/template``; tests fill it with invented rows). Text cells never become formulas
(:func:`app.supply.rate_sheet._append`). AA-1382: the Read me opens with the "Advanced file, Pilot FIT: use the Package
grid" line, and every code column has a dropdown (:data:`app.supply.template_lists.PACK_PLAN`)."""

from __future__ import annotations

import io
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Font

from app.suppliers.pack_sheet import (
    CONTRACT_LABELS,
    HOTEL_COLUMNS,
    HOTELS,
    LISTS,
    RATE_COLUMNS,
    RATES,
    README,
    SERVICE_COLUMNS,
    SERVICES,
    SUPPLIER,
    SUPPLIER_FIELDS,
    TERMS,
    TERMS_FIELDS,
)
from app.supply import rate_sheet, template_lists, workbook_lists

README_LINES = (
    "Supplier pack: one workbook per supplier. Fill the sheets, then in Booking > Suppliers > Import supplier pack "
    "press Check (nothing is saved) and, once it shows no problem, Import.",
    "The import creates the supplier pending activation, its hotels and room types (or links hotels already in "
    "Booking), its services, a draft contract with its rates and terms.",
    "A second person activates the supplier (its hotels and services go live with it) and publishes the contract.",
    "Import the same file again: nothing is duplicated. A pending supplier takes the file's values; an active "
    "supplier and existing hotels keep theirs; a draft contract with the same Title and Valid from is replaced.",
    "Supplier sheet (label / value): Company name and Categories are required. Categories, payment basis and method "
    "codes, countries: see the Lists sheet.",
    "Hotels & room types: one row per room type. Hotel code = the supplier's own code for the hotel (the Rates sheet "
    "uses it). AA hotel code = a hotel already in Booking (HTL-...): it is linked, not created.",
    "Services: Service code = an existing SVC- code, or your own short reference the Rates sheet uses. Type, Title "
    "and Unit are required for a new service.",
    "Rates: a row names a Hotel code + Room type, or a Service code. Net, or Published + Commission %. Dates inside "
    "the contract; empty dates = the contract's.",
    "Terms (label / value): Title, Valid from and Currency are required when there are rates. Cancellation tiers: "
    "days before : fee %, e.g. 60:0, 30:25, 0:100.",
    "Never put bank details (IBAN, SWIFT, account number) in this file: the import refuses them. They are entered on "
    "the supplier's Bank tab.",
    "Rows whose first cell starts with EXAMPLE are skipped. A text cannot start with =.",
)
SUPPLIER_HELP = {
    "Supplier code": "only to add to an existing supplier (SUP-...)",
    "Company name": "required",
    "Categories": "required: hotel, transport, guide, entrance, activity, meal, dmc (comma between; list = one)",
    "Country": "ISO code (VN) or name",
    "Place": "a CIS place name, exactly as in the place picker",
    "Payment basis": "a code from the Lists sheet; on the draft contract when the Terms sheet sets no payment term",
    "Deposit %": "with the deposit + balance basis only",
    "Payment due days": "0-365",
    "Payment method": "not stored: write it in the Terms sheet's Payment terms",
}
TERMS_HELP = {
    "Title": "required with rates, e.g. 2027 rates",
    "Valid from": "required, YYYY-MM-DD",
    "Valid to": "YYYY-MM-DD; empty = open-ended",
    "Currency": "required, e.g. USD",
    "Cancellation tiers": "days before : fee %, e.g. 60:0, 30:25, 0:100",
    "Deposit %": "with Deposit due days",
    "Balance due days before": "or Credit days after, not both",
    "Child %": "child net as % of the adult net, when no child rate",
}


def _label_sheet(wb: Workbook, title: str, labels: list[str], values: dict[str, Any], help_: dict[str, str]) -> None:
    ws = wb.create_sheet(title)
    for label in labels:
        rate_sheet._append(ws, [label, values.get(label), None if values else help_.get(label)])
    ws.column_dimensions["A"].width = 26
    ws.column_dimensions["B"].width = 40
    ws.column_dimensions["C"].width = 60


def _header_sheet(wb: Workbook, title: str, columns: tuple[str, ...], rows: list[tuple[Any, ...]]) -> None:
    ws = wb.create_sheet(title)
    ws.append(list(columns))
    for c in ws[1]:
        c.font = Font(bold=True)
    ws.freeze_panes = "A2"
    for row in rows:
        rate_sheet._append(ws, list(row))


def build_workbook(
    lists: dict[str, list[str]] | None = None,
    *,
    supplier: dict[str, Any] | None = None,
    hotels: list[tuple[Any, ...]] | None = None,
    services: list[tuple[Any, ...]] | None = None,
    rates: list[tuple[Any, ...]] | None = None,
    terms: dict[str, Any] | None = None,
) -> bytes:
    """The supplier pack: the blank template (``lists`` = the live codes, :func:`app.suppliers.pack_import.lists`) or,
    for tests, one filled with the given labels and rows. Text cells never become formulas."""
    wb = Workbook()
    readme = wb.active
    readme.title = README
    for line in (workbook_lists.PILOT_LINE, *README_LINES):
        readme.append([line])
    readme.column_dimensions["A"].width = 140
    _label_sheet(wb, SUPPLIER, list(SUPPLIER_FIELDS), supplier or {}, SUPPLIER_HELP)
    _header_sheet(wb, HOTELS, HOTEL_COLUMNS, hotels or [])
    _header_sheet(wb, SERVICES, SERVICE_COLUMNS, services or [])
    _header_sheet(wb, RATES, RATE_COLUMNS, rates or [])
    _label_sheet(wb, TERMS, [*CONTRACT_LABELS, *TERMS_FIELDS], terms or {}, TERMS_HELP)
    if lists:  # AA-1382: the live codes, and a dropdown on every code column that points at them
        workbook_lists.apply(wb, template_lists.PACK_PLAN, workbook_lists.write_lists(wb, lists, LISTS))
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
