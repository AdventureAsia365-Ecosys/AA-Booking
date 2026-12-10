"""The daily alert of open lines near travel (AA-1363 scope 4, bk-094; S302 gap analysis 2.3 "warning of open lines
within 14 days of departure").

**The job** ``bk_open_lines_alert`` runs once per UTC day (:class:`OpenLinesDailySchedule`, first worker pass at or
after the daily slot of the operations jobs; idempotency key ``<kind>:<UTC date>``) and can be queued by hand
(``POST /booking/open-lines-alert/runs``, ``ops.write``). Payloads carry ids only (DM-6.3): ``trigger``, ``dry_run``
and, for a manual run, ``case_ids`` (at most :data:`app.ops.lifecycle.MAX_CASE_IDS` trip case UUIDs: the Dev live check
on a synthetic case). Results carry case codes and counts only.

**Which trips**: B2B trip cases still before travel (``confirmed``, ``supplier_confirming``, ``pre_departure``) whose
start date falls from today to today + ``open_lines_alert_days`` (Pricing > Policy, seeded 14 by bk-094; dates in the
ops time zone) and that have an open line: a row of ``booking.v_trip_case_supply_blockers`` (an agency line still on
the desk, a part-less tour line without a confirmed booking, a waiting supplier booking, an item or tour component
with no booking), or, once the reconfirmation window opened (``start_date - supplier_reconfirm_days``), a confirmed
supplier booking of the travel window not (re)confirmed in it.

**The alert**: one staff notification ``trip_case.open_lines`` per case and ops day (the shared queue, the existing
staff alert path :func:`app.notifications.service.notify_staff_once`; ``reminder_key`` ``open_lines:<ops date>``, so a
second run the same day writes nothing and the next day reminds again while lines stay open). It names the open lines
(at most :data:`app.ops.travel_gates.MAX_NAMED`, by kind and ref: line refs, booking codes, item positions; never a
traveller) and the days left. A DRY RUN (manual default) writes nothing but its result. No value in force = the run
fails (no fallback number in code), the runner retries.
"""

from __future__ import annotations

import json
import logging
import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any

import asyncpg

from app import audit
from app.auth.staff import Staff
from app.jobs import queue
from app.jobs.queue import Job
from app.jobs.worker import Handler, PermanentError
from app.notifications import service as notifications
from app.ops import lifecycle
from app.ops.travel_gates import (
    ALERT_KIND,
    BLOCKING_ARRAY,
    MAX_NAMED,
    RECONFIRM_DAYS,
    UNRECONFIRMED_ARRAY,
    blocking_text,
)
from app.pricing import policy_values

log = logging.getLogger(__name__)

KIND = ALERT_KIND
ALERT_DAYS = "open_lines_alert_days"  # Pricing > Policy (bk-094)
NOTIFICATION_TYPE = "trip_case.open_lines"
SCHEDULER = "scheduler:aa1363-open-lines"
MAX_ATTEMPTS = lifecycle.MAX_ATTEMPTS
BEFORE_TRAVEL = ("confirmed", "supplier_confirming", "pre_departure")
MAX_CASES = 500  # technical-constant: one run's batch of trips (tens on Dev; the next day picks up the rest)
CASES_SQL = f"""
SELECT tc.id::text AS id, tc.code, tc.start_date, tc.status, {BLOCKING_ARRAY} AS blocking,
       CASE WHEN tc.start_date - $2::int <= $1::date THEN {UNRECONFIRMED_ARRAY} ELSE ARRAY[]::text[] END
           AS unreconfirmed
  FROM booking.trip_cases tc
 WHERE tc.deleted_at IS NULL AND tc.channel = 'b2b' AND tc.status = ANY($4::text[])
   AND tc.start_date BETWEEN $1::date AND $1::date + $5::int
   AND ($6::uuid[] IS NULL OR tc.id = ANY($6::uuid[]))
 ORDER BY tc.start_date, tc.code
 LIMIT $7
"""  # noqa: S608 — constant fragments; $2 = reconfirm days, $3 = ops time zone (the fragment's parameters)


def _case_ids(payload: dict[str, Any]) -> list[str] | None:
    raw = payload.get("case_ids")
    if raw is None:
        return None
    if not isinstance(raw, list) or not raw or len(raw) > lifecycle.MAX_CASE_IDS:
        raise PermanentError(f"case_ids must be a list of 1..{lifecycle.MAX_CASE_IDS} trip case ids")
    try:
        return sorted({str(uuid.UUID(str(v))) for v in raw})
    except ValueError as exc:
        raise PermanentError("case_ids must be trip case UUIDs") from exc


def alert_text(row: Any, today: date) -> tuple[str, str, list[str]]:
    """(title, message, the open lines named) of one trip's alert."""
    lines = [blocking_text(item) for item in row["blocking"] or ()]
    lines += [f"{code} not reconfirmed before travel" for code in row["unreconfirmed"] or ()]
    days = (row["start_date"] - today).days
    when = "today" if days == 0 else f"in {days} day{'s' if days != 1 else ''}"
    title = f"{row['code']}: {len(lines)} open line(s), travel {when}"[:200]
    named = "; ".join(lines[:MAX_NAMED]) + ("; …" if len(lines) > MAX_NAMED else "")
    message = (
        f"Travel starts {row['start_date'].isoformat()}. Close these before the trip can go on: {named}. Answer the "
        "agency on the B2B desk, book or confirm the suppliers on the case's Suppliers tab, and reconfirm them."
    )
    return title, message, lines


