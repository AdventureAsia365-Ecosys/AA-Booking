"""AA-1389 / AA-1390 — the switches and limits of the cross-app counts (root ADR 0025 6.7, threat T17): the serve side
``GET /booking/workqueue/v1/counts`` and the relay side ``GET /booking/today/peers`` (:mod:`app.workqueue_peers`).

One dedicated row, ``booking.settings`` key ``workqueue`` (bk-093), never the maker-checker pricing policy: turning
the edge OFF is one administrator action that applies at once (no second approver, no effective date), so the tech
lead cuts it without a deploy.

- :func:`read`: the values in force, cached :data:`CACHE_S` seconds per task (the task that wrote them drops its cache
  at once; another task sees an "off" within the cache window). A missing row or a read error is **off** (fail
  closed); the numbers are clamped to :data:`PERSON_BOUNDS` / :data:`CLIENT_BOUNDS` whatever is stored (bk-093's CHECK
  holds the same bounds). A missing ``relay_enabled`` (bk-113 keys are optional) is off, a missing relay limit its seed.
- :func:`write`: an administrator's change (capability ``workqueue.approve``, admin only, never a custom role) in one
  transaction with its ``booking.audit_logs`` row (who, when, before, after). Role ``booking`` may update this one row
  only (bk-093 trigger ``settings_update_guard``). A key the caller leaves out keeps its stored value, read under the
  row lock, so a page that knows the serve keys only never drops the relay keys.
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
PERSON_BOUNDS = (1, 120)  # technical-constant: root ADR 0025 6.7 clamp of serve_per_minute (bk-093 CHECK)
CLIENT_BOUNDS = (10, 3000)  # technical-constant: the per-client clamp, ten times the person range (bk-093 CHECK)
FRESH_BOUNDS = (10, 300)  # technical-constant: ADR 0025 6.7 clamp of relay_fresh_s, seconds (bk-113 CHECK)
STALE_BOUNDS = (0, 900)  # technical-constant: ADR 0025 6.7 clamp of relay_stale_max_s, seconds (bk-113 CHECK)
TIMEOUT_BOUNDS = (500, 3000)  # technical-constant: the clamp of relay_timeout_ms, under the proxy's 10 s (bk-113 CHECK)
PARALLEL_BOUNDS = (1, 32)  # technical-constant: the clamp of relay_max_parallel, calls to one peer (bk-113 CHECK)
NUMBERS: dict[str, tuple[int, int]] = {
    "serve_per_minute": PERSON_BOUNDS,
    "serve_per_client_per_minute": CLIENT_BOUNDS,
    "relay_fresh_s": FRESH_BOUNDS,
    "relay_stale_max_s": STALE_BOUNDS,
    "relay_timeout_ms": TIMEOUT_BOUNDS,
    "relay_max_parallel": PARALLEL_BOUNDS,
}
SEED = {
    "serve_enabled": True,
    "serve_per_minute": 30,
    "serve_per_client_per_minute": 300,
    "relay_enabled": True,
    "relay_fresh_s": 60,
    "relay_stale_max_s": 900,
    "relay_timeout_ms": 2000,
    "relay_max_parallel": 8,
}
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
    relay_enabled: bool
    relay_fresh_s: int
    relay_stale_max_s: int
    relay_timeout_ms: int
    relay_max_parallel: int


OFF = Values(**{**SEED, "serve_enabled": False, "relay_enabled": False})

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
    """The stored value as :class:`Values`: a side is on only when its switch is stored as a real ``true``."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return OFF
    if not isinstance(raw, dict):
        return OFF
    return Values(
        serve_enabled=raw.get("serve_enabled") is True,
        relay_enabled=raw.get("relay_enabled") is True,
        **{name: _clamp(raw.get(name), bounds, SEED[name]) for name, bounds in NUMBERS.items()},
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
        "bounds": {name: list(bounds) for name, bounds in NUMBERS.items()},
    }


class NotConfigured(Exception):  # noqa: N818 — reads as an outcome
    """bk-093 is not applied: there is no row to change (503)."""


def _summary(changed: list[str], after: dict[str, Any]) -> str:
    """The audit row in words: a switch first (each side by its own words), else the limits that changed."""
    switches = [
        words + ("on" if after[name] else "off")
        for name, words in (("serve_enabled", "switched "), ("relay_enabled", "relay switched "))
        if name in changed
    ]
    if switches:
        return ", ".join(switches)
    return "changed " + ", ".join(changed) if changed else "saved without a change"


async def write(pool: asyncpg.Pool, *, actor_ref: str, changes: dict[str, Any]) -> dict[str, Any]:
    """Store ``changes`` (already validated) over the stored values, with one audit row, in one transaction; this task
    applies it at once. All eight keys are stored, as clamped: a missing ``relay_enabled`` becomes a stored false."""
    async with pool.acquire() as conn, conn.transaction():
        before_raw = await conn.fetchval(LOCK_SQL, KEY)
        if before_raw is None:
            raise NotConfigured(KEY)
        before = asdict(parse(before_raw))
        after = asdict(parse({**before, **changes}))
        await conn.fetchval(UPDATE_SQL, KEY, json.dumps(after))
        changed = sorted(k for k in after if after[k] != before[k])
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
            summary=_summary(changed, after),
        )
    clear_cache()
    log.info(
        "workqueue_settings_updated changed=%s serve_enabled=%s relay_enabled=%s",
        ",".join(changed) or "-",
        after["serve_enabled"],
        after["relay_enabled"],
    )
    return await details(pool)
