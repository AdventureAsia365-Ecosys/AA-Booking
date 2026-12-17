"""Pricing rules and FX rates as staff data, with maker-checker (root ADR 0005 decisions 2, 5, 8; UI spec Q19).

Both tables are append-only (bk-004): a change is a new row. A new row is **pending** until a second staff member
approves it (``bk-007`` ``booking.policy_approvals``); only approved rows are in force (``app.pricing.repository``).
The creator of a row may not approve it (403 ``own_row``; a bk-007 trigger refuses it too). Every write is audited.

Row status, on the pricing day ``today``:

- ``pending``: not approved yet, never used for a price;
- ``in_force``: the newest approved row of its channel / currency dated on or before ``today``;
- ``scheduled``: approved, dated after ``today`` (it takes over on that day);
- ``superseded``: approved, older than the row in force;
- ``rejected`` / ``withdrawn`` (S280, bk-058 ``booking.policy_row_closures``): a pending row a second person
  rejected (with a reason) or its maker withdrew; it never prices anything and is never approved.

S280: a new row takes effect today or later (422 ``effective_in_past``), and a row whose day has passed is never
approved (409 ``effective_date_passed``). Approve, reject and withdraw take a per-row advisory lock, so they never race.

AA-1155 T4.1 (make / approve split): approving and rejecting a row is an approval and needs ``pricing.approve`` (admin,
contracting), checked by :func:`require_approve` before anything is read (403 ``forbidden``); making a row and
withdrawing one's own stay ``pricing.write``. The agency tier discounts and rate cards (:mod:`app.b2b.agency_pricing`)
and the cancellation policies (:mod:`app.b2b.cancellation`) go through the same functions.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

import asyncpg

from app import audit
from app.auth import owner_reader
from app.auth.owner_reader import Reader
from app.auth.staff import Staff
from app.errors import Conflict, Forbidden, Invalid, NotFound
from app.pricing import engine

MAX_ROWS = 500
RULE_FIELDS = (
    "channel",
    "target_margin",
    "floor_margin",
    "peak_uplift_pts",
    "card_fee_pct",
    "valid_from",
    "note",
    "rrp_markup_pct",
    "child_pct",
    "infant_flat_usd",
    "early_days",
    "early_discount_pts",
)
FX_FIELDS = ("currency", "rate_per_usd", "buffer_pct", "as_of", "source")

_STATUS = """
CASE
    WHEN c.id IS NOT NULL THEN c.event
    WHEN a.id IS NULL THEN 'pending'
    WHEN p.id IN (SELECT id FROM in_force) THEN 'in_force'
    WHEN p.{day} > $1 THEN 'scheduled'
    ELSE 'superseded'
END
"""
# S280: a pending row whose day has passed can no longer be approved (approve_row: 409 effective_date_passed), so the
# list says so and offers no Approve button; it can still be rejected or withdrawn (bk-058). Needs CLOSURE_JOIN.
DAY_PASSED = "(a.id IS NULL AND c.id IS NULL AND p.{day} < $1)"

# S280 (bk-058): the closure of a row (rejected / withdrawn), joined as ``c`` with its actor's name as ``ccs``
# (:data:`CLOSURE_JOIN`); every reader of :data:`_STATUS` joins it.
CLOSURE_COLUMNS = (
    "c.event AS closed_event, c.actor AS closed_by, ccs.name AS closed_by_name, c.created_at AS closed_at,"
    " c.reason AS close_reason"
)
CLOSURE_JOIN = (
    "LEFT JOIN booking.policy_row_closures c ON c.{column} = p.id"
    " LEFT JOIN booking.staff_users ccs ON ccs.cis_user_id = c.actor"
)

RULES_SQL = f"""
WITH in_force AS (
    SELECT DISTINCT ON (r.channel) r.id
    FROM booking.pricing_rules r
    JOIN booking.policy_approvals ap ON ap.pricing_rule_id = r.id
    WHERE r.valid_from <= $1
    ORDER BY r.channel, r.valid_from DESC, ap.approved_at DESC, r.id DESC
)
SELECT p.id::text AS id, p.channel, p.target_margin, p.floor_margin, p.peak_uplift_pts, p.card_fee_pct,
       p.valid_from, p.note, p.rrp_markup_pct, p.child_pct, p.infant_flat_usd, p.early_days, p.early_discount_pts,
       p.created_at, p.created_by,
       cs.name AS created_by_name,
       a.approved_by, aps.name AS approved_by_name, a.approved_at, {CLOSURE_COLUMNS},
       {_STATUS.format(day="valid_from")} AS status,
       {DAY_PASSED.format(day="valid_from")} AS day_passed
