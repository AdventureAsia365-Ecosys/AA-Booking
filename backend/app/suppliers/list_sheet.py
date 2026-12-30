"""The DMC list workbook (AA-1430): many suppliers, one row each, read without the database.

Sheet: ``DMC list`` (or the first sheet). Row 1 holds the headers, matched by name (case and spaces ignored; unknown
headers are reported and ignored); empty rows and rows whose first filled cell starts with EXAMPLE are skipped.

Template version (tech lead 18/12): the template carries a hidden sheet ``Template`` (A1 ``AA DMC list``, B1 the
version). Version 3 (AA-1489) added the address and payment columns; every column but the required ones is optional, so
a version 2 file still loads. A file without a marker, of another version, or without a required column (Company name,
Country) is refused before any row is read (422 ``supplier_list_template``, the missing columns and the version named):
the person downloads the current template and copies the rows into it.

Bank details are never imported (tech lead 18/12): a column whose header reads like a bank account or a payment
instruction (bank, IBAN, SWIFT, account number, beneficiary, ...) is never read; a row with a value in one gets a note
to enter it on the supplier's bank-detail approval screen (the pending / approval / 24 h lock flow stays the only
way). A cell that holds bank details (:func:`app.suppliers.list_cells.bank_details`) is dropped the same way: never
stored, diffed, audited or reported; the row's note names the column.

Columns: Supplier code (an existing ``SUP-`` code: the row adds to that supplier), Company name (required), Country
(ISO-2 or name: the supplier's own country; required), Countries served (``,`` ``;`` or ``/`` between them),
Categories (a new supplier needs one: a blank cell is reported, never filled), Source and Stage (a code or its English
label, Suppliers > Profile choices), Source note, Specialties, Website (``https://`` is added to a clean host, a
remark goes to the notes, no address = invalid), Contact name / title / email / phone (an e-mail address and a phone
number, else the row is invalid), Second channel, Address, Place, Region, Postal code, Deposit and Balance (a
percentage or words), Payment basis and Payment method (a code or its English label, Suppliers > Profile choices),
Payment note (Place and the payment columns are kept as labelled lines in the notes, :mod:`app.suppliers.list_cells`),
Document link, Tax code and Legal entity (the tax code is the first duplicate key), Notes, Replaces (the codes or
exact names of the old suppliers this row replaces, ``;`` between them: they are hidden and mapped to it). A cell
longer than the supplier form allows is a row problem.

Hidden sheet ``Supplier code series`` (AA-1489, :mod:`app.suppliers.code_series`): the numbering the file's supplier
codes belong to; a file without it was made before bk-115. The Replaces codes of another series are refused.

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
from app.suppliers import code_series, list_cells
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
    "address": "address",
    "place": "place",
    "region": "region",
    "postal code": "postal_code",
    "deposit": "deposit",
    "balance": "balance",
    "payment basis": "terms_basis",
    "payment method": "terms_method",
    "payment note": "terms_note",
    "document link": "document_url",
    "notes": "internal_notes",
    "replaces": "replaces",
    "tax code": "tax_code",
    "legal entity": "legal_entity",
}
REQUIRED = {"company_name": "Company name", "country": "Country"}  # column -> its header in the template
TEMPLATE_HEADERS = (
    "Supplier code", "Company name", "Country", "Countries served", "Categories", "Source", "Source note", "Stage",
    "Specialties", "Website", "Contact name", "Contact title", "Contact email", "Contact phone", "Second channel",
    "Address", "Place", "Region", "Postal code", "Document link", "Tax code", "Legal entity", "Deposit", "Balance",
    "Payment basis", "Payment method", "Payment note", "Notes", "Replaces",
)  # fmt: skip
EXAMPLE_ROW = (
    "EXAMPLE", "Example Lantern Trails", "VN", "VN, LA, KH", "dmc", "trade_fair", "Example fair 2026", "to_contact",
    "cycling; family", "https://example.org", "An Example", "Sales manager", "sales@example.org", "+00 000 000",
    "Chat app: @example", "1 Example Street", "Example Town", "Example Province", "000000",
    "https://example.org/profile.pdf", "0000000000", "Example Lantern Trails Co., Ltd", "30%",
    "70%, 30 days before arrival", "deposit_balance", "bank_transfer", "Example note", "", "",
)  # fmt: skip
TEMPLATE_SHEET = "Template"
TEMPLATE_MARK = "AA DMC list"
TEMPLATE_VERSION = 3  # technical-constant: the template's format version (1 = the AA-1430 first pass, no marker)
READ_VERSIONS = (2, TEMPLATE_VERSION)  # technical-constant: version 3 only added optional columns (AA-1489)
# A header that reads like a bank account or a payment instruction: never read (tech lead 18/12).
BANK_HEADER = re.compile(
    r"\b(bank|iban|swift|bic|beneficiary|routing|sort code|account (number|no|name|holder)|payment instructions?)\b"
)
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PHONE = re.compile(r"^\+?[0-9 ().\-/]+$")
PHONE_DIGITS = (6, 20)  # technical-constant: the shape of a phone number (digits), not a policy
LABELS = {HEADERS[label.lower()]: label for label in TEMPLATE_HEADERS}  # column -> its header, to name a cell


def bank_note(cells: list[str]) -> str:
    """The row's note: which cells were left out, never what they held."""
    where = ", ".join(dict.fromkeys(cells))
    return f"Bank details ignored in {where}: enter them through the supplier bank-detail approval screen"


