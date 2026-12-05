"""The cost vs billed panel of a trip case (bk-030 / bk-045; AA-682 S4, AA-1074): moved out of
:mod:`app.ops.supplier_bills` (file size limit, AA-1362) unchanged; ``supplier_bills.case_costs`` still names it.

Per supplier booking of a case, the expected net (``supplier_bookings``, ``pricing.read``) next to what suppliers
billed (lines of bills not cancelled) and the variance, plus the USD view at the snapshot rates and the case's share of
departure costs.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import asyncpg

from app.auth.staff import Staff
from app.errors import Forbidden, NotFound
from app.ops.supplier_bills import _json, _uuid, jsonable


def _total() -> dict[str, Any]:
    return {"net": Decimal(0), "billed": Decimal(0), "variance": None}


async def case_costs(conn: asyncpg.Connection, staff: Staff, ref: str) -> dict[str, Any]:
    """The case's cost vs billed panel: per supplier booking (live, or with a bill line), the expected net next to the
    sum of bill lines of bills not cancelled, per currency, and the variance (billed - net) once the booking is billed
    and the currencies agree. Totals per currency: net, billed, and the sum of the line variances (null when none).
    Needs ``pricing.read`` (net amounts; design §2 S4) on top of ``bill.read``."""
    if not staff.can("pricing.read"):
        raise Forbidden("forbidden", "the cost panel shows net amounts: it needs pricing.read")
    ident = _uuid(ref)
    case = await conn.fetchrow(
        "SELECT id::text AS id, code, channel FROM booking.trip_cases WHERE "  # noqa: S608 — fixed fragments, bound values
        + ("id = $1::uuid" if ident else "code = $1")
        + " AND deleted_at IS NULL",
        ident or (ref or "").strip().upper(),
    )
    if case is None:
        raise NotFound("trip_case_not_found", f"trip case {ref} not found")
    rows = await conn.fetch(
        """
        SELECT sb.id::text AS id, sb.code, sb.status, sb.item_description, sb.service_date,
               sb.net_amount, sb.net_currency, s.id::text AS supplier_id, s.company_name AS supplier_name,
               (SELECT coalesce(json_agg(json_build_object('currency', x.currency, 'amount', x.amount::text,
                                                           'bills', x.bills) ORDER BY x.currency), '[]'::json)
                  FROM (SELECT b.currency, sum(it.amount) AS amount, array_agg(b.code ORDER BY b.code) AS bills
                          FROM booking.supplier_bill_items it JOIN booking.supplier_bills b ON b.id = it.bill_id
                         WHERE it.supplier_booking_id = sb.id AND b.status <> 'cancelled'
                         GROUP BY b.currency) x) AS billed,
               cv.planned_usd, cv.billed_usd, cv.variance_usd, cv.fx_difference_usd, cv.cost_usd, cv.fx_missing,
               cv.billed AS billed_approved, cv.live
          FROM booking.supplier_bookings sb
          JOIN booking.suppliers s ON s.id = sb.supplier_id
          JOIN booking.v_cost_variance cv ON cv.supplier_booking_id = sb.id
         WHERE sb.trip_case_id = $1::uuid
           AND (sb.status IN ('pending', 'requested', 'confirmed')
                OR EXISTS (SELECT 1 FROM booking.supplier_bill_items it WHERE it.supplier_booking_id = sb.id))
         ORDER BY sb.service_date NULLS LAST, sb.code
        """,
        case["id"],
    )
    totals: dict[str, dict[str, Decimal]] = {}
    usd_total: dict[str, Any] = {
        "planned": Decimal(0),
        "billed": Decimal(0),
        "variance": Decimal(0),
        "fx_difference": Decimal(0),
        "cost": Decimal(0),
        "fx_missing": False,
    }
    lines = []
    for r in rows:
        billed = [
            {"currency": b["currency"], "amount": Decimal(b["amount"]), "bills": b["bills"]} for b in _json(r["billed"])
        ]
        net, net_cur = r["net_amount"], (r["net_currency"] or "").strip() or None
        variance = None
        if net is not None and net_cur:
            same = [b for b in billed if b["currency"] == net_cur]
            # A variance only once the booking is billed, in its net currency only (nothing billed yet is not "billed
            # less than costed").
            if billed and len(billed) == len(same):
                variance = same[0]["amount"] - net
            t = totals.setdefault(net_cur, _total())
            t["net"] += net
            if variance is not None:
                t["variance"] = (t["variance"] or Decimal(0)) + variance
        for b in billed:
            t = totals.setdefault(b["currency"], _total())
            t["billed"] += b["amount"]
        lines.append(
            {
                "supplier_booking": {"id": r["id"], "code": r["code"], "status": r["status"]},
                "supplier": {"id": r["supplier_id"], "name": r["supplier_name"]},
                "item_description": r["item_description"],
                "service_date": r["service_date"],
                "net_amount": net,
                "net_currency": net_cur,
                "billed": billed,
                "variance": variance,
                "currency_mismatch": bool(billed) and net_cur is not None and variance is None,
                "unbilled": not billed and r["status"] == "confirmed",
                # AA-1074 (bk-045, bk-07 / bk-10): USD at the snapshot rates; billed = approved / paid bills only.
                "usd": {
                    "planned": r["planned_usd"],
                    "billed": r["billed_usd"] if r["billed_approved"] else None,
                    "variance": r["variance_usd"],
                    "fx_difference": r["fx_difference_usd"],
                    "cost": r["cost_usd"],
                    "fx_missing": bool(r["fx_missing"]),
                },
            }
        )
        usd_total["planned"] += (r["planned_usd"] or 0) if r["live"] else 0
        usd_total["billed"] += (r["billed_usd"] or 0) if r["billed_approved"] else 0
        usd_total["variance"] += r["variance_usd"] or 0
        usd_total["fx_difference"] += r["fx_difference_usd"] or 0
        usd_total["cost"] += r["cost_usd"] or 0
        counted = r["live"] or r["billed_approved"]
        usd_total["fx_missing"] = usd_total["fx_missing"] or bool(r["fx_missing"] and counted)
    # Variance per currency: the sum of the line variances (bookings billed in their net currency); unbilled nets stay
    # in ``net`` but out of the variance, and a currency with no comparable line has none (null).
    by_currency = [
        {"currency": c, "net": t["net"], "billed": t["billed"], "variance": t["variance"]}
        for c, t in sorted(totals.items())
    ]
    shares = await conn.fetch(
        "SELECT sh.departure_cost_id::text AS departure_cost_id, dc.item_description, sh.seats, sh.departure_seats,"
        " sh.currency, sh.net_amount, sh.share_net, sh.share_planned_usd, sh.share_cost_usd"
        " FROM booking.v_departure_cost_share sh JOIN booking.departure_costs dc ON dc.id = sh.departure_cost_id"
        " WHERE sh.trip_case_id = $1::uuid ORDER BY dc.service_date, dc.created_at",
        case["id"],
    )
    shared = [dict(x) for x in shares]
    usd_total["shared"] = sum((x["share_cost_usd"] or Decimal(0) for x in shared), Decimal(0))
    usd_total["cost"] += usd_total["shared"]
    return jsonable(
        {"trip_case": dict(case), "lines": lines, "totals": by_currency, "usd": usd_total, "shared_costs": shared}
    )
