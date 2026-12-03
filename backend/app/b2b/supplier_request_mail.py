"""The supplier request e-mail, its reminders and the overdue notice (AA-1357, bk-081), on the booking.job worker.

- ``bk_supplier_request_mail`` (payload ``request_id``, ``reminder``: 0 = the request, n = the n-th reminder): e-mails
  one open request to the supplier's reservations contact (its ``role_contacts`` entry of role ``reservations``,
  else ``contact_email``). Outside prod the message goes to ``STAFF_NOTIFY_EMAIL`` with a test note, like the
  purchase orders (:mod:`app.finance.supplier_orders`). A supplier without an address or a refused message leaves
  ``mail_status`` ``no_email`` / ``failed`` and tells the staff once, so they phone the supplier; throttling and
  network errors retry on the runner.
- ``bk_supplier_request_tick`` (queued by :class:`TickSchedule` only while a request is due, at most once per UTC
  minute): for each open request whose ``next_reminder_at`` has come, one staff notification and one reminder e-mail
  job, then the next reminder ``supplier_request_reminder_every_hours`` later until ``supplier_request_max_reminders``
  is reached (read every run: an edit applies to the next reminder); for each open request past its due time, one
  "overdue" staff notification.
"""

from __future__ import annotations

import html
import logging
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import asyncpg

from app import mailer
from app.b2b import supplier_requests as sr
from app.jobs import queue
from app.jobs.queue import Job
from app.jobs.worker import Handler, PermanentError
from app.notifications import service as notifications
from app.ops import lifecycle
from app.pricing import policy_params_supplier_requests as params
from app.pricing import policy_values
from app.settings import Settings

log = logging.getLogger("booking.b2b.supplier_request_mail")

MAIL_ACTOR = f"system:{sr.MAIL_KIND}"
TICK_ACTOR = f"system:{sr.TICK_KIND}"
SCHEDULER = "system:supplier_request_schedule"
BATCH = 200
REMINDER_TYPE = "supplier_request.reminder"
OVERDUE_TYPE = "supplier_request.overdue"
MAIL_FAILED_TYPE = "supplier_request.mail_failed"

DUE_SQL = """
SELECT EXISTS (SELECT 1 FROM booking.supplier_requests WHERE status = 'open' AND next_reminder_at <= now())
    OR EXISTS (SELECT 1 FROM booking.supplier_requests
               WHERE status = 'open' AND overdue_notified_at IS NULL AND due_at <= now())
"""
MAIL_SQL = """
SELECT r.id::text AS id, r.code, r.status, r.due_at, r.reminder_count, s.company_name AS supplier_name,
       coalesce((SELECT c ->> 'email' FROM jsonb_array_elements(s.role_contacts) c
                 WHERE c ->> 'role' = 'reservations' AND coalesce(c ->> 'email', '') <> '' LIMIT 1),
                nullif(s.contact_email, '')) AS supplier_email
FROM booking.supplier_requests r JOIN booking.suppliers s ON s.id = r.supplier_id
WHERE r.id = $1::uuid
"""
REMIND_SQL = """
SELECT r.id::text AS id, r.code, r.reminder_count, r.due_at, s.company_name AS supplier_name
FROM booking.supplier_requests r JOIN booking.suppliers s ON s.id = r.supplier_id
WHERE r.status = 'open' AND r.next_reminder_at <= $1
ORDER BY r.next_reminder_at
LIMIT $2
FOR UPDATE OF r SKIP LOCKED
"""
OVERDUE_SQL = """
SELECT r.id::text AS id, r.code, r.due_at, s.company_name AS supplier_name
FROM booking.supplier_requests r JOIN booking.suppliers s ON s.id = r.supplier_id
WHERE r.status = 'open' AND r.overdue_notified_at IS NULL AND r.due_at <= $1
ORDER BY r.due_at
LIMIT $2
FOR UPDATE OF r SKIP LOCKED
"""


def _when(at: datetime, tz: str) -> str:
    return f"{at.astimezone(ZoneInfo(tz)):%d %b %Y %H:%M} ({tz})"


def render_text(view: dict[str, Any], *, redirect_note: str | None = None) -> str:
    out = [*([redirect_note, ""] if redirect_note else [])]
    head = "Reminder: booking request" if view["reminder"] else "Booking request"
    out += [f"{head} {view['code']} from Adventure Asia", f"Please answer by {view['due']}.", ""]
    out += [f"{n}. {item}" for n, item in enumerate(view["items"], start=1)]
    out += [
        "",
        f"Please reply to this e-mail quoting {view['code']} with one of:",
        "- confirmed, with your booking reference;",
        "- confirmed at a new net price, with your reference and the new net amount and currency;",
        "- declined, with the reason (sold out, unavailable, other).",
        "",
        "-- ",
        "Adventure Asia, automatic message.",
    ]
    return "\n".join(out)


