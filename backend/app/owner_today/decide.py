"""AA-1394 — the "Only you decide" band of the business-owner Today (root ADR 0025 decision 5).

One queue per kind of decision the business owner takes, in this order, each only for a holder of its capability:

    key                         needs                   count from               list page (filter)
    supplier_bills_to_pay       payout.write            My work tile (same       /billing (bill_status=approved,
                                                        counter)                 approvable=me)
    supplier_bills_to_approve   bill.approve            My work tile             /billing (received, mine)
    supplier_bank_to_approve    supplier_bank.approve   My work tile             /suppliers (bank=pending, mine)
    terms_clauses_to_approve    terms_clause.approve    the drafts (all)         /agency-billing (tab=settings,
                                                                                 clauses=to_approve)
    agency_prices_to_approve    pricing.approve         :mod:`.prices` (all)     /pricing/agency-tiers
    billing_changes_to_approve  billing_config.approve  My work tile, no items   /agency-billing (tab=settings,
                                                                                 approvable=me)

Each queue answers ``{key, capability, available, count, oldest_at, href, items}``. ``items`` are the first
:data:`app.my_work_open_items.MAX_ITEMS` decisions, oldest first, read with the WHERE of the count (a bill tile's own
``bill_filter`` kwargs, the bank tile's approver rule), each ``{id, kind, ref, label, detail, amount, change, since,
due_at, href}``:

- ``amount``: ``{value, currency, usd}`` for a bill (to pay: what is still open; ``usd`` from the bill's own FX rate,
  null when it has none), null otherwise.
- ``change``: ``{before, after}`` in words (a bank account by bank name and last 4 digits only, a discount as a
  percentage, a clause by its heading and version), null for a bill (its amount is the decision).
- ``since``: when it started waiting (a bill: entered, or approved for a payout; a bank account: entered; a clause:
  last edited; a price row: created).

No account number, no free-text reason and no UUID in a label. The row opens a drawer on the page; the drawer approves
through the existing endpoint (never the row itself).
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any

import asyncpg

from app import my_work
from app import my_work_open_items as open_items
from app.auth import self_approval
from app.auth.staff import Staff
from app.errors import Unavailable
from app.ops import bill_filters, supplier_bills
from app.owner_today import prices
from app.owner_today.rows import iso, item, money
from app.suppliers import bank_accounts

log = logging.getLogger(__name__)

READ_ERRORS = (asyncpg.UndefinedTableError, asyncpg.UndefinedColumnError, Unavailable)


# ── supplier bills ───────────────────────────────────────────────────────────

BILL_KIND = {"supplier_bills_to_pay": "bill_pay", "supplier_bills_to_approve": "bill_approve"}


def _bill_items(key: str) -> Callable[[asyncpg.Connection, Staff, int], Awaitable[list[dict[str, Any]]]]:
    paying = key == "supplier_bills_to_pay"

    async def _fetch(conn: asyncpg.Connection, staff: Staff, n: int) -> list[dict[str, Any]]:
        clause, args = bill_filters.bill_filter(**await my_work.BILL_FILTERS[key](conn, staff))
        rows = await conn.fetch(
            "SELECT b.code, s.company_name AS supplier_name, b.bill_number, b.amount, bal.balance, b.currency,"
            " b.fx_rate_per_usd, b.created_at, b.approved_at, b.due_date"
            f" {supplier_bills.BILL_FROM} WHERE {clause}"  # noqa: S608 — constant fragments
            f" ORDER BY b.due_date, b.created_at, b.id LIMIT ${len(args) + 1}",
            *args,
            n,
        )
        return [
            item(
                BILL_KIND[key],
                r["code"],
                r["supplier_name"],
                f"/billing?bill={r['code']}",
                detail=f"{r['code']} · {r['bill_number']}",
                amount=money(r["balance"] if paying else r["amount"], r["currency"], r["fx_rate_per_usd"]),
                since=(r["approved_at"] or r["created_at"]) if paying else r["created_at"],
                due_at=r["due_date"],
            )
            for r in rows
        ]

    return _fetch


# ── supplier bank accounts ───────────────────────────────────────────────────

BANK_SQL = """
SELECT a.id::text AS id, s.code AS supplier_code, s.company_name, a.bank_name, a.account_last4, a.currency::text AS
       currency, a.entered_at, prev.bank_name AS prev_bank, prev.account_last4 AS prev_last4
  FROM booking.supplier_bank_account a
  JOIN booking.suppliers s ON s.id = a.supplier_id
  LEFT JOIN LATERAL (
      SELECT p.bank_name, p.account_last4 FROM booking.supplier_bank_account p
       WHERE p.supplier_id = a.supplier_id AND p.status = 'approved'
       ORDER BY p.approved_at DESC LIMIT 1
  ) prev ON true
 WHERE a.status = 'pending' AND ($1::text IS NULL OR a.entered_by <> $1)
 ORDER BY a.entered_at, a.id
 LIMIT $2
