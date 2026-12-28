"""AA-1475 — the values of old trip case audit rows that ``bk_retention_audit_redact`` redacts: ``before`` / ``after``
become the marker, ``entity_label`` NULL and ``summary`` ``[redacted]``. The row (who, what, when, about which record)
stays. Which rows are in scope is one rule in the database (bk-112 ``retention_audit_in_scope``: trip case and trip
check edits, never a row of money or an approval); the audit guard checks scope and window again.
"""

from __future__ import annotations

from typing import Any

import asyncpg

REDACTED = "[redacted]"
MARKER_JSON = '\'{"redacted": "retention"}\'::jsonb'

# Whether an audit row (alias ``t``) still holds a value; one redacted before (an erasure's marker too) does not.
LEFT = (
    "(t.before IS NOT NULL AND NOT t.before ? 'redacted') OR (t.after IS NOT NULL AND NOT t.after ? 'redacted')"
    f" OR t.entity_label IS NOT NULL OR (t.summary IS NOT NULL AND t.summary <> '{REDACTED}')"
)

_REDACT = (
    f"UPDATE booking.audit_logs SET before = CASE WHEN before IS NULL THEN NULL ELSE {MARKER_JSON} END,"  # noqa: S608
    f" after = CASE WHEN after IS NULL THEN NULL ELSE {MARKER_JSON} END, entity_label = NULL,"
    f" summary = CASE WHEN summary IS NULL THEN NULL ELSE '{REDACTED}' END WHERE id = ANY($1::uuid[])"
)


async def redact_rows(conn: asyncpg.Connection, ids: list[Any]) -> tuple[int, dict[str, int]]:
    """Redacts the locked audit rows ``ids``; -> (rows written, no per-field counts)."""
    return int((await conn.execute(_REDACT, ids)).split()[-1]), {}
