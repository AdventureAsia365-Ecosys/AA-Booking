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

**Tabs per role** (AA-1390). A queue is answered only when the page it opens is one of the person's tabs
(:data:`QUEUE_TABS`; :func:`app.role_tabs.tabs_for`, the same call as ``GET /booking/staff/me``), so another app never
links to a page the staff admin hides from that person. My work itself does not narrow by tab.

**Read only.** One ``READ ONLY`` transaction with ``statement_timeout`` :data:`STATEMENT_TIMEOUT_MS`, one savepoint
per counter: a counter that times out or fails answers ``available: false``, the others still count.

**One deadline** (:data:`COUNT_DEADLINE_MS`): the counters share one budget a little under the relay's 2 s timeout;
each counter's ``statement_timeout`` is the smaller of :data:`STATEMENT_TIMEOUT_MS` and what is left, and a counter that
would start after the deadline is not run (``available: false``).

**Switch and limits** (:class:`Limits`): the dedicated settings row ``booking.settings`` ``workqueue`` (bk-093,
:mod:`app.workqueue_settings`: admin only, audited, one action, clamped). **Phase B fence:** outside dev / test / local
the switch reads as off whatever the row says until :data:`PHASE_B_LIVE` (root ADR 0025 Phase B: the audience-bound
token and ``forbid_aud`` live in every verifier copy). The rate windows are in memory per ECS task (the effective limit
is the number of tasks times the value); both are checked before either is counted, so one person over their limit
never spends the peer client's budget.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any, Literal

import asyncpg
import jwt
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app import my_work, role_tabs, workqueue_settings
from app.auth import admin_mfa, custom_roles, e2e_owner, e2e_staff, pilot_fence
from app.auth import staff as staff_auth
from app.errors import Unavailable
from app.rate_window import MinuteWindow  # AA-1411: shared with the DMC answer link

log = logging.getLogger(__name__)

CONTRACT = "workqueue.counts.v1"
APP = "booking"
GRANTED, NONE, LINK_REQUIRED, MFA_REQUIRED = "granted", "none", "link_required", "mfa_required"
STATEMENT_TIMEOUT_MS = 1500  # technical-constant: one counter statement (ADR 0025 6.4); the relay waits 2 s
MAX_COUNT = 100_000  # technical-constant: the contract's bound on one count (workqueue.counts.v1)
DEV_ENVIRONMENTS = frozenset({"dev", "test", "local"})
# technical-constant: every counter of one request together, under the relay's 2 s timeout (the rest answer unavailable)
COUNT_DEADLINE_MS = 1800
MIN_COUNTER_MS = 50  # technical-constant: below this many milliseconds left a counter is not started
# Root ADR 0025 Phase B (audience-bound token, forbid_aud live in all four verifier copies): until it is live, the serve
# switch reads as off outside dev / test / local, whatever the settings row says. True only in the Phase B PR set.
PHASE_B_LIVE = False
# A token holding it lets its holder enrol an authenticator: neither served nor relayed (ADR 0025 6.3).
SELF_SERVICE_SCOPE = "aws.cognito.signin.user.admin"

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
    "cancellations_contract_mismatch": ("watch", False),  # AA-1416 (replaces the AA-1412 AA-loss row)
}

# AA-1390: the tab (app.role_tabs.TABS) of the page each queue opens. The same answer as frontend/lib/rbac.ts tabOf on
# the registry path; a test compares the two.
QUEUE_TABS: dict[str, str] = {
    "my_open_cases": "cases",
    "trip_checks_overdue": "trip-checks",
    "trip_checks_unassigned": "trip-checks",
    "b2b_on_request": "b2b-desk",
    "supplier_bills_overdue": "billing",
    "supplier_bills_due_soon": "billing",
    "agency_invoices_overdue": "agency-billing",
    "contracts_ending_soon": "suppliers",
    "supplier_bills_to_approve": "billing",
    "supplier_bills_to_pay": "billing",
    "agency_payments_to_approve": "agency-billing",
    "stop_sales_to_review": "stop-sales",
    "suppliers_to_activate": "suppliers",
    "billing_changes_to_approve": "agency-billing",
    "supplier_bank_to_approve": "suppliers",
    "price_versions_to_approve": "pricing/workbench",
    "addons_to_publish": "add-ons",
    "season_changes_to_approve": "pricing/seasons",
    "holiday_events_to_approve": "pricing/holiday-events",
    "owner_self_approvals": "audit-log",
    "cancellations_contract_mismatch": "audit-log",
}

# My work tiles that stay Booking-only: never served to a peer app's Today (not in the root registry).
# AA-1405 v1: the "Decided by rules" watch row is for Booking's own Today only.
# AA-1446: the price versions ending soon are Booking's own pricing work (not in the root registry v1).
LOCAL_ONLY = frozenset({"rule_decisions", "price_versions_ending"})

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
    async def current(cls, environment: str, pool: asyncpg.Pool | None) -> Limits:
        """The settings row in force (off when unreadable); off outside Dev until Phase B."""
        values = await workqueue_settings.read(pool)
        dev = (environment or "").strip().lower() in DEV_ENVIRONMENTS
        return cls(
            serve_enabled=values.serve_enabled and (dev or PHASE_B_LIVE),
            per_person=values.serve_per_minute,
            per_client=values.serve_per_client_per_minute,
        )


def unverified_claims(token: str) -> dict[str, Any]:
    """The payload WITHOUT any check: only to word a refusal or read the scope of a token already verified."""
    try:
        claims = jwt.decode(token, options={"verify_signature": False})
    except jwt.PyJWTError:
        return {}
    return claims if isinstance(claims, dict) else {}


def self_service_scope(token: str) -> bool:
    scope = unverified_claims(token).get("scope")
    if scope is None:
        return False
    return not isinstance(scope, str) or SELF_SERVICE_SCOPE in scope.split()


LIMITER = MinuteWindow()


def rate_limited(iss: str, sub: str, client_id: str, limits: Limits) -> int | None:
    """Retry-After seconds when the person or the peer client is over its limit this minute, else None (the person's
    window first; a refusal counts in neither)."""
    return LIMITER.hit_all([(f"person|{iss}|{sub}", limits.per_person), (f"client|{client_id}", limits.per_client)])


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
    """The person's queues whose page is one of their tabs, counted in one READ ONLY transaction (one savepoint per
    counter). The tabs are read first, on their own connection; an unreadable row serves the seed, never every tab."""
    tabs = await role_tabs.tabs_for(pool, staff.role)
    tiles = [t for t in my_work.tiles_for(staff) if t.key in QUEUES and (tabs is None or QUEUE_TABS[t.key] in tabs)]
    if not tiles:
        return []
    custom_roles.VIEWING.set(False)
    out: list[dict[str, Any]] = []
    deadline = time.monotonic() + COUNT_DEADLINE_MS / 1000
    async with pool.acquire() as conn, conn.transaction(readonly=True):
        for tile in tiles:
            left_ms = int((deadline - time.monotonic()) * 1000)
            if left_ms < MIN_COUNTER_MS:
                log.warning("workqueue_counts_queue_unavailable app=%s queue=%s error=deadline", APP, tile.key)
                out.append(_queue(tile.key, None, False))
                continue
            await conn.execute(f"SET LOCAL statement_timeout = {min(STATEMENT_TIMEOUT_MS, left_ms)}")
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