FROM booking.pricing_rules p
LEFT JOIN booking.policy_approvals a ON a.pricing_rule_id = p.id
{CLOSURE_JOIN.format(column="pricing_rule_id")}
LEFT JOIN booking.staff_users cs ON cs.cis_user_id = p.created_by
LEFT JOIN booking.staff_users aps ON aps.cis_user_id = a.approved_by
WHERE ($2::text IS NULL OR p.channel = $2) AND ($3::uuid IS NULL OR p.id = $3)
ORDER BY p.valid_from DESC, p.channel, p.created_at DESC
LIMIT $4
"""  # noqa: S608 — constant fragments only

FX_SQL = f"""
WITH in_force AS (
    SELECT DISTINCT ON (f.currency) f.id
    FROM booking.fx_rates f
    JOIN booking.policy_approvals ap ON ap.fx_rate_id = f.id
    WHERE f.as_of <= $1
    ORDER BY f.currency, f.as_of DESC, ap.approved_at DESC, f.id DESC
)
SELECT p.id::text AS id, p.currency, p.rate_per_usd, p.buffer_pct, p.as_of, p.source, p.created_at,
       p.created_by, cs.name AS created_by_name,
       a.approved_by, aps.name AS approved_by_name, a.approved_at, {CLOSURE_COLUMNS},
       {_STATUS.format(day="as_of")} AS status,
       {DAY_PASSED.format(day="as_of")} AS day_passed
