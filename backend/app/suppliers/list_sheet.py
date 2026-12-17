"""The DMC list workbook (AA-1430): many suppliers, one row each, read without the database.

Sheet: ``DMC list`` (or the first sheet). Row 1 holds the headers, matched by name (case and spaces ignored; unknown
headers are reported and ignored); empty rows and rows whose first filled cell starts with EXAMPLE are skipped.

Columns: Supplier code (an existing ``SUP-`` code: the row adds to that supplier), Company name (required), Country
(ISO-2 or name: the supplier's own country), Countries served (``,`` ``;`` or ``/`` between them), Categories (default
dmc), Source and Stage (a code or its English label, Suppliers > Profile choices), Source note, Specialties, Website,
Contact name / title / email / phone, Second channel, Document link, Notes, Replaces (the codes or exact names of the
old suppliers this row replaces, ``;`` between them: they are hidden and mapped to it).

Upload safety is the rate sheet's (:func:`app.supply.rate_sheet._open`: size limits, read-only, values only, no
formula, no macro) and every text cell is cleaned (:func:`app.supply.rate_sheet_cells.clean_cell`). Rows count against
the pricing policy ``rate_sheet_max_rows`` (the cap of every Booking sheet import; 422 ``supplier_list_too_many_rows``),
and the sheet is read inside fixed bounds whatever dimension the file claims.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from typing import Any

from openpyxl import Workbook

from app.errors import Invalid
from app.supply import rate_sheet
from app.supply.rate_sheet_cells import _key, clean_cell, skip_row

SHEET = "DMC list"
HEADERS = {
    "supplier code": "code",
    "company name": "company_name",
    "country": "country",
    "countries served": "countries_served",
    "categories": "categories",
    "source": "lead_source",
    "source note": "lead_source_note",
    "stage": "contact_stage",
    "specialties": "specialties",
    "website": "website",
    "contact name": "contact_name",
    "contact title": "contact_title",
    "contact email": "contact_email",
    "contact phone": "contact_phone",
    "second channel": "contact_channel2",
    "document link": "document_url",
    "notes": "internal_notes",
    "replaces": "replaces",
}
TEMPLATE_HEADERS = (
    "Supplier code", "Company name", "Country", "Countries served", "Categories", "Source", "Source note", "Stage",
    "Specialties", "Website", "Contact name", "Contact title", "Contact email", "Contact phone", "Second channel",
    "Document link", "Notes", "Replaces",
)  # fmt: skip
EXAMPLE_ROW = (
    "EXAMPLE", "Example Lantern Trails", "VN", "VN, LA, KH", "dmc", "trade_fair", "Example fair 2026", "to_contact",
    "cycling; family", "https://example.org", "An Example", "Sales manager", "sales@example.org", "+00 000 000",
    "Chat app: @example", "https://example.org/profile.pdf", "", "",
)  # fmt: skip
LIST_COLUMNS = ("countries_served", "categories", "specialties")
LIST_SEP = re.compile(r"[,;/]")
REPLACES_SEP = re.compile(r";")  # clean_cell folds line breaks into spaces
MAX_COLUMNS = 2 * len(HEADERS)  # technical-constant: read bound (twice the known columns)


@dataclass
class Row:
    number: int  # the sheet row (1 = headers)
    values: dict[str, Any]
    problems: list[str] = field(default_factory=list)


@dataclass
class Sheet:
    rows: list[Row] = field(default_factory=list)
    ignored_headers: list[str] = field(default_factory=list)
    skipped: int = 0


def _items(value: Any, sep: re.Pattern[str]) -> list[str]:
    return [p.strip() for p in sep.split(str(value)) if p.strip()] if value is not None else []


def _cell(value: Any, row: Row, column: str) -> Any:
    try:
        value = clean_cell(value)
    except ValueError as exc:
        row.problems.append(f"{column}: {exc}")
        return None
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return None if value is None else str(value) if not isinstance(value, str) else value


def _header_map(header: tuple[Any, ...], sheet: Sheet) -> dict[int, str]:
    columns: dict[int, str] = {}
    for i, label in enumerate(header):
        if label is None or not str(label).strip():
            continue
        name = HEADERS.get(_key(label))
        if name is None:
            sheet.ignored_headers.append(str(label).strip())
        elif name not in columns.values():
            columns[i] = name
    if "company_name" not in columns.values():
        raise Invalid("supplier_list_no_name_column", "the sheet needs a Company name column in row 1")
    return columns


def _row(number: int, raw: tuple[Any, ...], columns: dict[int, str]) -> Row:
    row = Row(number, {})
    for i, name in columns.items():
        value = _cell(raw[i] if i < len(raw) else None, row, name)
        if name in LIST_COLUMNS:
            row.values[name] = _items(value, LIST_SEP)
        elif name == "replaces":
            row.values[name] = _items(value, REPLACES_SEP)
        elif value is not None:
            row.values[name] = value
    if not row.values.get("company_name"):
        row.problems.append("Company name is required")
    return row


def _worksheet(book: Any) -> Any:
    for ws in book.worksheets:
        if _key(ws.title) == _key(SHEET):
            return ws
    return book.worksheets[0]


def parse(data: bytes, max_rows: int) -> Sheet:
    """Every data row of the workbook; 422 when the file is not a workbook, has no name column or too many rows."""
    book = rate_sheet._open(data)
    try:
        ws = _worksheet(book)
        sheet = Sheet()
        lines = ws.iter_rows(min_row=1, max_row=2 * max_rows + 1, max_col=MAX_COLUMNS, values_only=True)
        header = next(lines, None)
        if header is None:
            raise Invalid("supplier_list_empty", "the sheet is empty")
        columns = _header_map(header, sheet)
        for number, raw in enumerate(lines, start=2):
            if skip_row(raw):
                sheet.skipped += 1
                continue
            if len(sheet.rows) >= max_rows:
                raise Invalid("supplier_list_too_many_rows", f"a DMC list holds at most {max_rows} rows; split it")
            sheet.rows.append(_row(number, raw, columns))
        return sheet
    finally:
        book.close()


def template() -> bytes:
    """The blank DMC list: the header row and one EXAMPLE row (skipped on import)."""
    book = Workbook()
    ws = book.active
    ws.title = SHEET
    ws.append(list(TEMPLATE_HEADERS))
    ws.append(list(EXAMPLE_ROW))
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()
