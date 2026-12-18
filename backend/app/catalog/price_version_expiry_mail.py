"""The price version end e-mail (AA-1446): one e-mail per ``price_version.ending`` announcement (one per version, last
day and reminder step), sent by the daily job ``bk_price_version_expiry_watch`` right after the announcement
(:mod:`app.catalog.price_version_expiry`).

- **What is mailed**: every ``price_version.ending`` staff notification whose version is still published, still
  ends today or later, and whose mail record is not ``done``. The record lives on the notification row
  (``data.mail``, the same shape and loop as the supplier contract expiry e-mail,
  :func:`app.supply.contract_expiry_mail.mail_item`), whose ``reminder_key`` is unique per version, last day and step:
  a second run sends nothing, each step is mailed once.
- **Who gets it**: resolved at send time: the active Booking staff whose role is one of the pricing policy value
  ``price_version_reminder_mail_roles`` (Pricing > Policy, seeded admin and contracting, the built-in roles holding
  ``price_version.write``), or a custom role cloned from one of them that still holds ``price_version.write``. A
  built-in role in the list is mailed whatever its capabilities: the value is the business owner's choice of who is
  told (the policy guide names adding sales or finance, who read prices but do not make versions), it changes only
  through the maker-checker approval of Pricing > Policy, and the e-mail holds no price (tour, version, last travel
  day). Only a custom role is checked against ``price_version.write``, so a custom role cloned from sales is mailed
  only when it was given that capability. The bell and the Today tile stay with ``price_version.write``. Each
  person gets their own message; a person without an address is skipped. An empty list sends nothing (``off``); no
  value in force = ``PolicyUnavailable`` (the job retries), never a list in code.
- **Not configured** (no ``SES_FROM_ADDRESS``): skipped with the reason, nothing written, so the announcements are
  mailed once mail is configured. A throttled or failed send leaves ``done`` false and the job retries.
- **Body**: English, then Vietnamese. Business facts only (tour, version, last travel day, days left, the link to
  the version on Price setup); no price. Outside prod the subject starts with the environment.
"""

from __future__ import annotations

import html
import logging
from datetime import date
from typing import Any
from urllib.parse import urlencode

import asyncpg

from app import mail_roles, mailer
from app.pricing import policy_values
from app.pricing.policy_params_price_versions import REMINDER_MAIL_ROLES
from app.supply import contract_expiry_mail
from app.supply.contract_expiry_mail import Mailer as Mailer  # re-exported: the job builds it from the settings
from app.supply.contract_expiry_mail import MailFailed, Record

log = logging.getLogger(__name__)

NOTIFICATION_TYPE = "price_version.ending"
CAPABILITY = "price_version.write"

PENDING_SQL = """
SELECT n.id::text AS notification_id, n.data -> 'mail' AS mail, (n.data ->> 'step')::int AS step,
       v.id::text AS version_id, v.version_no, v.label, p.source_id, v.travel_to - 1 AS last_day,
       (v.travel_to - 1) - $1::date AS days_left
FROM booking.notifications n
JOIN booking.price_list_versions v ON v.id = n.entity_id
JOIN booking.trip_plans p ON p.id = v.trip_plan_id
WHERE n.recipient_type = 'staff' AND n.type = $2 AND n.entity_type = 'price_list_version'
  AND n.data ->> 'reminder_key' LIKE 'ending:' || (v.travel_to - 1)::text || ':%'
  AND v.status = 'published' AND v.travel_to - 1 >= $1::date
  AND coalesce(n.data -> 'mail' ->> 'done', 'false') <> 'true'
ORDER BY v.travel_to, p.source_id, v.version_no, n.id
"""


def page(source_id: str, version_id: str) -> str:
    """The version on the tour's Versions tab of Price setup (where "Repeat for next year" is)."""
    return "/pricing/workbench?" + urlencode({"tour": source_id, "tab": "versions", "version": version_id})


async def roles(conn: asyncpg.Connection, today: date) -> list[str]:
    """The staff roles mailed: the policy value ``price_version_reminder_mail_roles`` in force on ``today``
    (``PolicyUnavailable`` without one). A built-in role here is mailed whatever its capabilities (module docstring)."""
    return list((await policy_values.require(conn, today, REMINDER_MAIL_ROLES)).get(REMINDER_MAIL_ROLES))


def _days(n: int, vi: bool = False) -> str:
    return f"{n} ngày" if vi else f"{n} day{'s' if n != 1 else ''}"