FROM booking.fx_rates p
LEFT JOIN booking.policy_approvals a ON a.fx_rate_id = p.id
{CLOSURE_JOIN.format(column="fx_rate_id")}
LEFT JOIN booking.staff_users cs ON cs.cis_user_id = p.created_by
LEFT JOIN booking.staff_users aps ON aps.cis_user_id = a.approved_by
WHERE ($2::text IS NULL OR p.currency = $2) AND ($3::uuid IS NULL OR p.id = $3)
ORDER BY p.as_of DESC, p.currency, p.created_at DESC
LIMIT $4
"""  # noqa: S608 — constant fragments only

POLICY_SQL = {
    "pricing_rule": "SELECT p.created_by, p.valid_from AS day, a.id AS approval_id, c.id AS closure_id"
    " FROM booking.pricing_rules p LEFT JOIN booking.policy_approvals a ON a.pricing_rule_id = p.id"
    " LEFT JOIN booking.policy_row_closures c ON c.pricing_rule_id = p.id WHERE p.id = $1::uuid",
    "fx_rate": "SELECT p.created_by, p.as_of AS day, a.id AS approval_id, c.id AS closure_id"
    " FROM booking.fx_rates p LEFT JOIN booking.policy_approvals a ON a.fx_rate_id = p.id"
    " LEFT JOIN booking.policy_row_closures c ON c.fx_rate_id = p.id WHERE p.id = $1::uuid",
    # bk-021 (AA-974): B2B cancellation-fee policies, same maker-checker (app.b2b.cancellation).
    "cancellation_policy": "SELECT p.created_by, p.valid_from AS day, a.id AS approval_id, c.id AS closure_id"
    " FROM booking.cancellation_policies p LEFT JOIN booking.policy_approvals a ON a.cancellation_policy_id = p.id"
    " LEFT JOIN booking.policy_row_closures c ON c.cancellation_policy_id = p.id WHERE p.id = $1::uuid",
}
APPROVE_SQL = {
    "pricing_rule": "INSERT INTO booking.policy_approvals (entity_type, pricing_rule_id, approved_by)"
    " VALUES ('pricing_rule', $1::uuid, $2)",
    "fx_rate": "INSERT INTO booking.policy_approvals (entity_type, fx_rate_id, approved_by)"
    " VALUES ('fx_rate', $1::uuid, $2)",
    "cancellation_policy": "INSERT INTO booking.policy_approvals (entity_type, cancellation_policy_id, approved_by)"
    " VALUES ('cancellation_policy', $1::uuid, $2)",
}
_CLOSE_INSERT = "INSERT INTO booking.policy_row_closures (entity_type, {column}, event, maker, actor, reason)"
CLOSE_SQL = {
    "pricing_rule": _CLOSE_INSERT.format(column="pricing_rule_id") + " VALUES ($1, $2::uuid, $3, $4, $5, $6)",
    "fx_rate": _CLOSE_INSERT.format(column="fx_rate_id") + " VALUES ($1, $2::uuid, $3, $4, $5, $6)",
    "cancellation_policy": _CLOSE_INSERT.format(column="cancellation_policy_id")
    + " VALUES ($1, $2::uuid, $3, $4, $5, $6)",
}
LOCK_SQL = "SELECT pg_advisory_xact_lock(hashtext('booking.policy_row:' || $1))"
MAX_REASON = 300  # technical-constant: text column bound, the bk-058 CHECK (reason 1 to 300 characters)
NOT_FOUND = {
    "pricing_rule": "rule_not_found",
    "fx_rate": "fx_rate_not_found",
    "cancellation_policy": "cancellation_policy_not_found",
}


APPROVE = "pricing.approve"


def require_approve(staff: Staff) -> None:
    """AA-1155 T4.1: approving or rejecting a pricing row is an approval (``pricing.approve``), not a write."""
    if not staff.can(APPROVE):
        raise Forbidden("forbidden", "approving or rejecting a pricing row needs pricing.approve (an approval)")


def _person(ref: str | None, name: str | None) -> dict[str, Any] | None:
    if ref is None:
        return None
    return {"id": ref, "name": name}


def _common(row: Any, reader: Reader) -> dict[str, Any]:
    pending = row["status"] == "pending"
    # Rows read without DAY_PASSED (agency tier discounts and rate cards) have no approve-by-day rule.
    day_passed = pending and bool(row.get("day_passed"))
    return {
        "id": row["id"],
        "status": row["status"],
        "created_by": _person(row["created_by"], row["created_by_name"]),
        "created_at": row["created_at"],
        "approved_by": _person(row["approved_by"], row["approved_by_name"]),
        "approved_at": row["approved_at"],
        # Maker-checker, as the approve endpoint decides it (the UI only shows the button).
        "can_approve": pending
        and not day_passed
        and reader.can(APPROVE)
        and row["created_by"] != owner_reader.key(reader),
        "day_passed": day_passed,
    }


def closable(row: Any, staff: Staff) -> dict[str, Any]:
    """S280 (bk-058): the reject / withdraw fields of a pricing rule, FX rate or cancellation policy row (rows read
    with :data:`CLOSURE_COLUMNS`). A second person rejects a pending row with a reason; its maker withdraws it."""
    pending = row["status"] == "pending"
    writer = staff.can("pricing.write")
    mine = row["created_by"] == staff.cis_user_id
    return {
        "can_reject": pending and staff.can(APPROVE) and not mine,
        "can_withdraw": pending and writer and mine,
        "closed_by": _person(row["closed_by"], row["closed_by_name"]),
        "closed_at": row["closed_at"],
        "close_reason": row["close_reason"],
    }


def _rule(row: Any, staff: Staff) -> dict[str, Any]:
    return {
        **_common(row, staff),
        **closable(row, staff),
        "channel": row["channel"],
        "target_margin": row["target_margin"],
        "floor_margin": row["floor_margin"],
        "peak_uplift_pts": row["peak_uplift_pts"],
        "card_fee_pct": row["card_fee_pct"],
        "valid_from": row["valid_from"],
        "note": row["note"],
        "rrp_markup_pct": row.get("rrp_markup_pct"),
        "child_pct": row.get("child_pct"),
        "infant_flat_usd": row.get("infant_flat_usd"),
        "early_days": row.get("early_days"),
        "early_discount_pts": row.get("early_discount_pts"),
    }


def _fx(row: Any, staff: Staff) -> dict[str, Any]:
    return {
        **_common(row, staff),
        **closable(row, staff),
        "currency": row["currency"].strip(),
        "rate_per_usd": row["rate_per_usd"],
        "buffer_pct": row["buffer_pct"],
        "as_of": row["as_of"],
        "source": row["source"],
    }


async def list_rules(
    conn: asyncpg.Connection, staff: Staff, *, today: date, channel: str | None = None, limit: int = MAX_ROWS
) -> list[dict[str, Any]]:
    rows = await conn.fetch(RULES_SQL, today, channel, None, min(limit, MAX_ROWS))
    return [_rule(r, staff) for r in rows]


async def list_fx_rates(
    conn: asyncpg.Connection, staff: Staff, *, today: date, currency: str | None = None, limit: int = MAX_ROWS
) -> list[dict[str, Any]]:
    rows = await conn.fetch(FX_SQL, today, currency, None, min(limit, MAX_ROWS))
    return [_fx(r, staff) for r in rows]


async def _rule_by_id(conn: asyncpg.Connection, staff: Staff, rule_id: str, today: date) -> dict[str, Any]:
    row = await conn.fetchrow(RULES_SQL, today, None, rule_id, 1)
    if row is None:
        raise NotFound("rule_not_found", "no pricing rule with this id")
    return _rule(row, staff)


async def _fx_by_id(conn: asyncpg.Connection, staff: Staff, fx_id: str, today: date) -> dict[str, Any]:
    row = await conn.fetchrow(FX_SQL, today, None, fx_id, 1)
    if row is None:
        raise NotFound("fx_rate_not_found", "no FX rate with this id")
    return _fx(row, staff)


def check_effective_day(day: date, today: date) -> None:
    """S280: a new row takes effect today or later, never backwards (same rule as the pricing policy parameters)."""
    if day < today:
        raise Invalid("effective_in_past", "a new row takes effect today or later, never backwards")


def _pct(value: Decimal) -> str:
    return f"{(value * 100).normalize():f}%"


async def create_rule(conn: asyncpg.Connection, staff: Staff, data: dict[str, Any], *, today: date) -> dict[str, Any]:
    """A new pending rule row. ``data``: channel, target_margin, floor_margin, peak_uplift_pts, card_fee_pct,
    valid_from, note (already shape-checked by the router)."""
    channel = engine.Channel(data["channel"])
    check_effective_day(data["valid_from"], today)
    try:  # the engine's own invariants (floor <= target, margin + uplift + fee < 1), same as the table CHECKs
        engine.PricingRule(
            channel=channel,
            target_margin=data["target_margin"],
            floor_margin=data["floor_margin"],
            peak_uplift_pts=data["peak_uplift_pts"],
            card_fee_pct=data["card_fee_pct"],
        )
    except engine.PricingError as exc:
        raise Invalid("invalid_rule", str(exc)) from None
    note = (data.get("note") or "").strip() or None
    markup = data.get("rrp_markup_pct")
    if markup is not None and channel is not engine.Channel.B2B:
        # bk-039 (AA-1029, root ADR 0019 b15): the RRP is the agency net price + the markup, so only the b2b rule
        # carries it (the table CHECK says the same).
        raise Invalid("rrp_markup_b2b_only", "the RRP markup belongs to the b2b rule")
    early_days, early_pts = data.get("early_days"), data.get("early_discount_pts")
    if (early_days is None) != (early_pts is None):
        raise Invalid("invalid_early_booking", "early_days and early_discount_pts go together")
    if early_days is not None:
        # bk-048 (AA-1073, bk-17): an early-booking discount takes margin points off a fixed-departure price, so only
        # the b2b and fixed_departure rules carry it, and never more points than the target margin (table CHECK).
        if channel not in (engine.Channel.B2B, engine.Channel.FIXED_DEPARTURE):
            raise Invalid(
                "early_booking_channel", "the early-booking discount belongs to the b2b and fixed_departure rules"
            )
        if early_pts > data["target_margin"]:
            raise Invalid("invalid_early_booking", "early_discount_pts is at most the target margin")
    try:
        rule_id = await conn.fetchval(
            """
            INSERT INTO booking.pricing_rules
                (channel, target_margin, floor_margin, peak_uplift_pts, card_fee_pct, valid_from, note, created_by,
                 rrp_markup_pct, child_pct, infant_flat_usd, early_days, early_discount_pts)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13)
            RETURNING id::text
            """,
            channel.value,
            data["target_margin"],
            data["floor_margin"],
            data["peak_uplift_pts"],
            data["card_fee_pct"],
            data["valid_from"],
            note,
            staff.cis_user_id,
            markup,
            data.get("child_pct"),
            data.get("infant_flat_usd"),
            early_days,
            early_pts,
        )
    except asyncpg.UniqueViolationError:
        raise Conflict(
            "rule_exists", f"a {channel.value} rule dated {data['valid_from']} already exists; use another date"
        ) from None
    except asyncpg.CheckViolationError:
        raise Invalid("invalid_rule", "the rule breaks a pricing_rules check") from None
    row = await _rule_by_id(conn, staff, rule_id, today)
    label = f"{channel.value} from {data['valid_from']}"
    await audit.record(
        conn,
        actor_type="staff",
        actor_ref=staff.cis_user_id,
        action="pricing_rule.created",
        entity_type="pricing_rule",
        entity_id=rule_id,
        after={k: row[k] for k in RULE_FIELDS},
        entity_label=label,
        summary=f"New pricing rule {label}: target {_pct(data['target_margin'])}, floor {_pct(data['floor_margin'])}"
        + (f", RRP markup {_pct(markup)}" if markup is not None else "")
        + " (pending approval)",
    )
    return row


async def create_fx_rate(
    conn: asyncpg.Connection, staff: Staff, data: dict[str, Any], *, today: date
) -> dict[str, Any]:
    """A new pending FX row. ``data``: currency, rate_per_usd, buffer_pct, as_of, source."""
    currency = data["currency"]
    check_effective_day(data["as_of"], today)
    if currency == engine.BASE_CURRENCY:
        raise Invalid("usd_is_base", "USD is the base currency and has no FX rate")
    source = (data.get("source") or "").strip()
    if not source:
        raise Invalid("source_required", "an FX rate needs its source (bank, ECB, manual-dev, …)")
    try:
        fx_id = await conn.fetchval(
            """
            INSERT INTO booking.fx_rates (currency, rate_per_usd, buffer_pct, as_of, source, created_by)
            VALUES ($1, $2, $3, $4, $5, $6)
            RETURNING id::text
            """,
            currency,
            data["rate_per_usd"],
            data["buffer_pct"],
            data["as_of"],
            source,
            staff.cis_user_id,
        )
    except asyncpg.UniqueViolationError:
        raise Conflict(
            "fx_rate_exists", f"an {currency} rate dated {data['as_of']} already exists; use another date"
        ) from None
    except asyncpg.CheckViolationError:
        raise Invalid("invalid_fx_rate", "the rate breaks an fx_rates check") from None
    row = await _fx_by_id(conn, staff, fx_id, today)
    label = f"{currency} {data['as_of']}"
    await audit.record(
        conn,
        actor_type="staff",
        actor_ref=staff.cis_user_id,
        action="fx_rate.created",
        entity_type="fx_rate",
        entity_id=fx_id,
        after={k: row[k] for k in FX_FIELDS},
        entity_label=label,
        summary=f"New FX rate {label}: {data['rate_per_usd']} per USD, buffer {_pct(data['buffer_pct'])}"
        " (pending approval)",
    )
    return row


async def _locked_row(conn: asyncpg.Connection, entity_type: str, entity_id: str) -> Any:
    """The row's maker, day, approval and closure, under a per-row lock (approve, reject and withdraw never race)."""
    await conn.execute(LOCK_SQL, entity_id)
    row = await conn.fetchrow(POLICY_SQL[entity_type], entity_id)
    if row is None:
        raise NotFound(NOT_FOUND[entity_type], f"no {entity_type.replace('_', ' ')} with this id")
    return row


