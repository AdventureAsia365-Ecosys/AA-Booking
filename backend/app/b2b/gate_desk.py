"""The staff side of the supplier gate (AA-1358; Jira PR-33 step 3 to 4, :mod:`app.b2b.confirm_gate`).

- **Holds waiting for suppliers** (:func:`list_holds`, ``b2b_desk.read``): the agencies' live holds with a line that
  needs a supplier's yes, each line's basis, state and the supplier requests behind it (staff see the supplier
  names; the agency never does). ``blocked`` (default) keeps the holds AA cannot confirm yet. Each line carries the
  name staff read on the case (:func:`app.b2b.holds.line_titles`: the CIS tour title, "hotel · room type" or the
  service title), its service date, nights or tour days, and the hold its title and travel dates (:func:`labels`),
  so the tab never prints a line id or the agency's raw reference as the only label. AA-1355: a new-net request
  says how its DMC price hold stands (``price_hold``: held until ``price_hold_until``, lapsed, or not stated) and a
  line whose DMC price hold lapsed is blocking (``price_hold_lapsed``: withdraw the request and ask again).
- **Ask the suppliers of a hold** (:func:`ask_for_hold`, ``b2b_desk.write``): a hold whose quote never asked (a quote
  made before the CRM sent ``request_suppliers``, or a room the quote answered available that the hold held on
  request because its allotment was used up meanwhile) gets its supplier requests now
  (:func:`app.b2b.supplier_requests.open_for_quote`, keyed by the hold's agency and proposal ref, so the agency's
  requote reuses them).
- **Staff desk bookings** (:mod:`app.b2b.desk_bookings`): :func:`ask_for_entry` asks the suppliers of a booking
  before it is entered (a quote of the agency reference, no hold); the entry itself links its quote to those requests
  (:func:`link_entry`), so the confirm passes once they confirmed. ``confirm_gate.staff_override`` checks an
  administrator's reason to book before that (``supplier_gate.approve``).
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

import asyncpg

from app.auth.staff import Staff
from app.b2b import confirm_gate, desk_filters, final_quote, holds, plan_span, quotes, supplier_requests
from app.b2b.errors import B2BError
from app.errors import Conflict, Invalid, NotFound, Unavailable
from app.pricing import policy_values
from app.terms import price_hold

log = logging.getLogger(__name__)

MAX_HOLDS = 100  # technical-constant: one page of the staff list (the query's LIMIT bound)

HOLDS_SQL = """
SELECT h.id::text AS id, h.quote_id::text AS quote_id, h.partner_id::text AS partner_id, h.proposal_ref,
       h.proposal_version, h.expires_at, h.created_at, p.agency_name
FROM booking.b2b_holds h
JOIN booking.b2b_partners p ON p.id = h.partner_id
WHERE h.status = 'active' AND h.expires_at > now()
  AND EXISTS (SELECT 1 FROM booking.b2b_hold_lines x
              WHERE x.hold_id = h.id AND x.held_as = 'on_request' AND x.departure_id IS NULL)
  AND {agency}
ORDER BY h.expires_at, h.id
LIMIT $1
"""
HOLD_SQL = """
SELECT h.id::text AS id, h.quote_id::text AS quote_id, h.partner_id::text AS partner_id, h.proposal_ref, h.status,
       h.expires_at
