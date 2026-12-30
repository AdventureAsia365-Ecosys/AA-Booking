"""Test suppliers stay out of what staff see (AA-1489, bk-115; tech lead 30/12/2026).

A test run creates its suppliers under a name that starts with SYNTHETIC or ZZ. The database gives such a supplier a
``TEST-000001`` code when it is created (``booking.is_test_supplier_name``, trigger ``suppliers_code``) and every other
one the next ``SUP-000001`` code. The code never changes, so the code is the mark: a rename never hides a real supplier.

The lists, counts, pickers and suggestions leave ``TEST-`` codes out unless the reader is an E2E identity
(:func:`sees`): the nightly runs work with them. This is not ``hidden_at``: a hidden supplier is out of every picker,
the runs' too. A read of one supplier by id or code, and every record that names one (a trip plan, a booking, a bill),
still shows it.
"""

from __future__ import annotations

import re
from typing import Any

from app.auth.pilot_fence import is_e2e_identity

PREFIX = "TEST-"
# A supplier code of either series (a path or body reference that is not a UUID).
CODE_RE = re.compile(r"(?:SUP|TEST)-[0-9]{6,12}")
# ``s`` = booking.suppliers. Before bk-115 is applied no code matches: nothing is left out.
REAL = f"s.code NOT LIKE '{PREFIX}%'"


def is_test(code: str | None) -> bool:
    return (code or "").startswith(PREFIX)


def sees(reader: Any) -> bool:
    """Whether ``reader`` (a Staff session; an OwnerReader has no address) works with test suppliers."""
    return is_e2e_identity(getattr(reader, "email", None))


def unless(param: str, alias: str = "s") -> str:
    """SQL: the supplier ``alias`` may be listed; ``param`` ($n) is the reader's :func:`sees`."""
    return f"({param}::boolean OR {REAL.replace('s.', alias + '.', 1)})"
