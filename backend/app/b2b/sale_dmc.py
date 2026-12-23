"""A sale cannot change under a hold (AA-1466; S318 system audit BK-06, bk-107).

**The quote line keeps its DMC.** Each ``tp:`` quote line stores the DMC that operates the sale as quoted
(``b2b_quote_lines.operating_supplier_id``, :func:`for_lines`): the DMC of the price option that priced it (a DMC
package, AA-1447: the package part's supplier), else the tour's operating DMC (``trip_plans.supplier_id``) at the
quote. Asking that DMC for the tour (:mod:`app.b2b.supplier_requests`) and generating its supplier booking
(:mod:`app.ops.hand_tour_bookings`) read the stored DMC, the tour's only for a line quoted before bk-107.

**No DMC change while an agency holds the tour.** :func:`require_no_live_sale` refuses (409
``dmc_change_blocked_by_hold``) a change of a tour's operating DMC to another one or to none (the trip plan form, the
price setup workbook) and a change of its chosen DMC package (the DMCs panel) while a live sale of the tour exists:
an ``active`` hold not past its expiry, or a ``confirmed`` one whose line is not declined or cancelled and whose trip
has not ended (service date + the tour's days, :mod:`app.b2b.plan_span`). The undo of a suggestion batch skips such a
tour (``held_by_agency``). Setting a DMC on a tour that has none stays allowed: nothing a hold holds moves (its line
keeps NULL only when quoted before bk-107 or with no DMC, and then the staff need that DMC to ask and book).

**The hold and the confirm check the sale again** (:func:`check_at_hold`, :func:`check_at_confirm`):

- at the hold, a line whose sale changed since its quote is refused before anything is held: its price option is no
  longer offered to the agency (409 ``price_option_withdrawn``, ``line_refs``: re-quote and pick again; a re-quote
  flags the line, :mod:`app.b2b.dmc_choice`), or the tour's operating DMC is no longer the one the line was quoted
  with (409 ``price_changed`` with the quote's hash: a re-quote prices it with the tour's DMC);
- at the hold and at the confirm, the can-operate gate of the quote (N1-N3, :mod:`app.catalog.operability`) runs
  again on the stored lines, fixed-departure and hand-priced lines included (their operating DMC check), and refuses
  409 ``not_operable`` naming the line (never a supplier code: root ADR 0024 d13). Each line is judged as it was sold
  (:func:`sold_by`): the operator check reads the DMC the line stores, not the tour's (a line on another DMC's price
  option is refused when that DMC is no longer active, and passes when only the tour's default DMC is not), and a line
  priced by another DMC's package is judged on that package (N2: its rates; N3: its state and its DMC's).

Agencies never see a DMC: every refusal names the line, never the supplier.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from datetime import date, datetime, timedelta
from typing import Any

import asyncpg

from app.b2b import plan_span, served
from app.b2b.components import PREFIX_PLAN, LineCost, parse_component
from app.b2b.errors import B2BError
from app.catalog import operability
from app.errors import Conflict

PLAN_DMC_SQL = (
    "SELECT id::text AS plan_id, supplier_id::text AS supplier_id FROM booking.trip_plans WHERE id = ANY($1::uuid[])"
)
# Every hold of the plans that may still be a live sale (the trip end is judged in Python, per tour length).
LIVE_SALES_SQL = """
SELECT split_part(ql.component_id, ':', 2) AS plan_id, h.id::text AS hold_id, h.status, ql.service_date
FROM booking.b2b_holds h
JOIN booking.b2b_quote_lines ql ON ql.quote_id = h.quote_id AND ql.component_kind = 'trip_plan'
LEFT JOIN booking.b2b_hold_lines hl ON hl.hold_id = h.id AND hl.line_no = ql.line_no
WHERE split_part(ql.component_id, ':', 2) = ANY($1::text[])
  AND ((h.status = 'active' AND h.expires_at > now())
       OR (h.status = 'confirmed' AND coalesce(hl.status, '') NOT IN ('declined', 'cancelled')))
