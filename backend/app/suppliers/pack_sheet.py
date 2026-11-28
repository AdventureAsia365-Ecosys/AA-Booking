"""The supplier pack workbook (AA-1187 step 2): one file per supplier, read without the database.

Sheets (row 1 holds the labels or headers, matched by name, case and spaces ignored; other sheets are ignored and
reported, the ``Read me`` and ``Lists`` sheets of the template silently):

- ``Supplier`` (label / value): Supplier code (an existing ``SUP-`` code: the pack adds to that supplier), Company
  name and Categories (``,`` between them) required, Country (ISO-2 or name), Place (a CIS place name or id), Website,
  Address, Region, Postal code, Contact name / title / email / phone, Legal entity, Tax code, Payment basis, Deposit %,
  Payment due days, Payment method, Payment note (the supplier's payment terms, bk-067 codes), Internal notes.
- ``Hotels & room types`` (one row per room type; the hotel facts once per Hotel code, or the same on every row):
  Hotel code (required: the supplier's own code for the hotel, the DMC link code the Rates sheet names), AA hotel code
  (an existing ``HTL-`` hotel: link it instead of creating one), Hotel name, Place, Country, Star rating, Hotel style,
  Address, Latitude, Longitude, Check-in, Check-out, Preferred (yes / no), Not a duplicate because (a reason, when a
  similar hotel is near), Room type, Max occupancy, Bed types, Supplier room name (the supplier's alias).
- ``Services``: Service code (required: an existing ``SVC-`` code, or the pack's own reference the Rates sheet names),
  Type, Title, Unit (required for a new service), Place, Country, Max group size, Duration minutes, Inclusions (``;``
  between them), Notes.
- ``Rates``: the rate sheet's rows on one sheet (:func:`app.supply.rate_sheet._rows` reads them): a row names a Hotel
  code + Room type, or a Service code, never both; Season, Valid from, Valid to, Meal plan (hotels), Pax min, Pax max,
  Net (or Published + Commission %), Pax type, Age min, Age max (services), Currency, Notes.
- ``Terms`` (label / value): the rate sheet's contract block (:func:`app.supply.rate_sheet._contract`: Title,
  Reference, Valid from, Valid to, Currency, Payment terms, Cancellation policy) and the structured terms
  (:func:`app.supply.contract_terms.parse`): Cancellation tiers (``60:0, 30:25, 0:100`` = days before : fee %),
  Deposit %, Deposit due days, Balance due days before, Credit days after, Child %. Empty with no rates = no contract.

Upload safety: the rate sheet's size limits and open (:func:`app.supply.rate_sheet._open`: read-only, values only, so
no formula ever runs, no macro); every text cell is cleaned (:func:`app.supply.rate_sheet_cells.clean_cell`: control
and invisible characters dropped, a leading ``=`` refused); example rows are skipped and listed
(:func:`app.supply.rate_sheet_cells.skip_row`); any label or header about bank details (IBAN, SWIFT, account number,
...) is refused: bank details are entered on the supplier's Bank tab only (AA-1158, maker-checker). Rows count
against the pricing policy ``rate_sheet_max_rows`` (all sheets together; 422 ``supplier_pack_too_many_rows``). A sheet
is read inside fixed bounds whatever dimension the file claims (:func:`_bounds`: twice its known columns, twice the
policy's rows with blank rows included), so a tiny file with one far-away cell cannot make the reader pad billions of
empty cells.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, time
from decimal import Decimal, InvalidOperation
from typing import Any

from app.errors import Invalid
from app.supply import activity_import, rate_sheet, records
from app.supply.rate_sheet_cells import (
    Budget,
    Problem,
    _int,
    _key,
    _text,
    clean_cell,
    is_example_row,
    skip_row,
)

SUPPLIER = "Supplier"
HOTELS = "Hotels & room types"
SERVICES = "Services"
RATES = "Rates"
TERMS = "Terms"
README = "Read me"
LISTS = "Lists"
QUIET = (README, LISTS)  # template sheets the parser passes over without reporting them

SUPPLIER_FIELDS = {
    "Supplier code": "code",
    "Company name": "company_name",
    "Categories": "categories",
    "Country": "country",
    "Place": "place",
    "Website": "website",
    "Address": "address",
    "Region": "region",
    "Postal code": "postal_code",
    "Contact name": "contact_name",
    "Contact title": "contact_title",
    "Contact email": "contact_email",
    "Contact phone": "contact_phone",
    "Legal entity": "legal_entity",
    "Tax code": "tax_code",
    "Payment basis": "terms_basis",
    "Deposit %": "terms_deposit",
    "Payment due days": "terms_due_days",
    "Payment method": "terms_method",
    "Payment note": "terms_note",
    "Internal notes": "internal_notes",
}
TERMS_FIELDS = {
    "Cancellation tiers": "cancellation_tiers",
    "Deposit %": "deposit_pct",
    "Deposit due days": "deposit_due_days",
    "Balance due days before": "balance_due_days_before",
    "Credit days after": "credit_days_after",
    "Child %": "child_pct",
}
CONTRACT_LABELS = {
    "Title": "title",
    "Reference": "reference",
    "Valid from": "valid_from",
    "Valid to": "valid_to",
    "Currency": "currency",
    "Payment terms": "payment_terms",
    "Cancellation policy": "cancellation_policy",
}
HOTEL_COLUMNS = (
    "Hotel code",
    "AA hotel code",
    "Hotel name",
    "Place",
    "Country",
    "Star rating",
    "Hotel style",
    "Address",
    "Latitude",
    "Longitude",
    "Check-in",
    "Check-out",
    "Preferred",
    "Not a duplicate because",
    "Room type",
    "Max occupancy",
    "Bed types",
    "Supplier room name",
)
ROOM_COLUMNS = ("Room type", "Max occupancy", "Bed types", "Supplier room name")
SERVICE_COLUMNS = (
    "Service code",
    "Type",
    "Title",
    "Unit",
    "Place",
    "Country",
    "Max group size",
    "Duration minutes",
    "Inclusions",
    "Notes",
)
RATE_COLUMNS = (
    "Hotel code",
    "Room type",
    "Service code",
    "Season",
    "Valid from",
    "Valid to",
    "Meal plan",
    "Pax min",
    "Pax max",
    "Net",
    "Published",
    "Commission %",
    "Pax type",
    "Age min",
    "Age max",
    "Currency",
    "Notes",
)
TABLE_COLUMNS = {HOTELS: HOTEL_COLUMNS, SERVICES: SERVICE_COLUMNS, RATES: RATE_COLUMNS}  # the header sheets
HOTEL_ONLY = ("Meal plan",)
SERVICE_ONLY = ("Pax type", "Age min", "Age max")
TYPE_ALIASES = {"transport": "transfer"}  # the rate sheet's sheet name for transfers
YES = {"yes", "y", "true", "1", "x"}
NO = {"no", "n", "false", "0"}
BANK_LABEL = re.compile(
    r"\b(iban|swift|bic|bank|routing|sort\s*code|beneficiary|account\s*(number|no\.?|#|holder|name))\b", re.IGNORECASE
)
LIST_SEP = re.compile(r"[,;]")
TIER = re.compile(r"^\s*(\d+)\s*[:=]\s*(\d+(?:\.\d{1,2})?)\s*%?\s*$")


@dataclass
class Room:
    row: int
    name: str
    values: dict[str, Any]
    alias: str | None


@dataclass
class Hotel:
    code: str
    row: int
    aa_code: str | None
    name: str | None
    place: str | None
    country: str | None
    facts: dict[str, Any]
    preferred: bool | None
    reason: str | None
    rooms: list[Room] = field(default_factory=list)


@dataclass
class Service:
    row: int
    ref: str
    place: str | None
    country: str | None
    values: dict[str, Any]


@dataclass
class Pack:
    supplier: dict[str, Any] = field(default_factory=dict)
    supplier_rows: dict[str, int] = field(default_factory=dict)  # key -> row, for the problems of the DB phase
    hotels: list[Hotel] = field(default_factory=list)
    services: list[Service] = field(default_factory=list)
    rates: list[rate_sheet.RateRow] = field(default_factory=list)
    contract: dict[str, Any] = field(default_factory=dict)
    contract_rows: dict[str, int] = field(default_factory=dict)
    terms: dict[str, Any] | None = None
    problems: list[Problem] = field(default_factory=list)
    ignored_sheets: list[str] = field(default_factory=list)
    examples: list[dict[str, Any]] = field(default_factory=list)


class View:
    """A sheet read once, cleaned (:func:`clean_cell`), with example rows blanked: the ``iter_rows`` the rate-sheet
    readers call (row numbers stay those of the workbook)."""

    def __init__(self, rows: list[tuple[Any, ...]]) -> None:
        self.rows = rows

    def iter_rows(self, min_row: int = 1, max_col: int | None = None, values_only: bool = True) -> Any:
        for row in self.rows[min_row - 1 :]:
            yield row[:max_col] if max_col else row

    def keep(self, wanted: Any) -> View:
        """The header and the rows ``wanted(row)`` keeps; every other row blank (so it is skipped, numbers kept)."""
        return View([self.rows[0], *(r if wanted(r) else () for r in self.rows[1:])] if self.rows else [])


# ── Cells ─────────────────────────────────────────────────────────────────────


def _bounds(sheet: str, max_rows: int | None) -> tuple[int, int | None]:
    """How much of a sheet is read: ``(columns, rows)``. A sheet's stored dimension is the file's word (one cell at
    XFD1048576 makes openpyxl pad every row, blank ones included, to 16384 cells), so it is ignored and the read stops
    at twice the known columns (as many extra, ignored columns as known ones; 2 on a label / value sheet) and at twice
    the pricing policy ``rate_sheet_max_rows`` plus the header (as many blank rows as counted rows; None = no row cap,
    a parse outside an import). Derived from the sheet's own columns and the policy value, no separate limit."""
    columns = 2 * len(TABLE_COLUMNS[sheet]) if sheet in TABLE_COLUMNS else 2
    return columns, None if max_rows is None else 2 * max_rows + 1


