"""One friendly link for the DMC to answer a supplier request (AA-1411, bk-096; tech lead S311: "light and friendly,
no stress").

Every supplier request e-mail and every reminder (:mod:`app.b2b.supplier_request_mail`) carries a link to a small page
of the staff admin web (``/supplier-answer/<token>``, no sign-in, no OTP, no terms). The page shows what AA asks (the
e-mail's item lines, the due time, the net AA expects) and three answers: **Confirm**, **Can't do it**, **Confirm
with a new price** (amount, currency, the DMC's price hold when its contract states none, an optional note).

The safety runs in the background:

- **The token**: 32 random bytes (URL-safe text), one per e-mail (``mail_no`` 0 = the request, n = reminder n); only
  its SHA-256 is stored (``booking.supplier_request_links``). It opens that one request and nothing else. A mail job
  retried before its e-mail left replaces its own row's hash (the earlier token never reached anyone).
- **When it works**: until ``expires_at`` (``supplier_request_link_valid_days`` after the e-mail, Pricing > Policy) and
  only while the request takes an answer: open, or answered and still changeable
  (:func:`app.b2b.supplier_answer_change.change_refusal`: no confirmed booking holds it, and a declined one only until
  its case moved on: alternatives offered, quoted again, its holds ended). Withdrawn, superseded, ended with the hold,
  moved on after a decline, or booked: the page says so kindly ("already answered / closed"), never an error.
- **A new price is above 0** through the link (a 0 price is a decline); a yes with no reference typed stores the
  request code, which every reader drops (never shown or prefilled as the DMC's own reference).
- **Single use per answer**: every answer carries the ``version`` the page was showing (the time of the answer it
  replaces, empty for none). A second submit of the same page (a double click, a second tab, a replay) finds a newer
  answer and gets the "already answered" page with that answer and a way to change it, never a second write.
- **The DMC may change its answer** while the request takes one; so may the desk. The latest answer wins and the audit
  log keeps each (``before`` / ``after``).
- **Same path as the desk**: an answer through the link is :func:`app.b2b.supplier_requests.answer_locked` with actor
  ``supplier:link`` (audit actor type ``system``, ``answered_by = 'supplier:link'``): the agency feed, the final quote
  of a new net (same margin, ADR 0024 auto-forward; the hold rules), the auto-accept and the decline alternatives of
  the desk (AA-1365) follow as for a desk entry. Staff also get one notification per link answer.
- **Switch and limits** (Pricing > Policy, section operations, an administrator approves):
  ``supplier_request_link_answers`` (off: no link in the e-mails, every link page says "please reply to the e-mail"),
  ``supplier_request_link_valid_days`` and ``supplier_request_link_per_minute`` (per API task: a link found this
  minute has its own allowance; every other token, new, unknown or malformed, counts in ONE shared allowance before
  the database is read, so a flood of made-up tokens costs at most that many lookups a minute; a refused call shows
  "please try again in a minute"). No value or no approved version: off (fail closed).
- **What the page shows**: the request code, the supplier's own name, the due time, the item lines of the e-mail
  (no traveller identity, AA-1383) and their nets; never the agency, its references, AA's selling price or margin.
  The currency picker offers the request's own currencies, then the enabled ones (CIS setting).
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import secrets
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import asyncpg

from app.agency_billing import currencies as billing_currencies
from app.b2b import supplier_answer_change as change
from app.b2b import supplier_requests as sr
from app.errors import Conflict, Invalid
from app.notifications import service as notifications
from app.ops import lifecycle
from app.pricing import policy_params_supplier_requests as params
from app.pricing import policy_values
from app.rate_window import MinuteWindow
from app.terms import price_hold
from app.terms.resolve import basis_value

log = logging.getLogger("booking.b2b.supplier_request_links")

PAGE_PATH = "/supplier-answer/"
TOKEN_BYTES = 32  # technical-constant: 256 random bits per link (token_urlsafe gives 43 characters)
TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{43}$")
LINK_ANSWER_TYPE = "supplier_request.link_answer"
# The page's three answers, as the DMC sees them, and the outcome each records.
CHOICES = {"confirm": "confirmed", "new_price": "confirmed_new_net", "decline": "declined"}
DECLINE_REASONS = sr.DECLINE_CODES
# Page states: the request takes an answer (open, answered); or it does not (the rest).
OPEN, ANSWERED, LOCKED, CLOSED, EXPIRED, UNKNOWN, OFF, BUSY = (
    "open", "answered", "locked", "closed", "expired", "unknown", "off", "busy",
)  # fmt: skip
LANGUAGES = {"VN": "vi"}  # supplier country -> page language (English otherwise)

LIMITER = MinuteWindow()
LOOKUP_WINDOW = "lookup"  # the shared window of tokens not found earlier in the minute (new, unknown, malformed)

UPSERT_SQL = """
INSERT INTO booking.supplier_request_links (supplier_request_id, mail_no, token_hash, created_at, expires_at)
VALUES ($1::uuid, $2, $3, $4, $5)
ON CONFLICT (supplier_request_id, mail_no) DO UPDATE
    SET token_hash = EXCLUDED.token_hash, created_at = EXCLUDED.created_at, expires_at = EXCLUDED.expires_at
