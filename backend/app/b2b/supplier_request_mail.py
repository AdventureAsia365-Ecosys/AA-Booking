"""The supplier request e-mail, its reminders and the overdue notice (AA-1357, bk-081), on the booking.job worker.

- ``bk_supplier_request_mail`` (payload ``request_id``, ``reminder``: 0 = the request, n = the n-th reminder): e-mails
  one open request to the supplier's reservations contact (its ``role_contacts`` entry of role ``reservations``,
  else ``contact_email``). Outside prod the message goes to ``STAFF_NOTIFY_EMAIL`` with a test note, like the
  purchase orders (:mod:`app.finance.supplier_orders`). A supplier without an address or a refused message leaves
  ``mail_status`` ``no_email`` / ``failed`` and tells the staff once, so they phone the supplier; throttling and
  network errors retry on the runner.
- ``bk_supplier_request_tick`` (queued by :class:`TickSchedule` only while a request is due, at most once per UTC
  minute): for each open request whose ``next_reminder_at`` has come, one staff notification and one reminder e-mail
  job, then the next reminder (:func:`next_reminder`); for each open request past its due time, one "overdue" staff
  notification.
- **Cadence** (AA-1383, owner meeting of 04/12/2026, D4a option C: "reply within 24 h, reminders at hour 12 and hour
  20, then an overdue alert"): reminder 1 at ``supplier_request_first_reminder_hours`` after the request was sent,
  reminder 2 at ``supplier_request_second_reminder_hours``, any later one ``supplier_request_reminder_every_hours``
  after the one before, at most ``supplier_request_max_reminders``, and **never at or after the due time**: once it
  passes, the overdue alert is the last automatic step (staff may still "remind now"). Read every run, so an edit on
  Pricing > Policy applies to the next reminder of every open request. Seeded 24 / 12 / 20 (/ 8 / 6): reminders at
  12 h and 20 h, the overdue alert at 24 h.
- **Withdrawn notice** (AA-1383, bk-088; payload ``notice = 'withdrawn'``, queued by
  :mod:`app.b2b.supplier_request_hold_end` when an agency hold ends and its request e-mail had reached the DMC): one
  e-mail saying the request is no longer needed (same address, same test redirect); only while the request is
  cancelled. It never touches the request's ``mail_status`` (that is the request e-mail's); a refused one tells the
  staff once, so they phone the supplier.
- **No traveller identity** (AA-1383 guard): the e-mail carries the request code, the due time and each item's
  :func:`app.b2b.supplier_request_plan.describe` text (:func:`mail_view`); the job payload is the request id and the
  reminder number. Never the agency's references, a name, an e-mail or a phone of a traveller.
- **The answer link** (AA-1411, bk-096): the request e-mail and every reminder carry a link of their own
  (:mod:`app.b2b.supplier_request_links`: a new token per e-mail, only its hash stored) to the page where the supplier
  confirms, declines or gives a new price with no sign-in; the reply instructions stay below it. With the links off
  (``supplier_request_link_answers``) or no value in force, the e-mail is as before.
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

from app import mail_roles, mailer
from app.b2b import supplier_request_links as links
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
WITHDRAWN = "withdrawn"  # AA-1383: payload notice of the withdrawn e-mail (app.b2b.supplier_request_hold_end)
WITHDRAWN_FAILED_TYPE = "supplier_request.withdrawn_mail_failed"
CANCEL_REASON = "booking_cancelled"  # AA-1416: the withdrawn notice becomes a cancellation the DMC confirms

DUE_SQL = """
SELECT EXISTS (SELECT 1 FROM booking.supplier_requests WHERE status = 'open' AND next_reminder_at <= now())
    OR EXISTS (SELECT 1 FROM booking.supplier_requests
               WHERE status = 'open' AND overdue_notified_at IS NULL AND due_at <= now())
"""
MAIL_SQL = """
SELECT r.id::text AS id, r.code, r.status, r.due_at, r.reminder_count, s.company_name AS supplier_name, r.cancel_reason,
       coalesce((SELECT c ->> 'email' FROM jsonb_array_elements(s.role_contacts) c
                 WHERE c ->> 'role' = 'reservations' AND coalesce(c ->> 'email', '') <> '' LIMIT 1),
                nullif(s.contact_email, '')) AS supplier_email