FROM booking.b2b_holds h WHERE h.id = $1::uuid
"""
HELD_SQL = """
SELECT line_no, line_ref, held_as, departure_id::text AS departure_id
FROM booking.b2b_hold_lines WHERE hold_id = $1::uuid ORDER BY line_no
"""
REQUESTS_SQL = """
SELECT DISTINCT i.line_ref, r.id::text AS id, r.code, r.status, r.due_at, s.company_name AS supplier_name
FROM booking.supplier_request_items i
JOIN booking.supplier_requests r ON r.id = i.supplier_request_id
JOIN booking.suppliers s ON s.id = r.supplier_id
WHERE i.quote_id = $1::uuid
ORDER BY r.code
"""
# The quote lines' labels only (no price or net column): what the line is and when.
QUOTE_LINES_SQL = """
SELECT line_no, line_ref, component_id, component_kind, service_date, nights
FROM booking.b2b_quote_lines WHERE quote_id = $1::uuid ORDER BY line_no
"""


def _on_request(line: Any) -> bool:
    return line["held_as"] == "on_request" and not line["departure_id"]


async def labels(conn: asyncpg.Connection, quote_id: str) -> tuple[dict[int, dict[str, Any]], dict[str, Any]]:
    """({line_no: the line's title, service date, nights, tour days}, the hold's title and travel dates) of a quote.

    The title is :func:`app.b2b.holds.line_titles` (the trip case's item names; a name that cannot be read falls back
    to the kind). The hold's title is its first tour line's, else its first line's; its dates run from the first
    service date to the trip's last day (:func:`app.b2b.plan_span.trip_end`, as the confirmation shows)."""
    lines = await conn.fetch(QUOTE_LINES_SQL, quote_id)
    plan_of = {r["line_no"]: plan_span.plan_id_of(r["component_id"]) for r in lines}
    days, source = await plan_span.plan_days(conn, sorted({p for p in plan_of.values() if p}))
    titles = await holds.line_titles(conn, lines, source) if lines else {}
    per_line = {
        r["line_no"]: {
            "title": titles.get(r["line_no"]),
            "service_date": r["service_date"],
            "nights": r["nights"],
            "days": plan_span.line_span(r, days) if plan_of[r["line_no"]] else None,
        }
        for r in lines
    }
    return per_line, _hold_label(lines, titles, plan_of, days)


def _hold_label(
    lines: list[Any], titles: dict[int, str], plan_of: dict[int, str | None], days: dict[str, int]
) -> dict[str, Any]:
    """The hold's title (its first tour line's, else its first line's) and travel dates."""
    first = ([r for r in lines if plan_of[r["line_no"]]] or list(lines))[:1]
    dated = [r["service_date"] for r in lines if r["service_date"]]
    return {
        "title": titles.get(first[0]["line_no"]) if first else None,
        "start_date": min(dated) if dated else None,
        "end_date": plan_span.trip_end(lines, days),
    }


NO_LABEL: dict[str, Any] = {"title": None, "service_date": None, "nights": None, "days": None}


def _line_out(v: confirm_gate.Verdict, requests: list[dict[str, Any]], label: dict[str, Any]) -> dict[str, Any]:
    return {
        "line_ref": v.line_ref,
        **label,
        "basis": v.basis,
        "supplier_state": v.state,
        "due_at": v.due_at if v.state == "waiting" else None,
        "blocking": v.blocking,
        "price_hold_lapsed": v.lapsed,
        "requests": requests,
    }


def _request_out(r: Any, held: dict[str, price_hold.DmcHold], now: datetime) -> dict[str, Any]:
    """A request behind a line; a new-net one also says how its DMC price hold stands (AA-1355: held until a time,
    lapsed, or not stated: staff ask the DMC again before the price is passed on)."""
    dmc = held.get(r["id"])
    return {
        "code": r["code"],
        "status": r["status"],
        "due_at": r["due_at"],
        "supplier_name": r["supplier_name"],
        "price_hold": dmc.state(now) if dmc is not None else None,
        "price_hold_until": dmc.until(now) if dmc is not None else None,
    }


async def hold_view(conn: asyncpg.Connection, hold: Any) -> dict[str, Any]:
    """One hold with each line's gate verdict and the supplier requests behind it."""
    now = datetime.now(UTC)
    found = await confirm_gate.verdicts(conn, hold["quote_id"], await conn.fetch(HELD_SQL, hold["id"]))
    holds = await price_hold.quote_holds(conn, hold["quote_id"])  # read once: the lapsed lines and the requests
    found = await confirm_gate.mark_lapsed(conn, hold["quote_id"], found, now, holds)
    held = {h.request_id: h for h in holds}
    by_line: dict[str, list[dict[str, Any]]] = {}
    for r in await conn.fetch(REQUESTS_SQL, hold["quote_id"]):
        by_line.setdefault(r["line_ref"], []).append(_request_out(r, held, now))
    per_line, span = await labels(conn, hold["quote_id"])
    lines = [_line_out(v, by_line.get(v.line_ref, []), per_line.get(v.line_no, NO_LABEL)) for v in found]
    final = final_quote.staff_part(await final_quote.latest(conn, hold["id"]))  # AA-1359
    return {
        "hold_id": hold["id"],
        "quote_id": hold["quote_id"],
        "partner_id": hold["partner_id"],
        "agency_name": hold.get("agency_name"),
        "proposal_ref": hold["proposal_ref"],
        **span,
        "expires_at": hold["expires_at"],
        "placed_at": hold.get("created_at"),  # AA-1322: the desk inbox counts the agency's wait from here
        "ready": not any(line["blocking"] for line in lines),
        "lines": lines,
        "final_quote": final,
    }


async def list_holds(
    conn: asyncpg.Connection, *, blocked: bool = True, limit: int = 50, include_test: bool = False
) -> dict[str, Any]:
    """``include_test``: also the holds of synthetic agencies (B2B desk UX: hidden by default, :mod:`desk_filters`)."""
    if not 1 <= limit <= MAX_HOLDS:
        raise Invalid("invalid_page", f"limit is 1..{MAX_HOLDS}")
    sql = HOLDS_SQL.format(agency=await desk_filters.agency_filter(conn, "p", include_test))
    items = [await hold_view(conn, h) for h in await conn.fetch(sql, limit)]
    return {"items": [i for i in items if not (blocked and i["ready"])]}


async def live_count(conn: asyncpg.Connection, *, include_test: bool = False) -> int:
    """How many live holds the tab could list before the ``blocked`` filter (``HOLDS_SQL`` without its bound:
    ``LIMIT NULL`` is no limit), so a reader of one page knows whether more holds exist (AA-1322 inbox)."""
    sql = HOLDS_SQL.format(agency=await desk_filters.agency_filter(conn, "p", include_test))
    return int(await conn.fetchval(f"SELECT count(*) FROM ({sql}) x", None) or 0)  # noqa: S608


async def waiting_count(conn: asyncpg.Connection, *, include_test: bool = False) -> int:
    """How many holds the tab lists by default (waiting for suppliers): its own list, so the badge matches it."""
    return len((await list_holds(conn, blocked=True, limit=MAX_HOLDS, include_test=include_test))["items"])


async def _open(
    conn: asyncpg.Connection,
    *,
    partner_id: str,
    proposal_ref: str,
    quote_id: str,
    actor: str,
    held: list[int] | None = None,
) -> None:
    try:
        await supplier_requests.open_for_quote(
            conn, partner_id=partner_id, proposal_ref=proposal_ref, quote_id=quote_id, actor=actor, held=held
        )
    except policy_values.PolicyUnavailable as exc:
        log.warning("supplier_gate_policy_unavailable error=%s", exc)
        raise Unavailable("unavailable", "supplier request timings are not available (Pricing > Policy)") from None


async def ask_for_hold(pool: asyncpg.Pool, staff: Staff, hold_id: str) -> dict[str, Any]:
    """Ask the suppliers of a live hold's quote now (a request already live is reused, nothing asked twice)."""
    async with pool.acquire() as conn, conn.transaction():
        hold = await conn.fetchrow(HOLD_SQL, hold_id)
        if hold is None:
            raise NotFound("hold_not_found", "no B2B hold with this id")
        if hold["status"] != "active" or hold["expires_at"] <= datetime.now(UTC):
            raise Conflict("hold_not_active", "the hold is not live; the agency places a new one")
        # The hold's own on-request lines are asked too: a room the quote answered available may have been held on
        # request (its allotment was used up before the hold), and the quote alone never asked about it.
        held = [r["line_no"] for r in await conn.fetch(HELD_SQL, hold_id) if _on_request(r)]
        await _open(conn, partner_id=hold["partner_id"], proposal_ref=hold["proposal_ref"],
                    quote_id=hold["quote_id"], actor=staff.cis_user_id, held=held)  # fmt: skip
        return await hold_view(conn, hold)


async def link_entry(
    conn: asyncpg.Connection, staff: Staff, *, partner_id: str, agency_ref: str, quote_id: str
) -> None:
    """A staff desk booking's quote names the supplier requests of its agency reference (asked earlier by
    :func:`ask_for_entry`; a line not asked yet is asked now, and that request only lives if the booking does)."""
    await _open(conn, partner_id=partner_id, proposal_ref=agency_ref, quote_id=quote_id, actor=staff.cis_user_id)


async def ask_for_entry(
    pool: asyncpg.Pool,
    staff: Staff,
    *,
    partner: Any,
    agency_ref: str,
    version: int,
    currency: str,
    lines: list[quotes.AskLine],
) -> dict[str, Any]:
    """Ask the suppliers of a booking staff are about to enter: a quote of the agency reference (no hold), its
    supplier requests, and each line's state. Enter the booking once they confirmed."""
    async with pool.acquire() as conn, conn.transaction():
        try:
            stored = await quotes.quote_in(
                conn,
                partner_id=partner["id"],
                client_id=partner["m2m_client_id"],
                proposal_ref=agency_ref,
                proposal_version=version,
                currency=currency,
                lines=lines,
            )
        except B2BError as exc:
            raise Conflict(exc.error, exc.message, **exc.extra) from None
        await _open(conn, partner_id=partner["id"], proposal_ref=agency_ref, quote_id=stored.quote_id,
                    actor=staff.cis_user_id)  # fmt: skip
        states = await supplier_requests.line_states(conn, stored.quote_id)
    return {
        "agency_ref": agency_ref,
        "quote_id": stored.quote_id,
        "lines": [{"line_ref": x.ask.line_ref, "supplier_request": states.get(x.ask.line_ref)} for x in lines],
    }
