"""The ``Package grid`` sheet of a DMC rate sheet (AA-1379; the S304 data-entry plan, option E, slice S1): one tour per
row instead of one rate per row, for the DMC package price per tour (:mod:`app.supply.rate_sheet_package`).

The per-DMC workbook comes prefilled from Price setup (:mod:`app.supply.package_grid`); this module reads the sheet
back and builds its header. No database here.

**Columns** (row 1, matched by name, any order): ``Tour key`` (required: the CIS tour key, as on Price setup; AA-1378:
99 % of the live tours have no SKU, so the grid keys on the tour key), ``SKU``, ``Tour name`` and ``Price source
today`` (read only, never imported), ``Valid from`` / ``Valid to`` (empty = the contract's), ``Season``, one **net
per person** column per group size (``Net 1 traveller``, ``Net 5-7 travellers``, ``Net 11+ travellers``: the pricing
policy ``price_pax_bands`` in force when the file was made; a column's group size is read from its header, so an older
file still imports), ``Single supplement``, ``Child net`` with ``Child age min`` / ``Child age max``, ``Notes``. The
currency is the Contract sheet's (one currency per contract).

**Row splitting**: a row with at least one price becomes one rate per filled cell on the tour's DMC package: an
``adult`` rate per group-size column (``pax_min`` / ``pax_max`` = the band, the net per person sharing a twin room), a
``single_supplement`` rate and a ``child`` rate (with its age band); the row's dates, season and notes go on each. A
row with no price (a prefilled tour the DMC does not sell) is skipped. Every problem names the grid row and the
column of the cell (:class:`app.supply.rate_sheet_cells.Problem`): a bad number, a single supplement or child net
without any adult net, ages without a child net, and the same tour on two rows for overlapping dates
(:func:`check_overlaps`, after the seasons are expanded).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from datetime import date
from typing import Any

from app.pricing import pax_bands
from app.supply.rate_sheet_cells import SINGLE_SUPPLEMENT, Budget, Problem, _age, _amount, _date, _key, _text, skip_row
from app.supply.rate_sheet_package import GRID_SHEET, KEY_COLUMN

SHEET = GRID_SHEET
INFO_COLUMNS = ("SKU", "Tour name", "Price source today")  # read only: shown to staff, never imported
LEAD_COLUMNS = (KEY_COLUMN, *INFO_COLUMNS, "Valid from", "Valid to", "Season")
SINGLE, CHILD, CHILD_MIN, CHILD_MAX, NOTES = "Single supplement", "Child net", "Child age min", "Child age max", "Notes"
TAIL_COLUMNS = (SINGLE, CHILD, CHILD_MIN, CHILD_MAX, NOTES)
MAX_COLUMNS = 60  # technical-constant: cells read per row whatever width the file claims (the grid has about 20)
# "Net 4 travellers", "Net 5-7 travellers", "Net 11+ travellers", "Net 1 traveller" (pax / people accepted too).
BAND_HEADER = re.compile(r"^net\s+(\d{1,3})\s*(?:(?:-|–|to)\s*(\d{1,3})|(\+))?\s+(?:travell?ers?|pax|people|persons?)$")
README = "Read me"
TOUR_LIST = "Tour list"
LISTS = "Lists"
TEMPLATE_SHEETS = frozenset({_key(README), _key(LISTS)})  # AA-1382: every rate sheet template's own help sheets
HELPER_SHEETS = TEMPLATE_SHEETS | {_key(TOUR_LIST)}  # the grid workbook's own help sheets

Band = pax_bands.Band
Make = Callable[..., Any]


def band_header(band: Band) -> str:
    """The column header of a group size: ``Net 1 traveller``, ``Net 2 travellers``, ``Net 5-7 travellers``, ``Net 11+
    travellers`` (an ASCII hyphen, easy to type)."""
    low, high = band
    if high is None:
        return f"Net {low}+ travellers"
    if high == low:
        return f"Net {low} traveller" if low == 1 else f"Net {low} travellers"
    return f"Net {low}-{high} travellers"


def header_band(text: Any) -> Band | None:
    """The group size of a ``Net …`` header, or None when the header is not a group-size column."""
    found = BAND_HEADER.match(_key(text))
    if found is None:
        return None
    low = int(found.group(1))
    if found.group(3):
        return low, None
    high = int(found.group(2)) if found.group(2) else low
    return low, high


def columns(bands: Sequence[Band]) -> tuple[str, ...]:
    """The grid's header row for the group sizes in force."""
    return (*LEAD_COLUMNS, *(band_header(b) for b in bands), *TAIL_COLUMNS)


