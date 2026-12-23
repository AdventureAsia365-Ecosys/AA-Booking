"""``booking.audit_logs``: one row per write (``before`` / ``after`` snapshots) and the admin read."""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable, Iterable, Mapping
from datetime import UTC, date, datetime, time
from typing import Any
from zoneinfo import ZoneInfo

import asyncpg

from app import audit_names, paging
from app.dates import end_bound

MAX_PAGE = 200


def as_uuid(value: str | None) -> str | None:
    """``value`` when it is a UUID (``audit_logs.actor_id`` / ``entity_id`` are UUID columns), else None."""
    if value is None:
        return None
    try:
        return str(uuid.UUID(value))
    except ValueError:
        return None


def _json(value: Any) -> str | None:
    return None if value is None else json.dumps(value, default=str, sort_keys=True)


async def record(
    conn: asyncpg.Connection,
    *,
    actor_type: str,
    actor_ref: str | None,
    action: str,
    entity_type: str,
    entity_id: str | None,
    before: Any = None,
    after: Any = None,
    entity_label: str | None = None,
    summary: str | None = None,
) -> None:
    """``entity_label`` (e.g. ``TC-000123 V2``) and ``summary`` are written at write time (bk-005), so the
    audit log page never has to re-derive them from a row that may have changed since."""
    await conn.execute(
        """
        INSERT INTO booking.audit_logs
            (actor_type, actor_id, actor_ref, action, entity_type, entity_id, before, after, entity_label, summary)
        VALUES ($1, $2::uuid, $3, $4, $5, $6::uuid, $7::jsonb, $8::jsonb, $9, $10)
        """,
        actor_type,
        as_uuid(actor_ref),
        actor_ref,
        action,
        entity_type,
        as_uuid(entity_id),
        _json(before),
        _json(after),
        entity_label,
        summary[:500] if summary else None,
    )


# AA-1158: the audit filter of business-owner self-approvals (the partial index audit_logs_owner_self_idx, bk-064).
OWNER_SELF = "(l.after->>'owner_self_approved') = 'true'"
# AA-1405: the decisions a listed rule made on its own (after.auto_rule; partial index audit_logs_auto_rule_idx and the
# closed list of the CHECK audit_logs_auto_rule_chk, bk-097; app.rule_decisions).
AUTO_DECIDED = "(l.after->>'auto_rule') IS NOT NULL"
LOG_FROM = "FROM booking.audit_logs l LEFT JOIN booking.staff_users s ON s.cis_user_id = l.actor_ref"


async def owner_self_approvals_month(conn: asyncpg.Connection) -> dict[str, Any]:
    """AA-1158 My work: the business-owner self-approvals of the current UTC calendar month, the oldest one, and the
    list filter that shows exactly them."""
    start = datetime.now(UTC).date().replace(day=1)
    row = await conn.fetchrow(
        f"SELECT count(*)::int AS count, min(l.created_at) AS oldest_at FROM booking.audit_logs l"  # noqa: S608
        f" WHERE {OWNER_SELF} AND l.created_at >= $1",
        _day_start(start),
    )
    return {**dict(row), "filter": {"owner_self_approved": "true", "from": start.isoformat()}}


def _day_start(value: date | None, tz: str | None = None) -> datetime | None:
    """The first instant of the day ``value``: UTC midnight, or with ``tz`` (AA-1405) midnight in that zone."""
    return None if value is None else datetime.combine(value, time.min, tzinfo=ZoneInfo(tz) if tz else UTC)


def _loads(raw: str | None) -> Any:
    return None if raw is None else json.loads(raw)