"""
LINK_SQL = """
SELECT l.id::text AS link_id, l.supplier_request_id::text AS request_id, l.expires_at, l.opened_at,
       s.country_code::text AS country_code, r.terms_basis
FROM booking.supplier_request_links l
JOIN booking.supplier_requests r ON r.id = l.supplier_request_id
JOIN booking.suppliers s ON s.id = r.supplier_id
WHERE l.token_hash = $1
"""


def new_token() -> str:
    return secrets.token_urlsafe(TOKEN_BYTES)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def well_formed(token: str) -> bool:
    return bool(TOKEN_RE.match(token or ""))


def link_url(base_url: str, token: str) -> str:
    return f"{base_url.rstrip('/')}{PAGE_PATH}{token}"


async def settings(conn: asyncpg.Connection, on: datetime) -> tuple[bool, int, int] | None:
    """(answers on, valid days, per minute) in force, or None when any is missing (fail closed: no link)."""
    try:
        policy = await policy_values.require(conn, on.date(), *params.LINK_KEYS)
    except policy_values.PolicyUnavailable:
        log.warning("supplier_request_link_policy_unavailable")
        return None
    return (
        policy.flag(params.LINK_ANSWERS),
        policy.integer(params.LINK_VALID_DAYS),
        policy.integer(params.LINK_PER_MINUTE),
    )


async def issue(conn: asyncpg.Connection, request_id: str, mail_no: int, now: datetime | None = None) -> str | None:
    """A new link for e-mail ``mail_no`` of the request (its hash stored), or None when the links are off. The caller
    puts :func:`link_url` of it in that e-mail."""
    now = now or datetime.now(UTC)
    found = await settings(conn, now)
    if found is None or not found[0]:
        return None
    token = new_token()
    await conn.execute(UPSERT_SQL, request_id, mail_no, token_hash(token), now, now + timedelta(days=found[1]))
    return token


def language(country_code: str | None) -> str:
    return LANGUAGES.get((country_code or "").strip().upper(), "en")


def version_of(row: dict[str, Any]) -> str:
    """The page's answer version: the time of the answer it shows (empty before the first answer)."""
    at = row.get("answered_at")
    return at.isoformat() if at is not None else ""


def answer_out(row: dict[str, Any], *, public: bool = False) -> dict[str, Any] | None:
    """The answer a request holds. ``public`` (the DMC's link page): a note the desk wrote stays staff-only."""
    if row["status"] not in sr.OUTCOMES:
        return None
    net = row.get("new_net_amount")
    via = "link" if row.get("answered_by") == sr.LINK_ACTOR else "desk"
    return {
        "outcome": row["status"],
        "supplier_ref": row.get("supplier_ref"),
        "new_net_amount": format(net, "f") if net is not None else None,
        "new_net_currency": row.get("new_net_currency"),
        "decline_code": row.get("decline_code"),
        "price_hold_hours": row.get("answer_price_hold_hours"),
        "note": None if public and via == "desk" else row.get("answer_note"),
        "answered_at": row.get("answered_at"),
        "via": via,
    }


def net_total(items: list[dict[str, Any]]) -> tuple[str | None, str | None]:
    """The net AA expects for the whole request, when every item has a net in one currency."""
    currencies = {i["net_currency"] for i in items}
    if not items or None in currencies or len(currencies) != 1 or any(i["net_amount"] is None for i in items):
        return None, None
    return format(sum((Decimal(i["net_amount"]) for i in items), Decimal(0)), "f"), currencies.pop()


def state_of(row: dict[str, Any], link: dict[str, Any], now: datetime, booked: bool, moved_on: bool = False) -> str:
    """Where the page stands for this request and link (pure). ``moved_on``: a declined request whose case moved on
    (:data:`app.b2b.supplier_answer_change.CHANGE_SQL`) is closed, never answerable again."""
    if row["status"] not in ("open", *sr.OUTCOMES) or moved_on:
        return CLOSED
    if booked:
        return LOCKED
    if link["expires_at"] <= now:
        return EXPIRED
    return OPEN if row["status"] == "open" else ANSWERED


