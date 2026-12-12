"""Approve clean price list versions from one review sheet, and submit every draft of one workbook import (AA-1400;
root ADR 0005b d8 and the d9 Note on the review sheet).

Fewer clicks, never fewer people. Maker-checker stays per version: each approved version gets its own approval (its
``approved_by``) and its own ``price_version.approved`` audit row; the system is never the approver.

- :func:`reasons` (pure) says why a pending version may NOT join a batch; an empty list means "clean". It reads the
  frozen diff and, where stricter, today's Policy (the existing ``diff_highlight_pct`` and each channel's
  ``floor_margin`` from Pricing > Rules; no new setting):

  ``not_pending``; ``own_version`` (the caller made it: always refused, the business owner included, even while
  ``owner_self_approval_allowed`` is on; she approves her own one by one, the diff open); ``provisional``;
  ``no_diff`` (missing, migrated by bk-054, or no row); ``first_price`` (a row ``added``: a first price is opened and
  approved on its own, d8); ``rows_removed`` (dates would become unquotable); ``highlighted`` (frozen as highlighted,
  or a change above today's threshold); ``below_floor`` (frozen below the floor, or under today's floor);
  ``floor_unknown`` (the floor cannot be checked for a row: on a tour with components a ``b2b`` row without a
  component margin; any other row without a net (no ``effective_margin``); or no floor for its channel);
  ``window_passed`` (the last travel day is before today: Reject only).
- :func:`review_sheet`: every pending version, oldest first, with its frozen diff and impact (the diff shown before
  approval, d9), its diff SHA-256, a summary, ``eligible`` and ``reasons``. Reads only.
- :func:`approve_batch`: one ``batch_id`` and ``batch_size`` (the number of items asked) for the request (at most
  :data:`BATCH_MAX`, an API input bound; the sheet sends a larger selection in several requests); each item in
  its own transaction through :func:`app.catalog.price_versions.approve` with ``batch`` (strict maker-checker) and a
  re-check of :func:`reasons` on the locked row (409 ``not_eligible`` with the reasons), so a row is either published
  with its matrix rebuild and audit row, or untouched. One result per item; a batch can partly succeed.
- :func:`import_file_drafts` / :func:`submit_import_file`: the maker's open drafts of the same workbook file
  (``source = import``, the same ``source_sha256``, the caller's own), submitted one by one with one reason through
  :func:`app.catalog.price_versions.submit` (each its own transaction; ``pending_exists`` and the others per draft).
"""

from __future__ import annotations

import json
import logging
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

import asyncpg

from app.auth.staff import Staff
from app.catalog import price_version_queue, price_versions
from app.errors import Conflict, Forbidden, Invalid, ServiceError

log = logging.getLogger(__name__)

REASONS = (
    "not_pending",
    "own_version",
    "provisional",
    "no_diff",
    "first_price",
    "rows_removed",
    "highlighted",
    "below_floor",
    "floor_unknown",
    "window_passed",
)
B2B = "b2b"
# The most versions one approve-batch request may carry: an API input bound that keeps one request (each item an
# approval, a re-check and a matrix rebuild) far inside the API Gateway timeout. Not a business cap: the review sheet
# sends a larger selection as several requests of BATCH_CHUNK (frontend ui/booking/priceVersions.ts).
BATCH_MAX = 50  # technical-constant: API input bound of one request, not a business limit
DETAIL_SQL = "SELECT id::text AS id, diff, impact FROM booking.price_list_versions WHERE id = ANY($1::uuid[])"
MARGINS_SQL = (
    "SELECT version_id::text AS version_id, position, effective_margin FROM booking.price_list_version_rows"
    " WHERE version_id = ANY($1::uuid[])"
)
SOURCE_SHA_SQL = "SELECT source_sha256 FROM booking.price_list_versions WHERE id = $1::uuid"
FILE_DRAFTS_SQL = (
    price_versions.VERSION_SQL
    + " WHERE v.source = 'import' AND v.status = 'draft' AND v.created_by = $1 AND v.source_sha256 = $2"
    " ORDER BY v.created_at, p.source_id, v.version_no"
)


@dataclass(frozen=True)
class Rules:
    """Today's Policy the sheet checks against, and who asks."""

    highlight_pct: Decimal
    floors: Mapping[str, Decimal]
    today: date
    caller: str


# ── Eligibility (pure) ───────────────────────────────────────────────────────


def _dec(value: Any) -> Decimal | None:
    try:
        return None if value is None else Decimal(str(value))
    except InvalidOperation:
        return None


def _version_reasons(version: Mapping[str, Any], rules: Rules) -> set[str]:
    """``version`` = a :data:`app.catalog.price_versions.VERSION_SQL` row (``travel_to`` half-open, as stored)."""
    found = set()
    if version["status"] != "pending":
        found.add("not_pending")
    if version["created_by"] == rules.caller:
        found.add("own_version")
    if version["source"] == "provisional":
        found.add("provisional")
    if version["travel_to"] <= rules.today:  # the last inclusive travel day is before today
        found.add("window_passed")
    return found


