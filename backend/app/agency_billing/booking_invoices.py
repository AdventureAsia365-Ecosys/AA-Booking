"""Per-booking agency invoices (AA-1361, bk-084; Jira PR-33 pipeline steps 4, 5 and 7, business owner decision D4c
of 04/12/2026: the deposit deadline follows the DMC, and AA applies it again to the agency): ``bk_booking_invoices``.

Every confirmed B2B booking (``b2b_holds.status = confirmed``, AA-1358: AA confirms once every supplier line is
confirmed) gets its own tour settlement invoices, issued by the job (no person, no monthly wait), each with one line
and the hold it bills on the invoice (``agency_invoice.source_hold_id``):

**Whose terms (D4c).** The deposit %, the deposit due day and the balance days come from the supplier contracts that
priced the booking (:mod:`app.agency_billing.booking_terms`: the strictest when several, each value with the contract
that set it); a value no contract sets is the **AA default**: the deposit % and balance days of the agency's terms
(agency + tour > tour > agency > default, :func:`app.agency_billing.config.plan_terms`) and the deposit due
``agency_deposit_due_business_days`` business days (Mon-Fri, the ops time zone, SQL ``booking.b2b_answer_due``) after
the confirmation (pricing policy, Pricing > Policy, finance; seeded 3). Each invoice keeps what it used
(``agency_invoice.terms_basis``, staff only); :func:`hold_terms` shows the same for the booking page.

- **deposit** when AA confirms: the B2B total x the deposit %, due on the deposit due day;
- **balance** = the total less the deposit, issued ``settlement_due_days`` (the terms' invoice due days) before the
  balance date (departure - the balance days) and due on the balance date;
- **full** (one invoice for the total) for a late booking: the balance invoice would already be issued on the
  confirmation day (or the departure is unknown). Due on the later of the deposit due day and the balance date, so the
  agency never pays a part sooner than two invoices would have asked;
- a 0 % deposit: nothing at confirmation, one full invoice when the balance invoice would be issued.

Every due date lies between the issue day and the day before departure.

**Cancelled booking.** The cancel (:func:`app.b2b.cancellation.cancel_in`, under the hold lock, in its transaction)
calls :func:`release_cancelled`: each unpaid per-booking invoice of the hold is voided (issued, no approved payment and
none waiting; actor ``system:agency_billing``, fixed reason) and a per-booking draft is deleted, so no reminder or
credit stop runs on a booking that no longer exists. An invoice with an approved or a waiting payment stays as it is
for finance. The cancellation fee (the fee less what is still billed on live lines, a credit when negative) stays on
the monthly settlement draft (:mod:`app.agency_billing.drafts`, which now keeps fees only): after the void it bills
the whole fee. Overdue invoices follow the reminder run
(:mod:`app.agency_billing.reminders`): e-mails at ``agency_reminder_steps_days`` and the credit stop at
``suspend_after_days`` (new holds paused); nothing here or there ever cancels a booking (decision D4c).

**Once per (hold, role).** The line index ``agency_invoice_line_hold_uq`` (one live line per hold and role) and the
invoice key ``booking:<hold>:<role>`` (``agency_invoice_idempotency_uq``) keep a booking from being billed twice; the
hold row is locked while its invoice is written, so the confirm run and the daily run never race. Lines billed by the
monthly draft before this job (deposit or full on an older draft) count as billed, so an older booking only gets what
is still missing.

**After a void.** Finance voids an issued invoice to correct it (bk-042: its lines are voided). The job then writes the
same role again as a **draft** for finance to check and issue (counted ``drafted``), never a second automatic issue.

**Blocked.** An issue the configuration refuses (no default billing entity, no terms, a currency not enabled) rolls
the booking back and is counted under its code in ``blocked``; the next run tries again. Any other error is counted
``failed`` and the run raises at the end (retried); the other bookings are kept.

**When.** The confirm queues a run for its hold in the confirm transaction (payload ``hold_id``, key per hold);
:class:`BookingInvoiceSchedule` queues one run over every booking per UTC day (balances, catch-up). Not deploy-gate
exempt (seconds).
"""