def _read(ws: Any, sheet: str, pack: Pack, *, table: bool, max_rows: int | None = None) -> View:
    """Every row of a worksheet inside :func:`_bounds`, cleaned; a text starting with ``=`` is a problem (the cell then
    reads empty). More rows than the bound (blank ones included): 422 ``supplier_pack_too_many_rows``."""
    columns, cap = _bounds(sheet, max_rows)
    rows: list[tuple[Any, ...]] = []
    # The file's dimension is ignored (it would pad trailing blank rows up to its claim); no max_row either (openpyxl
    # drops a row past it silently): the loop counts the rows, the blank ones between data rows included, and refuses.
    ws.reset_dimensions()
    for n, raw in enumerate(ws.iter_rows(max_col=columns, values_only=True), start=1):
        if cap is not None and n > cap:
            raise Invalid(
                "supplier_pack_too_many_rows",
                f"the {sheet} sheet has more than {cap} rows, blank ones included (Pricing > Policy: rate sheet max "
                "rows); delete the empty rows under the data",
            )
        cells: list[Any] = []
        for i, value in enumerate(raw or ()):
            try:
                cells.append(clean_cell(value))
            except ValueError as exc:
                label = _label_of(rows[0] if rows and table else raw, i if table else 0)
                pack.problems.append(Problem(sheet, n, label, "formula_text", str(exc)))
                cells.append(None)
        if table and n > 1 and is_example_row(tuple(cells)):
            pack.examples.append({"sheet": sheet, "row": n})
            cells = []
        rows.append(tuple(cells))
    return View(rows)