def _large(row: Mapping[str, Any], highlight_pct: Decimal) -> bool:
    pct = _dec(row.get("change_pct"))
    return bool(row.get("highlight")) or (pct is not None and abs(pct) > highlight_pct)


def _floor_reasons(
    row: Mapping[str, Any], basis: bool, margins: Mapping[int, Any], floors: Mapping[str, Decimal]
) -> set[str]:
    """One diff row: below the floor (frozen, or under today's floor) or a floor that cannot be checked."""
    if row.get("below_floor"):
        return {"below_floor"}
    channel = row.get("channel")
    floor = floors.get(str(channel))
    if basis and channel == B2B:
        margin = _dec(row.get("component_margin"))
    else:
        margin = _dec(margins.get(row.get("position", 0)))
    if margin is None or floor is None:
        return {"floor_unknown"}
    return {"below_floor"} if margin < floor else set()


def _diff_reasons(diff: Mapping[str, Any], margins: Mapping[int, Any], rules: Rules) -> set[str]:
    rows = diff["rows"]
    summary = diff.get("summary") or {}
    found: set[str] = set()
    if any(r.get("kind") == "added" for r in rows):
        found.add("first_price")
    if int(summary.get("removed") or 0) > 0 or diff.get("removed"):
        found.add("rows_removed")
    if int(summary.get("highlighted") or 0) > 0 or any(_large(r, rules.highlight_pct) for r in rows):
        found.add("highlighted")
    basis = diff.get("component_basis") is True
    for row in rows:
        found |= _floor_reasons(row, basis, margins, rules.floors)
    return found


def reasons(version: Mapping[str, Any], diff: Any, margins: Mapping[int, Any], rules: Rules) -> list[str]:
    """Why ``version`` may not be approved from the sheet ([] = clean). ``diff`` = its frozen diff; ``margins`` = the
    ``effective_margin`` of its rows by position (None = a row priced by hand, no net)."""
    found = _version_reasons(version, rules)
    if not isinstance(diff, Mapping) or diff.get("migrated") or not diff.get("rows"):
        found.add("no_diff")
    else:
        found |= _diff_reasons(diff, margins, rules)
    return [r for r in REASONS if r in found]


def summarize(diff: Any) -> dict[str, Any]:
    """The sheet's one-line view of a frozen diff: row counts, the lowest and highest change in percent."""
    if not isinstance(diff, Mapping) or not diff.get("rows"):
        return {"rows": 0, "min_change_pct": None, "max_change_pct": None, "below_floor": False}
    rows = diff["rows"]
    pcts = [p for p in (_dec(r.get("change_pct")) for r in rows) if p is not None]
    return {
        **{k: int(v) for k, v in (diff.get("summary") or {}).items()},
        "rows": len(rows),
        "min_change_pct": str(min(pcts)) if pcts else None,
        "max_change_pct": str(max(pcts)) if pcts else None,
        "below_floor": any(bool(r.get("below_floor")) for r in rows),
    }


# ── Reads ────────────────────────────────────────────────────────────────────


def _can_approve(staff: Staff) -> None:
    if not staff.can("price_version.approve"):
        raise Forbidden("forbidden", "approving prices needs price_version.approve")


def _json(value: Any) -> Any:
    return json.loads(value) if isinstance(value, str) else value


async def _rules(conn: asyncpg.Connection, staff: Staff) -> Rules:
    day = price_versions.today()
    policy = await price_versions._policy(conn, day)
    floors = await price_versions._floors(conn, day)
    return Rules(policy.diff_highlight_pct, floors, day, staff.cis_user_id)


async def _facts(conn: asyncpg.Connection, ids: list[str]) -> tuple[dict[str, Any], dict[str, dict[int, Any]]]:
    """The frozen diff and impact, and the rows' effective margins, of versions ``ids``."""
    if not ids:
        return {}, {}
    details = {r["id"]: r for r in await conn.fetch(DETAIL_SQL, ids)}
    margins: dict[str, dict[int, Any]] = {}
    for r in await conn.fetch(MARGINS_SQL, ids):
        margins.setdefault(r["version_id"], {})[r["position"]] = r["effective_margin"]
    return details, margins


async def review_sheet(conn: asyncpg.Connection, staff: Staff) -> dict[str, Any]:
    """Every pending version, oldest first, with its frozen diff, impact, SHA-256, summary and eligibility."""
    _can_approve(staff)
    rows = await price_version_queue.pending_rows(conn, staff, price_versions.VERSION_SQL)
    details, margins = await _facts(conn, [r["id"] for r in rows])
    rules = await _rules(conn, staff)
    items = await price_versions.versions_out(conn, rows)
    for item, row in zip(items, rows, strict=True):
        diff = _json(details[row["id"]]["diff"])
        found = reasons(row, diff, margins.get(row["id"], {}), rules)
        item.update(
            diff=diff,
            impact=_json(details[row["id"]]["impact"]),
            summary=summarize(diff),
            eligible=not found,
            reasons=found,
        )
    return {"items": items, "highlight_pct": str(rules.highlight_pct), "today": rules.today}


