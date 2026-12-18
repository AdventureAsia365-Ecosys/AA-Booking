"""AA-1432 — which tabs of the staff admin each standard role sees (owner meeting 17/12/2026; bk-101).

One ``booking.settings`` row, key ``role_tabs``: role code -> the tab ids that role sees. A tab id is a staff admin
page path without its leading slash (``b2b-desk``, ``pricing/rules``); :data:`TABS` lists the known ones, the
sidebar's entries in their order (the frontend test ``lib/roleTabs.test.mjs`` keeps ``ui/local/nav.tsx`` equal to
it). Today, Notifications, Settings and one's own profile are not tabs: every signed-in person sees them.

- **Admin sees every tab** and is never in the row (:func:`tabs_for` answers ``None`` = no narrowing), so an
  administrator can never hide a page from himself.
- **The row only narrows**: the capabilities (:data:`app.auth.staff.PERMISSIONS`) still decide what a role may do and
  which pages open; a listed tab the capabilities do not open stays hidden. A role not in the row (a legacy built-in
  role, a custom role) follows its capabilities only (``None``).
- :func:`read`: the matrix in force, cached :data:`CACHE_S` seconds per task (the writing task drops its cache at once).
  A missing row (the migration not applied) or a read error serves :data:`SEED`, the migration's seed (never "every
  tab", so a fault does not widen what a role sees). Unknown tab ids and unknown role keys are dropped.
- :func:`write`: an administrator's change (capability ``staff.admin``: the admin role only, never a custom role, it
  is in the approve class) in one transaction with its ``booking.audit_logs`` row (who, when, before, after). Role
  ``booking`` may update this row and ``workqueue`` only (trigger ``settings_update_guard``).
"""

from __future__ import annotations

import json
import logging
import time
from typing import Any

import asyncpg

from app import audit

log = logging.getLogger(__name__)

KEY = "role_tabs"
# technical-constant: how long a task may serve the matrix it read; the writing task drops it at once (bk-093 pattern)
CACHE_S = 10.0

# The tabs of the staff admin, in sidebar order (ui/local/nav.tsx). Adding a page to the sidebar adds its id here.
TABS: tuple[str, ...] = (
    "agency-billing",
    "b2b-desk",
    "agency-bookings",
    "cases",
    "proposals",
    "billing",
    "finance",
    "departures",
    "trip-checks",
    "suppliers",
    "hotels",
    "services",
    "stop-sales",
    "add-ons",
    "pricing/calculator",
    "pricing/rules",
    "pricing/agency-tiers",
    "pricing/workbench",
    "pricing/policy",
    "pricing/seasons",
    "pricing/holiday-events",
    "catalog/trip-plans",
    "catalog/destinations",
    "catalog/countries",
    "staff",
    "roles",
    "audit-log",
)
# The roles the row may list: every built-in role but admin (the bk-101 CHECK holds the same keys).
NARROWED_ROLES: tuple[str, ...] = ("sales", "contracting", "content_creator", "finance")
# The standard roles the editor shows (owner meeting 17/12): admin is fixed to every tab, the other two are edited.
EDITED_ROLES: tuple[str, ...] = ("sales", "contracting")

# The migration's seed (bk-101 section 1), in sidebar order, served when the row cannot be read.
SEED: dict[str, tuple[str, ...]] = {
    "sales": (
        "b2b-desk",
        "agency-bookings",
        "cases",
        "proposals",
        "departures",
        "trip-checks",
        "pricing/calculator",
        "catalog/trip-plans",
    ),
    "contracting": (
        "billing",
        "finance",
        "departures",
        "trip-checks",
        "suppliers",
        "hotels",
        "services",
        "stop-sales",
        "add-ons",
        "pricing/calculator",
        "pricing/rules",
        "pricing/agency-tiers",
        "pricing/workbench",
        "pricing/policy",
        "pricing/seasons",
        "pricing/holiday-events",
        "catalog/trip-plans",
        "catalog/destinations",
        "catalog/countries",
    ),
}

AUDIT_ACTION = "role_tabs.updated"
AUDIT_ENTITY = "role_tabs"
READ_SQL = "SELECT value, updated_at FROM booking.settings WHERE key = $1"
LOCK_SQL = "SELECT value FROM booking.settings WHERE key = $1 FOR UPDATE"
UPDATE_SQL = "UPDATE booking.settings SET value = $2::jsonb, updated_at = now() WHERE key = $1 RETURNING updated_at"

Matrix = dict[str, tuple[str, ...]]

_cache: dict[str, tuple[float, Matrix]] = {}


def clear_cache() -> None:
    _cache.clear()


def _known(tabs: Any) -> tuple[str, ...]:
    """The known tab ids of ``tabs``, in sidebar order, each once (anything else is dropped)."""
    if not isinstance(tabs, list | tuple):
        return ()
    wanted = {t for t in tabs if isinstance(t, str)}
    return tuple(t for t in TABS if t in wanted)