"""


def _account(bank: str | None, last4: str | None) -> str | None:
    return f"{bank} {bank_accounts.masked(last4)}" if bank and last4 else None


async def _bank_items(conn: asyncpg.Connection, staff: Staff, n: int) -> list[dict[str, Any]]:
    """The pending accounts the caller may approve now (the rule of :func:`app.suppliers.bank_accounts.queue`)."""
    if await bank_accounts.approver_kind(conn, staff) is None:
        return []
    mine_too = await self_approval.may_self_approve(conn, staff)
    rows = await conn.fetch(BANK_SQL, None if mine_too else staff.cis_user_id, n)
    return [
        item(
            "bank",
            r["supplier_code"],
            r["company_name"],
            f"/suppliers/{r['supplier_code']}?tab=bank",
            detail=r["currency"],
            change={
                "before": _account(r["prev_bank"], r["prev_last4"]),
                "after": _account(r["bank_name"], r["account_last4"]),
            },
            since=r["entered_at"],
        )
        for r in rows
    ]


# ── partner terms clauses ────────────────────────────────────────────────────

# AA-1394 (live check 09/12/2026): "Open all N" opens the Terms clauses list filtered to the drafts the caller may
# approve (draft, last edited by another person: the same rule as CLAUSES_SQL), so the list total is N.
CLAUSES_HREF = "/agency-billing?tab=settings&clauses=to_approve"

CLAUSES_SQL = """
SELECT code, heading, body, version, updated_at, count(*) OVER ()::int AS total, min(updated_at) OVER () AS oldest
  FROM booking.partner_terms_clause
 WHERE status = 'draft' AND updated_by <> $1
 ORDER BY updated_at, code
"""


async def _clauses(conn: asyncpg.Connection, staff: Staff, n: int) -> dict[str, Any]:
    """The draft clauses the caller may approve (not their own last edit: the approve endpoint's maker-checker)."""
    rows = await conn.fetch(CLAUSES_SQL, staff.cis_user_id)
    items = [
        item(
            "terms_clause",
            r["code"],
            r["heading"],
            CLAUSES_HREF,
            detail=f"Version {r['version']}",
            change={"before": None, "after": f"{r['heading']} (version {r['version']})"},
            version=r["version"],
            text=r["body"],
            since=r["updated_at"],
        )
        for r in rows[:n]
    ]
    return {"count": len(rows), "oldest_at": rows[0]["oldest"] if rows else None, "items": items}


# ── the band ─────────────────────────────────────────────────────────────────

TILE_QUEUES: tuple[tuple[str, str], ...] = (
    ("supplier_bills_to_pay", "/billing"),
    ("supplier_bills_to_approve", "/billing"),
    ("supplier_bank_to_approve", "/suppliers"),
)
ITEMS = {
    "supplier_bills_to_pay": _bill_items("supplier_bills_to_pay"),
    "supplier_bills_to_approve": _bill_items("supplier_bills_to_approve"),
    "supplier_bank_to_approve": _bank_items,
}


def href(path: str, query: dict[str, str]) -> str:
    return path + ("?" + "&".join(f"{k}={v}" for k, v in query.items()) if query else "")


def _unavailable(key: str, capability: str, link: str) -> dict[str, Any]:
    return {
        "key": key,
        "capability": capability,
        "available": False,
        "count": None,
        "oldest_at": None,
        "href": link,
        "items": [],
    }


async def _tile_queue(conn: asyncpg.Connection, staff: Staff, key: str, path: str, n: int) -> dict[str, Any] | None:
    tile = await my_work.count_tile(conn, staff, key)
    if tile is None:
        return None
    link = href(path, tile["filter"])
    if not tile["available"]:
        return _unavailable(key, tile["capability"], link)
    fetch = ITEMS.get(key)
    try:
        items = await fetch(conn, staff, n) if (fetch and tile["count"]) else []
    except READ_ERRORS as exc:
        log.warning("owner_today_items_unavailable queue=%s error=%s", key, type(exc).__name__)
        items = []
    return {
        "key": key,
        "capability": tile["capability"],
        "available": True,
        "count": tile["count"],
        "oldest_at": tile["oldest_at"],
        "href": link,
        "items": items,
    }


async def _own_queue(
    conn: asyncpg.Connection,
    staff: Staff,
    key: str,
    capability: str,
    link: str,
    read: Callable[[asyncpg.Connection, Staff, int], Awaitable[dict[str, Any]]],
    n: int,
) -> dict[str, Any] | None:
    if not staff.can(capability):
        return None
    try:
        got = await read(conn, staff, n)
    except READ_ERRORS as exc:
        log.warning("owner_today_queue_unavailable queue=%s error=%s", key, type(exc).__name__)
        return _unavailable(key, capability, link)
    return {
        "key": key,
        "capability": capability,
        "available": True,
        "count": got["count"],
        "oldest_at": iso(got["oldest_at"]),
        "href": link,
        "items": got["items"],
    }


async def band(conn: asyncpg.Connection, staff: Staff, n: int = open_items.MAX_ITEMS) -> list[dict[str, Any]]:
    """The queues of the band the caller holds, in display order (see the module docstring)."""
    queues = [await _tile_queue(conn, staff, key, path, n) for key, path in TILE_QUEUES]
    queues.append(
        await _own_queue(conn, staff, "terms_clauses_to_approve", "terms_clause.approve", CLAUSES_HREF, _clauses, n)
    )
    queues.append(
        await _own_queue(
            conn, staff, "agency_prices_to_approve", "pricing.approve", "/pricing/agency-tiers", prices.pending, n
        )
    )
    queues.append(await _tile_queue(conn, staff, "billing_changes_to_approve", "/agency-billing", 0))
    return [q for q in queues if q is not None]
