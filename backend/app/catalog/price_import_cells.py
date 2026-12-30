"""Cell readers of the price setup workbook (``app.catalog.price_import`` and its tour pack sheets,
``app.catalog.price_import_pack``): each takes one raw cell and returns the value, ``None`` for an empty cell, or
raises ``ValueError`` with the message the row problem shows (``invalid_value``). At the end, what the
export writes into a cell."""

from __future__ import annotations

from datetime import datetime, time
from decimal import Decimal
from typing import Any

from app.supply import rate_sheet as rs
from app.supply.rate_sheet_cells import clean_cell
from app.supply.rates import MEAL_PLANS

YES = frozenset({"yes", "y", "true", "1", "x"})
NO = frozenset({"no", "n", "false", "0"})
NONE_WORDS = frozenset({"none", "no", "-"})
MINUTES_A_DAY = 24 * 60  # technical-constant: a clock


def _yes_no(value: Any) -> bool | None:
    text = (rs._text(value) or "").lower()
    if not text:
        return None
    if text in YES:
        return True
    if text in NO:
        return False
    raise ValueError("yes or no is expected")


def _count(value: Any, low: int, high: int) -> int | None:
    if value is None or value == "":
        return None
    try:
        number = Decimal(str(value).strip())
    except ArithmeticError:
        raise ValueError("a whole number is expected") from None
    if number != number.to_integral_value() or not low <= number <= high:
        raise ValueError(f"a whole number from {low} to {high} is expected")
    return int(number)


def _upper(value: Any) -> str | None:
    text = rs._text(value)
    return text.upper() if text else None


def _lower(value: Any) -> str | None:
    text = rs._text(value)
    return text.lower() if text else None


# AA-1187: a board by its code or its name, as the rate drawer labels them (case, spaces, "&" / "and" ignored).
MEAL_PLAN_NAMES = {
    "roomonly": "RO",
    "bedandbreakfast": "BB",
    "bedbreakfast": "BB",
    "halfboard": "HB",
    "fullboard": "FB",
    "allinclusive": "AI",
}


def _meal_plan(value: Any) -> str | None:
    text = rs._text(value)
    if not text:
        return None
    code = text.strip().upper()
    if code in MEAL_PLANS:
        return code
    name = "".join(ch for ch in text.lower().replace("&", "and") if ch.isalpha())
    if name in MEAL_PLAN_NAMES:
        return MEAL_PLAN_NAMES[name]
    raise ValueError(f"a meal plan is one of {', '.join(MEAL_PLANS)} (or its name, e.g. Half board)")


# ── AA-1187 step 3: the tour pack columns ────────────────────────────────────


def _free_text(value: Any) -> str | None:
    """A text a person typed (a reason, a meeting point, a trip style): no control or invisible character, single
    spaces, never a formula (``rate_sheet_cells.clean_cell``, the supplier pack's rule)."""
    cleaned = clean_cell(value)
    if cleaned is None:
        return None
    return " ".join(str(cleaned).split()) or None


def _nights(value: Any) -> list[int] | None:
    """The nights that need no hotel: ``3; 4`` (``;``, ``,`` or spaces between them), one number (a number cell), or
    ``none`` = clear them all (``[]``). Empty = unchanged (``None``). The range check needs the tour's days (match)."""
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError("night numbers are expected, e.g. 3; 4, or none")
    if isinstance(value, int | float | Decimal):
        number = Decimal(str(value))
        if number != number.to_integral_value():
            raise ValueError("separate the nights with ; (e.g. 3; 4): a comma between digits reads as a decimal")
        return [int(number)]
    text = str(value).strip().lower()
    if text in NONE_WORDS:
        return []
    out: list[int] = []
    for part in text.replace(";", " ").replace(",", " ").split():
        if not part.isdigit():
            raise ValueError("night numbers are expected, e.g. 3; 4, or none")
        out.append(int(part))
    if not out:
        raise ValueError("night numbers are expected, e.g. 3; 4, or none")
    return sorted(set(out))


def _time(value: Any) -> time | None:
    """A time of day: a time cell, a date-time cell (its time), ``HH:MM`` text (24 h), or Excel's day fraction."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.time().replace(second=0, microsecond=0)
    if isinstance(value, time):
        return value.replace(second=0, microsecond=0)
    if isinstance(value, int | float | Decimal) and not isinstance(value, bool):
        if not 0 <= value < 1:  # a number cell is Excel's day fraction; 1.5 is not 01:05
            raise ValueError("a time of day is expected (HH:MM, 24 h, e.g. 08:30)")
        minutes = round(float(value) * MINUTES_A_DAY) % MINUTES_A_DAY
        return time(minutes // 60, minutes % 60)
    text = str(value).strip()
    for fmt in ("%H:%M", "%H:%M:%S", "%H.%M", "%Hh%M"):
        try:
            return datetime.strptime(text, fmt).time().replace(second=0)  # noqa: DTZ007 — a local time of day
        except ValueError:
            continue
    raise ValueError("a time of day is expected (HH:MM, 24 h, e.g. 08:30)")


# ── Written by the export ────────────────────────────────────────────────────


def _yn(value: bool | None) -> str | None:
    return None if value is None else ("yes" if value else "no")


def _num(value: Any) -> Any:
    return None if value is None else float(value) if isinstance(value, Decimal) else value


def _as_text(cell: Any) -> None:
    """A database text that starts like a formula stays text (openpyxl turns a str starting with "=" into a formula):
    a string cell with Excel's quote prefix, the value unchanged (no "'" added, so the round trip still matches)."""
    cell.data_type = "s"
    cell.quotePrefix = True