def parse(raw: Any) -> Matrix:
    """The stored value as a matrix of known roles and tabs; anything but a JSON object is the seed."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return dict(SEED)
    if not isinstance(raw, dict):
        return dict(SEED)
    return {role: _known(raw[role]) for role in NARROWED_ROLES if role in raw}


async def read(pool: asyncpg.Pool | None, *, clock: Any = time.monotonic) -> Matrix:
    """The matrix in force (cached per task; the seed when the row cannot be read, not cached)."""
    now = clock()
    hit = _cache.get(KEY)
    if hit is not None and hit[0] > now:
        return hit[1]
    if pool is None:
        return dict(SEED)
    try:
        async with pool.acquire() as conn:
            row = await conn.fetchrow(READ_SQL, KEY)
    except Exception as exc:  # noqa: BLE001 — a read fault serves the seed (never every tab) and is not cached
        log.warning("role_tabs_unreadable error=%s", type(exc).__name__)
        return dict(SEED)
    matrix = parse(row["value"]) if row is not None else dict(SEED)
    _cache[KEY] = (now + CACHE_S, matrix)
    return matrix


def tabs_in(matrix: Matrix, role: str) -> list[str] | None:
    """The tabs ``role`` sees under ``matrix``: ``None`` (no narrowing) for admin and for a role not in the matrix."""
    if role == "admin" or role not in matrix:
        return None
    return list(matrix[role])


async def tabs_for(pool: asyncpg.Pool | None, role: str) -> list[str] | None:
    """The tabs ``role`` sees now (``GET /booking/staff/me`` ``tabs``); admin never reads the row."""
    if role == "admin" or role not in NARROWED_ROLES:
        return None
    return tabs_in(await read(pool), role)


def _view(matrix: Matrix, updated_at: Any, configured: bool) -> dict[str, Any]:
    return {
        "tabs": list(TABS),
        "roles": {role: list(matrix.get(role, ())) for role in EDITED_ROLES},
        "listed": sorted(matrix),
        "configured": configured,
        "updated_at": updated_at,
    }


async def details(pool: asyncpg.Pool) -> dict[str, Any]:
    """The admin view: the known tabs, the matrix of the edited roles, when it changed."""
    async with pool.acquire() as conn:
        row = await conn.fetchrow(READ_SQL, KEY)
    if row is None:
        return _view(dict(SEED), None, False)
    return _view(parse(row["value"]), row["updated_at"], True)


class NotConfigured(Exception):  # noqa: N818 — reads as an outcome
    """The migration is not applied: there is no row to change (503)."""


class UnknownTab(ValueError):
    """A tab id the staff admin does not know (422)."""


def check(roles: dict[str, list[str]]) -> Matrix:
    """The editor's change as a matrix: only the edited roles, only known tabs (else :class:`UnknownTab`)."""
    out: Matrix = {}
    for role, tabs in roles.items():
        if role not in EDITED_ROLES:
            raise UnknownTab(f"role {role!r} is not edited here")
        unknown = sorted(set(tabs) - set(TABS))
        if unknown:
            raise UnknownTab("unknown tab(s): " + ", ".join(unknown))
        out[role] = _known(tabs)
    return out


async def write(pool: asyncpg.Pool, *, actor_ref: str, change: Matrix) -> dict[str, Any]:
    """Store ``change`` (already checked) over the row with one audit row, in one transaction; applies at once here.
    Roles the change does not name keep their stored tabs (the legacy roles the editor does not show included)."""
    async with pool.acquire() as conn, conn.transaction():
        before_raw = await conn.fetchval(LOCK_SQL, KEY)
        if before_raw is None:
            raise NotConfigured(KEY)
        before = parse(before_raw)
        after = {**before, **change}
        stored = {role: list(after[role]) for role in NARROWED_ROLES if role in after}
        await conn.fetchval(UPDATE_SQL, KEY, json.dumps(stored))
        changes = []
        for role in sorted(change):
            added = sorted(set(after[role]) - set(before.get(role, ())))
            removed = sorted(set(before.get(role, ())) - set(after[role]))
            if added or removed:
                changes.append(f"{role}: " + " ".join([*(f"+{t}" for t in added), *(f"-{t}" for t in removed)]))
        await audit.record(
            conn,
            actor_type="staff",
            actor_ref=actor_ref,
            action=AUDIT_ACTION,
            entity_type=AUDIT_ENTITY,
            entity_id=None,
            before={role: list(tabs) for role, tabs in before.items()},
            after=stored,
            entity_label="Tabs per role",
            summary="; ".join(changes) if changes else "saved without a change",
        )
    clear_cache()
    log.info("role_tabs_updated roles=%s", ",".join(sorted(change)) or "-")
    return await details(pool)