def _bare(state: str, lang: str = "en", **extra: Any) -> dict[str, Any]:
    return {"state": state, "language": lang, "request": None, "answer": None, "version": "",
            "needs_price_hold": False, "can_confirm_as_asked": True, "currencies": [], "result": None,
            **extra}  # fmt: skip


async def _view(
    conn: asyncpg.Connection, link: dict[str, Any], row: dict[str, Any], now: datetime, result: str | None = None
) -> dict[str, Any]:
    found = await conn.fetchrow(change.CHANGE_SQL, row["id"])
    state = state_of(row, link, now, bool(found["booked"]), bool(found["moved_on"]))
    lang = language(link["country_code"])
    answer = answer_out(row, public=True)
    head = {"code": row["code"], "supplier_name": row["supplier_name"]}
    if state in (CLOSED, EXPIRED):  # kind, short: the code (and the answer it holds), nothing more
        return _bare(state, lang, request=head, answer=answer, result=result)
    items = [dict(r) for r in await conn.fetch(sr.ITEMS_SQL, row["id"])]
    total, currency = net_total(items)
    request = {
        **head,
        "due_at": row["due_at"],
        "time_zone": await lifecycle.ops_timezone(conn),
        "items": [
            {"description": i["description"], "service_date": i["service_date"], "nights": i["nights"],
             "quantity": i["quantity"], "pax": i["pax"],
             "net_amount": format(i["net_amount"], "f") if i["net_amount"] is not None else None,
             "net_currency": i["net_currency"]}
            for i in items
        ],
        "net_total": total,
        "net_currency": currency or next((i["net_currency"] for i in items if i["net_currency"]), None),
    }  # fmt: skip
    basis = link["terms_basis"]
    stated = basis_value(json.loads(basis) if isinstance(basis, str) else basis, price_hold.DMC_KEY)
    as_asked = not (row["status"] == "confirmed_new_net" and found["passed_on"])
    offered = [i["net_currency"] for i in items if i["net_currency"]] + list(await billing_currencies.enabled(conn))
    return {"state": state, "language": lang, "request": request, "answer": answer, "version": version_of(row),
            "needs_price_hold": stated is None, "can_confirm_as_asked": as_asked,
            "currencies": list(dict.fromkeys(offered)), "result": result}  # fmt: skip


async def _resolve(conn: asyncpg.Connection, token: str, limit: int, *, lock: bool) -> dict[str, Any] | str:
    """The link row of ``token``, or the state to show instead (unknown, busy).

    The rate windows (per API task, ``limit`` a minute each) are counted BEFORE any database read:

    - a token found earlier in this minute has a window of its own (``link|<hash>``);
    - every other token (new this minute, unknown or malformed) counts in ONE shared window (``lookup``) first, so a
      flood of made-up tokens costs at most ``limit`` lookups a minute and gets ``busy`` after that, real or not;
    - only a token the lookup found gets a key of its own, so made-up tokens never fill (or flush) the window map.
    """
    digest = token_hash(token) if well_formed(token) else None
    key = f"link|{digest}"
    if digest is not None and LIMITER.counting(key):
        if LIMITER.hit(key, limit) is not None:
            return BUSY
    else:
        if LIMITER.hit(LOOKUP_WINDOW, limit) is not None:
            return BUSY
        if digest is None:
            return UNKNOWN
    row = await conn.fetchrow(LINK_SQL + (" FOR UPDATE OF l" if lock else ""), digest)
    if row is None:
        return UNKNOWN
    if not LIMITER.counting(key):
        LIMITER.hit(key, limit)  # the found link's own window starts with this call
    return dict(row)


async def view(pool: asyncpg.Pool, token: str, now: datetime | None = None) -> dict[str, Any]:
    """The page for ``token`` (a read; the first open is noted on the link)."""
    now = now or datetime.now(UTC)
    async with pool.acquire() as conn:
        found = await settings(conn, now)
        if found is None or not found[0]:
            return _bare(OFF)
        link = await _resolve(conn, token, found[2], lock=False)
        if isinstance(link, str):
            return _bare(link)
        if link["opened_at"] is None:
            await conn.execute(
                "UPDATE booking.supplier_request_links SET opened_at = $2 WHERE id = $1::uuid AND opened_at IS NULL",
                link["link_id"],
                now,
            )
        row = await sr.find(conn, link["request_id"])
        return await _view(conn, link, row, now)


