"""Price versions about to end (AA-1446; the business owner's pricing request of 18/12/2026): reminders on the
pricing staff's Today page and one e-mail per step.

- **Ending**: a published price version whose last travel day falls from today to today + the earliest reminder step
  (pricing policy ``price_version_reminder_days``, Pricing > Policy, seeded 7, 30 and 60 days; read through
  :mod:`app.catalog.price_version_spans`), and that no other published version of the same tour follows (one that
  starts on or before the day after its last day and runs past it). A tour whose prices continue is not reminded. No
  value in force = the job fails and the list answers 503 ``policy_unavailable`` (no fallback number in code).
- **Steps**: a version ``days_left`` days before its last day has reached the smallest step that is at least
  ``days_left`` (:func:`app.catalog.price_version_spans.step_for`). The daily job ``bk_price_version_expiry_watch``
  writes one staff notification ``price_version.ending`` per version, last day and step (shared queue,
  ``reminder_key`` ``ending:<last day>:<step>``, bk-027 ``notifications_reminder_uq``): with the steps 60, 30 and 7 a
  version is reminded three times, each step once, and a step missed while the worker was down is not sent late
  once a nearer step is reached (only the step reached that day). ``dry_run`` reports and writes nothing.
- **The e-mail** (:mod:`app.catalog.price_version_expiry_mail`): after the announcement, the same job mails the staff
  who make price versions, once per announcement (the record on the notification row, ``data.mail``).
- **The list** :func:`ending` (``GET /booking/catalog/price-versions/ending``) is computed live, so Price setup shows
  it before the first run; the My work tile ``price_versions_ending`` (``price_version.write``, Today's "Needs you
  now") counts it (:func:`queue_count`).

After the last day the tour is not priced from that version any more; what agencies see then and a quote already
sent keeping its price are the B2B rules (:mod:`app.b2b.quotes`: a sent quote keeps its frozen price until it
expires).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any

import asyncpg

from app import mailer
from app.catalog import price_version_expiry_mail, price_version_spans
from app.jobs import queue
from app.jobs.queue import Job
from app.jobs.worker import Handler
from app.notifications import service as notifications
from app.pricing import policy_values
from app.settings import Settings

log = logging.getLogger(__name__)

KIND = "bk_price_version_expiry_watch"
NOTIFICATION_TYPE = price_version_expiry_mail.NOTIFICATION_TYPE
MAX_ATTEMPTS = 3  # technical-constant: job retries, like the other daily jobs (app.supply.contract_expiry)
SCHEDULE_UTC_HOUR = 1  # technical-constant: the daily jobs' slot (app.supply.contract_expiry uses the same hour)
SCHEDULER = "scheduler:aa1446-price-version-expiry"
MAX_LISTED = 50  # technical-constant: how many versions a job result names (the counts cover every one)

ENDING_SQL = """
SELECT v.id::text AS id, p.source_id, v.version_no, v.label, v.travel_from, v.travel_to - 1 AS last_day,
       (v.travel_to - 1) - $1::date AS days_left
FROM booking.price_list_versions v
JOIN booking.trip_plans p ON p.id = v.trip_plan_id
WHERE v.status = 'published' AND v.travel_to - 1 BETWEEN $1::date AND $2::date
  AND NOT EXISTS (SELECT 1 FROM booking.price_list_versions w
                  WHERE w.trip_plan_id = v.trip_plan_id AND w.status = 'published' AND w.id <> v.id
                    AND w.travel_from <= v.travel_to AND w.travel_to > v.travel_to)
ORDER BY v.travel_to, p.source_id, v.version_no
"""
TITLES_SQL = """
SELECT DISTINCT ON (source_id) source_id, title FROM catalog.v_tour
 WHERE source_system = 'cis' AND source_id = ANY($1::text[]) ORDER BY source_id