ORDER BY h.created_at, h.id
"""
BLOCKED_CODE = "dmc_change_blocked_by_hold"
# The DMC package that priced each line of a quote (its package part: the agency's price option, AA-1447).
LINE_PACKAGES_SQL = """
SELECT ql.line_ref, p.service_id::text AS service_id
FROM booking.b2b_quote_lines ql
JOIN booking.b2b_quote_line_parts p ON p.quote_id = ql.quote_id AND p.line_no = ql.line_no
JOIN booking.services s ON s.id = p.service_id AND s.service_type = 'package'
WHERE ql.quote_id = $1::uuid
ORDER BY ql.line_no, p.part_no
"""


def plan_of(component_id: str) -> str | None:
    try:
        prefix, ident = parse_component(component_id)
    except ValueError:
        return None
    return ident if prefix == PREFIX_PLAN else None


# ── The DMC a quote line stores ──────────────────────────────────────────────


def line_dmc(component_id: str, cost: LineCost, plan_dmc: Mapping[str, str | None]) -> str | None:
    """The operating DMC one priced line stores: its DMC package part's supplier, else its tour's operating DMC; None
    for a room or service line (its supplier is on its parts)."""
    plan = plan_of(component_id)
    if plan is None:
        return None
    if cost.package is not None and cost.parts and cost.parts[0].supplier_id:
        return str(cost.parts[0].supplier_id)
    return plan_dmc.get(plan)


async def plan_dmcs(conn: asyncpg.Connection, plan_ids: Collection[str]) -> dict[str, str | None]:
    """``{plan id: operating DMC or None}`` (one query)."""
    ids = sorted(set(plan_ids))
    if not ids:
        return {}
    return {r["plan_id"]: r["supplier_id"] for r in await conn.fetch(PLAN_DMC_SQL, ids)}


async def for_lines(
    conn: asyncpg.Connection, component_ids: Sequence[str], costs: Sequence[LineCost]
) -> list[str | None]:
    """The operating DMC of each priced line (same order as ``component_ids``)."""
    dmcs = await plan_dmcs(conn, [p for c in component_ids if (p := plan_of(c))])
    return [line_dmc(c, cost, dmcs) for c, cost in zip(component_ids, costs, strict=True)]


# ── No DMC change while a hold exists ────────────────────────────────────────


def live(rows: Sequence[Mapping[str, Any]], days: Mapping[str, int], today: date) -> list[Mapping[str, Any]]:
    """The live sales among :data:`LIVE_SALES_SQL` rows: every active hold, and a confirmed one until its trip ended
    (the last day = service date + the tour's days - 1)."""
    out = []
    for r in rows:
        if r["status"] == "active":
            out.append(r)
            continue
        length = max(1, int(days.get(r["plan_id"], 1)))
        if r["service_date"] + timedelta(days=length - 1) >= today:
            out.append(r)
    return out


async def live_sales(conn: asyncpg.Connection, plan_ids: Collection[str], today: date) -> list[Mapping[str, Any]]:
    """The live sales of the plans (:func:`live`)."""
    ids = sorted(set(plan_ids))
    if not ids:
        return []
    rows = await conn.fetch(LIVE_SALES_SQL, ids)
    if not rows:
        return []
    days, _ = await plan_span.plan_days(conn, sorted({r["plan_id"] for r in rows}))
    return live(rows, days, today)


async def require_no_live_sale(conn: asyncpg.Connection, plan_ids: Collection[str], today: date) -> None:
    """409 ``dmc_change_blocked_by_hold`` when an agency holds or has booked one of the plans (module doc)."""
    found = await live_sales(conn, plan_ids, today)
    if not found:
        return
    holds = list(dict.fromkeys(r["hold_id"] for r in found))
    raise Conflict(
        BLOCKED_CODE,
        f"an agency holds or has booked this tour ({len(holds)} live hold(s)): its DMC cannot change until the hold"
        " is released or expires, or the booked trip is over",
        hold_ids=holds[:20],
    )


async def guard_change(
    conn: asyncpg.Connection, plan_id: str | None, before: str | None, after: str | None, today: date
) -> None:
    """Refuse a change of one tour's operating DMC to another one or to none while it has a live sale
    (:func:`require_no_live_sale`); a first DMC (``before`` None) or no change passes."""
    if plan_id is None or before is None or before == after:
        return
    await require_no_live_sale(conn, [plan_id], today)


# ── The hold and the confirm check the sale again ────────────────────────────


def _gate_lines(lines: Sequence[Mapping[str, Any]]) -> tuple[list[tuple[str, str | None, str | None, date]], set[str]]:
    gate = [(r["line_ref"], plan_of(r["component_id"]), r.get("departure_id"), r["service_date"]) for r in lines]
    hand = {r["line_ref"] for r in lines if r.get("price_version_id") is not None}
    return gate, hand


async def sold_by(conn: asyncpg.Connection, lines: Sequence[Mapping[str, Any]]) -> dict[str, operability.SoldBy]:
    """``{line_ref: the DMC and the DMC package it stores}`` of the ``tp:`` lines that store either (a line stored
    before bk-107 stores no DMC: the tour's own judges it); one query per quote (a hold has one)."""
    packages: dict[str, str] = {}
    for quote_id in sorted({str(q) for r in lines if (q := r.get("quote_id"))}):
        for row in await conn.fetch(LINE_PACKAGES_SQL, quote_id):
            packages.setdefault(row["line_ref"], row["service_id"])
    out: dict[str, operability.SoldBy] = {}
    for r in lines:
        sold = operability.SoldBy(r.get("operating_supplier_id"), packages.get(r["line_ref"]))
        if plan_of(r["component_id"]) is not None and (sold.supplier_id or sold.package_id):
            out[r["line_ref"]] = sold
    return out


async def operable(conn: asyncpg.Connection, lines: Sequence[Mapping[str, Any]], now: datetime) -> None:
    """N1-N3 on the stored lines (the quote's gate, 409 ``not_operable``), each judged as it was sold: the operator
    check on the DMC the line stores, and a line priced by another DMC's package on that package
    (:func:`app.catalog.operability.as_sold`)."""
    gate, hand = _gate_lines(lines)
    sold = await sold_by(conn, lines)
    await operability.require_for_quote(conn, gate, on=now.date(), now=now, hand=frozenset(hand), sale=True, sold=sold)


def changed_lines(
    lines: Sequence[Mapping[str, Any]],
    current: Mapping[str, str | None],
    offered: Mapping[str, tuple[Any, list[Any]]],
    option_ref: Any,
) -> tuple[list[str], list[str]]:
    """``(withdrawn, moved)`` line refs: a line priced by a DMC option the agency is no longer offered, and a line
    whose tour's operating DMC is not the one it was quoted with (``offered`` = :func:`app.b2b.dmc_choice.offer`;
    a line stored before bk-107 has no DMC and reads as moved when the tour has one)."""
    withdrawn: list[str] = []
    moved: list[str] = []
    for r in lines:
        plan = plan_of(r["component_id"])
        if plan is None:
            continue
        stored = r.get("operating_supplier_id")
        tour = offered.get(plan)
        if tour is not None and tour[0].chosen:  # a tour priced by DMC packages: the option must still be offered
            if stored is None:
                moved.append(r["line_ref"])
            elif option_ref(plan, stored) not in {o.ref for o in tour[1]}:
                withdrawn.append(r["line_ref"])
            continue
        if stored != current.get(plan):
            moved.append(r["line_ref"])
    return withdrawn, moved


async def check_at_hold(
    conn: asyncpg.Connection,
    partner_id: str,
    quote: Mapping[str, Any],
    lines: Sequence[Mapping[str, Any]],
    now: datetime,
) -> None:
    """Refuse a hold whose sale changed since the quote (module doc), then run N1-N3 again."""
    from app.b2b import dmc_choice  # noqa: PLC0415 — dmc_choice imports quotes, which imports this module

    plans = sorted({p for r in lines if (p := plan_of(r["component_id"]))})
    if plans:
        offered = await dmc_choice.offer(conn, partner_id, plans, now.date())
        current = await plan_dmcs(conn, plans)
        withdrawn, moved = changed_lines(lines, current, offered, dmc_choice.option_ref)
        if withdrawn:
            raise B2BError(
                "price_option_withdrawn",
                f"line {withdrawn[0]}: the price option it was quoted with is no longer offered; re-quote and pick"
                " one of the tour's price options again",
                line_refs=withdrawn,
            )
        if moved:
            raise B2BError(
                "price_changed",
                f"line {moved[0]}: the tour's operator changed since the quote; re-quote",
                price_hash=quote["price_hash"],
            )
    await operable(conn, lines, now)


async def check_at_confirm(conn: asyncpg.Connection, lines: Sequence[Mapping[str, Any]], now: datetime) -> None:
    """N1-N3 again before a hold becomes a booking (its DMC cannot change under the hold:
    :func:`require_no_live_sale`)."""
    await operable(conn, lines, now)


async def require_at_hold(
    conn: asyncpg.Connection, caller: Any, quote: Mapping[str, Any], lines: Sequence[Mapping[str, Any]], now: datetime
) -> None:
    """Every check of a new hold on the quote's lines: the tour is served (and, for the agency's own sale, in its
    assortment: :func:`app.b2b.served.require_served`), the quote still has a line (a quote whose every line waits for
    a new price option pick holds nothing: 422 ``invalid``), and :func:`check_at_hold`."""
    await served.require_served(conn, [(r["line_ref"], r["component_id"]) for r in lines], sale=caller)
    if not lines:
        raise B2BError("invalid", "the quote has no line to hold; re-quote with a price option the tour offers")
    await check_at_hold(conn, caller.partner_id, quote, lines, now)


async def require_at_confirm(
    conn: asyncpg.Connection, caller: Any, lines: Sequence[Mapping[str, Any]], now: datetime
) -> None:
    """Every check of a confirm on the hold's quote lines: the tour is served (:func:`app.b2b.served.require_served`)
    and :func:`check_at_confirm`."""
    await served.require_served(conn, [(r["line_ref"], r["component_id"]) for r in lines], sale=caller)
    await check_at_confirm(conn, lines, now)