FROM booking.supplier_requests r JOIN booking.suppliers s ON s.id = r.supplier_id
WHERE r.id = $1::uuid
"""
REMIND_SQL = """
SELECT r.id::text AS id, r.code, r.reminder_count, r.sent_at, r.due_at, s.company_name AS supplier_name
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


# AA-1383 guard: the only keys of what an e-mail to a supplier shows (render_text / render_html read nothing else).
MAIL_VIEW_KEYS = ("code", "due", "items", "reminder", "link")


def mail_view(code: str, due: str, items: list[str], reminder: int, link: str | None = None) -> dict[str, Any]:
    """What the supplier e-mail shows: the request code, the due time, the item lines, the reminder number and the
    answer link (AA-1411; None: no link, reply by e-mail)."""
    return {"code": code, "due": due, "items": list(items), "reminder": reminder, "link": link}


def reminder_offset(n: int, first: int, second: int, every: int) -> int:
    """Hours after the request is sent that reminder ``n`` (1-based) falls: the first and second policy values, then
    ``every`` hours apart. A second value not after the first counts as ``first + every``."""
    if n <= 1:
        return first
    two = second if second > first else first + every
    return two + (n - 2) * every


def next_reminder(row: Any, count: int, now: datetime, timings: tuple[int, int, int, int]) -> datetime | None:
    """When reminder ``count + 1`` of an open request falls, or None: the most reminders reached, or it would fall at
    or after the due time (the overdue alert comes then instead). A reminder whose time already passed (a late run, a
    "remind now") moves ``every`` hours after now, so two reminders never go out back to back. ``timings`` =
    (first, second, every, most)."""
    first, second, every, most = timings
    if count >= most:
        return None
    at = row["sent_at"] + timedelta(hours=reminder_offset(count + 1, first, second, every))
    if at <= now:
        at = now + timedelta(hours=every)
    return at if at < row["due_at"] else None


