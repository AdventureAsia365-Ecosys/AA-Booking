"""AA-1318 — My work v2: the ``open_items.v1`` fields of the Booking My work summary (root ADR 0025 decision 2).

The Today page (``/today``) reads ``GET /booking/my-work/summary`` like the old dashboard band, with more per tile
(every field additive, so a caller of the v1 shape is unchanged):

- ``band``: ``late`` (something in the queue is past its due time), ``due_today`` (due by the end of today in the ops
  time zone ``b2b_ops_timezone``, ICT, and not late), ``decide`` (an approval waiting for the viewer), ``do`` (work)
  or ``watch`` (shown, never added to the badge: the business-owner self-approvals of the month; AA-1405 the
  decisions the rules made on their own; AA-1412 the cancellations that leave AA paying supplier fees).
- ``severity``: ``danger`` (late), ``warn`` (due today, or an approval waiting), ``info`` (work waiting) or ``none``.
- ``late`` / ``due_today``: counts of the tile's own items, from the tile's own due column; ``null`` when the queue has
  no due date (never 0 then). ``due_at``: the earliest due time (the tile's ``earliest_due``; for on-request lines
  the answer deadline ``answer_due_at``).
- ``counts_toward_total``: false only for ``watch`` tiles.
- ``items`` (only with ``?items=N``, N at most :data:`MAX_ITEMS`): the first N named items of the queue, in the order
  of the list the tile opens (on-request lines by answer deadline), each ``{id, label, reason, href, since, due_at}``.
  They are read with the WHERE of that list, so they are always among the items the count counts. No UUID, money or
  issue id in a label.

Due rules, per tile (one place, :data:`OVERDUE_TILES` / :func:`_due`):

- ``trip_checks_overdue`` / ``trip_checks_unassigned`` / ``supplier_bills_overdue`` / ``agency_invoices_overdue``:
  every item is past its due date: ``late`` = count, ``due_today`` = 0.
- ``b2b_on_request``: ``late`` = lines whose answer deadline has passed, ``due_today`` = the rest due by the end of
  today (one count query with the On request tab's WHERE).
- ``supplier_bills_due_soon``: ``late`` = 0 (an overdue bill is the overdue tile), ``due_today`` = the bills of the
  tile due today or earlier (the list's own ``due_before`` filter).
- ``contracts_ending_soon``: ``late`` = 0 (an ended contract is not listed), ``due_today`` = the contracts ending today
  (the expiring list itself); ``price_versions_ending`` (AA-1446) the same over the price versions ending list.
- every other tile: no due date (``null``).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from typing import Any
from zoneinfo import ZoneInfo

import asyncpg

from app.agency_billing import invoices as agency_invoices
from app.auth import owner_reader
from app.auth.owner_reader import Reader
from app.b2b import desk, desk_filters
from app.catalog import price_version_expiry
from app.ops import bill_filters, lifecycle, supplier_bills, trip_checks
from app.suppliers import code_series
from app.supply import contract_expiry
from app.trip_cases import service as trip_cases

CONTRACT = "open_items.v1"
APP = "booking"
ENDING_VERSIONS = "price_versions_ending"  # AA-1446: the My work tile of the price versions ending soon
MAX_ITEMS = 5  # technical-constant: open_items.v1 caps items[] at 5 per queue (root ADR 0025 decision 2 rule 2)

LATE, DUE_TODAY, DECIDE, DO, WATCH = "late", "due_today", "decide", "do", "watch"
BANDS = (LATE, DUE_TODAY, DECIDE, DO, WATCH)
SEVERITIES = ("danger", "warn", "info", "none")

WATCH_TILES = frozenset({"owner_self_approvals", "rule_decisions", "cancellations_contract_mismatch"})
# Every item of these tiles is already past its due date.
OVERDUE_TILES = frozenset(
    {"trip_checks_overdue", "trip_checks_unassigned", "supplier_bills_overdue", "agency_invoices_overdue"}
)


@dataclass(frozen=True)
class Clock:
    """When the counts are taken: now (UTC), today and the end of today in the ops time zone."""

    now: datetime
    today: date
    day_end: datetime


async def clock(conn: asyncpg.Connection, now: datetime | None = None) -> Clock:
    tz = ZoneInfo(await lifecycle.ops_timezone(conn))
    at = (now or datetime.now(UTC)).astimezone(tz)
    end = datetime.combine(at.date(), time.max, tzinfo=tz)
    return Clock(now=at.astimezone(UTC), today=at.date(), day_end=end.astimezone(UTC))


# ── due counts ───────────────────────────────────────────────────────────────


async def _on_request_due(conn: asyncpg.Connection, at: Clock) -> dict[str, Any]:
    where = f"{desk.STATE_WHERE['open']} AND {await desk_filters.agency_filter(conn, 'p', False)}"
    row = await conn.fetchrow(
        "SELECT count(*) FILTER (WHERE l.answer_due_at <= $1)::int AS late,"
        " count(*) FILTER (WHERE l.answer_due_at > $1 AND l.answer_due_at <= $2)::int AS due_today,"
        f" min(l.answer_due_at) AS due_at {desk.LINE_FROM} WHERE {where}",  # noqa: S608 — constant fragments
        at.now,
        at.day_end,
    )
    return {"late": int(row["late"] or 0), "due_today": int(row["due_today"] or 0), "due_at": row["due_at"]}


async def _bills_due_today(conn: asyncpg.Connection, at: Clock, tile: dict[str, Any]) -> dict[str, Any]:
    first = tile.get("earliest_due")
    if first is None or first > at.today:
        return {"late": 0, "due_today": 0, "due_at": first}
    days = tile.get("days")
    got = await supplier_bills.queue(conn, status="open", due_soon_days=days, due_before=at.today)
    return {"late": 0, "due_today": int(got["count"] or 0), "due_at": first}


async def _contracts_ending_today(
    conn: asyncpg.Connection, at: Clock, tile: dict[str, Any], include_test: bool
) -> dict[str, Any]:
    first = tile.get("earliest_due")
    if first is None or first > at.today:
        return {"late": 0, "due_today": 0, "due_at": first}
    listed = await contract_expiry.expiring(conn, today=at.today, include_test=include_test)
    return {"late": 0, "due_today": sum(1 for r in listed["items"] if r["valid_to"] <= at.today), "due_at": first}


async def _price_versions_ending_today(conn: asyncpg.Connection, at: Clock, tile: dict[str, Any]) -> dict[str, Any]:
    """AA-1446: like the contracts, ``late`` = 0 (an ended version is not listed), ``due_today`` = the versions whose
    last travel day is today."""
    first = tile.get("earliest_due")
    if first is None or first > at.today:
        return {"late": 0, "due_today": 0, "due_at": first}
    listed = await price_version_expiry.ending(conn, today=at.today)
    return {"late": 0, "due_today": sum(1 for r in listed["items"] if r["last_day"] <= at.today), "due_at": first}


async def _due(
    conn: asyncpg.Connection, key: str, tile: dict[str, Any], at: Clock, *, include_test: bool = False
) -> dict[str, Any]:
    """``late`` / ``due_today`` / ``due_at`` of one available tile (``null`` counts: no due date)."""
    count = int(tile.get("count") or 0)
    if key in OVERDUE_TILES:
        return {"late": count, "due_today": 0, "due_at": tile.get("earliest_due")}
    if count == 0 and key in ("b2b_on_request", "supplier_bills_due_soon", "contracts_ending_soon", ENDING_VERSIONS):
        return {"late": 0, "due_today": 0, "due_at": None}
    if key == "b2b_on_request":
        return await _on_request_due(conn, at)
    if key == "supplier_bills_due_soon":
        return await _bills_due_today(conn, at, tile)
    if key == "contracts_ending_soon":
        return await _contracts_ending_today(conn, at, tile, include_test)
    if key == ENDING_VERSIONS:
        return await _price_versions_ending_today(conn, at, tile)
    return {"late": None, "due_today": None, "due_at": None}


def band_of(key: str, group: str, late: int | None, due_today: int | None) -> str:
    if key in WATCH_TILES:
        return WATCH
    if late:
        return LATE
    if due_today:
        return DUE_TODAY
    return DECIDE if group == "approve" else DO


def severity_of(band: str, count: int | None) -> str:
    if not count or band == WATCH:
        return "none"
    if band == LATE:
        return "danger"
    if band in (DUE_TODAY, DECIDE):
        return "warn"
    return "info"


# ── named items ──────────────────────────────────────────────────────────────

ItemsFn = Callable[[asyncpg.Connection, Reader, dict[str, Any], int], Awaitable[list[dict[str, Any]]]]


def _iso(value: Any) -> str | None:
    return value.isoformat() if value is not None else None


def _item(ident: str, label: str, href: str, *, reason: str | None = None, since: Any = None, due: Any = None) -> dict:
    return {"id": ident, "label": label, "reason": reason, "href": href, "since": _iso(since), "due_at": _iso(due)}


async def _case_items(conn: asyncpg.Connection, staff: Reader, _f: dict[str, Any], n: int) -> list[dict[str, Any]]:
    open_statuses = [st for st in trip_cases.STATUSES if st not in trip_cases.TERMINAL_STATUSES]
    clause, args = trip_cases.case_filter(statuses=open_statuses, assignee=owner_reader.key(staff))
    rows = await conn.fetch(
        f"SELECT tc.code, tc.created_at, {trip_cases.PARTY_AGENCY} FROM booking.trip_cases tc WHERE {clause}"  # noqa: S608
        f" ORDER BY tc.created_at DESC LIMIT ${len(args) + 1}",
        *args,
        n,
    )
    return [
        _item(
            f"case:{r['code']}", r["code"], f"/cases/{r['code']}", reason=r["party_agency_name"], since=r["created_at"]
        )
        for r in rows
    ]


def _check_items(assignee: Callable[[Reader], str]) -> ItemsFn:
    async def _fetch(conn: asyncpg.Connection, staff: Reader, _f: dict[str, Any], n: int) -> list[dict[str, Any]]:
        rows = await conn.fetch(
            f"SELECT k.id::text AS id, k.title, k.due_date, tc.code {trip_checks.CHECK_FROM}"  # noqa: S608
            f" WHERE {trip_checks.COUNT_WHERE} AND {trip_checks.OVERDUE}"
            " ORDER BY k.due_date NULLS LAST, tc.start_date NULLS LAST, tc.code, k.created_at, k.id LIMIT $6",
            list(trip_checks.BOARD_STATUSES),
            assignee(staff),
            None,
            None,
            None,
            n,
        )
        return [
            _item(f"check:{r['id']}", r["code"], f"/cases/{r['code']}?tab=checks", reason=r["title"], due=r["due_date"])
            for r in rows
        ]

    return _fetch


async def _on_request_items(conn: asyncpg.Connection, _s: Reader, _f: dict[str, Any], n: int) -> list[dict[str, Any]]:
    listed = await desk.list_on_request(conn, state="open", limit=n)
    out = []
    for line in listed["items"]:
        case = line.get("trip_case") or {}
        agency = (line.get("partner") or {}).get("agency_name")
        code = case.get("code") or ""
        label = " · ".join(x for x in (agency, code) if x) or code
        what = (line.get("component") or {}).get("label")
        out.append(
            _item(
                f"on_request:{line['hold_id']}:{line['line_ref']}",
                label,
                f"/cases/{code}?tab=suppliers" if code else "/b2b-desk",
                reason=what,
                since=line.get("requested_at"),
                due=line.get("answer_due_at"),
            )
        )
    return out


def bill_items(filters: Callable[[asyncpg.Connection, Reader], Awaitable[dict[str, Any]]]) -> ItemsFn:
    """The first bills of a bill tile, by the /billing list's order, with the tile's own filter kwargs."""

    async def _fetch(conn: asyncpg.Connection, staff: Reader, _f: dict[str, Any], n: int) -> list[dict[str, Any]]:
        clause, args = bill_filters.bill_filter(**await filters(conn, staff))
        rows = await conn.fetch(
            f"SELECT b.code, s.company_name AS supplier_name, b.due_date, b.created_at {supplier_bills.BILL_FROM}"  # noqa: S608
            f" WHERE {clause} ORDER BY b.due_date, b.created_at DESC, b.id DESC LIMIT ${len(args) + 1}",
            *args,
            n,
        )
        return [
            _item(
                f"bill:{r['code']}",
                r["code"],
                f"/billing?bill={r['code']}",
                reason=r["supplier_name"],
                since=r["created_at"],
                due=r["due_date"],
            )
            for r in rows
        ]

    return _fetch


async def _invoice_items(conn: asyncpg.Connection, _s: Reader, _f: dict[str, Any], n: int) -> list[dict[str, Any]]:
    cond, args = agency_invoices.invoice_filter(status="overdue")
    rows = await conn.fetch(
        f"SELECT i.number, p.agency_name, i.due_date, i.created_at {agency_invoices.INVOICE_FROM}"  # noqa: S608
        f" WHERE {cond} ORDER BY i.due_date, i.created_at LIMIT ${len(args) + 1}",
        *args,
        n,
    )
    return [
        _item(
            f"invoice:{r['number']}",
            r["number"] or "",
            f"/agency-billing?status=overdue&q={r['number']}",
            reason=r["agency_name"],
            since=r["created_at"],
            due=r["due_date"],
        )
        for r in rows
    ]


async def _ending_version_items(conn: asyncpg.Connection, _s: Reader, _f: dict[str, Any], n: int) -> list[dict]:
    """AA-1446: the versions ending soonest, by tour title (the tour key when the catalog has none), each opening the
    version on Price setup."""
    listed = await price_version_expiry.ending(conn)
    return [
        _item(
            f"price_version:{r['id']}",
            f"{r['title'] or r['source_id']} · v{r['version_no']}",
            r["page"],
            reason=r["label"],
            due=r["last_day"],
        )
        for r in listed["items"][:n]
    ]


ITEMS: dict[str, ItemsFn] = {
    "my_open_cases": _case_items,
    "trip_checks_overdue": _check_items(owner_reader.key),
    "trip_checks_unassigned": _check_items(lambda _s: "none"),
    "b2b_on_request": _on_request_items,
    "agency_invoices_overdue": _invoice_items,
    ENDING_VERSIONS: _ending_version_items,  # AA-1446
}


# ── one tile ─────────────────────────────────────────────────────────────────


async def extend(
    conn: asyncpg.Connection,
    staff: Reader,
    tile: dict[str, Any],
    raw: dict[str, Any] | None,
    at: Clock,
    items: int,
    items_fn: ItemsFn | None,
) -> dict[str, Any]:
    """The open_items.v1 fields of one tile answer (``tile`` = the v1 answer, ``raw`` = its counter's result, None
    when the tile is not available)."""
    key, group = tile["key"], tile["group"]
    if not tile["available"] or raw is None:
        band = WATCH if key in WATCH_TILES else (DECIDE if group == "approve" else DO)
        out = {"band": band, "severity": "none", "late": None, "due_today": None, "due_at": None}
        return {**tile, **out, "counts_toward_total": key not in WATCH_TILES, **({"items": []} if items else {})}
    due = await _due(conn, key, raw, at, include_test=code_series.sees(staff))
    band = band_of(key, group, due["late"], due["due_today"])
    out = {
        **tile,
        "band": band,
        "severity": severity_of(band, tile["count"]),
        "late": due["late"],
        "due_today": due["due_today"],
        "due_at": _iso(due["due_at"]),
        "counts_toward_total": key not in WATCH_TILES,
    }
    if items:
        out["items"] = await items_fn(conn, staff, raw, items) if (items_fn and tile["count"]) else []
    return out


def as_of(at: Clock) -> str:
    return at.now.isoformat()