LIST_COLUMNS = ("countries_served", "categories", "specialties")
LIST_SEP = re.compile(r"[,;/]")
REPLACES_SEP = re.compile(r";")  # clean_cell folds line breaks into spaces
MAX_COLUMNS = 3 * len(HEADERS)  # technical-constant: read bound (three times the known columns)


@dataclass
class Row:
    number: int  # the sheet row (1 = headers)
    values: dict[str, Any]
    problems: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)  # what the reader changed in a cell
    bank_ignored: list[str] = field(default_factory=list)  # the headers of the cells left out for bank details


@dataclass
class Sheet:
    rows: list[Row] = field(default_factory=list)
    ignored_headers: list[str] = field(default_factory=list)
    bank_headers: list[str] = field(default_factory=list)
    skipped: int = 0
    code_series: str = code_series.FIRST  # AA-1489: which numbering the file's supplier codes belong to


def _items(value: Any, sep: re.Pattern[str]) -> list[str]:
    return [p.strip() for p in sep.split(str(value)) if p.strip()] if value is not None else []


def _cell(value: Any, row: Row, column: str) -> Any:
    try:
        value = clean_cell(value)
    except ValueError as exc:
        row.problems.append(f"{LABELS[column]}: {exc}")
        return None
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return None if value is None else str(value) if not isinstance(value, str) else value


def _header_map(header: tuple[Any, ...], sheet: Sheet) -> tuple[dict[int, str], dict[int, str]]:
    """The known columns by index, and the bank / payment columns (never read)."""
    columns: dict[int, str] = {}
    bank: dict[int, str] = {}
    for i, label in enumerate(header):
        if label is None or not str(label).strip():
            continue
        name = HEADERS.get(_key(label))
        if name is None and BANK_HEADER.search(_key(label)):
            bank[i] = str(label).strip()
            sheet.bank_headers.append(bank[i])
        elif name is None:
            sheet.ignored_headers.append(str(label).strip())
        elif name not in columns.values():
            columns[i] = name
    return columns, bank


def _check_lengths(row: Row) -> None:
    for name, limit in {**list_cells.MAX_LENGTH, **list_cells.LINE_LENGTH}.items():
        size = len(row.values.get(name) or "")
        if size > limit:
            row.problems.append(f"{LABELS[name]}: at most {limit} characters (this cell has {size})")


def _read_website(row: Row) -> None:
    """The address in the cell; a remark next to it goes to the notes (``website_remark``)."""
    cell = row.values.get("website")
    if not cell:
        return
    url, remark = list_cells.website(cell)
    if url is None:
        row.problems.append(f"Website: no web address can be read in '{cell[:80]}'")
        return
    row.values["website"] = url
    if remark:
        row.values["website_remark"] = remark
        row.notes.append(f"Website: read as {url}; the rest of the cell goes to the notes")


def _read_shares(row: Row) -> None:
    for name in ("deposit", "balance"):
        if row.values.get(name):
            try:
                row.values[name] = list_cells.share(row.values[name])
            except ValueError as exc:
                row.problems.append(f"{LABELS[name]}: {exc}")


def _check_shape(row: Row) -> None:
    for name, label in REQUIRED.items():
        if not row.values.get(name):
            row.problems.append(f"{label} is required")
    email = row.values.get("contact_email")
    if email and not EMAIL.match(email):
        row.problems.append(f"Contact email: {email} is not an e-mail address")
    phone = row.values.get("contact_phone")
    digits = sum(c.isdigit() for c in phone or "")
    if phone and (not PHONE.match(phone) or not PHONE_DIGITS[0] <= digits <= PHONE_DIGITS[1]):
        row.problems.append(f"Contact phone: {phone} is not a phone number")