def render_html(view: dict[str, Any], *, redirect_note: str | None = None) -> str:
    esc = html.escape
    note = f"<p><em>{esc(redirect_note)}</em></p>" if redirect_note else ""
    head = "Reminder: booking request" if view["reminder"] else "Booking request"
    items = "".join(f"<li>{esc(item)}</li>" for item in view["items"])
    return (
        f"{note}<h2>{esc(head)} {esc(view['code'])}</h2><p>Please answer by <strong>{esc(view['due'])}</strong>.</p>"
        f"<ol>{items}</ol><p>Please reply to this e-mail quoting {esc(view['code'])} with one of:</p><ul>"
        "<li>confirmed, with your booking reference;</li>"
        "<li>confirmed at a new net price, with your reference and the new net amount and currency;</li>"
        "<li>declined, with the reason (sold out, unavailable, other).</li></ul>"
        "<p>Adventure Asia, automatic message.</p>"
    )


def _reason(settings: Settings, email: str | None) -> str | None:
    if not email:
        return "no_email"
    if not settings.ses_from_address:
        return "SES_FROM_ADDRESS not set"
    if settings.environment != "prod" and not settings.staff_notify_email:
        return "STAFF_NOTIFY_EMAIL not set (supplier requests go to staff outside prod)"
    return None


def _message(settings: Settings, view: dict[str, Any], email: str) -> mailer.Message:
    prod = settings.environment == "prod"
    note = (
        None if prod else f"Test copy: on {settings.environment} this request goes to the staff inbox, not to {email}."
    )
    prefix = "" if prod else f"[{settings.environment}] "
    head = "Reminder: booking request" if view["reminder"] else "Booking request"
    return mailer.Message(
        to=email if prod else settings.staff_notify_email,
        subject=f"{prefix}{head} {view['code']}, answer by {view['due']}"[:200],
        text=render_text(view, redirect_note=note),
        html=render_html(view, redirect_note=note),
    )


async def _record(
    pool: asyncpg.Pool, row: dict[str, Any], *, status: str, email: str | None, ref: str | None, error: str | None,
    redirected: bool,
) -> None:  # fmt: skip
    async with pool.acquire() as conn, conn.transaction():
        await conn.execute(
            "UPDATE booking.supplier_requests SET mail_status = $2, sent_to = coalesce($3, sent_to),"
            " last_mail_ref = coalesce($4, last_mail_ref), mail_error = $5, redirected = $6 WHERE id = $1::uuid",
            row["id"],
            status,
            email,
            ref,
            error,
            redirected,
        )
        if status in ("failed", "no_email"):
            await notifications.notify_staff_once(
                conn,
                type=MAIL_FAILED_TYPE,
                title=f"{row['code']}: e-mail to {row['supplier_name']} not sent",
                message="Phone or message the supplier and record its answer on the B2B desk."
                + (" The supplier has no reservations e-mail." if status == "no_email" else f" {error}"),
                entity_type=sr.ENTITY,
                entity_id=row["id"],
                reminder_key=f"mail:{status}",
                data={"code": row["code"]},
            )


async def run_mail(
    pool: asyncpg.Pool, settings: Settings, send_mail: Callable[[mailer.Message], Any], request_id: str, reminder: int
) -> dict[str, Any]:
    """E-mail one open request (or its reminder); a closed request is skipped."""
    async with pool.acquire() as conn:
        row = await conn.fetchrow(MAIL_SQL, request_id)
        if row is None:
            raise PermanentError(f"supplier request {request_id} not found")
        row = dict(row)
        if row["status"] != "open":
            return {"outcome": "skipped", "reason": f"request is {row['status']}"}
        tz = await lifecycle.ops_timezone(conn)
        items = [r["description"] for r in await conn.fetch(sr.ITEMS_SQL, request_id)]
    email = row["supplier_email"]
    reason = _reason(settings, email)
    if reason is not None:
        status = "no_email" if reason == "no_email" else "failed"
        await _record(pool, row, status=status, email=email, ref=None, error=reason[:500], redirected=False)
        log.warning("%s %s not sent: %s", sr.MAIL_KIND, row["code"], reason)
        return {"outcome": "not_sent", "reason": reason, "request": row["code"]}
    view = {"code": row["code"], "due": _when(row["due_at"], tz), "items": items, "reminder": reminder}
    try:
        ref = str(await send_mail(_message(settings, view, email)))[:200]
    except mailer.MailError as exc:
        if not exc.permanent:
            raise  # throttling / network: the runner retries
        error = f"e-mail refused: {exc.code}"[:500]
        await _record(pool, row, status="failed", email=email, ref=None, error=error, redirected=False)
        return {"outcome": "not_sent", "reason": error, "request": row["code"]}
    redirected = settings.environment != "prod"
    await _record(pool, row, status="sent", email=email, ref=ref, error=None, redirected=redirected)
    return {"outcome": "sent", "request": row["code"], "reminder": reminder, "redirected": redirected}


def _uuid(value: Any) -> str | None:
    try:
        return str(uuid.UUID(str(value)))
    except ValueError:
        return None


