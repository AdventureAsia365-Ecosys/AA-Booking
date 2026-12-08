"""The B2B desk inbox (AA-1322; UI/UX audit of 01/12/2026 §7.4 "B2B desk inbox for what agencies wait on").

One list of the cases where the next move is AA's while an agency waits, read from the lists the desk already has, so
a row here and the row on its own tab never disagree. Each row says how long the agency has waited
(``waiting_since``), the agency, the case code (or the agency's proposal reference before AA confirmed), what is
concerned, the next action (``action``, a code the page words) and, when one applies, a deadline (``due_at``).
``GET /booking/b2b-desk/inbox`` (``b2b_desk.read``) answers them ordered by how long the agency has waited.

Kinds (:data:`KINDS`), each with the sources behind it:

- ``quote_requested``: an open supplier request (the agency asked for a quote AA must confirm with the supplier:
  ``chase_supplier``, :func:`app.b2b.supplier_request_desk.list_requests`), a live hold whose suppliers were never
  asked (``ask_suppliers``, :func:`app.b2b.gate_desk.list_holds`), and a booking staff entered for an agency at a
  price below the floor that waits for a second person's approval (``approve_price``, the Agency bookings page's
  "awaiting approval", :mod:`app.b2b.desk_bookings`);
- ``supplier_answered``: a live hold a supplier answered so that AA must act before the agency can confirm: a declined
  line (``offer_alternative``) or a DMC price hold that lapsed (``ask_again``);
- ``price_changed``: a live hold whose final quote is higher than the provisional one (the CRM was told by event; AA
  follows up with the agency before the hold ends, ``follow_up_price``);
- ``agency_confirmed``: the agency confirmed and AA owes the next step: an on-request line to accept or decline
  (``answer_line``, or ``answer_on_suppliers_tab`` when a supplier booking covers it,
  :func:`app.b2b.desk.list_on_request`),
  a supplier booking still to send (``send_supplier_booking``) and, for ``agency_billing.read``, a per-booking agency
  invoice left as a draft (``issue_invoice``, the job drafts one again after a void);
- ``payment_received``: an agency payment recorded on a tour settlement invoice (one case's booking) that waits for
  its approval (``approve_payment``, never by the person who recorded it), ``agency_billing.read`` only. Payments on
  other invoices (period statements, credit notes) are not one case's wait: Agency billing > Payments and My work
  list every payment to approve;
- ``hold_ends_soon``: a live hold that ends within ``b2b_desk_hold_ends_soon_hours`` (Pricing > Policy, bk-094):
  ``chase_suppliers_hold`` while one of its supplier requests is open, else ``remind_agency``. Without a value in
  force the kind is listed in ``unavailable`` and the other kinds still answer. A hold that already has a row of
  another kind (a gate row, a price change, a price approval) is not listed twice: that row carries
  ``hold_ends_soon`` instead (its ``due_at`` is already the hold's end), and ``counts["hold_ends_soon"]`` still
  counts it.

Rows of a hold say whether the Waiting for suppliers tab lists it (``on_gate``: the hold has an on-request line with
no departure, ``gate_desk.HOLDS_SQL``), so the page links there only when the hold is on that tab.

Test data is hidden like every desk list (:mod:`app.b2b.desk_filters`). Each source reads at most
:data:`SOURCE_CAP` rows; ``counts`` are the full totals per kind, ``total`` the distinct rows (a merged hold-ends-soon
row is counted once) and ``truncated`` says a source had more (for the gate list: more live holds than its page).
No traveller data: the agency's name, codes, dates, item titles and the money of AA's own documents only (no payment
reference, no floor price).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any

import asyncpg

from app.b2b import desk, desk_filters, gate_desk
from app.b2b import supplier_request_desk as desk_requests
from app.pricing import policy_values
from app.pricing.policy_params_supplier_requests import DESK_HOLD_ENDS_SOON_HOURS

KINDS = (
    "quote_requested",
    "supplier_answered",
    "price_changed",
    "agency_confirmed",
    "payment_received",
    "hold_ends_soon",
)
SOURCE_CAP = 100  # technical-constant: rows read per source (one page of each desk list, desk.MAX_PAGE)
BILLING_PERMISSION = "agency_billing.read"
LATEST = datetime.max.replace(tzinfo=UTC)

PRICE_CHANGED_SQL = """
SELECT h.id::text AS hold_id, h.quote_id::text AS quote_id, h.proposal_ref, h.expires_at, p.agency_name,
       f.created_at, f.currency::text AS currency, f.provisional_total, f.final_total,
       EXISTS (SELECT 1 FROM booking.b2b_hold_lines x
               WHERE x.hold_id = h.id AND x.held_as = 'on_request' AND x.departure_id IS NULL) AS on_gate,
       count(*) OVER () AS total
