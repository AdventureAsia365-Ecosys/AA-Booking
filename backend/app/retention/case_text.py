"""AA-1475 — the free text of a settled trip case that ``bk_retention_case_text`` redacts (the case row and its money
stay).

``trip_cases.notes`` and ``inquiry_snapshot``, the status notes, and the ``notes`` / ``voucher_note`` /
``cancel_reason`` of its supplier bookings: the same writes as a traveller erasure
(:mod:`app.retention.subject_erase`). Which cases are due is one rule in the database (bk-112
``retention_case_settled`` and ``retention_case_last_change``). The status notes go first: the bk-112 guard checks the
case's last change, which the two later statements move to now.
"""

from __future__ import annotations

from typing import Any

import asyncpg

REDACTED = "[redacted]"
_NOTE_LEFT = "note IS NOT NULL"
_SUPPLIER_LEFT = f"(notes IS NOT NULL OR voucher_note IS NOT NULL OR cancel_reason <> '{REDACTED}')"

# Whether a trip case (alias ``t``) still holds any of the text.
LEFT = (
    "t.notes IS NOT NULL OR t.inquiry_snapshot IS NOT NULL"  # noqa: S608 — constant fragments
    f" OR EXISTS (SELECT 1 FROM booking.trip_case_status_history WHERE trip_case_id = t.id AND {_NOTE_LEFT})"
    f" OR EXISTS (SELECT 1 FROM booking.supplier_bookings WHERE trip_case_id = t.id AND {_SUPPLIER_LEFT})"
)

_CHILDREN = (
    (
        "status_notes",
        "UPDATE booking.trip_case_status_history SET note = NULL"  # noqa: S608 — constant fragments
        f" WHERE trip_case_id = ANY($1::uuid[]) AND {_NOTE_LEFT}",
    ),
    (
        "supplier_bookings",
        "UPDATE booking.supplier_bookings SET notes = NULL, voucher_note = NULL,"  # noqa: S608 — constant fragments
        f" cancel_reason = CASE WHEN cancel_reason IS NULL THEN NULL ELSE '{REDACTED}' END"
        f" WHERE trip_case_id = ANY($1::uuid[]) AND {_SUPPLIER_LEFT}",
    ),
)
_CASES = "UPDATE booking.trip_cases SET notes = NULL, inquiry_snapshot = NULL WHERE id = ANY($1::uuid[])"


async def redact_rows(conn: asyncpg.Connection, ids: list[Any]) -> tuple[int, dict[str, int]]:
    """Redacts the text of the locked cases ``ids``; -> (cases written, rows written per child table)."""
    counts = {}
    for label, sql in _CHILDREN:
        counts[label] = int((await conn.execute(sql, ids)).split()[-1])
    return int((await conn.execute(_CASES, ids)).split()[-1]), counts