def _band_columns(header: Sequence[Any], problems: list[Problem]) -> list[tuple[int, str, Band]]:
    """``(index, header, band)`` of each group-size column; overlapping group sizes are a problem (nothing read)."""
    found = [(i, str(h).strip(), b) for i, h in enumerate(header) if (b := header_band(h)) is not None]
    ordered = sorted(found, key=lambda f: f[2][0])
    for (_, _, (_, high)), (_, label, (low, _)) in zip(ordered, ordered[1:], strict=False):
        if high is None or low <= high:
            problems.append(Problem(SHEET, 1, label, "invalid_band_column", "two group-size columns overlap"))
            return []
    if not found:
        problems.append(
            Problem(SHEET, 1, "Net 1 traveller", "missing_column", "no group-size column (Net 1 traveller, …)")
        )
    return found


def read(ws: Any, problems: list[Problem], budget: Budget, make: Make) -> list[Any]:
    """The grid's rows as rate rows (``make`` = the importer's ``RateRow``; this module never imports it)."""
    rows = ws.iter_rows(values_only=True, max_col=MAX_COLUMNS)
    header = next(rows, None)
    if header is None:
        return []
    index = {_key(h): i for i, h in enumerate(header) if h is not None}
    if _key(KEY_COLUMN) not in index:
        problems.append(Problem(SHEET, 1, KEY_COLUMN, "missing_column", f"missing column(s): {KEY_COLUMN}"))
        return []
    bands = _band_columns(header, problems)
    if not bands:
        return []
    out: list[Any] = []
    for n, row in enumerate(rows, start=2):
        if skip_row(row):
            continue
        made = _row(_Cells(row, index), n, bands, problems, make)
        budget.take(max(1, len(made)))
        out += made
    return out


def read_record(record: dict[str, Any], problems: list[Problem], make: Make, n: int = 2) -> list[Any]:
    """AA-1381: one grid row given as ``{column header: value}`` (the one-tour package price form) read like a sheet
    row ``n``: the same rates and the same problems, each naming its column."""
    header = list(record)
    bands = _band_columns(header, problems)
    if not bands:
        return []
    return _row(_Cells(tuple(record.values()), {_key(h): i for i, h in enumerate(header)}), n, bands, problems, make)


class _Cells:
    """One grid row's cells by header (missing column or short row = None)."""

    def __init__(self, row: tuple[Any, ...], index: dict[str, int]) -> None:
        self.row, self.index = row, index

    def __getitem__(self, name: str) -> Any:
        i = self.index.get(_key(name))
        return self.row[i] if i is not None and i < len(self.row) else None

    def at(self, i: int) -> Any:
        return self.row[i] if i < len(self.row) else None


def _filled(value: Any) -> bool:
    return value is not None and str(value).strip() != ""


def _row(cells: _Cells, n: int, bands: list[tuple[int, str, Band]], problems: list[Problem], make: Make) -> list[Any]:
    """The rates of grid row ``n`` (none when it carries no price)."""
    prices = [(label, band, cells.at(i)) for i, label, band in bands if _filled(cells.at(i))]
    if not prices and not _filled(cells[SINGLE]) and not _filled(cells[CHILD]):
        return []  # a prefilled tour this DMC does not price
    key = (_text(cells[KEY_COLUMN]) or "").upper() or None
    if key is None:
        problems.append(Problem(SHEET, n, KEY_COLUMN, "required", f"{KEY_COLUMN} is required"))
    common = _common(cells, n, problems)

    def rate(column: str, values: dict[str, Any]) -> Any:
        return make(SHEET, n, service_code=key, values={**common, **values}, column=column)

    out = []
    for label, (low, high), raw in prices:
        if (net := _cell(_amount, raw, n, label, problems)) is not None:
            out.append(rate(label, {"net_amount": net, "pax_min": low, "pax_max": high}))
    if not out and not any(p.row == n and p.sheet == SHEET for p in problems):
        why = "a package needs the net per person for at least one group size"
        problems.append(Problem(SHEET, n, bands[0][1], "adult_net_required", why))
    if (single := _cell(_amount, cells[SINGLE], n, SINGLE, problems)) is not None:
        out.append(rate(SINGLE, {"net_amount": single, "pax_type": SINGLE_SUPPLEMENT}))
    out += _child(cells, n, problems, rate)
    return out if key is not None else []