def _close_reason(event: str, reason: str | None) -> str | None:
    text = (reason or "").strip()
    if event == "withdrawn":
        return text or None
    if not text or len(text) > MAX_REASON:
        raise Invalid("reason_required", f"a reason of 1 to {MAX_REASON} characters is required")
    return text


async def close_row(
    conn: asyncpg.Connection, staff: Staff, entity_type: str, entity_id: str, *, event: str, reason: str | None
) -> None:
    """S280 (bk-058): end a pending row: ``rejected`` by a second person with a reason, ``withdrawn`` by its maker.
    404 / 409 ``already_approved`` / ``already_decided`` / 403 ``own_row`` / ``not_maker`` / 422 ``reason_required``.
    AA-1155 T4.1: a rejection needs ``pricing.approve`` (403 ``forbidden`` before any read)."""
    if event == "rejected":
        require_approve(staff)
    why = _close_reason(event, reason)
    row = await _locked_row(conn, entity_type, entity_id)
    if row["approval_id"] is not None:
        raise Conflict("already_approved", "this row is already approved")
    if row["closure_id"] is not None:
        raise Conflict("already_decided", "this row was already rejected or withdrawn")
    mine = row["created_by"] == staff.cis_user_id
    if event == "rejected" and mine:
        raise Forbidden("own_row", "maker-checker: withdraw a row you created instead of rejecting it")
    if event == "withdrawn" and not mine:
        raise Forbidden("not_maker", "only the maker withdraws a pending row")
    try:
        await conn.execute(CLOSE_SQL[entity_type], entity_type, entity_id, event, row["created_by"],
                           staff.cis_user_id, why)  # fmt: skip
    except asyncpg.UniqueViolationError:
        raise Conflict("already_decided", "this row was already rejected or withdrawn") from None
    except asyncpg.CheckViolationError:  # the bk-058 CHECKs and guard: same rules as above
        raise Conflict("already_decided", "this row can no longer be rejected or withdrawn") from None