FROM booking.b2b_final_quotes f
JOIN booking.b2b_holds h ON h.id = f.hold_id AND h.quote_id = f.final_quote_id
JOIN booking.b2b_partners p ON p.id = h.partner_id
WHERE f.direction = 'higher' AND h.status = 'active' AND h.expires_at > now() AND {agency}
ORDER BY f.created_at, h.id
LIMIT $1
"""
SUPPLIER_BOOKINGS_SQL = """
SELECT sb.code, sb.item_description, sb.service_date, s.company_name AS supplier_name, h.confirmed_at,
       c.code AS case_code, p.agency_name, count(*) OVER () AS total
FROM booking.supplier_bookings sb
JOIN booking.b2b_holds h ON h.id = sb.b2b_hold_id AND h.status = 'confirmed'
JOIN booking.trip_cases c ON c.id = h.trip_case_id
JOIN booking.b2b_partners p ON p.id = h.partner_id
JOIN booking.suppliers s ON s.id = sb.supplier_id
WHERE sb.status = 'pending' AND {agency}
ORDER BY h.confirmed_at, sb.code
LIMIT $1
"""
DRAFT_INVOICES_SQL = """
SELECT i.id::text AS invoice_id, i.created_at, i.currency::text AS currency, i.total, c.code AS case_code,
       p.agency_name,
       (SELECT min(l.line_role) FROM booking.agency_invoice_line l
         WHERE l.invoice_id = i.id AND NOT l.voided AND l.source_hold_id IS NOT NULL) AS line_role,
       count(*) OVER () AS total_rows
FROM booking.agency_invoice i
JOIN booking.b2b_holds h ON h.id = i.source_hold_id
LEFT JOIN booking.trip_cases c ON c.id = h.trip_case_id
JOIN booking.b2b_partners p ON p.id = h.partner_id
WHERE i.status = 'draft' AND i.source_hold_id IS NOT NULL AND {agency}
ORDER BY i.created_at, i.id
LIMIT $1
"""
# The payment's own columns are AA's record of money received: amount, currency and when; never its bank reference,
# document or note.
PAYMENTS_SQL = """
SELECT ap.id::text AS payment_id, ap.recorded_at, ap.amount, ap.currency::text AS currency, ap.received_on,
       i.id::text AS invoice_id, i.number AS invoice_number, c.code AS case_code, p.agency_name,
       count(*) OVER () AS total
FROM booking.agency_payment ap
JOIN booking.agency_invoice i ON i.id = ap.invoice_id AND i.invoice_kind = 'settlement'
JOIN booking.b2b_partners p ON p.tenant_id = i.party_tenant_id
LEFT JOIN booking.b2b_holds h ON h.id = i.source_hold_id
LEFT JOIN booking.trip_cases c ON c.id = h.trip_case_id
WHERE ap.status = 'recorded' AND {agency}
ORDER BY ap.recorded_at, ap.id
LIMIT $1
"""
ENDS_SOON_SQL = """
SELECT h.id::text AS hold_id, h.quote_id::text AS quote_id, h.proposal_ref, h.created_at, h.expires_at,
       p.agency_name,
       EXISTS (SELECT 1 FROM booking.supplier_requests r
               WHERE r.partner_id = h.partner_id AND r.proposal_ref = h.proposal_ref AND r.status = 'open')
         AS suppliers_open,
       EXISTS (SELECT 1 FROM booking.b2b_hold_lines x
               WHERE x.hold_id = h.id AND x.held_as = 'on_request' AND x.departure_id IS NULL) AS on_gate,
       count(*) OVER () AS total
