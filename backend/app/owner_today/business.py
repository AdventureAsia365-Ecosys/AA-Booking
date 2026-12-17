"""AA-1394 — the business part of the business-owner Today: B2B funnel, sellable tours by country, pilot agencies.

Each part is answered only for a holder of its capabilities, and ``available: false`` (never a made-up 0) when its data
cannot be read:

- **Funnel, this month** (``b2b_desk.read`` + ``trip_case.read``). The calendar month of today in the ops time zone,
  counted over whole UTC days, the day bounds of the trip case list's ``from`` / ``to`` filter
  (:func:`app.trip_cases.service.case_filter`): quotes priced for agencies (``booking.b2b_quotes``), holds placed
  (``booking.b2b_holds``) and trip cases booked by agencies (source ``crm``, counted with the case list's own WHERE, so
  the number opens ``/cases?source=crm&from&to`` with the same total). Quotes and holds are counted with the B2B desk
  lists' own condition (:mod:`app.b2b.funnel_lists`) and open the desk tabs
  ``/b2b-desk?tab=quotes|holds&from&to&test=1`` with the same total. Every agency counts, the synthetic E2E agencies
  included (the case list has no agency filter either, so the desk links switch test data on), and the three numbers
  stay comparable.
- **Sellable tours by country** (``pricing.read``). The price workbench's own rows
  (:func:`app.catalog.price_workbench.rows`, the price setup card's read): per country, the tours served to agencies
  (next step not ``not_served``) and the sellable ones (next step ``done``); each sellable count opens
  ``/pricing/workbench?country=<c>&next_step=done`` and each served count ``/pricing/workbench?country=<c>&served=true``
  (the totals: the same without ``country``), whose filter (:func:`app.catalog.price_workbench.matches`) gives the
  same number.
- **Pilot agencies** (``agency_billing.read``). The B2B partners of the pilot tenant (``catalog.v_tenant_account_v1``
  ``is_pilot``, :func:`app.pilot.pilot_tenants`; unreadable view = ``available: false``): holds active now, bookings
  confirmed, invoices open and overdue (each invoice count with the invoice list's WHERE,
  :func:`app.agency_billing.invoices.invoice_filter`, opening ``/agency-billing?status=<s>&tenant=<tenant>``). The page
  links each agency to its CIS Tenant 360.
"""

from __future__ import annotations

import calendar
import logging
from datetime import date
from typing import Any
from urllib.parse import urlencode

import asyncpg

from app import pilot
from app.agency_billing import invoices as agency_invoices
from app.auth.owner_reader import Reader
from app.b2b import funnel_lists
from app.catalog import cost_sheet, price_readiness, price_workbench
from app.errors import Unavailable
from app.trip_cases import service as trip_cases

log = logging.getLogger(__name__)

READ_ERRORS = (asyncpg.UndefinedTableError, asyncpg.UndefinedColumnError, Unavailable)
B2B_SOURCE = "crm"  # booking.b2b.v1 confirm opens a trip case with source crm (app.trip_cases.service.SOURCES)


def month_of(today: date) -> tuple[date, date]:
    """The first and the last day of ``today``'s month."""
    return today.replace(day=1), today.replace(day=calendar.monthrange(today.year, today.month)[1])


# ── funnel ───────────────────────────────────────────────────────────────────


def _desk_href(tab: str, first: date, last: date) -> str:
    return "/b2b-desk?" + urlencode({"tab": tab, "from": first.isoformat(), "to": last.isoformat(), "test": "1"})


async def funnel(conn: asyncpg.Connection, staff: Reader, today: date) -> dict[str, Any] | None:
    if not (staff.can("b2b_desk.read") and staff.can("trip_case.read")):
        return None
    first, last = month_of(today)
    try:
        quotes = await funnel_lists.count(conn, "quotes", first, last, include_test=True)
        holds = await funnel_lists.count(conn, "holds", first, last, include_test=True)
        booked = await trip_cases.case_queue(conn, source=B2B_SOURCE, created_from=first, created_to=last)
    except READ_ERRORS as exc:
        log.warning("owner_today_funnel_unavailable error=%s", type(exc).__name__)
        return {"available": False, "from": first.isoformat(), "to": last.isoformat()}
    query = urlencode({"source": B2B_SOURCE, "from": first.isoformat(), "to": last.isoformat()})
    return {
        "available": True,
        "from": first.isoformat(),
        "to": last.isoformat(),
        "quotes": quotes,
        "quotes_href": _desk_href("quotes", first, last),
        "holds": holds,
        "holds_href": _desk_href("holds", first, last),
        "booked": int(booked["count"] or 0),
        "booked_href": f"/cases?{query}",
    }