async def approve_row(conn: asyncpg.Connection, staff: Staff, entity_type: str, entity_id: str, *, today: date) -> None:
    """Second-person approval of one policy row (``POLICY_SQL`` entity types); 404 / 409 / 403 ``own_row``.

    S280: a row whose day has passed is 409 ``effective_date_passed``: approved now it would apply backwards, or be
    superseded at once by a newer row (the maker enters it again with a later day). AA-1155 T4.1: needs
    ``pricing.approve`` (403 ``forbidden`` before any read)."""
    require_approve(staff)
    row = await _locked_row(conn, entity_type, entity_id)
    if row["approval_id"] is not None:
        raise Conflict("already_approved", "this row is already approved")
    if row["closure_id"] is not None:
        raise Conflict("already_decided", "this row was rejected or withdrawn")
    if row["created_by"] == staff.cis_user_id:
        raise Forbidden("own_row", "maker-checker: a second person must approve a row you created")
    if row["day"] < today:
        raise Conflict(
            "effective_date_passed",
            "the effective day has passed: approving now would apply it backwards; the maker enters it again",
        )
    try:
        await conn.execute(APPROVE_SQL[entity_type], entity_id, staff.cis_user_id)
    except asyncpg.UniqueViolationError:  # approved concurrently by someone else
        raise Conflict("already_approved", "this row is already approved") from None
    except asyncpg.CheckViolationError:  # the bk-007 trigger: same rule as above, enforced by the DB
        raise Forbidden("own_row", "maker-checker: a second person must approve a row you created") from None