from __future__ import annotations

import json
import logging
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

import asyncpg

from app.agency_billing import booking_terms, config, invoices
from app.agency_billing.drafts import ROLE_LABEL, insert_lines
from app.b2b import desk
from app.errors import Conflict, Invalid
from app.jobs import queue
from app.jobs.queue import Job
from app.pricing import policy_params_agency_billing, policy_values

log = logging.getLogger(__name__)

KIND = "bk_booking_invoices"
SCHEDULER = "system:agency_billing"
ACTOR = "system:agency_billing"
MAX_ATTEMPTS = 3  # technical-constant: job runner retries of a failed run (the job template), not a policy
DUE_DAYS_KEY = policy_params_agency_billing.DEPOSIT_DUE_BUSINESS_DAYS
ROLES = ("deposit", "balance", "full")
CENT = Decimal("0.01")
_ONE_DAY = timedelta(days=1)


class BookingInvoicesFailed(RuntimeError):
    """Some bookings failed: the others are stored, the job is retried."""


@dataclass(frozen=True)
class Booking:
    hold_id: str
    tenant_id: Any
    trip_case_code: str | None
    proposal_ref: str
    currency: str
    total: Decimal
    confirmed_on: date
    departure: date | None
    deposit_due: date
    plan_id: str | None = None
    confirmed_local: date | None = (
        None  # the confirmation day in the ops time zone (supplier deposit days count from it)
    )


@dataclass(frozen=True)
class Next:
    """The invoice a booking needs now: its line role, amount and due date."""

    role: str
    amount: Decimal
    due_date: date


def balance_dates(departure: date | None, terms: dict[str, Any]) -> tuple[date | None, date | None]:
    """(balance due date, balance invoice issue day) of a departure under ``terms``; (None, None) without one."""
    if departure is None:
        return None, None
    due = departure - timedelta(days=int(terms["balance_days_before_departure"]))
    return due, due - timedelta(days=int(terms["settlement_due_days"]))


def next_invoice(b: Booking, billed: dict[str, Decimal], terms: dict[str, Any], today: date) -> Next | None:
    """The invoice the booking needs on ``today`` (pure), or None. ``billed`` = role -> amount on live (not voided)
    lines of every invoice (monthly or per booking)."""
    if "full" in billed:
        return None
    balance_due, balance_issue = balance_dates(b.departure, terms)
    last_day = max(today, b.departure - _ONE_DAY) if b.departure else None

    def bounded(day: date) -> date:
        day = max(day, today)
        return min(day, last_day) if last_day is not None else day

    if "deposit" not in billed and "balance" not in billed:
        if balance_due is None or balance_issue is None or balance_issue <= b.confirmed_on:
            due = b.deposit_due if balance_due is None else max(b.deposit_due, balance_due)
            return Next("full", b.total, bounded(due))
        deposit = (b.total * Decimal(terms["deposit_pct"])).quantize(CENT, rounding=ROUND_HALF_UP)
        if deposit > 0:
            return Next("deposit", deposit, bounded(min(b.deposit_due, balance_due)))
        return Next("full", b.total, bounded(balance_due)) if today >= balance_issue else None
    if "deposit" not in billed:  # the deposit was voided after its balance was billed: bill the rest again
        rest = b.total - billed["balance"]
        return Next("deposit", rest, bounded(b.deposit_due)) if rest > 0 else None
    if "balance" not in billed and balance_due is not None and balance_issue is not None and today >= balance_issue:
        rest = b.total - billed["deposit"]
        return Next("balance", rest, bounded(balance_due)) if rest > 0 else None
    return None


def invoice_key(hold_id: str, role: str) -> str:
    return f"booking:{hold_id}:{role}"