def activity(rows: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The "recent activity" items of a record page (supplier, hotel, service) from ``booking.audit_logs`` rows
    selected with ``id``, ``at``, ``action``, ``entity_type``, ``entity_label``, ``summary``, ``actor_ref`` and
    ``actor_name``."""
    return [
        {
            **{k: r[k] for k in ("id", "at", "action", "entity_type", "entity_label", "summary")},
            "actor": {"id": r["actor_ref"], "name": r["actor_name"]},
        }
        for r in rows
    ]


def _record_filters(
    add: Callable[[str, Any], None],
    *,
    actor: str | None,
    entity_type: str | None,
    entity_id: str | None,
    date_from: date | None,
    date_to: date | None,
    tz: str | None = None,
) -> None:
    """The who / what / when filters of :func:`list_logs` (``date_to`` inclusive; days in ``tz``, else UTC)."""
    if actor:
        add("l.actor_ref = {p}", actor)
    if entity_type:
        add("l.entity_type = {p}", entity_type)
    if entity_id:
        add("l.entity_id = {p}::uuid", entity_id)
    if date_from:
        add("l.created_at >= {p}", _day_start(date_from, tz))
    if date_to and (bound := end_bound(date_to)) is not None:  # AA-1477: 9999-12-31 = no upper bound
        add("l.created_at < {p}", _day_start(bound, tz))


class _Where:
    """The WHERE of :func:`list_logs` and :func:`count_logs` (one text for both, so a count equals its list)."""

    def __init__(self) -> None:
        self.where: list[str] = []
        self.args: list[Any] = []

    def add(self, fragment: str, value: Any) -> None:
        self.args.append(value)
        self.where.append(fragment.format(p=f"${len(self.args)}"))

    def clause(self) -> str:
        return f"WHERE {' AND '.join(self.where)}" if self.where else ""


def _filters(
    *,
    actor: str | None = None,
    entity_type: str | None = None,
    entity_id: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    q: str | None = None,
    owner_self_approved: bool | None = None,
    hidden_families: tuple[str, ...] = (),
    auto_decided: bool | None = None,
    auto_rule: str | None = None,
    action: str | None = None,
    tz: str | None = None,
) -> _Where:
    w = _Where()
    _record_filters(
        w.add, actor=actor, entity_type=entity_type, entity_id=entity_id, date_from=date_from, date_to=date_to, tz=tz
    )
    if owner_self_approved:
        w.where.append(OWNER_SELF)
    if auto_decided or auto_rule:
        w.where.append(AUTO_DECIDED)
    if auto_rule:
        w.add("(l.after->>'auto_rule') = {p}", auto_rule)
    if action:
        w.add("l.action = {p}", action)
    if hidden_families:
        w.add("split_part(l.action, '.', 1) <> ALL({p}::text[])", list(hidden_families))
    if q and q.strip():
        w.add(
            "(l.summary ILIKE {p} OR l.action ILIKE {p} OR l.entity_label ILIKE {p} OR s.name ILIKE {p})",
            paging.contains(q),
        )
    return w


async def count_logs(conn: asyncpg.Connection, **filters: Any) -> dict[str, Any]:
    """The number of rows :func:`list_logs` lists with the same filters (every page) and the oldest one's time."""
    w = _filters(**filters)
    row = await conn.fetchrow(
        f"SELECT count(*)::int AS count, min(l.created_at) AS oldest_at {LOG_FROM} {w.clause()}",  # noqa: S608
        *w.args,
    )
    return dict(row)


async def _by_rule(conn: asyncpg.Connection, w: _Where) -> list[dict[str, Any]]:
    """AA-1405: the listed rows per rule code (every page, before the cursor), most first."""
    rows = await conn.fetch(
        f"SELECT l.after->>'auto_rule' AS rule, count(*)::int AS count {LOG_FROM} {w.clause()}"  # noqa: S608
        " GROUP BY 1 ORDER BY 2 DESC, 1",
        *w.args,
    )
    return [{"rule": r["rule"], "count": r["count"]} for r in rows]


async def list_logs(
    conn: asyncpg.Connection,
    *,
    actor: str | None = None,
    entity_type: str | None = None,
    entity_id: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    q: str | None = None,
    before: str | None = None,
    limit: int = 50,
    owner_self_approved: bool | None = None,
    hidden_families: tuple[str, ...] = (),
    auto_decided: bool | None = None,
    auto_rule: str | None = None,
    action: str | None = None,
    tz: str | None = None,
) -> dict[str, Any]:
    """Newest first, keyset-paged (``before`` = the ``next_before`` of the previous page, ``app.paging``).

    ``date_to`` is inclusive (the whole day). ``q`` (AA-996) matches the summary, the action, the record label or the
    actor's name anywhere, case-insensitive, with ``%`` / ``_`` taken literally. ``owner_self_approved=True``
    (AA-1158): only the business-owner self-approvals (``after.owner_self_approved``; index bk-064).

    ``names`` (AA-1226): ``{id: display name}`` for the page's record ids and the ids inside its diffs, resolved now
    (``app.audit_names``), so the UI never shows an id as a record's label.

    ``hidden_families`` (AA-1393): action families (the part before the first dot) the reader may not see, left out
    before the limit, e.g. ``supplier_bank_account`` for a reader who may not list a supplier's bank accounts.

    AA-1405: ``auto_decided=True`` lists only the decisions a listed rule made on its own (``after.auto_rule``,
    :mod:`app.rule_decisions`), ``auto_rule`` one rule's; the answer then also carries ``by_rule`` (the rows per rule
    over every page). AA-1412: ``action`` = one exact action (AA-1416: ``b2b_cancellation.contract_mismatch``, the
    cancellations with a contract mismatch). ``tz`` (the ops time zone): ``date_from`` / ``date_to`` are days of that
    zone, not UTC days. :func:`count_logs` counts with the same WHERE (the Today watch tiles)."""
    w = _filters(
        actor=actor,
        entity_type=entity_type,
        entity_id=entity_id,
        date_from=date_from,
        date_to=date_to,
        q=q,
        owner_self_approved=owner_self_approved,
        hidden_families=hidden_families,
        auto_decided=auto_decided,
        auto_rule=auto_rule,
        action=action,
        tz=tz,
    )
    by_rule = await _by_rule(conn, w) if (auto_decided or auto_rule) else None
    cursor = paging.decode(before)
    if cursor:
        w.args.append(cursor[0])
        w.add(f"(l.created_at, l.id) < (${len(w.args)}, {{p}}::uuid)", cursor[1])
    args = w.args
    args.append(min(limit, MAX_PAGE))
    rows = await conn.fetch(
        f"""
        SELECT l.id::text AS id, l.created_at, l.actor_type, l.actor_ref, s.name AS actor_name, l.action,
               l.entity_type, l.entity_id::text AS entity_id, l.entity_label, l.summary,
               l.before::text AS before, l.after::text AS after
        {LOG_FROM}
        {w.clause()}
        ORDER BY l.created_at DESC, l.id DESC
        LIMIT ${len(args)}
        """,  # noqa: S608 — fixed fragments, values are bound
        *args,
    )
    items = [
        {
            "id": r["id"],
            "at": r["created_at"],
            "actor": {"type": r["actor_type"], "id": r["actor_ref"], "name": r["actor_name"]},
            "action": r["action"],
            "entity_type": r["entity_type"],
            "entity_id": r["entity_id"],
            "entity_label": r["entity_label"],
            "summary": r["summary"],
            "before": _loads(r["before"]),
            "after": _loads(r["after"]),
        }
        for r in rows
    ]
    next_before = paging.next_cursor(items, args[-1])
    out = {"items": items, "next_before": next_before, "names": await audit_names.resolve(conn, items)}
    if by_rule is not None:
        out["by_rule"] = by_rule
    return out
