"""AA-1389 — Booking open-item counts for another app's Today (root ADR 0025 decision 6, ``workqueue.counts.v1``).

The route (``app.routers.workqueue``) verifies the peer token (WORKFORCE x {cis-admin, crm-staff}, its own verifier);
this module answers what waits for that person in Booking, counts only.

**The person, read only** (:func:`resolve_serve`, ADR 0025 6.4 "mode serve"). The refusal steps of
:func:`app.auth.staff.current_staff` in the same order, with the same helpers, and without any write: the Dev-only E2E
owner and E2E writer checks, the Booking role from the ``booking-*`` group (or the custom role of ``booking-custom``),
the pilot fence, the administrator MFA check; then the ``booking.staff_users`` row by ``(cognito_iss, cognito_sub)``
only: no INSERT, no role sync, no ``last_seen_at``, no audit row. Outcomes: no Booking role, a refused E2E identity or
pilot fence, an inactive row -> ``none``; no row (never signed in to Booking) -> ``link_required``; the MFA rule ->
``mfa_required``; a custom role that cannot be read -> 503 (never 0).

**Queues.** :func:`app.my_work.tiles_for` (the My work tiles of the same :meth:`Staff.can` capabilities), each counted
by the tile's own counter, the WHERE of the list it opens. Only keys of the registry (:data:`QUEUES`, the Booking block
of the root ``docs/contracts/rules/workqueue.registry.v1.json``, byte copy in this repo; a test keeps them in step). A
queue whose items are all overdue answers ``late`` = ``counted``; the others have no due-date concept (null).

**Read only.** One ``READ ONLY`` transaction with ``statement_timeout`` :data:`STATEMENT_TIMEOUT_MS`, one savepoint
per counter: a counter that times out or fails answers ``available: false``, the others still count.

**Switch and limits** (:class:`Limits`): serve on in dev / test / local only until the workqueue settings row
exists (ADR 0025 6.7, a later slice), per person 30 and per peer client 300 requests a minute; the window is in memory
per ECS task (the effective limit is the number of tasks times the value).
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any, Literal

import asyncpg
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app import my_work
from app.auth import admin_mfa, custom_roles, e2e_owner, e2e_staff, pilot_fence
from app.auth import staff as staff_auth
from app.errors import Unavailable

log = logging.getLogger(__name__)

CONTRACT = "workqueue.counts.v1"
APP = "booking"
GRANTED, NONE, LINK_REQUIRED, MFA_REQUIRED = "granted", "none", "link_required", "mfa_required"
STATEMENT_TIMEOUT_MS = 1500  # technical-constant: one counter statement (ADR 0025 6.4); the relay waits 2 s
MAX_COUNT = 100_000  # technical-constant: the contract's bound on one count (workqueue.counts.v1)
DEV_ENVIRONMENTS = frozenset({"dev", "test", "local"})

# The Booking block of the root registry: key -> (band, every item counted is late).
QUEUES: dict[str, tuple[str, bool]] = {
    "my_open_cases": ("do", False),
    "trip_checks_overdue": ("late", True),
    "trip_checks_unassigned": ("late", True),
    "b2b_on_request": ("do", False),
    "supplier_bills_overdue": ("late", True),
    "supplier_bills_due_soon": ("do", False),
    "agency_invoices_overdue": ("late", True),
    "contracts_ending_soon": ("watch", False),
    "supplier_bills_to_approve": ("decide", False),
    "supplier_bills_to_pay": ("decide", False),
    "agency_payments_to_approve": ("decide", False),
    "stop_sales_to_review": ("decide", False),
    "suppliers_to_activate": ("decide", False),
    "billing_changes_to_approve": ("decide", False),
    "supplier_bank_to_approve": ("decide", False),
    "price_versions_to_approve": ("decide", False),
    "addons_to_publish": ("decide", False),
    "season_changes_to_approve": ("decide", False),
    "holiday_events_to_approve": ("decide", False),
    "owner_self_approvals": ("watch", False),
}

ROW_SQL = (
    f"SELECT {staff_auth.STAFF_COLUMNS} FROM booking.staff_users "  # noqa: S608 — constants only
    "WHERE cognito_iss = $1 AND cognito_sub = $2"
)


class QueueCount(BaseModel):
    """One queue of the contract (documents the route; the handler builds plain dicts of the same shape)."""

    model_config = ConfigDict(extra="forbid")
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{1,63}$")
    band: Literal["late", "due_today", "decide", "do", "watch"]
    counted: int | None = Field(default=None, ge=0, le=MAX_COUNT)
    late: int | None = Field(default=None, ge=0, le=MAX_COUNT)
    due_today: int | None = Field(default=None, ge=0, le=MAX_COUNT)
    available: bool


class WorkqueueCounts(BaseModel):
    """``workqueue.counts.v1``: counts only, never money, names, ids, links or free text."""

    model_config = ConfigDict(extra="forbid")
    contract: Literal["workqueue.counts.v1"] = CONTRACT
    app: Literal["cis", "booking", "partner"] = APP
    checked_at: str
    access: Literal["granted", "none", "link_required", "mfa_required"]
    queues: list[QueueCount] = Field(default_factory=list, max_length=64)


class ServeUnavailable(Exception):  # noqa: N818 — reads as an outcome
    """The person's grants cannot be read (a custom role view down): 503, never a count of 0."""