def line_for(b: Booking, nxt: Next) -> dict[str, Any]:
    ref = b.trip_case_code or b.proposal_ref
    dep = f", departs {b.departure.isoformat()}" if b.departure else ""
    return {
        "line_role": nxt.role,
        "source_hold_id": b.hold_id,
        "quantity": Decimal(1),
        "unit_price": nxt.amount,
        "description": f"{ROLE_LABEL[nxt.role]}: {ref} ({b.proposal_ref}){dep}"[:300],
    }


# A booking with its AA default deposit due day: n business days after the confirmation in the ops time zone.
BOOKING_FROM = """
SELECT h.id::text AS hold_id, p.tenant_id, tc.code AS trip_case_code, h.proposal_ref, q.currency, q.total_b2b_price,
       (h.confirmed_at AT TIME ZONE 'UTC')::date AS confirmed_on,
       (h.confirmed_at AT TIME ZONE $3)::date AS confirmed_local,
       coalesce(tc.start_date, (SELECT min(ql.service_date) FROM booking.b2b_quote_lines ql WHERE ql.quote_id = q.id))
           AS departure,
       (booking.b2b_answer_due(h.confirmed_at, $2, $3) AT TIME ZONE $3)::date AS deposit_due,
       (SELECT substr(ql.component_id, 4) FROM booking.b2b_quote_lines ql
         WHERE ql.quote_id = q.id AND ql.component_id LIKE 'tp:%' ORDER BY ql.line_no LIMIT 1) AS plan_id,
       (SELECT sum(x.refundable_amount) FROM booking.b2b_line_reductions x WHERE x.hold_id = h.id) AS refunded
  FROM booking.b2b_holds h
  JOIN booking.b2b_partners p ON p.id = h.partner_id
  JOIN booking.b2b_quotes q ON q.id = h.quote_id
  LEFT JOIN booking.trip_cases tc ON tc.id = h.trip_case_id
"""
# The confirmed bookings not cancelled that may still need an invoice (no live full line, not both deposit and balance
# billed).
BOOKINGS_SQL = (
    BOOKING_FROM  # noqa: S608 — two module constants, no input
    + """
 WHERE h.status = 'confirmed'
   AND NOT EXISTS (SELECT 1 FROM booking.b2b_cancellations c WHERE c.hold_id = h.id)
   AND ($1::uuid IS NULL OR h.id = $1::uuid)
   AND NOT EXISTS (SELECT 1 FROM booking.agency_invoice_line l
                    WHERE l.source_hold_id = h.id AND NOT l.voided AND l.line_role = 'full')
   AND (SELECT count(DISTINCT l.line_role) FROM booking.agency_invoice_line l
         WHERE l.source_hold_id = h.id AND NOT l.voided AND l.line_role IN ('deposit', 'balance')) < 2
 ORDER BY h.confirmed_at, h.id
"""
)
# One booking AA confirmed (any status since), for the booking page ($2 / $3 as above).
HOLD_SQL = BOOKING_FROM + " WHERE h.id = $1::uuid AND h.confirmed_at IS NOT NULL"
# The per-booking invoices of a hold (staff: the booking page lists them beside the terms).
HOLD_INVOICES_SQL = """
SELECT i.id::text AS id, i.number, i.status, i.due_date, i.total, i.currency,
       (SELECT l.line_role FROM booking.agency_invoice_line l WHERE l.invoice_id = i.id ORDER BY l.line_no LIMIT 1)
           AS role
  FROM booking.agency_invoice i
 WHERE i.source_hold_id = $1::uuid
 ORDER BY i.created_at, i.id
"""
LOCK_SQL = "SELECT status FROM booking.b2b_holds WHERE id = $1::uuid FOR UPDATE"
CANCELLED_SQL = "SELECT EXISTS (SELECT 1 FROM booking.b2b_cancellations WHERE hold_id = $1::uuid)"
# The open per-booking invoices of a hold (a monthly invoice has no source_hold_id and is never touched here).
OPEN_FOR_HOLD_SQL = """
SELECT id::text AS id, status FROM booking.agency_invoice
 WHERE source_hold_id = $1::uuid AND status IN ('draft', 'issued')
 ORDER BY created_at, id
"""
CANCEL_VOID_REASON = "Booking cancelled: the unpaid booking invoice no longer applies (any fee is billed monthly)"
BILLED_SQL = """
SELECT line_role, sum(amount) AS amount FROM booking.agency_invoice_line
 WHERE source_hold_id = $1::uuid AND NOT voided AND line_role = ANY($2::text[])
 GROUP BY line_role
"""
VOIDED_SQL = """
SELECT EXISTS (SELECT 1 FROM booking.agency_invoice
                WHERE source_hold_id = $1::uuid AND idempotency_key = $2 AND status = 'void')
"""
INSERT_SQL = """
INSERT INTO booking.agency_invoice (party_tenant_id, invoice_kind, period_start, period_end, currency, tax_rule_id,
                                    tax_rate, source, created_by, idempotency_key, source_hold_id, terms_basis)
VALUES ($1::uuid, 'settlement', $2, $3, $4, $5::uuid, $6, 'job', $7, $8, $9::uuid, $10::jsonb) RETURNING id::text
"""