def build_mail_handler(
    settings: Settings, client_factory: Callable[[str], mailer.SesClient] = mailer.ses_client
) -> Handler:
    """The ``bk_supplier_request_mail`` handler bound to settings (the SES client is made on the first send)."""
    clients: list[mailer.SesClient] = []

    async def send_mail(message: mailer.Message) -> str:
        if not clients:
            clients.append(client_factory(settings.ses_region))
        return await mailer.send(
            clients[0], message, sender=settings.ses_from_address,
            configuration_set=settings.ses_configuration_set or None,
        )  # fmt: skip

    async def handle(pool: asyncpg.Pool, job: Job) -> dict[str, Any]:
        payload = job.payload or {}
        request_id = _uuid(payload.get("request_id"))
        reminder = payload.get("reminder", 0)
        if request_id is None or not isinstance(reminder, int) or isinstance(reminder, bool) or reminder < 0:
            raise PermanentError("payload needs request_id (uuid) and reminder (integer >= 0)")
        return await run_mail(pool, settings, send_mail, request_id, reminder)

    return handle


async def _remind(conn: asyncpg.Connection, row: Any, now: datetime, every: int, most: int, tz: str) -> bool:
    count = row["reminder_count"] + 1
    if row["reminder_count"] >= most:  # the policy was lowered below the reminders already sent
        await conn.execute(
            "UPDATE booking.supplier_requests SET next_reminder_at = NULL WHERE id = $1::uuid", row["id"]
        )
        return False
    nxt = now + timedelta(hours=every) if count < most else None
    await conn.execute(
        "UPDATE booking.supplier_requests SET reminder_count = $2, last_reminded_at = $3, next_reminder_at = $4"
        " WHERE id = $1::uuid",
        row["id"],
        count,
        now,
        nxt,
    )
    await notifications.notify_staff_once(
        conn,
        type=REMINDER_TYPE,
        title=f"{row['code']}: {row['supplier_name']} has not answered (reminder {count})",
        message=f"Due {_when(row['due_at'], tz)}. The supplier got reminder {count} by e-mail; follow up by phone.",
        entity_type=sr.ENTITY,
        entity_id=row["id"],
        reminder_key=f"reminder:{count}",
        data={"code": row["code"], "reminder": count},
    )
    await queue.enqueue(
        conn,
        sr.MAIL_KIND,
        {"request_id": row["id"], "reminder": count},
        idempotency_key=f"{sr.MAIL_KIND}:{row['id']}:{count}",
        created_by=TICK_ACTOR,
    )
    return True


async def _overdue(conn: asyncpg.Connection, row: Any, now: datetime, tz: str) -> None:
    await conn.execute(
        "UPDATE booking.supplier_requests SET overdue_notified_at = $2 WHERE id = $1::uuid", row["id"], now
    )
    await notifications.notify_staff_once(
        conn,
        type=OVERDUE_TYPE,
        title=f"{row['code']}: {row['supplier_name']} is overdue",
        message=f"The answer was due {_when(row['due_at'], tz)}. Chase the supplier or decline the request.",
        entity_type=sr.ENTITY,
        entity_id=row["id"],
        reminder_key="overdue",
        data={"code": row["code"]},
    )


async def run_tick(pool: asyncpg.Pool, now: datetime | None = None) -> dict[str, Any]:
    """One reminder run: due reminders, then overdue notices (one transaction, at most :data:`BATCH` of each)."""
    now = now or datetime.now(UTC)
    async with pool.acquire() as conn, conn.transaction():
        policy = await policy_values.require(conn, now.date(), params.REMINDER_EVERY_HOURS, params.MAX_REMINDERS)
        every, most = policy.integer(params.REMINDER_EVERY_HOURS), policy.integer(params.MAX_REMINDERS)
        tz = await lifecycle.ops_timezone(conn)
        reminded = 0
        for row in await conn.fetch(REMIND_SQL, now, BATCH):
            reminded += await _remind(conn, row, now, every, most, tz)
        overdue = await conn.fetch(OVERDUE_SQL, now, BATCH)
        for row in overdue:
            await _overdue(conn, row, now, tz)
    result = {"reminded": reminded, "overdue": len(overdue)}
    log.info("%s %s", sr.TICK_KIND, result)
    return result


async def handle_tick(pool: asyncpg.Pool, job: Job) -> dict[str, Any]:
    return await run_tick(pool)


def schedule_key(at: datetime) -> str:
    return f"{sr.TICK_KIND}:{at.astimezone(UTC):%Y%m%dT%H%M}"


class TickSchedule:
    """Worker maintenance hook: queue one reminder run when a request is due (at most one per UTC minute)."""

    def __init__(self, now: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self._now = now

    async def __call__(self, pool: asyncpg.Pool) -> str | None:
        async with pool.acquire() as conn:
            if not await conn.fetchval(DUE_SQL):
                return None
        return await queue.enqueue(
            pool, sr.TICK_KIND, {"trigger": "schedule"}, idempotency_key=schedule_key(self._now()), max_attempts=3,
            created_by=SCHEDULER,
        )  # fmt: skip


def build_handlers(settings: Settings) -> dict[str, Handler]:
    return {sr.MAIL_KIND: build_mail_handler(settings), sr.TICK_KIND: handle_tick}