def _choice(body: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """The outcome and the :func:`app.b2b.supplier_requests.answer_locked` arguments of the page's answer (422 on a
    bad one; the page checks the same first)."""
    outcome = CHOICES.get(body.get("choice") or "")
    if outcome is None:
        raise Invalid("invalid_supplier_answer", "choice is one of confirm, new_price, decline")
    args: dict[str, Any] = {"note": body.get("note")}
    if outcome == "declined":
        reason = body.get("decline_reason") or "supplier_unavailable"
        if reason not in DECLINE_REASONS:
            raise Invalid("invalid_supplier_answer", f"decline_reason is one of {', '.join(DECLINE_REASONS)}")
        args["decline_code"] = reason
    if outcome == "confirmed_new_net":
        amount = body.get("new_net_amount")
        if amount is not None and Decimal(str(amount)) <= 0:  # no money change nobody checked: a 0 price is a decline
            raise Invalid("invalid_supplier_answer", "a new price is above 0; if you cannot do it, decline")
        args.update(new_net=body.get("new_net_amount"), currency=body.get("new_net_currency"),
                    price_hold_hours=body.get("price_hold_hours"))  # fmt: skip
    return outcome, args


async def answer(pool: asyncpg.Pool, token: str, body: dict[str, Any], now: datetime | None = None) -> dict[str, Any]:
    """Record the DMC's answer through the link: the desk's path (:func:`app.b2b.supplier_requests.answer_locked`),
    actor ``supplier:link``. Returns the page after it (``result``: ``saved``, or ``stale`` when the page was not
    showing the latest answer: nothing written). A request that takes no answer returns its page, nothing written."""
    now = now or datetime.now(UTC)
    outcome, args = _choice(body)
    async with pool.acquire() as conn, conn.transaction():
        found = await settings(conn, now)
        if found is None or not found[0]:
            return _bare(OFF)
        link = await _resolve(conn, token, found[2], lock=True)
        if isinstance(link, str):
            return _bare(link)
        row = await sr.find(conn, link["request_id"], lock=True)
        page = await _view(conn, link, row, now)
        if page["state"] not in (OPEN, ANSWERED):
            return page
        if (body.get("version") or "") != page["version"]:
            return {**page, "result": "stale"}
        if outcome == "confirmed_new_net" and page["needs_price_hold"] and not args.get("price_hold_hours"):
            raise Invalid("price_hold_needed", "say how many hours you hold this price")
        # No reference typed: the request code stands in (the DB wants one on a yes); every reader drops a ref equal
        # to the code (FIND_SQL, app.ops.request_answers), so it is never shown or prefilled as the DMC's own.
        reference = (body.get("supplier_ref") or "").strip() or row["code"]
        try:
            await sr.answer_locked(conn, row, actor_ref=sr.LINK_ACTOR, outcome=outcome, supplier_ref=reference, **args)
        except Conflict as exc:  # a change the request no longer takes: show the page as it is
            log.info("supplier_request_link_refused code=%s reason=%s", row["code"], exc.code)
            return {**page, "state": CLOSED if exc.code == change.MOVED_ON else page["state"], "result": exc.code}
        await conn.execute(
            "UPDATE booking.supplier_request_links SET answer_count = answer_count + 1, answered_at = $2"
            " WHERE id = $1::uuid",
            link["link_id"],
            now,
        )
        await _tell_staff(conn, row, outcome)
        after = await sr.find(conn, link["request_id"])
        return await _view(conn, link, after, now, result="saved")


async def _tell_staff(conn: asyncpg.Connection, row: dict[str, Any], outcome: str) -> None:
    """One staff notification per link answer (a desk entry needs none: staff typed it). A decline points to the
    alternatives (AA-1365); a changed answer says so."""
    what = {"confirmed": "confirmed", "confirmed_new_net": "confirmed at a new price", "declined": "can't do it"}
    changed = row["status"] != "open"
    message = (
        "Offer the agency an alternative from the B2B desk (Supplier requests, Alternatives)."
        if outcome == "declined"
        else "The booking moves on as for a desk entry; nothing to type."
    )
    await notifications.notify_staff(
        conn,
        type=LINK_ANSWER_TYPE,
        title=f"{row['code']}: {row['supplier_name']} {'changed its answer: ' if changed else 'answered: '}"
        f"{what[outcome]} (through the link)",
        message=message,
        entity_type=sr.ENTITY,
        entity_id=row["id"],
        data={"code": row["code"], "outcome": outcome, "changed": changed},
    )