def _booking(row: Any) -> Booking:
    refunded = Decimal(row["refunded"] or 0)  # AA-1075: partial cancellations take their refundable part off
    return Booking(
        hold_id=row["hold_id"],
        tenant_id=row["tenant_id"],
        trip_case_code=row["trip_case_code"],
        proposal_ref=row["proposal_ref"],
        currency=str(row["currency"]).strip(),
        total=Decimal(row["total_b2b_price"]) - refunded,
        confirmed_on=row["confirmed_on"],
        departure=row["departure"],
        deposit_due=row["deposit_due"],
        plan_id=row["plan_id"],
        confirmed_local=row.get("confirmed_local"),
    )


async def due_policy(conn: asyncpg.Connection) -> tuple[int, str]:
    """(deposit due business days, ops time zone): the policy value in force today (PolicyUnavailable without one:
    the runner retries the job) and the desk's time zone setting."""
    today = await policy_values.today_utc(conn)
    days = (await policy_values.require(conn, today, DUE_DAYS_KEY)).integer(DUE_DAYS_KEY)
    return days, await desk.ops_timezone(conn)


async def booking_terms_of(
    conn: asyncpg.Connection, b: Booking
) -> tuple[Booking, dict[str, Any], booking_terms.Resolved]:
    """The booking with its deposit due day, the terms its invoices follow (supplier terms laid over the agency's)
    and which source set each value (D4c). 409 ``no_terms`` without the default billing terms."""
    terms = await config.plan_terms(conn, b.tenant_id, b.plan_id)
    if terms is None:
        raise Conflict("no_terms", "set the default billing terms first")
    resolved = booking_terms.resolve(
        await booking_terms.for_hold(conn, b.hold_id),
        confirmed_on=b.confirmed_local or b.confirmed_on,
        agency_terms=terms,
        aa_deposit_due=b.deposit_due,
    )
    return replace(b, deposit_due=resolved.deposit_due), resolved.apply(terms), resolved