FROM booking.b2b_holds h
JOIN booking.b2b_partners p ON p.id = h.partner_id
WHERE h.status = 'active' AND h.expires_at > now() AND h.expires_at <= now() + make_interval(hours => $2)
  AND {agency}
ORDER BY h.created_at, h.id
LIMIT $1
"""
# A desk booking below the floor waiting for a second person (app.b2b.desk_bookings: stored awaiting_approval and its
# hold still live, the page's "awaiting approval"; a lapsed hold is the page's "lapsed"). No floor or margin column.
PRICE_APPROVALS_SQL = """
SELECT d.id::text AS desk_id, d.agency_ref, d.entered_at, d.quote_id::text AS quote_id, h.id::text AS hold_id,
       h.expires_at, p.agency_name, tc.code AS case_code,
       EXISTS (SELECT 1 FROM booking.b2b_hold_lines x
               WHERE x.hold_id = h.id AND x.held_as = 'on_request' AND x.departure_id IS NULL) AS on_gate,
       count(*) OVER () AS total
FROM booking.b2b_desk_bookings d
JOIN booking.b2b_holds h ON h.id = d.hold_id
JOIN booking.b2b_partners p ON p.id = d.partner_id
LEFT JOIN booking.trip_cases tc ON tc.id = d.trip_case_id
WHERE d.status = 'awaiting_approval' AND h.status = 'active' AND h.expires_at > now() AND {agency}
ORDER BY d.entered_at, d.id
LIMIT $1
"""


class Source:
    """The rows one source gave, how many it has in all and whether it may have more than it read (``more``: a list
    whose total is not known, the gate's page of live holds)."""

    def __init__(self, items: list[dict[str, Any]], total: int, more: bool = False) -> None:
        self.items = items
        self.total = total
        self.more = more

    @property
    def truncated(self) -> bool:
        return self.more or self.total > len(self.items)


def item(kind: str, action: str, key: str, **fields: Any) -> dict[str, Any]:
    """One inbox row (every field present, ``None`` when it does not apply)."""
    out: dict[str, Any] = {
        "key": key,
        "kind": kind,
        "action": action,
        "waiting_since": None,
        "due_at": None,
        "agency_name": None,
        "case_code": None,
        "proposal_ref": None,
        "title": None,
        "detail": None,
        "service_date": None,
        "service_date_passed": False,
        "hold_id": None,
        "line_ref": None,
        "request_code": None,
        "supplier_booking": None,
        "invoice_id": None,
        "invoice_number": None,
        "amount": None,
        "on_gate": False,
        "hold_ends_soon": False,
    }
    unknown = set(fields) - set(out)
    if unknown:
        raise KeyError(f"unknown inbox fields {sorted(unknown)}")
    out.update(fields)
    return out


def money(currency: Any, value: Any, before: Any = None) -> dict[str, Any] | None:
    """An amount of AA's own document (``before``: the provisional total of a price change)."""
    if currency is None or value is None:
        return None
    return {"currency": currency, "value": value, "before": before}


def _total(rows: list[Any], column: str = "total") -> int:
    return int(rows[0][column]) if rows else 0


# ── Sources ──────────────────────────────────────────────────────────────────────────────────────────────────────


async def open_requests(conn: asyncpg.Connection, include_test: bool) -> Source:
    """Open supplier requests (the Supplier requests tab, state open)."""
    rows = await desk_requests.list_requests(conn, status="open", limit=SOURCE_CAP, include_test=include_test)
    total = (await desk_requests.counts(conn, include_test=include_test))["open"]
    items = [
        item(
            "quote_requested",
            "chase_supplier",
            f"request:{r['code']}",
            waiting_since=r["sent_at"],
            due_at=r["due_at"],
            agency_name=r.get("agency_name"),
            proposal_ref=r["proposal_ref"],
            title=r.get("first_item"),
            detail=r.get("supplier_name"),
            service_date=r.get("start_date"),
            request_code=r["code"],
        )
        for r in rows
    ]
    return Source(items, max(total, len(items)))


def gate_action(hold: dict[str, Any]) -> tuple[str, str] | None:
    """(kind, action) of a hold waiting for suppliers when the move is AA's; None while it only waits for a supplier
    answer (its open requests are rows of their own)."""
    lines = [line for line in hold.get("lines", []) if line.get("blocking")]
    if any(line.get("price_hold_lapsed") for line in lines):
        return "supplier_answered", "ask_again"
    if any(line.get("supplier_state") == "declined" for line in lines):
        return "supplier_answered", "offer_alternative"
    if any(line.get("supplier_state") in (None, "not_requested") for line in lines):
        return "quote_requested", "ask_suppliers"
    return None


async def gate_holds(conn: asyncpg.Connection, include_test: bool) -> Source:
    """Live holds waiting for suppliers where AA must ask, ask again or find another option (the Waiting for
    suppliers tab's own list)."""
    found = await gate_desk.list_holds(conn, blocked=True, limit=gate_desk.MAX_HOLDS, include_test=include_test)
    more = await gate_desk.live_count(conn, include_test=include_test) > gate_desk.MAX_HOLDS
    items = []
    for hold in found["items"]:
        what = gate_action(hold)
        if what is None:
            continue
        items.append(
            item(
                *what,
                f"hold:{hold['hold_id']}:{what[1]}",
                waiting_since=hold.get("placed_at"),
                due_at=hold.get("expires_at"),
                agency_name=hold.get("agency_name"),
                proposal_ref=hold.get("proposal_ref"),
                title=hold.get("title"),
                service_date=hold.get("start_date"),
                hold_id=hold["hold_id"],
                on_gate=True,
            )
        )
    return Source(items, len(items), more=more)


Titles = dict[str, tuple[str | None, date | None]]


async def _hold_title(conn: asyncpg.Connection, quote_id: str, titles: Titles | None) -> tuple[str | None, date | None]:
    """The hold's title and first service date, as the Waiting for suppliers tab names it (read once per quote per
    inbox: ``titles`` is the request's cache)."""
    if titles is not None and quote_id in titles:
        return titles[quote_id]
    _, span = await gate_desk.labels(conn, quote_id)
    found = (span.get("title"), span.get("start_date"))
    if titles is not None:
        titles[quote_id] = found
    return found


async def price_changes(conn: asyncpg.Connection, include_test: bool, titles: Titles | None = None) -> Source:
    """Live holds whose final quote rose over the provisional one (the agency must decide on the new price)."""
    agency = await desk_filters.agency_filter(conn, "p", include_test)
    rows = await conn.fetch(PRICE_CHANGED_SQL.format(agency=agency), SOURCE_CAP)
    items = []
    for r in rows:
        title, start = await _hold_title(conn, r["quote_id"], titles)
        items.append(
            item(
                "price_changed",
                "follow_up_price",
                f"price:{r['hold_id']}",
                waiting_since=r["created_at"],
                due_at=r["expires_at"],
                agency_name=r["agency_name"],
                proposal_ref=r["proposal_ref"],
                title=title,
                service_date=start,
                hold_id=r["hold_id"],
                on_gate=bool(r["on_gate"]),
                amount=money(r["currency"], r["final_total"], r["provisional_total"]),
            )
        )
    return Source(items, _total(rows))


async def on_request_lines(conn: asyncpg.Connection, include_test: bool) -> Source:
    """On-request lines of confirmed bookings to accept or decline (the On request tab, state open)."""
    page = await desk.list_on_request(conn, state="open", limit=desk.MAX_PAGE, include_test=include_test)
    items = [
        item(
            "agency_confirmed",
            "answer_on_suppliers_tab" if line.get("supplier_booking") else "answer_line",
            f"line:{line['hold_id']}:{line['line_ref']}",
            waiting_since=line.get("requested_at"),
            due_at=line.get("answer_due_at"),
            agency_name=line["partner"]["agency_name"],
            case_code=line["trip_case"]["code"],
            proposal_ref=line.get("proposal_ref"),
            title=line["component"].get("label"),
            detail=(line["component"].get("supplier") or {}).get("name"),
            service_date=line.get("service_date"),
            service_date_passed=bool(line.get("service_date_passed")),
            hold_id=line["hold_id"],
            line_ref=line["line_ref"],
            supplier_booking=line.get("supplier_booking"),
        )
        for line in page["items"]
    ]
    return Source(items, max(int(page.get("total") or 0), len(items)))


async def supplier_bookings_to_send(conn: asyncpg.Connection, include_test: bool, today: date | None) -> Source:
    """Supplier bookings of confirmed agency bookings still pending (made, not sent to the supplier)."""
    agency = await desk_filters.agency_filter(conn, "p", include_test)
    rows = await conn.fetch(SUPPLIER_BOOKINGS_SQL.format(agency=agency), SOURCE_CAP)
    items = [
        item(
            "agency_confirmed",
            "send_supplier_booking",
            f"supplier-booking:{r['code']}",
            waiting_since=r["confirmed_at"],
            agency_name=r["agency_name"],
            case_code=r["case_code"],
            title=r["item_description"],
            detail=r["supplier_name"],
            service_date=r["service_date"],
            service_date_passed=desk.service_date_passed(r["service_date"], today),
            supplier_booking=r["code"],
        )
        for r in rows
    ]
    return Source(items, _total(rows))


async def draft_invoices(conn: asyncpg.Connection, include_test: bool) -> Source:
    """Per-booking agency invoices left as drafts (finance checks and issues them)."""
    agency = await desk_filters.agency_filter(conn, "p", include_test)
    rows = await conn.fetch(DRAFT_INVOICES_SQL.format(agency=agency), SOURCE_CAP)
    items = [
        item(
            "agency_confirmed",
            "issue_invoice",
            f"invoice:{r['invoice_id']}",
            waiting_since=r["created_at"],
            agency_name=r["agency_name"],
            case_code=r["case_code"],
            detail=r["line_role"],
            invoice_id=r["invoice_id"],
            amount=money(r["currency"], r["total"]),
        )
        for r in rows
    ]
    return Source(items, _total(rows, "total_rows"))


async def payments_to_approve(conn: asyncpg.Connection, include_test: bool) -> Source:
    """Agency payments recorded on tour settlement invoices, waiting for a second person to approve them."""
    agency = await desk_filters.agency_filter(conn, "p", include_test)
    rows = await conn.fetch(PAYMENTS_SQL.format(agency=agency), SOURCE_CAP)
    items = [
        item(
            "payment_received",
            "approve_payment",
            f"payment:{r['payment_id']}",
            waiting_since=r["recorded_at"],
            agency_name=r["agency_name"],
            case_code=r["case_code"],
            invoice_id=r["invoice_id"],
            invoice_number=r["invoice_number"],
            amount=money(r["currency"], r["amount"]),
        )
        for r in rows
    ]
    return Source(items, _total(rows))


async def holds_ending(
    conn: asyncpg.Connection, include_test: bool, hours: int, titles: Titles | None = None
) -> Source:
    """Live holds that end within ``hours``."""
    agency = await desk_filters.agency_filter(conn, "p", include_test)
    rows = await conn.fetch(ENDS_SOON_SQL.format(agency=agency), SOURCE_CAP, hours)
    items = []
    for r in rows:
        title, start = await _hold_title(conn, r["quote_id"], titles)
        items.append(
            item(
                "hold_ends_soon",
                "chase_suppliers_hold" if r["suppliers_open"] else "remind_agency",
                f"ends:{r['hold_id']}",
                waiting_since=r["created_at"],
                due_at=r["expires_at"],
                agency_name=r["agency_name"],
                proposal_ref=r["proposal_ref"],
                title=title,
                service_date=start,
                hold_id=r["hold_id"],
                on_gate=bool(r["on_gate"]),
                hold_ends_soon=True,
            )
        )
    return Source(items, _total(rows))


async def price_approvals(conn: asyncpg.Connection, include_test: bool, titles: Titles | None = None) -> Source:
    """Bookings staff entered for an agency below the floor price, waiting for a second person's approval (the
    Agency bookings page, "awaiting approval"); the hold keeps the seats meanwhile."""
    agency = await desk_filters.agency_filter(conn, "p", include_test)
    rows = await conn.fetch(PRICE_APPROVALS_SQL.format(agency=agency), SOURCE_CAP)
    items = []
    for r in rows:
        title, start = await _hold_title(conn, r["quote_id"], titles)
        items.append(
            item(
                "quote_requested",
                "approve_price",
                f"desk-entry:{r['desk_id']}",
                waiting_since=r["entered_at"],
                due_at=r["expires_at"],
                agency_name=r["agency_name"],
                case_code=r["case_code"],
                proposal_ref=r["agency_ref"],
                title=title,
                service_date=start,
                hold_id=r["hold_id"],
                on_gate=bool(r["on_gate"]),
            )
        )
    return Source(items, _total(rows))


async def ends_soon_hours(conn: asyncpg.Connection) -> int | None:
    """``b2b_desk_hold_ends_soon_hours`` in force today, None when it has no approved value (before bk-094)."""
    policy = await policy_values.load(conn, await policy_values.today_utc(conn))
    try:
        return policy.integer(DESK_HOLD_ENDS_SOON_HOURS)
    except policy_values.PolicyUnavailable:
        return None


# ── The list ─────────────────────────────────────────────────────────────────────────────────────────────────────


def merge_ending(rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    """Drop a hold-ends-soon row whose hold already has a row of another kind and mark those rows ``hold_ends_soon``
    (their ``due_at`` is the hold's end); answers the rows and how many were merged."""
    by_hold: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        if row["kind"] != "hold_ends_soon" and row["hold_id"]:
            by_hold.setdefault(row["hold_id"], []).append(row)
    kept: list[dict[str, Any]] = []
    merged = 0
    for row in rows:
        others = by_hold.get(row["hold_id"] or "") if row["kind"] == "hold_ends_soon" else None
        if others:
            for other in others:
                other["hold_ends_soon"] = True
            merged += 1
            continue
        kept.append(row)
    return kept, merged


def order_key(row: dict[str, Any]) -> tuple[datetime, datetime, str]:
    """Longest wait first; then the nearest deadline; then the key (a stable order)."""
    return (row["waiting_since"] or LATEST, row["due_at"] or LATEST, row["key"])


async def sources(conn: asyncpg.Connection, *, include_test: bool, billing: bool, hours: int | None) -> list[Source]:
    """Every source the viewer may see, in the order of :data:`KINDS`."""
    today = await desk.ops_today(conn)
    titles: Titles = {}
    readers: list[Callable[[], Any]] = [
        lambda: open_requests(conn, include_test),
        lambda: gate_holds(conn, include_test),
        lambda: price_approvals(conn, include_test, titles),
        lambda: price_changes(conn, include_test, titles),
        lambda: on_request_lines(conn, include_test),
        lambda: supplier_bookings_to_send(conn, include_test, today),
    ]
    if billing:
        readers += [lambda: draft_invoices(conn, include_test), lambda: payments_to_approve(conn, include_test)]
    if hours is not None:
        readers.append(lambda: holds_ending(conn, include_test, hours, titles))
    return [await read() for read in readers]


async def inbox(conn: asyncpg.Connection, *, billing: bool, include_test: bool = False) -> dict[str, Any]:
    """The inbox (see the module docstring). ``billing``: the viewer has ``agency_billing.read`` (draft invoices and
    payments to approve are listed)."""
    hours = await ends_soon_hours(conn)
    found = await sources(conn, include_test=include_test, billing=billing, hours=hours)
    counts = dict.fromkeys(KINDS, 0)
    for source in found:
        for row in source.items:
            counts[row["kind"]] += 1
        if source.items:  # rows past the cap count for the source's kind (one kind per capped source)
            counts[source.items[0]["kind"]] += source.total - len(source.items)
    rows, merged = merge_ending([row for source in found for row in source.items])
    return {
        "items": sorted(rows, key=order_key),
        "counts": counts,
        "total": sum(counts.values()) - merged,
        "truncated": any(source.truncated for source in found),
        "unavailable": [] if hours is not None else ["hold_ends_soon"],
        "billing": billing,
        "hold_ends_soon_hours": hours,
        "time_zone": await desk.ops_timezone(conn),
    }