def render(row: Any, *, to: str, environment: str, admin_url: str) -> mailer.Message:
    """One announcement's e-mail to one person: English, then Vietnamese, plain text with an HTML twin."""
    prefix = "" if environment == "prod" else f"[{environment.capitalize()}] "
    last = row["last_day"].isoformat()
    subject = f"{prefix}Tour prices end {last} / Giá tour hết hạn {last}: {row['source_id']}"
    link = admin_url.rstrip("/") + page(row["source_id"], row["version_id"])
    e = html.escape
    text: list[str] = []
    body = ['<div style="font-family:Arial,Helvetica,sans-serif;font-size:14px;color:#222">']
    for vi in (False, True):
        days = _days(int(row["days_left"]), vi)
        if vi:
            lead = f"Một phiên bản giá tour đã xuất bản sẽ hết hạn sau {days}, và chưa có phiên bản nào nối tiếp."
            ask = (
                "Hãy làm phiên bản giá tiếp theo (Lặp cho năm sau sao chép các khoảng ngày này) và cho duyệt trước "
                "ngày đó; sau ngày kết thúc, đại lý không báo giá được tour cho tới khi giá mới được duyệt (tour được "
                "đánh dấu đang chờ giá mới)."
            )
            labels = ("Tour", "Phiên bản", "Ngày đi cuối", "Còn lại")
            open_label = "Mở phiên bản"
        else:
            lead = f"A published tour price version ends in {days}, and no version follows it yet."
            ask = (
                "Make the next price version (Repeat for next year copies these ranges) and have it approved before "
                "then; after the end, agencies cannot quote the tour until new prices are approved (it is marked as "
                "waiting for new prices)."
            )
            labels = ("Tour", "Version", "Last travel day", "Days left")
            open_label = "Open the version"
        values = (row["source_id"], f"{row['version_no']} · {row['label']}", last, days)
        facts = list(zip(labels, values, strict=True))
        text += [lead, "", *(f"{k}: {v}" for k, v in facts), "", ask, f"{open_label}: {link}", ""]
        cells = "".join(
            f'<tr><td style="padding:2px 12px 2px 0;color:#555">{e(k)}</td><td>{e(str(v))}</td></tr>' for k, v in facts
        )
        body.append(
            f'<p>{e(lead)}</p><table>{cells}</table><p>{e(ask)}</p><p><a href="{e(link)}">{e(open_label)}</a></p>'
            + ("" if vi else '<hr style="border:none;border-top:1px solid #ddd">')
        )
    text += ["-- ", "Adventure Asia Booking, automatic message / tin nhắn tự động."]
    body.append('<p style="color:#888;font-size:12px">Adventure Asia Booking, automatic message.</p></div>')
    return mailer.Message(to=to, subject=subject[:200], text="\n".join(text), html="".join(body))


async def run(pool: asyncpg.Pool, mail: Mailer, *, today: date, dry_run: bool = False) -> dict[str, Any]:
    """Mail every announcement not mailed yet. Raises ``PermanentError`` when SES cannot send at all; failed sends are
    counted (:func:`raise_if_failed` turns them into a retry)."""
    if mail.skip_reason:
        return {"outcome": "skipped", "reason": mail.skip_reason}
    mail.boxes = await mail_roles.load(pool)
    async with pool.acquire() as conn:
        mailed = await roles(conn, today)
        pending = await conn.fetch(PENDING_SQL, today, NOTIFICATION_TYPE)
        people = await contract_expiry_mail.recipients(conn, mailed, CAPABILITY) if mailed else []
    counts: dict[str, Any] = {
        "outcome": "done",
        "roles": mailed,
        "announcements": len(pending),
        "recipients": len(people),
        "announcements_done": 0,
        "sent": 0,
        "refused": 0,
        "failed": 0,
    }
    if not mailed:
        return {**counts, "outcome": "off", "reason": f"{REMINDER_MAIL_ROLES} is empty"}
    if not people:
        # Nobody to mail yet: nothing is recorded, so the announcements are mailed once someone holds the role.
        return {**counts, "outcome": "no_recipients"}
    if dry_run:
        todo = sum(len([p for p in people if p.ref not in Record.load(r["mail"]).handled()]) for r in pending)
        return {**counts, "outcome": "dry_run", "would_send": todo}
    for row in pending:
        counts["announcements_done"] += int(
            await contract_expiry_mail.mail_item(pool, mail, row, people, counts, render)
        )
    return counts


def raise_if_failed(result: dict[str, Any]) -> None:
    if result.get("failed"):
        raise MailFailed(f"{result['failed']} price version end e-mail(s) not sent: {result}")