async def _write(conn: asyncpg.Connection, b: Booking, today: date, actor: str) -> str | None:
    """One booking in the caller's transaction: lock the hold, read what is billed, write (and issue) the invoice it
    needs. Returns ``issued`` / ``drafted`` or None when nothing is due."""
    if await conn.fetchval(LOCK_SQL, b.hold_id) != "confirmed" or await conn.fetchval(CANCELLED_SQL, b.hold_id):
        return None
    b, terms, resolved = await booking_terms_of(conn, b)
    billed = {r["line_role"]: Decimal(r["amount"]) for r in await conn.fetch(BILLED_SQL, b.hold_id, list(ROLES))}
    nxt = next_invoice(b, billed, terms, today)
    if nxt is None:
        return None
    key = invoice_key(b.hold_id, nxt.role)
    after_void = bool(await conn.fetchval(VOIDED_SQL, b.hold_id, key))
    rule = await config.pick_tax_rule(conn, "settlement", None, today)
    period_end = max(today, b.departure or today) + _ONE_DAY
    invoice_id = await conn.fetchval(
        INSERT_SQL,
        str(b.tenant_id),
        today,
        period_end,
        b.currency,
        rule["id"] if rule else None,
        Decimal(rule["rate"]) if rule else Decimal(0),
        actor,
        key,
        b.hold_id,
        json.dumps(resolved.basis(b.departure)),
    )
    await insert_lines(conn, invoice_id, "settlement", [line_for(b, nxt)], actor)
    await invoices.recompute(conn, invoice_id)
    if after_void:
        log.info("bk_booking_invoices drafted hold=%s role=%s (an earlier invoice was voided)", b.hold_id, nxt.role)
        return "drafted"
    await invoices.issue(conn, invoice_id, ACTOR, due_date=nxt.due_date)
    log.info("bk_booking_invoices issued hold=%s role=%s due=%s terms=%s", b.hold_id, nxt.role, nxt.due_date,
             resolved.source)  # fmt: skip
    return "issued"


async def _booking_run(pool: asyncpg.Pool, b: Booking, today: date, actor: str, blocked: dict[str, int],
                       written: dict[str, int]) -> str:  # fmt: skip
    """Every invoice one booking needs today, one transaction each (a booking found after a missed day may need its
    deposit and its balance), at most one per role. Returns the booking's outcome: ``invoiced``, ``not_due``,
    ``blocked_bookings`` (the configuration refused an issue: rolled back, tried next run) or ``failed``."""
    wrote = 0
    for _ in ROLES:
        try:
            async with pool.acquire() as conn, conn.transaction():
                outcome = await _write(conn, b, today, actor)
        except (Conflict, Invalid) as exc:
            blocked[exc.code] += 1
            log.warning("bk_booking_invoices blocked hold=%s code=%s", b.hold_id, exc.code)
            return "blocked_bookings"
        except Exception:  # noqa: BLE001 — one booking never holds the others; the run raises at the end
            log.exception("bk_booking_invoices_failed hold=%s", b.hold_id)
            return "failed"
        if outcome is None:
            break
        wrote += 1
        written[outcome] += 1
        if outcome == "drafted":  # a draft waits for finance: nothing after it is issued in this run
            break
    return "invoiced" if wrote else "not_due"


async def run(pool: asyncpg.Pool, *, hold_id: str | None, actor: str) -> dict[str, Any]:
    """One pass over the confirmed bookings (or one hold): each booking its own transaction."""
    async with pool.acquire() as conn:
        days, tz = await due_policy(conn)
        today: date = await conn.fetchval("SELECT current_date")
        rows = await conn.fetch(BOOKINGS_SQL, hold_id, days, tz)
    counts: dict[str, Any] = {
        "bookings": len(rows),
        "invoiced": 0,
        "not_due": 0,
        "blocked_bookings": 0,
        "failed": 0,
        "issued": 0,
        "drafted": 0,
    }
    blocked: dict[str, int] = defaultdict(int)
    written: dict[str, int] = defaultdict(int)
    for row in rows:
        counts[await _booking_run(pool, _booking(row), today, actor, blocked, written)] += 1
    counts["issued"], counts["drafted"] = written["issued"], written["drafted"]
    out = {"outcome": "ok", "day": today.isoformat(), **counts, "blocked": dict(blocked), "deposit_due_days": days}
    log.info("%s %s", KIND, out)
    if counts["failed"]:
        raise BookingInvoicesFailed(f"{counts['failed']} bookings failed: {out}")
    return out


async def handle(pool: asyncpg.Pool, job: Job) -> dict[str, Any]:
    p = job.payload or {}
    hold = p.get("hold_id")
    return await run(pool, hold_id=hold if isinstance(hold, str) and hold else None, actor=f"job:{job.id}")


