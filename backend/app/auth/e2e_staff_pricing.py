"""Record checks of the Dev-only E2E pricing pair on the price-version review sheet (A10e-10, AA-1400), beside
:mod:`app.auth.e2e_staff` and :mod:`app.auth.e2e_staff_supply` (which dispatches here from its ``check_record``).

- The batch approve (:data:`app.auth.e2e_staff.PRICE_VERSION_APPROVE_BATCH`, checker; the maker's call is a probe the
  service refuses, 403 ``maker_checker``): EVERY version id of the body is the A10e-2 maker's version of a synthetic
  plan (:data:`VERSIONS_SYNTHETIC_SQL`, the A10e-2 version rule for many ids in one query). One real id refuses the
  whole request, so the checker never decides a real person's version.
- The submit of one import file (:data:`app.auth.e2e_staff.PRICE_VERSION_SUBMIT_IMPORT`, maker): the path's version
  is the maker's version of a synthetic plan, and every open draft of the same file the route would submit (the same
  maker, ``source = import``, the same ``source_sha256``) is on a synthetic plan (:data:`FILE_SYNTHETIC_SQL`).

Fail closed: a malformed id, an unknown version, a missing view column or a database error answer False.
TEMPORARY: removed with the A10 family at go-live (AA-1054), with :mod:`app.auth.e2e_staff`.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import asyncpg

from app.auth.e2e_staff import (
    E2E_PRICING_MAKER_EMAIL,
    PLAN_SYNTHETIC_EXPR,
    PRICE_VERSION_APPROVE_BATCH,
    PRICE_VERSION_SUBMIT_IMPORT,
    VERSION_SYNTHETIC_SQL,
    _uuid,
    log,
)

# $1 uuid[] (distinct), $2 the maker's address, $3 the number of ids: True only when every id is a known version, the
# maker created it and its plan is synthetic.
VERSIONS_SYNTHETIC_SQL = (
    "SELECT count(*) = $3::int AND coalesce(bool_and(s.is_synthetic), false) FROM ("  # noqa: S608 — constant fragments
    + VERSION_SYNTHETIC_SQL.replace("WHERE v.id = $1::uuid", "WHERE v.id = ANY($1::uuid[])")
    + ") s"
)
# $1 the path's version, $2 the maker's address: the open drafts of that version's import file (none when it is not an
# import) are all on synthetic plans.
FILE_SYNTHETIC_SQL = (
    "SELECT count(*) > 0 AND coalesce(bool_and("  # noqa: S608 — constant fragments
    + PLAN_SYNTHETIC_EXPR.format(plan="v.trip_plan_id")
    + "), false) FROM booking.price_list_versions f JOIN booking.price_list_versions v"
    " ON v.source = 'import' AND v.status = 'draft' AND v.created_by = f.created_by"
    " AND v.source_sha256 = f.source_sha256"
    " WHERE f.id = $1::uuid"
)


async def _fetch(conn: asyncpg.Connection | asyncpg.Pool, route: str, sql: str, *args: Any) -> bool:
    try:
        return (await conn.fetchval(sql, *args)) is True
    except (asyncpg.PostgresError, OSError) as exc:
        log.warning("booking_e2e_synthetic_unknown route=%s error_class=%s", route, type(exc).__name__)
        return False


async def _batch_synthetic(conn: asyncpg.Connection | asyncpg.Pool, body: Any) -> bool:
    items = body.get("items") if isinstance(body, dict) else None
    ids = [_uuid(i.get("id")) if isinstance(i, dict) else None for i in items or ()]
    if not ids or any(i is None for i in ids):
        return False
    distinct = sorted({i for i in ids if i is not None})
    route = PRICE_VERSION_APPROVE_BATCH[1]
    return await _fetch(conn, route, VERSIONS_SYNTHETIC_SQL, distinct, E2E_PRICING_MAKER_EMAIL, len(distinct))


async def _import_file_synthetic(conn: asyncpg.Connection | asyncpg.Pool, params: Mapping[str, Any]) -> bool:
    version = _uuid(params.get("version_id"))
    route = PRICE_VERSION_SUBMIT_IMPORT[1]
    if version is None:
        return False
    return await _fetch(conn, route, VERSION_SYNTHETIC_SQL, version, E2E_PRICING_MAKER_EMAIL) and await _fetch(
        conn, route, FILE_SYNTHETIC_SQL, version
    )


async def check_record(
    conn: asyncpg.Connection | asyncpg.Pool, route: str, params: Mapping[str, Any], body: Any
) -> bool:
    """A10e-10: True only when the review-sheet write touches the E2E maker's versions of synthetic plans only."""
    if route == PRICE_VERSION_APPROVE_BATCH[1]:
        return await _batch_synthetic(conn, body)
    if route == PRICE_VERSION_SUBMIT_IMPORT[1]:
        return await _import_file_synthetic(conn, params)
    return False