# ── Batch approve ────────────────────────────────────────────────────────────


def _failed(version_id: str, exc: ServiceError) -> dict[str, Any]:
    return {
        "id": version_id,
        "ok": False,
        "status": exc.status_code,
        "code": exc.code,
        "message": exc.message,
        **exc.extra,
    }


async def _recheck(conn: asyncpg.Connection, staff: Staff, row: asyncpg.Record) -> None:
    """The sheet's rules again, on the locked row: never trusted from the sheet."""
    details, margins = await _facts(conn, [row["id"]])
    found = reasons(row, _json(details[row["id"]]["diff"]), margins.get(row["id"], {}), await _rules(conn, staff))
    if found:
        raise Conflict("not_eligible", "this version is approved on its own: open it from the tour", reasons=found)


async def _approve_one(
    conn: asyncpg.Connection, staff: Staff, version_id: str, sha: str, batch: dict[str, Any]
) -> dict[str, Any]:
    async def recheck(row: asyncpg.Record) -> None:
        await _recheck(conn, staff, row)

    try:
        async with conn.transaction():
            done = await price_versions.approve(conn, staff, version_id, sha, batch=batch, recheck=recheck)
    except ServiceError as exc:
        return _failed(version_id, exc)
    except asyncpg.PostgresError as exc:  # that row rolled back; the next one goes on
        log.warning("price_version_batch_row_failed version=%s error_class=%s", version_id, type(exc).__name__)
        return {"id": version_id, "ok": False, "status": 500, "code": "internal_error", "message": "not approved"}
    return {"id": version_id, "ok": True, "version_no": done["version_no"], "source_id": done["source_id"]}


async def approve_batch(conn: asyncpg.Connection, staff: Staff, items: Sequence[tuple[str, str]]) -> dict[str, Any]:
    """Approve ``items`` ((version id, the SHA-256 of the diff the checker saw) each) as one batch. ``conn`` must not
    be in a transaction: each item runs in its own."""
    _can_approve(staff)
    if not items:
        raise Invalid("no_items", "choose at least one version")
    if len({vid for vid, _ in items}) != len(items):
        raise Invalid("duplicate_version", "a version is listed twice")
    if len(items) > BATCH_MAX:
        raise Invalid("batch_too_large", f"send at most {BATCH_MAX} versions per request")
    batch = {"batch_id": str(uuid.uuid4()), "batch_size": len(items)}
    results = [await _approve_one(conn, staff, vid, sha, batch) for vid, sha in items]
    approved = sum(1 for r in results if r["ok"])
    log.info(
        "price_version_batch batch_id=%s size=%d approved=%d staff=%s",
        batch["batch_id"],
        len(items),
        approved,
        staff.cis_user_id,
    )
    return {**batch, "approved": approved, "items": results}


# ── Submit every draft of one import file ────────────────────────────────────


async def _file_drafts(conn: asyncpg.Connection, staff: Staff, version_id: str) -> list[asyncpg.Record]:
    """The caller's open drafts of the workbook file ``version_id`` (the caller's own import draft) came from."""
    price_versions._can_write(staff)
    row = await price_versions._version(conn, version_id)
    if row["created_by"] != staff.cis_user_id:
        raise Forbidden("not_the_maker", "only the person who imported the file submits its drafts")
    sha = await conn.fetchval(SOURCE_SHA_SQL, version_id)
    if row["source"] != "import" or row["status"] != "draft" or not sha:
        raise Conflict("not_an_import_draft", "this version is not an open draft of a workbook import")
    return list(await conn.fetch(FILE_DRAFTS_SQL, staff.cis_user_id, sha))


async def import_file_drafts(conn: asyncpg.Connection, staff: Staff, version_id: str) -> dict[str, Any]:
    """The drafts "Submit all drafts of this import file" would submit (tour, version, rows)."""
    return {"items": await price_versions.versions_out(conn, await _file_drafts(conn, staff, version_id))}


async def submit_import_file(conn: asyncpg.Connection, staff: Staff, version_id: str, reason: str) -> dict[str, Any]:
    """Submit every open draft of the file with one reason, each in its own transaction; one result per draft.
    ``conn`` must not be in a transaction."""
    results = []
    for draft in await _file_drafts(conn, staff, version_id):
        try:
            async with conn.transaction():
                await price_versions.submit(conn, staff, draft["id"], reason)
        except ServiceError as exc:
            results.append({**_failed(draft["id"], exc), "source_id": draft["source_id"]})
            continue
        results.append(
            {"id": draft["id"], "ok": True, "version_no": draft["version_no"], "source_id": draft["source_id"]}
        )
    return {"submitted": sum(1 for r in results if r["ok"]), "items": results}