def render_text(view: dict[str, Any], *, redirect_note: str | None = None) -> str:
    out = [*([redirect_note, ""] if redirect_note else [])]
    head = "Reminder: booking request" if view["reminder"] else "Booking request"
    out += [f"{head} {view['code']} from Adventure Asia", f"Please answer by {view['due']}.", ""]
    out += [f"{n}. {item}" for n, item in enumerate(view["items"], start=1)]
    if view.get("link"):
        out += [
            "",
            "Answer in one click (no sign-in; you can change your answer while the request is open):",
            view["link"],
        ]
    out += [
        "",
        ("Or reply" if view.get("link") else "Please reply") + f" to this e-mail quoting {view['code']} with one of:",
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
    link = view.get("link")
    button = (
        f'<p><a href="{esc(link, quote=True)}" style="display:inline-block;padding:10px 18px;border-radius:6px;'
        'background:#8a6d1f;color:#ffffff;text-decoration:none;font-weight:600">Answer this request</a></p>'
        "<p>No sign-in needed. You can change your answer while the request is open.</p>"
        if link
        else ""
    )
    lead = "Or reply" if link else "Please reply"
    return (
        f"{note}<h2>{esc(head)} {esc(view['code'])}</h2><p>Please answer by <strong>{esc(view['due'])}</strong>.</p>"
        f"<ol>{items}</ol>{button}<p>{lead} to this e-mail quoting {esc(view['code'])} with one of:</p><ul>"
        "<li>confirmed, with your booking reference;</li>"
        "<li>confirmed at a new net price, with your reference and the new net amount and currency;</li>"
        "<li>declined, with the reason (sold out, unavailable, other).</li></ul>"
        "<p>Adventure Asia, automatic message.</p>"
    )


def render_withdrawn_text(view: dict[str, Any], *, redirect_note: str | None = None) -> str:
    out = [*([redirect_note, ""] if redirect_note else [])]
    out += [f"Withdrawn: booking request {view['code']} from Adventure Asia", ""]
    out += ["Adventure Asia no longer needs this request:", ""]
    out += [f"{n}. {item}" for n, item in enumerate(view["items"], start=1)]
    out += ["", "If you confirmed it, please release what you held for it. No reply is needed.", "", "-- ",
            "Adventure Asia, automatic message."]  # fmt: skip
    return "\n".join(out)


def render_cancel_text(view: dict[str, Any], *, redirect_note: str | None = None) -> str:
    """AA-1416: the agency cancelled the booking this request served: the DMC is asked to cancel what it holds and to
    confirm, with the cancellation fee its terms charge (none: say so). The desk records the answer on the case."""
    out = [*([redirect_note, ""] if redirect_note else [])]
    out += [f"Cancellation: booking request {view['code']} from Adventure Asia", ""]
    out += ["The booking this request was for has been cancelled. Please cancel:", ""]
    out += [f"{n}. {item}" for n, item in enumerate(view["items"], start=1)]
    out += ["", "Please reply to confirm the cancellation, with the cancellation fee your terms charge for it (or that",
            "there is none).", "", "-- ", "Adventure Asia, automatic message."]  # fmt: skip
    return "\n".join(out)


def render_cancel_html(view: dict[str, Any], *, redirect_note: str | None = None) -> str:
    esc = html.escape
    note = f"<p><em>{esc(redirect_note)}</em></p>" if redirect_note else ""
    items = "".join(f"<li>{esc(item)}</li>" for item in view["items"])
    return (
        f"{note}<h2>Cancellation: booking request {esc(view['code'])}</h2>"
        f"<p>The booking this request was for has been cancelled. Please cancel:</p><ol>{items}</ol>"
        "<p>Please reply to confirm the cancellation, with the cancellation fee your terms charge for it (or that "
        "there is none).</p>"
        "<p>Adventure Asia, automatic message.</p>"
    )


def render_withdrawn_html(view: dict[str, Any], *, redirect_note: str | None = None) -> str:
    esc = html.escape
    note = f"<p><em>{esc(redirect_note)}</em></p>" if redirect_note else ""
    items = "".join(f"<li>{esc(item)}</li>" for item in view["items"])
    return (
        f"{note}<h2>Withdrawn: booking request {esc(view['code'])}</h2>"
        f"<p>Adventure Asia no longer needs this request:</p><ol>{items}</ol>"
        "<p>If you confirmed it, please release what you held for it. No reply is needed.</p>"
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


def _message(
    settings: Settings, view: dict[str, Any], email: str, *, withdrawn: bool = False, cancel: bool = False
) -> mailer.Message:
    prod = settings.environment == "prod"
    note = (
        None if prod else f"Test copy: on {settings.environment} this request goes to the staff inbox, not to {email}."
    )
    prefix = "" if prod else f"[{settings.environment}] "
    if cancel:
        subject = f"{prefix}Cancellation: booking request {view['code']}, please confirm"
        text, body = render_cancel_text(view, redirect_note=note), render_cancel_html(view, redirect_note=note)
    elif withdrawn:
        subject = f"{prefix}Withdrawn: booking request {view['code']}"
        text, body = render_withdrawn_text(view, redirect_note=note), render_withdrawn_html(view, redirect_note=note)
    else:
        head = "Reminder: booking request" if view["reminder"] else "Booking request"
        subject = f"{prefix}{head} {view['code']}, answer by {view['due']}"
        text, body = render_text(view, redirect_note=note), render_html(view, redirect_note=note)
    to = email if prod else settings.staff_notify_email
    return mailer.Message(to=to, subject=subject[:200], text=text, html=body)


async def _routed(pool: asyncpg.Pool, settings: Settings, message: mailer.Message) -> mailer.Message:
    """AA-1384: Reply-To info@ (the supplier role mailbox, CIS setting via catalog.v_mail_role_mailboxes_v1), plus
    the prod-only blind copy; unchanged when the mailboxes cannot be read."""
    boxes = await mail_roles.load(pool)
    return mail_roles.route(message, mail_roles.KIND_ROLES[sr.MAIL_KIND], boxes, environment=settings.environment)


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
    pool: asyncpg.Pool,
    settings: Settings,
    send_mail: Callable[[mailer.Message], Any],
    request_id: str,
    reminder: int,
    notice: str | None = None,
) -> dict[str, Any]:
    """E-mail one open request (or its reminder); a closed request is skipped. ``notice = 'withdrawn'``: the withdrawn
    notice of a cancelled request instead (:func:`run_withdrawn`)."""
    if notice == WITHDRAWN:
        return await run_withdrawn(pool, settings, send_mail, request_id)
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
    link = await _link(pool, settings, request_id, reminder)
    view = mail_view(row["code"], _when(row["due_at"], tz), items, reminder, link)
    message = await _routed(pool, settings, _message(settings, view, email))
    try:
        ref = str(await send_mail(message))[:200]
    except mailer.MailError as exc:
        if not exc.permanent:
            raise  # throttling / network: the runner retries
        error = f"e-mail refused: {exc.code}"[:500]
        await _record(pool, row, status="failed", email=email, ref=None, error=error, redirected=False)
        return {"outcome": "not_sent", "reason": error, "request": row["code"]}
    redirected = settings.environment != "prod"
    await _record(pool, row, status="sent", email=email, ref=ref, error=None, redirected=redirected)
    return {"outcome": "sent", "request": row["code"], "reminder": reminder, "redirected": redirected}


async def _link(pool: asyncpg.Pool, settings: Settings, request_id: str, reminder: int) -> str | None:
    """AA-1411: the answer link of this e-mail (a new token, its hash stored), or None when the links are off."""
    async with pool.acquire() as conn, conn.transaction():
        token = await links.issue(conn, request_id, reminder)
    return links.link_url(settings.staff_admin_url, token) if token else None


async def run_withdrawn(
    pool: asyncpg.Pool, settings: Settings, send_mail: Callable[[mailer.Message], Any], request_id: str
) -> dict[str, Any]:
    """AA-1383: tell the DMC a cancelled request is no longer needed (skipped unless it is cancelled). Never writes the
    request's ``mail_status``; a refused or unsendable notice tells the staff once (:data:`WITHDRAWN_FAILED_TYPE`)."""
    async with pool.acquire() as conn:
        row = await conn.fetchrow(MAIL_SQL, request_id)
        if row is None:
            raise PermanentError(f"supplier request {request_id} not found")
        row = dict(row)
        if row["status"] != "cancelled":
            return {"outcome": "skipped", "reason": f"request is {row['status']}"}
        items = [r["description"] for r in await conn.fetch(sr.ITEMS_SQL, request_id)]
    email = row["supplier_email"]
    reason = _reason(settings, email)
    if reason is None:
        # AA-1416: a request withdrawn because the agency cancelled the booking asks the DMC to confirm the cancel
        # and its fee (booking.supplier_cancel_requests); any other withdrawal needs no reply.
        cancel = row.get("cancel_reason") == CANCEL_REASON
        message = _message(settings, mail_view(row["code"], "", items, 0), email, withdrawn=True, cancel=cancel)
        try:
            ref = str(await send_mail(await _routed(pool, settings, message)))
        except mailer.MailError as exc:
            if not exc.permanent:
                raise  # throttling / network: the runner retries
            reason = f"e-mail refused: {exc.code}"
        else:
            return {"outcome": "sent", "request": row["code"], "notice": WITHDRAWN, "ref": ref[:200]}
    async with pool.acquire() as conn:
        await notifications.notify_staff_once(
            conn,
            type=WITHDRAWN_FAILED_TYPE,
            title=f"{row['code']}: withdrawal e-mail to {row['supplier_name']} not sent",
            message=f"Tell the supplier the request is withdrawn. {reason}"[:500],
            entity_type=sr.ENTITY,
            entity_id=row["id"],
            reminder_key="mail:withdrawn",
            data={"code": row["code"]},
        )
    log.warning("%s %s withdrawn notice not sent: %s", sr.MAIL_KIND, row["code"], reason)
    return {"outcome": "not_sent", "reason": reason[:500], "request": row["code"], "notice": WITHDRAWN}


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
        notice = payload.get("notice")
        if request_id is None or not isinstance(reminder, int) or isinstance(reminder, bool) or reminder < 0:
            raise PermanentError("payload needs request_id (uuid) and reminder (integer >= 0)")
        if notice not in (None, WITHDRAWN):
            raise PermanentError(f"notice is {WITHDRAWN!r} or absent")
        return await run_mail(pool, settings, send_mail, request_id, reminder, notice)

    return handle


async def _remind(
    conn: asyncpg.Connection, row: Any, now: datetime, timings: tuple[int, int, int, int], tz: str
) -> bool:
    count = row["reminder_count"] + 1
    if row["reminder_count"] >= timings[3]:  # the policy was lowered below the reminders already sent
        await conn.execute(
            "UPDATE booking.supplier_requests SET next_reminder_at = NULL WHERE id = $1::uuid", row["id"]
        )
        return False
    nxt = next_reminder(row, count, now, timings)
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
        policy = await policy_values.require(conn, now.date(), *params.CADENCE_KEYS)
        first, second, every, most = (policy.integer(k) for k in params.CADENCE_KEYS)
        timings = (first, second, every, most)
        tz = await lifecycle.ops_timezone(conn)
        reminded = 0
        for row in await conn.fetch(REMIND_SQL, now, BATCH):
            reminded += await _remind(conn, row, now, timings, tz)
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