def _row(number: int, raw: tuple[Any, ...], columns: dict[int, str], bank: dict[int, str]) -> Row:
    row = Row(number, {})
    for i, name in columns.items():
        value = _cell(raw[i] if i < len(raw) else None, row, name)
        if value is not None and list_cells.bank_details(name, value):
            row.bank_ignored.append(LABELS[name])  # dropped: never stored, diffed, audited or reported
        elif name in LIST_COLUMNS:
            row.values[name] = _items(value, LIST_SEP)
        elif name == "replaces":
            row.values[name] = _items(value, REPLACES_SEP)
        elif value is not None:
            row.values[name] = value
    row.bank_ignored += [h for i, h in bank.items() if i < len(raw) and raw[i] is not None and str(raw[i]).strip()]
    _read_website(row)
    _read_shares(row)
    _check_lengths(row)
    _check_shape(row)
    return row


def _worksheet(book: Any) -> Any:
    for ws in book.worksheets:
        if _key(ws.title) == _key(SHEET):
            return ws
    return book.worksheets[0]


def _version(book: Any) -> int | None:
    """The template version the file carries (None: no marker, a hand-made sheet or the first template)."""
    for ws in book.worksheets:
        if _key(ws.title) == _key(TEMPLATE_SHEET):
            mark = next(ws.iter_rows(min_row=1, max_row=1, max_col=2, values_only=True), (None, None))
            if len(mark) == 2 and _key(mark[0]) == _key(TEMPLATE_MARK):
                try:
                    return int(str(mark[1]).strip())
                except ValueError:
                    return None
    return None


def _code_series(book: Any) -> str:
    marks = [ws for ws in book.worksheets if _key(ws.title) == _key(code_series.SERIES_SHEET)]
    return code_series.read_mark(marks[0]) if marks else code_series.FIRST


def check_template(version: int | None, columns: dict[int, str]) -> None:
    """422 ``supplier_list_template`` before any row is read: a missing required column or another template version."""
    missing = [label for name, label in REQUIRED.items() if name not in columns.values()]
    problems = [f"missing column(s): {', '.join(missing)}"] if missing else []
    if version not in READ_VERSIONS:
        found = "no template version" if version is None else f"template version {version}"
        problems.append(f"the file has {found}, the current template is version {TEMPLATE_VERSION}")
    if problems:
        raise Invalid(
            "supplier_list_template",
            "; ".join(problems) + ": download the blank DMC list again and copy the rows into it",
        )


def parse(data: bytes, max_rows: int) -> Sheet:
    """Every data row of the workbook; 422 when the file is not a workbook, is not the current template (a required
    column missing, a version it cannot read) or has too many rows."""
    book = rate_sheet._open(data)
    try:
        ws = _worksheet(book)
        sheet = Sheet(code_series=_code_series(book))
        lines = ws.iter_rows(min_row=1, max_row=2 * max_rows + 1, max_col=MAX_COLUMNS, values_only=True)
        header = next(lines, None)
        if header is None:
            raise Invalid("supplier_list_empty", "the sheet is empty")
        columns, bank = _header_map(header, sheet)
        check_template(_version(book), columns)
        for number, raw in enumerate(lines, start=2):
            if skip_row(raw):
                sheet.skipped += 1
                continue
            if len(sheet.rows) >= max_rows:
                raise Invalid("supplier_list_too_many_rows", f"a DMC list holds at most {max_rows} rows; split it")
            sheet.rows.append(_row(number, raw, columns, bank))
        return sheet
    finally:
        book.close()


def template(series: str = code_series.FIRST) -> bytes:
    """The blank DMC list: the header row, one EXAMPLE row (skipped on import) and the hidden sheets with the version
    and the supplier code series (``series``: the database's)."""
    book = Workbook()
    ws = book.active
    ws.title = SHEET
    ws.append(list(TEMPLATE_HEADERS))
    ws.append(list(EXAMPLE_ROW))
    mark = book.create_sheet(TEMPLATE_SHEET)
    mark.append([TEMPLATE_MARK, TEMPLATE_VERSION])
    mark.sheet_state = "hidden"
    code_series.mark(book, series)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()