def _child(cells: _Cells, n: int, problems: list[Problem], rate: Callable[[str, dict[str, Any]], Any]) -> list[Any]:
    net = _cell(_amount, cells[CHILD], n, CHILD, problems)
    age_min, age_max = _cell(_age, cells[CHILD_MIN], n, CHILD_MIN, problems), _cell(_age, cells[CHILD_MAX], n,
                                                                                     CHILD_MAX, problems)  # fmt: skip
    if net is None:
        if age_min is not None or age_max is not None:
            problems.append(Problem(SHEET, n, CHILD, "required", "child ages need a Child net"))
        return []
    if age_min is not None and age_max is not None and age_max < age_min:
        problems.append(Problem(SHEET, n, CHILD_MAX, "invalid_age_band", "Child age max is below Child age min"))
        return []
    return [rate(CHILD, {"net_amount": net, "pax_type": "child", "age_min": age_min, "age_max": age_max})]


def _cell(conv: Callable[[Any], Any], raw: Any, n: int, column: str, problems: list[Problem]) -> Any:
    try:
        return conv(raw)
    except ValueError as exc:
        problems.append(Problem(SHEET, n, column, "invalid_value", str(exc)))
        return None


def _common(cells: _Cells, n: int, problems: list[Problem]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for label, name, conv in (
        ("Valid from", "valid_from", _date),
        ("Valid to", "valid_to", _date),
        ("Season", "season", _text),
        (NOTES, "notes", _text),
    ):
        if (value := _cell(conv, cells[label], n, label, problems)) is not None:
            out[name] = value
    return out


def not_read(ignored: list[str], sheets: dict[str, str]) -> list[str]:
    """The sheets an import reports as not read: the templates' own help is left out (AA-1382: every rate sheet's
    ``Read me`` and ``Lists``; a grid workbook's ``Tour list`` too; ``sheets`` = the workbook's sheet names by key)."""
    helpers = HELPER_SHEETS if _key(SHEET) in sheets else TEMPLATE_SHEETS
    return [name for name in ignored if _key(name) not in helpers]


def check_overlaps(rows: Sequence[Any], contract: dict[str, Any], problems: list[Problem]) -> None:
    """The same tour on two grid rows whose dates overlap (an empty date = the contract's): a problem on the later row
    (call after the seasons are expanded, so a season row counts with its ranges)."""
    start, end = contract.get("valid_from") or date.min, contract.get("valid_to") or date.max
    spans: dict[str, dict[int, list[tuple[date, date]]]] = {}
    for r in rows:
        if r.sheet == SHEET and r.service_code:
            span = (r.values.get("valid_from") or start, r.values.get("valid_to") or end)
            spans.setdefault(r.service_code, {}).setdefault(r.row, []).append(span)
    for key, by_row in spans.items():
        seen: list[tuple[int, list[tuple[date, date]]]] = []
        for n, ranges in sorted(by_row.items()):
            clash = next((m for m, other in seen if _overlap(ranges, other)), None)
            if clash is not None:
                why = f"tour {key} is already priced on row {clash} for overlapping dates"
                problems.append(Problem(SHEET, n, "Valid from", "tour_twice", why))
            seen.append((n, ranges))


def _overlap(a: list[tuple[date, date]], b: list[tuple[date, date]]) -> bool:
    return any(x0 <= y1 and y0 <= x1 for x0, x1 in a for y0, y1 in b)