async def approve_rule(conn: asyncpg.Connection, staff: Staff, rule_id: str, *, today: date) -> dict[str, Any]:
    await approve_row(conn, staff, "pricing_rule", rule_id, today=today)
    row = await _rule_by_id(conn, staff, rule_id, today)
    label = f"{row['channel']} from {row['valid_from']}"
    await audit.record(
        conn,
        actor_type="staff",
        actor_ref=staff.cis_user_id,
        action="pricing_rule.approved",
        entity_type="pricing_rule",
        entity_id=rule_id,
        before={"status": "pending"},
        after={"status": row["status"], "created_by": (row["created_by"] or {}).get("id")},
        entity_label=label,
        summary=f"Approved pricing rule {label} ({row['status'].replace('_', ' ')})",
    )
    return row


async def approve_fx_rate(conn: asyncpg.Connection, staff: Staff, fx_id: str, *, today: date) -> dict[str, Any]:
    await approve_row(conn, staff, "fx_rate", fx_id, today=today)
    row = await _fx_by_id(conn, staff, fx_id, today)
    label = f"{row['currency']} {row['as_of']}"
    await audit.record(
        conn,
        actor_type="staff",
        actor_ref=staff.cis_user_id,
        action="fx_rate.approved",
        entity_type="fx_rate",
        entity_id=fx_id,
        before={"status": "pending"},
        after={"status": row["status"], "created_by": (row["created_by"] or {}).get("id")},
        entity_label=label,
        summary=f"Approved FX rate {label} ({row['status'].replace('_', ' ')})",
    )
    return row


