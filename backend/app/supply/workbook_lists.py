"""Dropdowns and the "Advanced" Read me line of the Excel templates (AA-1382; the S304 data-entry plan, slice S4).

Every code column of the three item-by-item templates (the rate sheet, the supplier pack, the tour price workbook)
gets an Excel list validation (a dropdown) that points at one column of a visible ``Lists`` sheet, so staff pick a code
instead of typing it. The importers read the cells exactly as before (the dropdown is a help, never a new rule) and
skip the ``Read me`` and ``Lists`` sheets silently.

- :func:`write_lists` writes the ``Lists`` sheet (row 1 = the list names, the values below) and returns each list's
  absolute range.
- :func:`apply` adds the dropdowns of a plan ``{sheet: {column header or field label: (list name, strict)}}``: a header
  sheet gets it on rows 2..:data:`ROWS` of the column, a label / value sheet (column A = label) on the value cell.
  ``strict`` = Excel's *stop* style (only a listed value); not strict = *warning* style, for a column that also
  accepts another spelling (a country name, a meal plan name, comma separated categories, ``y`` / ``true``).
- :data:`PILOT_LINE` opens every Read me of these templates (they are marked Advanced in the UI too).
- :func:`count` counts the list validations per sheet of a workbook (the unit test opens each template with it).
"""

from __future__ import annotations

import io
from collections.abc import Mapping, Sequence
from typing import Any

from openpyxl import Workbook, load_workbook
from openpyxl.utils import get_column_letter, quote_sheetname
from openpyxl.worksheet.datavalidation import DataValidation

LISTS = "Lists"
ROWS = 1000  # technical-constant: rows of a header sheet that carry the dropdown (the importers cap rows by policy)
PILOT_LINE = (
    "Advanced file. Pilot FIT: use the Package grid (Booking > Price setup > DMC package prices: one row per tour, "
    "the DMC's net per person). Use this file only for hotels, services and prices entered item by item."
)
YES_NO = ("yes", "no")

Plan = Mapping[str, Mapping[str, tuple[str, bool]]]


def _key(value: Any) -> str:
    return " ".join(str(value or "").split()).lower()


def write_lists(wb: Workbook, lists: Mapping[str, Sequence[Any]], title: str = LISTS) -> dict[str, str]:
    """The ``Lists`` sheet (created, or reused when it exists empty) and ``{list name: absolute range}``; an empty list
    gets no range (its dropdown is left out)."""
    ws = wb[title] if title in wb.sheetnames else wb.create_sheet(title)
    refs: dict[str, str] = {}
    for i, (name, values) in enumerate(lists.items(), start=1):
        col = get_column_letter(i)
        ws.cell(row=1, column=i, value=name)
        for n, value in enumerate(values, start=2):
            ws.cell(row=n, column=i, value=value)
        if values:
            refs[name] = f"{quote_sheetname(title)}!${col}$2:${col}${len(values) + 1}"
        ws.column_dimensions[col].width = max(14, min(40, len(name) + 4))
    ws.freeze_panes = "A2"
    return refs


def _validation(ref: str, label: str, strict: bool) -> DataValidation:
    check = DataValidation(type="list", formula1=f"={ref}", allow_blank=True)
    check.errorStyle = "stop" if strict else "warning"
    check.errorTitle = label[:32]
    check.error = "Pick a value from the list" if strict else "Not in the list: keep it only if you are sure"
    return check


def _target(ws: Any, label: str) -> str | None:
    """The cells of a column header (row 1) or of a label's value (column A, value in column B)."""
    for cell in ws[1]:
        if _key(cell.value) == _key(label):
            col = cell.column_letter
            return f"{col}2:{col}{ROWS}"
    for (cell,) in ws.iter_rows(min_col=1, max_col=1):
        if _key(cell.value) == _key(label):
            return f"B{cell.row}"
    return None


def apply(wb: Workbook, plan: Plan, refs: Mapping[str, str]) -> int:
    """Add the plan's dropdowns (a sheet, column or list that is missing is skipped); returns how many were added."""
    added = 0
    for sheet, columns in plan.items():
        if sheet not in wb.sheetnames:
            continue
        ws = wb[sheet]
        for label, (name, strict) in columns.items():
            ref, cells = refs.get(name), _target(ws, label)
            if ref is None or cells is None:
                continue
            check = _validation(ref, label, strict)
            ws.add_data_validation(check)
            check.add(cells)
            added += 1
    return added


def add_readme(wb: Workbook, title: str, lines: Sequence[str]) -> Any:
    """A ``Read me`` sheet first in the workbook, opening with :data:`PILOT_LINE`."""
    ws = wb.create_sheet(title, 0)
    for line in (PILOT_LINE, *lines):
        ws.append([line])
    ws.column_dimensions["A"].width = 140
    return ws


def count(data: bytes) -> dict[str, int]:
    """``{sheet: list validations}`` of a workbook (only the sheets that have one)."""
    wb = load_workbook(io.BytesIO(data))
    out = {}
    for ws in wb.worksheets:
        n = sum(1 for dv in ws.data_validations.dataValidation if dv.type == "list")
        if n:
            out[ws.title] = n
    return out