"""


async def _titles(conn: asyncpg.Connection, keys: list[str]) -> dict[str, str]:
    """Tour key -> CIS title; {} when the catalog cannot be read (the rows then show the tour key)."""
    if not keys:
        return {}
    try:
        return {r["source_id"]: r["title"] for r in await conn.fetch(TITLES_SQL, keys) if r["title"]}
    except asyncpg.PostgresError as exc:
        log.warning("price_version_expiry_titles_unavailable error=%s", type(exc).__name__)
        return {}


async def _rows(conn: asyncpg.Connection, today: date, limits: price_version_spans.Limits) -> list[dict[str, Any]]:
    if not limits.steps:
        return []
    rows = [dict(r) for r in await conn.fetch(ENDING_SQL, today, today + timedelta(days=limits.window_days))]
    titles = await _titles(conn, sorted({r["source_id"] for r in rows}))
    for r in rows:
        r["days_left"] = int(r["days_left"])
        r["step"] = price_version_spans.step_for(r["days_left"], limits.steps)
        r["title"] = titles.get(r["source_id"])
        r["page"] = price_version_expiry_mail.page(r["source_id"], r["id"])
    return rows


async def ending(conn: asyncpg.Connection, *, today: date | None = None) -> dict[str, Any]:
    """The published versions ending within the earliest step that nothing follows, soonest first."""
    today = today or await policy_values.today_utc(conn)
    limits = await price_version_spans.load(conn, today)
    return {"steps": list(limits.steps), "today": today, "items": await _rows(conn, today, limits)}


async def queue_count(conn: asyncpg.Connection) -> dict[str, Any]:
    """The My work tile ``price_versions_ending``: how many versions :func:`ending` lists, the first last day and the
    window in days (503 ``policy_unavailable`` without the steps in force: the tile shows "not available")."""
    today = await policy_values.today_utc(conn)
    limits = await price_version_spans.load(conn, today)
    rows = await conn.fetch(ENDING_SQL, today, today + timedelta(days=limits.window_days)) if limits.steps else []
    return {
        "count": len(rows),
        "earliest_due": min((r["last_day"] for r in rows), default=None),
        "days": limits.window_days,
    }


async def run_watch(conn: asyncpg.Connection, *, today: date, dry_run: bool = False) -> dict[str, Any]:
    """One pass (call inside a transaction): announce every ending version at the step it reached today, once."""
    limits = await price_version_spans.load(conn, today)
    rows = await _rows(conn, today, limits)
    announced: list[dict[str, Any]] = []
    for r in rows:
        if r["step"] is None:
            continue
        last = r["last_day"].isoformat()
        brief = {"version_id": r["id"], "last_day": last, "step": r["step"], "days_left": r["days_left"]}
        if dry_run:
            announced.append(brief)
            continue
        name = r["title"] or f"tour {r['source_id']}"
        written = await notifications.notify_staff_once(
            conn,
            type=NOTIFICATION_TYPE,
            title=f"Prices of {name} (version {r['version_no']}) end on {last}"[:200],
            message=(
                f"{r['days_left']} days left. Make the next price version (Repeat for next year copies these ranges)"
                " and have it approved before then; after the end agencies cannot quote the tour until new prices are"
                " approved (it is marked as waiting for new prices)."
            ),
            entity_type="price_list_version",
            entity_id=r["id"],
            reminder_key=f"ending:{last}:{r['step']}",
            data={
                "version_id": r["id"],
                "source_id": r["source_id"],
                "version_no": r["version_no"],
                "last_day": last,
                "days_left": r["days_left"],
                "step": r["step"],
                "page": r["page"],
            },
        )
        if written:
            announced.append(brief)
    return {
        "dry_run": dry_run,
        "day": today.isoformat(),
        "steps": list(limits.steps),
        "ending_count": len(rows),
        "announced_count": len(announced),
        "announced": announced[:MAX_LISTED],
    }


async def handle_watch(
    pool: asyncpg.Pool, job: Job, mail: price_version_expiry_mail.Mailer | None = None
) -> dict[str, Any]:
    """Announce (one transaction), then e-mail what was announced and not mailed yet (outside it: a send is not undone
    by a rollback; each announcement's mail record is written right after its sends). ``payload.day`` overrides the
    clock (tests, a re-run of a missed day)."""
    payload = job.payload or {}
    today = date.fromisoformat(payload["day"]) if payload.get("day") else datetime.now(UTC).date()
    dry_run = bool(payload.get("dry_run"))
    async with pool.acquire() as conn, conn.transaction():
        result = await run_watch(conn, today=today, dry_run=dry_run)
    mailed = (
        await price_version_expiry_mail.run(pool, mail, today=today, dry_run=dry_run)
        if mail is not None
        else {"outcome": "skipped", "reason": "mail not configured"}
    )
    log.info(
        "price_version_expiry_watch day=%s ending=%s announced=%s mail=%s sent=%s dry_run=%s",
        today,
        result["ending_count"],
        result["announced_count"],
        mailed["outcome"],
        mailed.get("sent"),
        dry_run,
    )
    out = {"outcome": "ok", "trigger": payload.get("trigger"), **result, "mail": mailed}
    price_version_expiry_mail.raise_if_failed(mailed)
    return out


def build_handler(settings: Settings, client_factory: Callable[[str], mailer.SesClient] = mailer.ses_client) -> Handler:
    """The ``bk_price_version_expiry_watch`` handler bound to the mail settings (the SES client is made on the first
    send)."""
    mail = price_version_expiry_mail.Mailer.from_settings(settings, client_factory)

    async def handle(pool: asyncpg.Pool, job: Job) -> dict[str, Any]:
        return await handle_watch(pool, job, mail)

    return handle


def schedule_key(day: date) -> str:
    return f"{KIND}:{day.isoformat()}"


class ExpiryDailySchedule:
    """Worker maintenance hook: queue one ``trigger=schedule`` run per UTC day, on the first pass at or after
    :data:`SCHEDULE_UTC_HOUR`. Idempotent across workers and restarts (key per day)."""

    def __init__(self, now: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self._now = now
        self._done_day: date | None = None

    async def __call__(self, pool: asyncpg.Pool) -> list[str]:
        now = self._now().astimezone(UTC)
        today = now.date()
        if now.hour < SCHEDULE_UTC_HOUR or self._done_day == today:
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
