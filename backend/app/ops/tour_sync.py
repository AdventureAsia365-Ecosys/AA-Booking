"""``bk_tour_sync_check`` (AA-1473): Booking runs its own tour sync checks as a scheduled job in ``booking.job``.

After tours change in CIS (a rewrite, a repair, an import, a retirement), what Booking derives from them must follow:
trip plans, plan days, hotel assignments, reference prices, the lifecycle events. Until AA-1473 the root tool
``tools/tour-sync`` held these queries and the agent ran them by hand in this container. Now they live here, one
read-only SELECT per file in :data:`CHECKS_DIR` (the header format of the root ``tools/tour-sync/README.md``), and this
job runs them; the root tool only reads the newest result of this kind (its ``checks/booking_scheduled_job.sql``).

- **Schedule.** :class:`CheckSchedule` (worker maintenance hook) queues one run per :data:`SLOT_SECONDS` slot while
  ``catalog.v_tour`` is readable (key ``<kind>:slot:<n>``, idempotent across workers and restarts), the slot of the
  catalogue bridge ``bk_trip_plan_sync``. The root check register (``docs/ops/check-register.json``) lists every check
  of this job with its owner role and this schedule.
- **One run** reads every check in one READ ONLY transaction under a statement timeout. A check passes at 0 (the
  ``count`` column, summed over its rows). A query that fails raises, so the runner retries the job (lessons: a job
  that swallows a per-item error never retries); a count above 0 is a finding, not a job failure: the job succeeds and
  its result says ``FAIL``.
- **Gate.** A check whose header says ``gate: no`` (the soft-key orphan counts generated from the root contract
  register, :mod:`app.ops.soft_keys`, data standards DM-4.2) is reported with its count but never makes the result
  ``FAIL``: the root tour-sync check records it as information.
- **Result** (``booking.job.result``): ``result`` (``PASS`` / ``FAIL``), ``failed`` (gated checks above 0),
  ``checked`` and one entry per check: ``id``, ``count``, ``result``, ``gate``, ``datasets``. Counts and check ids
  only, never a row value (the queries may aggregate examples; the job keeps only ``count``).
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import asyncpg

from app.catalog import liveness
from app.jobs import queue
from app.jobs.queue import Job

log = logging.getLogger(__name__)

KIND = "bk_tour_sync_check"
SCHEDULER = "system:tour_sync_check"
MAX_ATTEMPTS = 3  # technical-constant: job retries, like the other scheduled catalogue jobs (bk_trip_plan_sync)
SLOT_SECONDS = 900  # technical-constant: the catalogue bridge slot (bk_trip_plan_sync); a check never runs more often
STATEMENT_TIMEOUT_MS = 60000  # technical-constant: the root tool's per-query timeout (tools/db q_build default 60 s)
CHECKS_DIR = Path(__file__).with_name("tour_sync_checks")
TOUR_VIEW = liveness.View("catalog", "v_tour", ("source_system", "source_id"))

HEADER = re.compile(
    r"^--\s*(id|service|compares|needs_empty_queue|repair|datasets|gate|generated):\s*(.+?)\s*$",
    re.M,
)
REQUIRED = ("id", "compares", "needs_empty_queue", "repair")
# One statement, read only: the header comments, then SELECT or WITH ... SELECT; no statement separator.
FIRST_WORD = re.compile(r"\A(?:\s*--[^\n]*\n)*\s*(select|with)\b", re.I)
WRITES = re.compile(r"\b(insert|update|delete|merge|truncate|alter|create|drop|grant|revoke|copy|call|do)\b", re.I)


class CheckDefinitionError(ValueError):
    """A check file this job cannot run (bad header, not one read-only SELECT)."""


@dataclass(frozen=True)
class Check:
    id: str
    compares: str
    needs_empty_queue: bool
    repair: str
    datasets: tuple[str, ...]
    gate: bool
    sql: str


def _code(sql: str) -> str:
    """The SQL without comments and string literals, for the read-only test (a quoted word is never a keyword)."""
    no_comments = re.sub(r"--[^\n]*", " ", sql)
    return re.sub(r"'(?:[^']|'')*'", "''", no_comments)


def load(path: Path) -> Check:
    sql = path.read_text(encoding="utf-8")
    head = dict(HEADER.findall(sql))
    missing = [k for k in REQUIRED if k not in head]
    if missing:
        raise CheckDefinitionError(f"{path.name}: header without {', '.join(missing)}")
    if head["id"] != path.stem:
        raise CheckDefinitionError(f"{path.name}: the id must be the file name ({path.stem})")
    if head.get("service", "booking") != "booking":
        raise CheckDefinitionError(f"{path.name}: service is booking (this job runs in the Booking container)")
    if head["needs_empty_queue"] not in ("yes", "no") or head.get("gate", "yes") not in ("yes", "no"):
        raise CheckDefinitionError(f"{path.name}: needs_empty_queue and gate are yes | no")
    if any(" | " in v for v in head.values()):
        raise CheckDefinitionError(f"{path.name}: a header value holds ' | ' (the root tool splits output cells on it)")
    code = _code(sql).strip().rstrip(";")
    if not FIRST_WORD.match(sql) or ";" in code or WRITES.search(code):
        raise CheckDefinitionError(f"{path.name}: not one read-only SELECT")
    datasets = tuple(d.strip() for d in head.get("datasets", "").split(",") if d.strip())
    return Check(
        id=head["id"],
        compares=head["compares"],
        needs_empty_queue=head["needs_empty_queue"] == "yes",
        repair=head["repair"],
        datasets=datasets,
        gate=head.get("gate", "yes") == "yes",
        sql=sql.strip().rstrip(";"),
    )


def load_all(folder: Path | None = None) -> tuple[Check, ...]:
    folder = folder or CHECKS_DIR
    checks = tuple(load(p) for p in sorted(folder.glob("*.sql")))
    if not checks:
        raise CheckDefinitionError(f"no check in {folder}")
    return checks


def count_of(rows: list[Any], check_id: str) -> int:
    """The check's ``count``: the sum of the ``count`` column over its rows (a query may return a row per group)."""
    if not rows:
        raise CheckDefinitionError(f"{check_id}: the query returned no row (never filter the zero away)")
    if "count" not in rows[0].keys():
        raise CheckDefinitionError(f"{check_id}: the query has no column named count")
    return sum(int(r["count"] or 0) for r in rows)


