"""AA-1389 — the switch and the limits of ``GET /booking/workqueue/v1/counts`` (root ADR 0025 6.7, threat T17).

One dedicated row, ``booking.settings`` key ``workqueue`` (bk-092), never the maker-checker pricing policy: turning
the edge OFF is one administrator action that applies at once (no second approver, no effective date), so the tech
lead cuts it without a deploy.

- :func:`read`: the values in force, cached :data:`CACHE_S` seconds per task (the task that wrote them drops its cache
  at once; another task sees an "off" within the cache window). A missing row or a read error is **off** (fail
  closed); the numbers are clamped to :data:`PERSON_BOUNDS` / :data:`CLIENT_BOUNDS` whatever is stored (bk-092's CHECK
  holds the same bounds).
- :func:`write`: an administrator's change (capability ``workqueue.approve``, admin only, never a custom role) in one
  transaction with its ``booking.audit_logs`` row (who, when, before, after). Role ``booking`` may update this one row
  only (bk-092 trigger ``settings_update_guard``).
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import asdict, dataclass
from typing import Any

import asyncpg

from app import audit

log = logging.getLogger(__name__)

KEY = "workqueue"
# technical-constant: how long a task may serve the switch it read; the writing task drops it at once (ADR 0025 6.7)
CACHE_S = 10.0
PERSON_BOUNDS = (1, 120)  # technical-constant: root ADR 0025 6.7 clamp of serve_per_minute (bk-092 CHECK)
CLIENT_BOUNDS = (10, 3000)  # technical-constant: the per-client clamp, ten times the person range (bk-092 CHECK)
SEED = {"serve_enabled": True, "serve_per_minute": 30, "serve_per_client_per_minute": 300}
AUDIT_ACTION = "workqueue_settings.updated"
AUDIT_ENTITY = "workqueue_settings"
READ_SQL = "SELECT value, updated_at FROM booking.settings WHERE key = $1"
LOCK_SQL = "SELECT value FROM booking.settings WHERE key = $1 FOR UPDATE"
UPDATE_SQL = "UPDATE booking.settings SET value = $2::jsonb, updated_at = now() WHERE key = $1 RETURNING updated_at"


@dataclass(frozen=True)
class Values:
    serve_enabled: bool
    serve_per_minute: int
    serve_per_client_per_minute: int


OFF = Values(serve_enabled=False, serve_per_minute=SEED["serve_per_minute"],
             serve_per_client_per_minute=SEED["serve_per_client_per_minute"])  # fmt: skip

_cache: dict[str, tuple[float, Values]] = {}


def clear_cache() -> None:
    _cache.clear()


def _clamp(value: Any, bounds: tuple[int, int], default: int) -> int:
    if isinstance(value, bool):
        return default
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(bounds[0], min(bounds[1], number))


def parse(raw: Any) -> Values:
    """The stored value as :class:`Values`: anything but a JSON object with ``serve_enabled`` true is off."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return OFF
    if not isinstance(raw, dict):
        return OFF
    return Values(
        serve_enabled=raw.get("serve_enabled") is True,
        serve_per_minute=_clamp(raw.get("serve_per_minute"), PERSON_BOUNDS, SEED["serve_per_minute"]),
        serve_per_client_per_minute=_clamp(
            raw.get("serve_per_client_per_minute"), CLIENT_BOUNDS, SEED["serve_per_client_per_minute"]
        ),
    )


async def read(pool: asyncpg.Pool | None, *, clock: Any = time.monotonic) -> Values:
    """The values in force (cached per task; off when the row cannot be read)."""
    now = clock()
    hit = _cache.get(KEY)
    if hit is not None and hit[0] > now:
        return hit[1]
    if pool is None:
        return OFF
    try:
        async with pool.acquire() as conn:
            row = await conn.fetchrow(READ_SQL, KEY)
    except Exception as exc:  # noqa: BLE001 — a read fault never opens the route (and is not cached)
        log.warning("workqueue_settings_unreadable error=%s", type(exc).__name__)
        return OFF
    values = parse(row["value"]) if row is not None else OFF
    _cache[KEY] = (now + CACHE_S, values)
    return values


async def details(pool: asyncpg.Pool) -> dict[str, Any]:
    """The admin view: the stored values (clamped as in force), when they changed, and the bounds."""
    async with pool.acquire() as conn:
        row = await conn.fetchrow(READ_SQL, KEY)
    values = parse(row["value"]) if row is not None else OFF
    return {
        **asdict(values),
        "configured": row is not None,
        "updated_at": row["updated_at"] if row is not None else None,
        "bounds": {"serve_per_minute": list(PERSON_BOUNDS), "serve_per_client_per_minute": list(CLIENT_BOUNDS)},
    }


class NotConfigured(Exception):  # noqa: N818 — reads as an outcome
    """bk-092 is not applied: there is no row to change (503)."""


async def write(pool: asyncpg.Pool, *, actor_ref: str, values: Values) -> dict[str, Any]:
    """Store ``values`` (already validated) with one audit row, in one transaction; this task applies it at once."""
    after = asdict(values)
    async with pool.acquire() as conn, conn.transaction():
        before_raw = await conn.fetchval(LOCK_SQL, KEY)
        if before_raw is None:
            raise NotConfigured(KEY)
        before = asdict(parse(before_raw))
        await conn.fetchval(UPDATE_SQL, KEY, json.dumps(after))
        changed = sorted(k for k in after if after[k] != before.get(k))
        await audit.record(
            conn,
            actor_type="staff",
            actor_ref=actor_ref,
            action=AUDIT_ACTION,
            entity_type=AUDIT_ENTITY,
            entity_id=None,
            before=before,
            after=after,
            entity_label="Cross-app counts",
            summary=("switched " + ("on" if values.serve_enabled else "off"))
            if "serve_enabled" in changed
            else ("changed " + ", ".join(changed) if changed else "saved without a change"),
        )
    clear_cache()
    log.info("workqueue_settings_updated changed=%s serve_enabled=%s", ",".join(changed) or "-", values.serve_enabled)
    return await details(pool)