@dataclass(frozen=True)
class Limits:
    serve_enabled: bool
    per_person: int
    per_client: int

    @classmethod
    def current(cls, environment: str) -> Limits:
        return cls(serve_enabled=(environment or "").strip().lower() in DEV_ENVIRONMENTS, per_person=30, per_client=300)


class MinuteWindow:
    """Fixed one-minute windows per key, in memory (bounded: cleared when it grows past ``max_keys``)."""

    def __init__(self, max_keys: int = 10_000, clock: Any = time.time) -> None:
        self._counts: dict[str, tuple[int, int]] = {}
        self._max = max_keys
        self._clock = clock

    def hit(self, key: str, limit: int) -> int | None:
        """None when allowed, else the seconds until the window ends (Retry-After)."""
        now = self._clock()
        minute = int(now // 60)
        window, count = self._counts.get(key, (minute, 0))
        if window != minute:
            window, count = minute, 0
        if count >= limit:
            return max(1, 60 - int(now) % 60)
        if len(self._counts) >= self._max and key not in self._counts:
            self._counts.clear()
        self._counts[key] = (window, count + 1)
        return None

    def clear(self) -> None:
        self._counts.clear()


LIMITER = MinuteWindow()


def rate_limited(iss: str, sub: str, client_id: str, limits: Limits) -> int | None:
    return LIMITER.hit(f"client|{client_id}", limits.per_client) or LIMITER.hit(
        f"person|{iss}|{sub}", limits.per_person
    )


@dataclass(frozen=True)
class Resolved:
    access: str
    reason: str
    staff: staff_auth.Staff | None = None


def _e2e_checks(principal: Any, path: str) -> tuple[bool, e2e_staff.E2EWriter | None]:
    """The checks of current_staff that need no database (403 HTTPException on refusal)."""
    is_owner = e2e_owner.check_session(principal.email, principal.groups)
    writer = e2e_staff.writer_for(principal.email)
    if writer is not None:
        e2e_staff.check_session(writer, principal.groups, "GET", None, path)
    return is_owner, writer


async def resolve_serve(pool: asyncpg.Pool, principal: Any, token: str, path: str) -> Resolved:
    """The person behind a verified peer token, read only (see the module docstring)."""
    try:
        is_owner, writer = _e2e_checks(principal, path)
        role = staff_auth.booking_role(principal.groups)
        if role is None and custom_roles.CUSTOM_GROUP not in principal.groups:
            return Resolved(NONE, "no_booking_role")
        await pilot_fence.check(pool, principal.email, sub=principal.sub)
        custom = None
        if role is None:
            custom = await custom_roles.resolve(pool, principal.sub)
            role = custom.code
        exempt = writer is not None or staff_auth.is_e2e_test_principal(principal) or is_owner
        await admin_mfa.check_session(pool, principal, token, role=role, exempt=exempt)
    except HTTPException as exc:
        detail = str(exc.detail)
        if detail == custom_roles.UNAVAILABLE:
            raise ServeUnavailable(detail) from exc
        return Resolved(MFA_REQUIRED if detail == admin_mfa.MFA_REQUIRED else NONE, detail)
    async with pool.acquire() as conn:
        row = await conn.fetchrow(ROW_SQL, principal.iss, principal.sub)
    if row is None:
        return Resolved(LINK_REQUIRED, "no_staff_row")
    staff = replace(staff_auth.Staff.from_row(row), role=role)
    staff = staff_auth._session(staff, custom=custom, preview=False, writer=None, method="GET", route=None)
    if not staff.active:
        return Resolved(NONE, "staff_inactive")
    return Resolved(GRANTED, "ok", staff)


def _count(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return max(0, min(MAX_COUNT, int(value)))
    except (TypeError, ValueError):
        return None


def _queue(key: str, counted: int | None, available: bool) -> dict[str, Any]:
    band, all_late = QUEUES[key]
    counted = counted if available else None
    return {
        "key": key,
        "band": band,
        "counted": counted,
        "late": counted if all_late else None,
        "due_today": None,
        "available": available,
    }


async def count_queues(pool: asyncpg.Pool, staff: staff_auth.Staff) -> list[dict[str, Any]]:
    """The person's queues, counted in one READ ONLY transaction (one savepoint per counter)."""
    tiles = [t for t in my_work.tiles_for(staff) if t.key in QUEUES]
    if not tiles:
        return []
    custom_roles.VIEWING.set(False)
    out: list[dict[str, Any]] = []
    async with pool.acquire() as conn, conn.transaction(readonly=True):
        await conn.execute(f"SET LOCAL statement_timeout = {STATEMENT_TIMEOUT_MS}")
        for tile in tiles:
            try:
                async with conn.transaction():
                    got = await tile.count(conn, staff)
            except (asyncpg.PostgresError, asyncpg.InterfaceError, Unavailable) as exc:
                log.warning(
                    "workqueue_counts_queue_unavailable app=%s queue=%s error=%s", APP, tile.key, type(exc).__name__
                )
                out.append(_queue(tile.key, None, False))
                continue
            out.append(_queue(tile.key, _count(got.get("count")), True))
    return out


def body(access: str, queues: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "contract": CONTRACT,
        "app": APP,
        "checked_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "access": access,
        "queues": queues,
    }
