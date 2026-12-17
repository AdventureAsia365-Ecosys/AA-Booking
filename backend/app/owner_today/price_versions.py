"""AA-1394 — tour price versions waiting for approval (the first queue of the "Only you decide" band, :mod:`.decide`).

The count is the My work tile's; the rows are the first versions of the same WHERE
(:func:`app.catalog.price_version_queue.approval_items`). A row names the tour by its CIS title (a tour that left the
catalog: "Tour" and the first block of its key, like the price setup), the version number, the travel dates and what
the frozen diff changes: how many prices are new, up, down and removed, and the price before and after when exactly one
price changes. It opens that version on the tour's Versions tab, where the diff is read: the approval carries the
SHA-256 of the diff shown, so the band never approves one.

Prices are commercial data: without ``pricing.read`` the queue answers its count only, like the list it opens.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Mapping
from datetime import timedelta
from decimal import Decimal
from typing import Any
from urllib.parse import urlencode

import asyncpg

from app.auth.owner_reader import Reader
from app.catalog import price_version_queue
from app.owner_today.rows import iso, item

log = logging.getLogger(__name__)

KIND = "price_version"
COUNTS = ("added", "up", "down", "removed")
TITLES_SQL = """
SELECT DISTINCT ON (source_id) source_id, title FROM catalog.v_tour
 WHERE source_system = 'cis' AND source_id = ANY($1::text[]) ORDER BY source_id
"""


def page(source_id: str, version_id: str) -> str:
    """The version on the tour's Versions tab of Price setup."""
    return "/pricing/workbench?" + urlencode({"tour": source_id, "tab": "versions", "version": version_id})


def _moves(rows: list[Mapping[str, Any]]) -> dict[str, int]:
    """Prices that go up and down, from the amounts: the diff's own ``up`` / ``down`` follow a percentage rounded to
    0.1, so a small change (2,450 to 2,451) would read as no change at all."""
    steps = [
        Decimal(str(r["new_amount"])) - Decimal(str(r["old_amount"]))
        for r in rows
        if r.get("kind") == "changed" and r.get("new_amount") is not None and r.get("old_amount") is not None
    ]
    return {"up": sum(1 for s in steps if s > 0), "down": sum(1 for s in steps if s < 0)}


def change_of(diff: Any) -> dict[str, Any]:
    """The frozen diff in numbers (null counts: a version without a readable diff) and, when exactly one price changes,
    that price: ``before`` (null for a new one), ``after`` and ``currency``."""
    diff = json.loads(diff) if isinstance(diff, str) else diff
    summary = diff.get("summary") if isinstance(diff, Mapping) else None
    if not summary:
        return {**dict.fromkeys(COUNTS), "before": None, "after": None, "currency": None}
    changed = [r for r in diff.get("rows") or [] if r.get("kind") != "unchanged"]
    counts = {k: int(summary.get(k) or 0) for k in COUNTS} | _moves(changed)
    one = changed[0] if len(changed) == 1 and not counts["removed"] else {}
    return {**counts, "before": one.get("old_amount"), "after": one.get("new_amount"), "currency": one.get("currency")}


async def _titles(conn: asyncpg.Connection, keys: list[str]) -> dict[str, str]:
    """Tour key -> CIS title; {} when the catalog cannot be read (the rows then show the short key)."""
    try:
        return {r["source_id"]: r["title"] for r in await conn.fetch(TITLES_SQL, keys) if r["title"]}
    except asyncpg.PostgresError as exc:
        log.warning("owner_today_tour_titles_unavailable error=%s", type(exc).__name__)
        return {}


async def items(conn: asyncpg.Connection, reader: Reader, n: int) -> list[dict[str, Any]]:
    """The first ``n`` versions the reader may approve, the longest waiting first."""
    if not reader.can("pricing.read"):
        return []
    rows = await price_version_queue.approval_items(conn, reader, n)
    titles = await _titles(conn, sorted({r["source_id"] for r in rows})) if rows else {}
    return [
        item(
            KIND,
            r["id"],
            titles.get(r["source_id"]) or f"Tour {r['source_id'].split('-')[0]}",
            page(r["source_id"], r["id"]),
            version=r["version_no"],
            price_change={
                "travel_from": iso(r["travel_from"]),
                "travel_to": iso(r["travel_to"] - timedelta(days=1)),  # stored half-open, shown inclusive
                **change_of(r["diff"]),
            },
            since=r["submitted_at"],
        )
        for r in rows
    ]