HANDLERS = {KIND: handle}


async def hold_terms(
    conn: asyncpg.Connection, hold_id: str, *, with_invoices: bool, with_suppliers: bool
) -> dict[str, Any] | None:
    """Staff, the booking page: the terms the booking's invoices follow (:meth:`booking_terms.Resolved.basis`: values,
    "DMC terms: <supplier>" or "AA default" per value) and its per-booking invoices. None when AA never confirmed it or
    no billing terms are set. The page is open to ``b2b_desk.read``, so the caller passes what this reader may see:
    the invoices only with ``agency_billing.read`` (else ``[]``, never queried) and the supplier names, contract
    titles and ids only with ``supply.read`` (else :func:`booking_terms.without_suppliers`)."""
    days, tz = await due_policy(conn)
    row = await conn.fetchrow(HOLD_SQL, hold_id, days, tz)
    if row is None:
        return None
    try:
        b, _, resolved = await booking_terms_of(conn, _booking(row))
    except Conflict:
        return None
    basis = resolved.basis(b.departure)
    rows = await conn.fetch(HOLD_INVOICES_SQL, hold_id) if with_invoices else []
    return {
        **(basis if with_suppliers else booking_terms.without_suppliers(basis)),
        "invoices": [
            {**dict(r), "total": format(Decimal(r["total"]), "f"), "currency": str(r["currency"]).strip()} for r in rows
        ],
    }


async def release_cancelled(conn: asyncpg.Connection, hold_id: str) -> dict[str, int]:
    """The cancel of a booking, in its transaction (the hold is locked, its cancellation row written): void each unpaid
    issued per-booking invoice of the hold and delete each per-booking draft. One with an approved or a waiting payment
    is ``kept`` (``invoices.void`` refuses it in its own savepoint; finance decides, the monthly fee line nets it)."""
    out = {"voided": 0, "deleted": 0, "kept": 0}
    for row in await conn.fetch(OPEN_FOR_HOLD_SQL, hold_id):
        try:
            if row["status"] == "draft":
                await invoices.delete_draft(conn, row["id"], ACTOR)
                out["deleted"] += 1
            else:
                await invoices.void(conn, row["id"], CANCEL_VOID_REASON, ACTOR)
                out["voided"] += 1
        except Conflict as exc:
            out["kept"] += 1
            log.info("bk_booking_invoices kept invoice=%s of cancelled hold=%s (%s)", row["id"], hold_id, exc.code)
    if any(out.values()):
        log.info("bk_booking_invoices cancelled hold=%s %s", hold_id, out)
    return out


async def enqueue_for_hold(conn: asyncpg.Connection, hold_id: str) -> str | None:
    """Queue the run of one confirmed hold inside the caller's (confirm) transaction: it starts once the confirm
    commits, and a rolled-back confirm queues nothing. Key per hold: a replayed confirm queues no second run."""
    return await queue.enqueue(conn, KIND, {"trigger": "confirm", "hold_id": hold_id},
                               idempotency_key=f"{KIND}:confirm:{hold_id}", max_attempts=MAX_ATTEMPTS,
                               created_by=SCHEDULER)  # fmt: skip


class BookingInvoiceSchedule:
    """Worker maintenance hook: one run over every booking per UTC day (key per day): the balance invoices whose day
    came, and any booking a confirm run missed."""

    def __init__(self, now: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self._now = now
        self._done_day: date | None = None

    async def __call__(self, pool: asyncpg.Pool) -> str | None:
        today = self._now().date()
        if self._done_day == today:
            return None
        job_id = await queue.enqueue(pool, KIND, {"trigger": "schedule", "day": today.isoformat()},
                                     idempotency_key=f"{KIND}:{today.isoformat()}", max_attempts=MAX_ATTEMPTS,
                                     created_by=SCHEDULER)  # fmt: skip
        self._done_day = today
        return job_id