async def record_close(
    conn: asyncpg.Connection, staff: Staff, entity_type: str, entity_id: str, row: dict[str, Any], label: str
) -> None:
    """The audit row of a rejected / withdrawn policy row (``row`` read after :func:`close_row`)."""
    event, noun = row["status"], entity_type.replace("_", " ")
    why = row["close_reason"]
    await audit.record(
        conn,
        actor_type="staff",
        actor_ref=staff.cis_user_id,
        action=f"{entity_type}.{event}",
        entity_type=entity_type,
        entity_id=entity_id,
        before={"status": "pending"},
        after={"status": event, "created_by": (row["created_by"] or {}).get("id"), "reason": why},
        entity_label=label,
        summary=f"{event.capitalize()} {noun} {label}" + (f": {why}" if why else ""),
    )


async def close_rule(
    conn: asyncpg.Connection, staff: Staff, rule_id: str, *, event: str, reason: str | None, today: date
) -> dict[str, Any]:
    """S280 (bk-058): reject (a second person, with a reason) or withdraw (its maker) a pending pricing rule."""
    await close_row(conn, staff, "pricing_rule", rule_id, event=event, reason=reason)
    row = await _rule_by_id(conn, staff, rule_id, today)
    await record_close(conn, staff, "pricing_rule", rule_id, row, f"{row['channel']} from {row['valid_from']}")
    return row


async def close_fx_rate(
    conn: asyncpg.Connection, staff: Staff, fx_id: str, *, event: str, reason: str | None, today: date
) -> dict[str, Any]:
    """S280 (bk-058): reject (a second person, with a reason) or withdraw (its maker) a pending FX rate."""
    await close_row(conn, staff, "fx_rate", fx_id, event=event, reason=reason)
    row = await _fx_by_id(conn, staff, fx_id, today)
    await record_close(conn, staff, "fx_rate", fx_id, row, f"{row['currency']} {row['as_of']}")
    return row