# ── sellable tours by country ────────────────────────────────────────────────


def by_country(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Per country: served and sellable tours, the most sellable first, then by name."""
    counts: dict[str, dict[str, int]] = {}
    for row in rows:
        c = counts.setdefault(row["country"] or price_readiness.NO_COUNTRY, {"served": 0, "sellable": 0})
        c["served"] += int(row["next_step"] != price_workbench.NOT_SERVED)
        c["sellable"] += int(row["next_step"] == price_workbench.DONE)
    out = [
        {
            "country": name,
            **c,
            "href": "/pricing/workbench?" + urlencode({"country": name, "next_step": price_workbench.DONE}),
            "served_href": "/pricing/workbench?" + urlencode({"country": name, "served": "true"}),
        }
        for name, c in counts.items()
        if c["served"]
    ]
    return sorted(out, key=lambda r: (-r["sellable"], r["country"]))


async def sellable(conn: asyncpg.Connection, staff: Reader) -> dict[str, Any] | None:
    if not staff.can("pricing.read"):
        return None
    try:
        rows, facts = await price_workbench.rows(conn, cost_sheet.today())
    except READ_ERRORS as exc:
        log.warning("owner_today_sellable_unavailable error=%s", type(exc).__name__)
        return {"available": False, "countries": []}
    countries = by_country(rows)
    return {
        "available": True,
        "degraded": bool(facts.degraded),
        "sellable": sum(c["sellable"] for c in countries),
        "served": sum(c["served"] for c in countries),
        "sellable_href": "/pricing/workbench?" + urlencode({"next_step": price_workbench.DONE}),
        "served_href": "/pricing/workbench?" + urlencode({"served": "true"}),
        "countries": countries,
    }


# ── pilot agencies ───────────────────────────────────────────────────────────

PILOTS_SQL = """
SELECT p.id::text AS partner_id, p.tenant_id::text AS tenant_id, p.agency_name, p.status, p.tier_code,
       count(h.id) FILTER (WHERE h.status = 'active' AND h.expires_at > now())::int AS holds_active,
       count(h.id) FILTER (WHERE h.status = 'confirmed')::int AS bookings
  FROM booking.b2b_partners p
  LEFT JOIN booking.b2b_holds h ON h.partner_id = p.id
 WHERE p.tenant_id = ANY($1::uuid[])
 GROUP BY p.id
 ORDER BY lower(p.agency_name)
"""


async def _invoices(conn: asyncpg.Connection, tenant_id: str, status: str) -> dict[str, Any]:
    got = await agency_invoices.queue(conn, status=status, tenant_id=tenant_id)
    query = urlencode({"tab": "invoices", "status": status, "tenant": tenant_id})
    return {"count": int(got["count"] or 0), "href": f"/agency-billing?{query}"}


async def pilots(conn: asyncpg.Connection, staff: Reader) -> dict[str, Any] | None:
    if not staff.can("agency_billing.read"):
        return None
    tenants = await pilot.pilot_tenants(conn)
    if tenants is None:
        return {"available": False, "agencies": []}
    try:
        rows = await conn.fetch(PILOTS_SQL, [str(t) for t in tenants]) if tenants else []
        agencies = [
            {
                **dict(r),
                "invoices_open": await _invoices(conn, r["tenant_id"], "issued"),
                "invoices_overdue": await _invoices(conn, r["tenant_id"], "overdue"),
            }
            for r in rows
        ]
    except READ_ERRORS as exc:
        log.warning("owner_today_pilots_unavailable error=%s", type(exc).__name__)
        return {"available": False, "agencies": []}
    return {"available": True, "agencies": agencies}