async def run_alert(
    pool: asyncpg.Pool, *, dry_run: bool, case_ids: list[str] | None = None, today: date | None = None
) -> dict[str, Any]:
    """One pass: alert staff once per trip (and ops day) about the open lines of every trip starting soon."""
    async with pool.acquire() as conn:
        tz = await lifecycle.ops_timezone(conn)
        if today is None:
            today = await lifecycle.ops_today(conn, tz)
        values = await policy_values.require(conn, await policy_values.today_utc(conn), ALERT_DAYS, RECONFIRM_DAYS)
    window, reconfirm = values.integer(ALERT_DAYS), values.integer(RECONFIRM_DAYS)
    listed: list[dict[str, Any]] = []
    checked = notified = with_lines = 0
    async with pool.acquire() as conn, conn.transaction():
        rows = await conn.fetch(CASES_SQL, today, reconfirm, tz, list(BEFORE_TRAVEL), window, case_ids, MAX_CASES)
        for row in rows:
            checked += 1
            title, message, lines = alert_text(row, today)
            if not lines:
                continue
            with_lines += 1
            if len(listed) < lifecycle.MAX_LISTED:
                listed.append({"code": row["code"], "start_date": row["start_date"].isoformat(), "open": len(lines)})
            if dry_run:
                continue
            if await notifications.notify_staff_once(
                conn,
                type=NOTIFICATION_TYPE,
                title=title,
                message=message,
                entity_type="trip_case",
                entity_id=row["id"],
                reminder_key=f"open_lines:{today.isoformat()}",
                data={
                    "code": row["code"],
                    "start_date": row["start_date"].isoformat(),
                    "open": len(lines),
                    "lines": list(row["blocking"] or ())[:MAX_NAMED],
                    "unreconfirmed": list(row["unreconfirmed"] or ())[:MAX_NAMED],
                },
            ):
                notified += 1
    return {
        "mode": "dry_run" if dry_run else "live",
        "today": today.isoformat(),
        "timezone": tz,
        "window_days": window,
        "reconfirm_days": reconfirm,
        "scoped": case_ids is not None,
        "cases_checked": checked,
        "cases_with_open_lines": with_lines,
        "notified": notified,
        "cases": listed,
    }


async def handle(pool: asyncpg.Pool, job: Job) -> dict[str, Any]:
    """Scheduled runs are live (an alert only: nothing to undo); a manual run is a DRY RUN unless it says otherwise."""
    payload = job.payload or {}
    scheduled = payload.get("trigger") == "schedule"
    dry_run = False if scheduled else payload.get("dry_run", True) is not False
    result = await run_alert(pool, dry_run=dry_run, case_ids=_case_ids(payload))
    result["trigger"] = payload.get("trigger", "manual")
    log.info(
        "open_lines_alert mode=%s checked=%s notified=%s", result["mode"], result["cases_checked"], result["notified"]
    )
    return result


HANDLERS: dict[str, Handler] = {KIND: handle}


def schedule_key(day: date) -> str:
    return f"{KIND}:{day.isoformat()}"


class OpenLinesDailySchedule:
    """Worker maintenance hook: queue one ``trigger=schedule`` run per UTC day, on the first pass at or after the
    daily slot of the operations jobs. Idempotent across workers and restarts (key per day)."""

    def __init__(self, now: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self._now = now
        self._done_day: date | None = None

    async def __call__(self, pool: asyncpg.Pool) -> list[str]:
        now = self._now().astimezone(UTC)
        today = now.date()
        if now.hour < lifecycle.SCHEDULE_UTC_HOUR or self._done_day == today:
            return []
        job_id = await queue.enqueue(
            pool,
            KIND,
            {"trigger": "schedule"},
            idempotency_key=schedule_key(today),
            max_attempts=MAX_ATTEMPTS,
            created_by=SCHEDULER,
        )
        self._done_day = today
        return [job_id] if job_id else []


async def enqueue_now(
    conn: asyncpg.Connection,
    staff: Staff,
    *,
    dry_run: bool,
    case_ids: list[str] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Staff "Run now": one run (key per mode, scope and UTC minute, so a double click queues once)."""
    minute = (now or datetime.now(UTC)).astimezone(UTC).strftime("%Y%m%dT%H%M")
    payload: dict[str, Any] = {"trigger": "manual", "dry_run": dry_run}
    if case_ids:
        payload["case_ids"] = sorted(case_ids)
    scope = uuid.uuid5(uuid.NAMESPACE_OID, json.dumps(payload.get("case_ids") or [])).hex[:12]
    job_id = await queue.enqueue(
        conn,
        KIND,
        payload,
        idempotency_key=f"{KIND}:manual:{'dry' if dry_run else 'live'}:{scope}:{minute}",
        max_attempts=MAX_ATTEMPTS,
        created_by=f"staff:{staff.cis_user_id}"[:128],
    )
    await audit.record(
        conn,
        actor_type="staff",
        actor_ref=staff.cis_user_id,
        action="open_lines_alert.queued",
        entity_type="job",
        entity_id=None,
        after={"dry_run": dry_run, "case_ids": payload.get("case_ids"), "job_id": job_id},
        summary=f"Open lines alert queued ({'dry run' if dry_run else 'live'})",
    )
    return {"dry_run": dry_run, "job_id": job_id}
