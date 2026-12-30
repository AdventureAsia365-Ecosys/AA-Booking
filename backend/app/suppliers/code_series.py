"""Test suppliers stay out of what staff see (AA-1489, bk-115; tech lead 30/12/2026).

A test run creates its suppliers under a name that starts with SYNTHETIC or ZZ. The database gives such a supplier a
``TEST-000001`` code when it is created (``booking.is_test_supplier_name``, trigger ``suppliers_code``) and every other
one the next ``SUP-000001`` code. The code never changes, so the code is the mark: a rename never hides a real supplier.

The lists, counts, pickers and suggestions leave ``TEST-`` codes out unless the reader is an E2E identity
(:func:`sees`): the nightly runs work with them. This is not ``hidden_at``: a hidden supplier is out of every picker,
the runs' too. A read of one supplier by id or code, and every record that names one (a trip plan, a booking, a bill),
still shows it.

bk-115 also renumbered the real suppliers, so a code written in a file before it can be another company's code today.
A workbook the app makes carries the series its codes belong to (:func:`mark`, a hidden sheet); an import that takes a
supplier from a code refuses one of another series (:func:`series` of the database, read after the codes are looked up).
A file without the mark was made before the marks: the first series.
"""

from __future__ import annotations

import re
from typing import Any

import asyncpg

from app.auth.pilot_fence import is_e2e_identity

PREFIX = "TEST-"
# A supplier code of either series (a path or body reference that is not a UUID).
CODE_RE = re.compile(r"(?:SUP|TEST)-[0-9]{6,12}")
# ``s`` = booking.suppliers. Before bk-115 is applied no code matches: nothing is left out.
REAL = f"s.code NOT LIKE '{PREFIX}%'"

SERIES_SHEET = "Supplier code series"
FIRST, RENUMBERED = "1", "2"  # technical-constant: the codes of bk-008, and those since bk-115
OUTDATED = "supplier_code_outdated"


def is_test(code: str | None) -> bool:
    return (code or "").startswith(PREFIX)


def sees(reader: Any) -> bool:
    """Whether ``reader`` (a Staff session; an OwnerReader has no address) works with test suppliers."""
    return is_e2e_identity(getattr(reader, "email", None))


def unless(param: str, alias: str = "s") -> str:
    """SQL: the supplier ``alias`` may be listed; ``param`` ($n) is the reader's :func:`sees`."""
    return f"({param}::boolean OR {REAL.replace('s.', alias + '.', 1)})"


async def series(conn: asyncpg.Connection) -> str:
    """The series the supplier codes of the database belong to (bk-115 brings the sequence of the test codes)."""
    renumbered = await conn.fetchval("SELECT to_regclass('booking.supplier_test_code_seq') IS NOT NULL AS ok")
    return RENUMBERED if renumbered else FIRST


def mark(book: Any, value: str) -> None:
    """Add the hidden sheet that says which series the workbook's supplier codes belong to."""
    sheet = book.create_sheet(SERIES_SHEET)
    sheet.append([SERIES_SHEET, value])
    sheet.sheet_state = "hidden"


def read_mark(sheet: Any) -> str:
    row = next(sheet.iter_rows(min_row=1, max_row=1, max_col=2, values_only=True), ())
    return str(row[1]).strip() if len(row) == 2 and row[1] is not None else FIRST