def _label_of(row: tuple[Any, ...] | None, i: int) -> str | None:
    return _text(row[i]) if row and i < len(row) and row[i] is not None else None


def _bank(labels: list[tuple[int | None, Any]], sheet: str, pack: Pack) -> None:
    for row, label in labels:
        text = _text(label)
        if text and BANK_LABEL.search(text):
            why = "bank details are never imported from a file: enter them on the supplier's Bank tab"
            pack.problems.append(Problem(sheet, row, text, "bank_detail_refused", why))


def _yes_no(value: Any) -> bool | None:
    text = (_text(value) or "").lower()
    if not text:
        return None
    if text in YES or text in NO:
        return text in YES
    raise ValueError("yes or no is expected")


def _decimal(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        number = Decimal(str(value).strip())
    except InvalidOperation:
        raise ValueError("a number is expected") from None
    if not number.is_finite():
        raise ValueError("a number is expected")
    return number


def _whole(value: Any, low: int, high: int) -> int | None:
    number = _decimal(value)
    if number is None:
        return None
    if number != number.to_integral_value() or not low <= number <= high:
        raise ValueError(f"a whole number from {low} to {high} is expected")
    return int(number)


def _time(value: Any) -> time | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.time()
    if isinstance(value, time):
        return value
    text = str(value).strip()
    for fmt in ("%H:%M", "%H:%M:%S", "%I:%M %p", "%I %p"):
        try:
            return datetime.strptime(text.upper(), fmt).time()  # noqa: DTZ007 — a time of day, no zone
        except ValueError:
            continue
    raise ValueError("a time of day is expected (14:00)")


def _items(value: Any) -> list[str]:
    return [t.strip() for t in LIST_SEP.split(_text(value) or "") if t.strip()]


def _upper(value: Any) -> str | None:
    text = _text(value)
    return text.upper() if text else None


def _take(pack: Pack, sheet: str, row: int, label: str, conv: Any, value: Any) -> Any:
    try:
        return conv(value)
    except ValueError as exc:
        pack.problems.append(Problem(sheet, row, label, "invalid_value", str(exc)))
        return None


# ── Label / value sheets ──────────────────────────────────────────────────────


def _pairs(view: View, sheet: str, known: dict[str, str], pack: Pack) -> dict[str, tuple[int, Any]]:
    """``{key: (row, value)}`` of a label / value sheet; an unknown or bank label is a problem."""
    lookup = {_key(label): key for label, key in known.items()}
    out: dict[str, tuple[int, Any]] = {}
    for n, row in enumerate(view.rows, start=1):
        label = _text(row[0]) if row else None
        if label is None:
            continue
        _bank([(n, label)], sheet, pack)
        key = lookup.get(_key(label))
        if key is None:
            if not BANK_LABEL.search(label):
                why = f"'{label}' is not a field of the {sheet} sheet (see the Read me sheet)"
                pack.problems.append(Problem(sheet, n, label, "unknown_field", why))
            continue
        out[key] = (n, row[1] if len(row) > 1 else None)
    return out


SUPPLIER_CONVERT = {
    "code": _upper,
    "country": _text,
    "categories": lambda v: [c.lower() for c in _items(v)],
    "terms_deposit": _decimal,
    "terms_due_days": lambda v: _whole(v, 0, 365),
}


def _supplier(view: View, pack: Pack) -> None:
    found = _pairs(view, SUPPLIER, SUPPLIER_FIELDS, pack)
    labels = {key: label for label, key in SUPPLIER_FIELDS.items()}
    for key, (row, raw) in found.items():
        pack.supplier_rows[key] = row
        pack.supplier[key] = _take(pack, SUPPLIER, row, labels[key], SUPPLIER_CONVERT.get(key, _text), raw)
    for key in ("company_name", "categories"):
        if not pack.supplier.get(key):
            pack.problems.append(
                Problem(SUPPLIER, pack.supplier_rows.get(key), labels[key], "required", f"{labels[key]} is required")
            )
    unknown = sorted(set(pack.supplier.get("categories") or []) - set(records_categories()))
    if unknown:
        why = f"unknown category {', '.join(unknown)}; use {', '.join(records_categories())}"
        pack.problems.append(
            Problem(SUPPLIER, pack.supplier_rows.get("categories"), "Categories", "unknown_category", why)
        )


def records_categories() -> tuple[str, ...]:
    from app.suppliers import service as suppliers  # noqa: PLC0415 — service imports this package's activation module

    return suppliers.CATEGORIES


def _tiers(value: Any) -> list[dict[str, Any]] | None:
    text = _text(value)
    if not text:
        return None
    tiers = []
    for part in LIST_SEP.split(text):
        if not part.strip():
            continue
        match = TIER.match(part)
        if match is None:
            raise ValueError("write tiers as days before : fee %, e.g. 60:0, 30:25, 0:100")
        tiers.append({"min_days": int(match.group(1)), "fee_pct": match.group(2)})
    return tiers


TERMS_CONVERT = {
    "cancellation_tiers": _tiers,
    "deposit_pct": _decimal,
    "child_pct": _decimal,
    "deposit_due_days": lambda v: _whole(v, 0, 365),
    "balance_due_days_before": lambda v: _whole(v, 0, 365),
    "credit_days_after": lambda v: _whole(v, 0, 365),
}


def _terms(view: View, pack: Pack, has_rates: bool) -> None:
    """The contract block (the rate sheet's reader) and the structured terms; nothing when empty and no rate."""
    found = _pairs(view, TERMS, {**CONTRACT_LABELS, **TERMS_FIELDS}, pack)
    if not has_rates and all(_text(v) is None for _, v in found.values()):
        return
    before = len(pack.problems)
    pack.contract = rate_sheet._contract(view, pack.problems)
    for p in pack.problems[before:]:
        p.sheet = TERMS
    pack.contract_rows = {k: row for k, (row, _) in found.items() if k in CONTRACT_LABELS.values()}
    labels = {key: label for label, key in TERMS_FIELDS.items()}
    terms: dict[str, Any] = {}
    for key, conv in TERMS_CONVERT.items():
        if key in found:
            row, raw = found[key]
            value = _take(pack, TERMS, row, labels[key], conv, raw)
            if value is not None:
                terms[key] = value
    pack.terms = terms
    _check_terms(pack, found, labels)


def _check_terms(pack: Pack, found: dict[str, tuple[int, Any]], labels: dict[str, str]) -> None:
    from app.supply import contract_terms  # noqa: PLC0415 — contract_terms imports app.suppliers.service

    try:
        contract_terms.parse(pack.terms or {})
    except Invalid as exc:
        key = exc.code.removeprefix("invalid_")
        label = labels.get(key)
        pack.problems.append(Problem(TERMS, found.get(key, (None,))[0], label, exc.code, exc.message))


# ── Tables ────────────────────────────────────────────────────────────────────


def _table(
    view: View, sheet: str, columns: tuple[str, ...], required: tuple[str, ...], pack: Pack, budget: Budget
) -> list[tuple[int, dict[str, Any]]]:
    """``(row, {column: value})`` of a header sheet; a missing required column or a bank header is a problem."""
    if not view.rows:
        return []
    header = view.rows[0]
    _bank([(1, h) for h in header], sheet, pack)
    index = {_key(h): i for i, h in enumerate(header) if h is not None}
    missing = [c for c in required if _key(c) not in index]
    if missing:
        pack.problems.append(
            Problem(sheet, 1, ", ".join(missing), "missing_column", f"missing column(s): {', '.join(missing)}")
        )
        return []
    out = []
    for n, row in enumerate(view.rows[1:], start=2):
        if skip_row(row):
            continue
        budget.take()
        cells = {c: row[index[_key(c)]] if _key(c) in index and index[_key(c)] < len(row) else None for c in columns}
        out.append((n, cells))
    return out


HOTEL_CONVERT: dict[str, tuple[str, Any]] = {
    "Star rating": ("star_rating", lambda v: _whole(v, 1, 5)),
    "Hotel style": ("hotel_style", _text),
    "Address": ("address", _text),
    "Latitude": ("latitude", _decimal),
    "Longitude": ("longitude", _decimal),
    "Check-in": ("check_in_time", _time),
    "Check-out": ("check_out_time", _time),
}


def _hotel_of(n: int, cells: dict[str, Any], pack: Pack) -> Hotel:
    facts = {}
    for label, (key, conv) in HOTEL_CONVERT.items():
        value = _take(pack, HOTELS, n, label, conv, cells[label])
        if value is not None:
            facts[key] = value
    return Hotel(
        code=_upper(cells["Hotel code"]) or "",
        row=n,
        aa_code=_upper(cells["AA hotel code"]),
        name=_text(cells["Hotel name"]),
        place=_text(cells["Place"]),
        country=_text(cells["Country"]),
        facts=facts,
        preferred=_take(pack, HOTELS, n, "Preferred", _yes_no, cells["Preferred"]),
        reason=_text(cells["Not a duplicate because"]),
    )


def _same(first: Hotel, other: Hotel, n: int, pack: Pack) -> None:
    """A later row of the same Hotel code may repeat the hotel facts, never contradict them."""
    pairs = [
        ("AA hotel code", first.aa_code, other.aa_code),
        ("Hotel name", first.name, other.name),
        ("Place", first.place, other.place),
        ("Country", first.country, other.country),
        ("Preferred", first.preferred, other.preferred),
        *((label, first.facts.get(key), other.facts.get(key)) for label, (key, _) in HOTEL_CONVERT.items()),
    ]
    for label, a, b in pairs:
        if b is not None and a != b:
            why = (
                f"hotel {first.code} says {a!r} on row {first.row}; give the hotel facts once, or the same on every row"
            )
            pack.problems.append(Problem(HOTELS, n, label, "conflicting_hotel", why))


def _room(n: int, cells: dict[str, Any], hotel: Hotel, pack: Pack) -> None:
    name = _text(cells["Room type"])
    if name is None:
        if any(_text(cells[c]) for c in ROOM_COLUMNS[1:]):
            pack.problems.append(Problem(HOTELS, n, "Room type", "required", "a room type row names the room type"))
        return
    if any(_key(r.name) == _key(name) for r in hotel.rooms):
        pack.problems.append(
            Problem(HOTELS, n, "Room type", "duplicate_room_type", f"{name} is listed twice for hotel {hotel.code}")
        )
        return
    values: dict[str, Any] = {"name": name}
    occupancy = _take(pack, HOTELS, n, "Max occupancy", lambda v: _whole(v, 1, 20), cells["Max occupancy"])
    if occupancy is not None:
        values["max_occupancy"] = occupancy
    beds = _items(cells["Bed types"])
    if beds:
        values["bed_types"] = beds
    hotel.rooms.append(Room(n, name, values, _text(cells["Supplier room name"])))


def _hotels(view: View, pack: Pack, budget: Budget) -> None:
    by_code: dict[str, Hotel] = {}
    for n, cells in _table(view, HOTELS, HOTEL_COLUMNS, ("Hotel code", "Hotel name"), pack, budget):
        candidate = _hotel_of(n, cells, pack)
        if not candidate.code:
            pack.problems.append(
                Problem(
                    HOTELS, n, "Hotel code", "required", "Hotel code is required (the supplier's code for the hotel)"
                )
            )
            continue
        hotel = by_code.get(candidate.code)
        if hotel is None:
            if not candidate.name and not candidate.aa_code:
                pack.problems.append(
                    Problem(HOTELS, n, "Hotel name", "required", "a new hotel needs a name (or give its AA hotel code)")
                )
            hotel = by_code[candidate.code] = candidate
            pack.hotels.append(hotel)
        else:
            _same(hotel, candidate, n, pack)
        _room(n, cells, hotel, pack)


SERVICE_CONVERT: dict[str, tuple[str, Any]] = {
    "Max group size": ("max_group_size", _int),
    "Duration minutes": ("duration_minutes", activity_import._minutes),
    "Notes": ("internal_notes", _text),
}


def _service_codes(n: int, cells: dict[str, Any], new: bool, pack: Pack) -> dict[str, Any]:
    """Type, Unit and Title of a Services row (required for a new service; an existing SVC- code may leave them out)."""
    values: dict[str, Any] = {}
    kind = (_text(cells["Type"]) or "").lower()
    kind = TYPE_ALIASES.get(kind, kind)
    unit = (_text(cells["Unit"]) or "").lower()
    title = _text(cells["Title"])
    for label, key, value, allowed in (
        ("Type", "service_type", kind, records.SERVICE_TYPES),
        ("Unit", "unit", unit, records.SERVICE_UNITS),
        ("Title", "title", title, None),
    ):
        if value and allowed and value not in allowed:
            pack.problems.append(Problem(SERVICES, n, label, "invalid_value", f"one of {', '.join(allowed)}"))
        elif value:
            values[key] = value
        elif new:
            pack.problems.append(Problem(SERVICES, n, label, "required", f"{label} is required for a new service"))
    return values


def _service_of(n: int, cells: dict[str, Any], pack: Pack) -> Service | None:
    ref = _upper(cells["Service code"])
    if not ref:
        pack.problems.append(
            Problem(
                SERVICES,
                n,
                "Service code",
                "required",
                "Service code is required (SVC- code or the pack's own reference)",
            )
        )
        return None
    new = not re.fullmatch(r"SVC-\d+", ref)
    values = _service_codes(n, cells, new, pack)
    for label, (key, conv) in SERVICE_CONVERT.items():
        value = _take(pack, SERVICES, n, label, conv, cells[label])
        if value is not None:
            values[key] = value
    inclusions = activity_import._items(cells["Inclusions"])
    if inclusions:
        values["inclusions"] = inclusions
    return Service(n, ref, _text(cells["Place"]), _text(cells["Country"]), values)


def _services(view: View, pack: Pack, budget: Budget) -> None:
    seen: dict[str, int] = {}
    for n, cells in _table(view, SERVICES, SERVICE_COLUMNS, ("Service code",), pack, budget):
        service = _service_of(n, cells, pack)
        if service is None:
            continue
        if service.ref in seen:
            why = f"{service.ref} is already on row {seen[service.ref]}"
            pack.problems.append(Problem(SERVICES, n, "Service code", "duplicate_service", why))
            continue
        seen[service.ref] = n
        pack.services.append(service)


def _rates(view: View, pack: Pack, budget: Budget) -> None:
    """The Rates sheet through the rate sheet's own row reader: hotel rows once as its Hotel sheet, service rows once as
    a service sheet (the other rows blank, row numbers kept); a row naming both or neither is a problem."""
    if not view.rows:
        return
    header = view.rows[0]
    _bank([(1, h) for h in header], RATES, pack)
    index = {_key(h): i for i, h in enumerate(header) if h is not None}

    def cell(row: tuple[Any, ...], name: str) -> Any:
        i = index.get(_key(name))
        return row[i] if i is not None and i < len(row) else None

    def hotel(row: tuple[Any, ...]) -> bool:
        return _text(cell(row, "Hotel code")) is not None

    def service(row: tuple[Any, ...]) -> bool:
        return not hotel(row) and _text(cell(row, "Service code")) is not None

    for n, row in enumerate(view.rows[1:], start=2):
        if skip_row(row):
            continue
        _rate_shape(n, row, cell, hotel(row), service(row), pack)
    before = len(pack.problems)
    rows = rate_sheet._rows(view.keep(hotel), rate_sheet.HOTEL_SHEET, pack.problems, budget)
    rows += rate_sheet._rows(view.keep(service), RATES, pack.problems, budget)
    seen: set[tuple[Any, ...]] = set()
    kept = pack.problems[:before]
    for p in pack.problems[before:]:  # both passes report a missing column once each: keep one
        p.sheet = RATES
        if (p.row, p.column, p.code) not in seen:
            seen.add((p.row, p.column, p.code))
            kept.append(p)
    pack.problems[:] = kept
    for r in rows:
        r.sheet = RATES
    pack.rates = sorted(rows, key=lambda r: r.row)


def _rate_shape(n: int, row: tuple[Any, ...], cell: Any, is_hotel: bool, is_service: bool, pack: Pack) -> None:
    if is_hotel and _text(cell(row, "Service code")):
        why = "a rate names a hotel (Hotel code + Room type) or a service (Service code), not both"
        pack.problems.append(Problem(RATES, n, "Service code", "rate_target", why))
    elif not is_hotel and not is_service:
        why = "a rate names a Hotel code and Room type, or a Service code"
        pack.problems.append(Problem(RATES, n, "Hotel code", "rate_target", why))
    wrong = SERVICE_ONLY if is_hotel else HOTEL_ONLY if is_service else ()
    for label in wrong:
        if _text(cell(row, label)):
            what = "a room" if is_hotel else "a service"
            pack.problems.append(
                Problem(RATES, n, label, "not_for_this_rate", f"{label} does not apply to {what} rate")
            )


# ── The workbook ──────────────────────────────────────────────────────────────


def parse(data: bytes, max_rows: int | None = None) -> Pack:
    """Read the workbook; shape problems are collected (never raised), except a file that is not a workbook (422) or
    one with more rows than ``max_rows`` (422 ``supplier_pack_too_many_rows``)."""
    wb = rate_sheet._open(data)
    pack = Pack()
    budget = Budget(max_rows)
    views: dict[str, View] = {}
    try:
        names = {_key(n): n for n in wb.sheetnames}
        for want in (SUPPLIER, HOTELS, SERVICES, RATES, TERMS):
            if (name := names.pop(_key(want), None)) is not None:
                views[want] = _read(wb[name], want, pack, table=want not in (SUPPLIER, TERMS), max_rows=max_rows)
        pack.ignored_sheets = [n for k, n in names.items() if k not in {_key(q) for q in QUIET}]
    finally:
        wb.close()
    if SUPPLIER not in views:
        pack.problems.append(Problem(SUPPLIER, None, None, "missing_sheet", "the Supplier sheet is missing"))
    try:
        _supplier(views.get(SUPPLIER, View([])), pack)
        _hotels(views.get(HOTELS, View([])), pack, budget)
        _services(views.get(SERVICES, View([])), pack, budget)
        _rates(views.get(RATES, View([])), pack, budget)
    except Invalid as exc:
        if exc.code != "rate_sheet_too_many_rows":
            raise
        raise Invalid(
            "supplier_pack_too_many_rows",
            f"a supplier pack has at most {max_rows} rows over all its sheets (Pricing > Policy: rate sheet max rows)",
        ) from None
    _terms(views.get(TERMS, View([])), pack, bool(pack.rates))
    if pack.rates and not pack.contract:
        pack.problems.append(Problem(TERMS, None, "Title", "required", "rates need the contract on the Terms sheet"))
    return pack