async def run_checks(conn: asyncpg.Connection, checks: tuple[Check, ...]) -> list[dict[str, Any]]:
    """Every check in one READ ONLY transaction; a failing query raises (the job is retried)."""
    out = []
    async with conn.transaction(readonly=True):
        await conn.execute(f"SET LOCAL statement_timeout = {int(STATEMENT_TIMEOUT_MS)}")
        for c in checks:
            n = count_of(await conn.fetch(c.sql), c.id)
            out.append(
                {
                    "id": c.id,
                    "count": n,
                    "result": "PASS" if n == 0 else ("FAIL" if c.gate else "INFO"),
                    "gate": c.gate,
                    "datasets": ", ".join(c.datasets),
                }
            )
    return out


async def run(pool: asyncpg.Pool, folder: Path | None = None) -> dict[str, Any]:
    checks = load_all(folder or CHECKS_DIR)
    async with pool.acquire() as conn:
        rows = await run_checks(conn, checks)
    failed = sum(1 for r in rows if r["result"] == "FAIL")
    log.info("tour_sync_check checked=%s failed=%s", len(rows), failed)
    return {
        "outcome": "ok",
        "result": "FAIL" if failed else "PASS",
        "failed": failed,
        "checked": len(rows),
        "checks": rows,
    }


async def handle(pool: asyncpg.Pool, job: Job) -> dict[str, Any]:
    return {"trigger": (job.payload or {}).get("trigger"), **await run(pool)}


HANDLERS = {KIND: handle}


def schedule_key(at: datetime) -> str:
    return f"{KIND}:slot:{int(at.timestamp()) // SLOT_SECONDS}"


class CheckSchedule:
    """Worker maintenance hook: one ``bk_tour_sync_check`` run per :data:`SLOT_SECONDS` slot while ``catalog.v_tour``
    is readable (feature detection cached by :func:`app.catalog.liveness.view_ready`)."""

    def __init__(self, now: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self._now = now
        self._done_slot: str | None = None

    async def __call__(self, pool: asyncpg.Pool) -> str | None:
        key = schedule_key(self._now())
        if self._done_slot == key:
            return None
        async with pool.acquire() as conn:
            if not await liveness.view_ready(conn, TOUR_VIEW):
                return None
        job_id = await queue.enqueue(
            pool, KIND, {"trigger": "schedule"}, idempotency_key=key, max_attempts=MAX_ATTEMPTS, created_by=SCHEDULER
        )
        self._done_slot = key
        return job_id
