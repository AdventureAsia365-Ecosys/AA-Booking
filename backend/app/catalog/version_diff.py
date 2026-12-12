"""The frozen diff of a price list version (AA-1091, bk-054, root ADR 0005b d9; split out of
:mod:`app.catalog.price_versions`, file size limit) and its margin against the tour's component cost (AA-1189 D3).

- :func:`diff_rows` (pure): per new row the price in force for the same channel, currency and pax band on its first
  day, the change in percent, highlighted above the policy's ``diff_highlight_pct``, ``below_floor`` when a row priced
  from a net sells under its channel's floor margin; the rows in force that no new row covers (``removed``).
- :func:`with_component_margin` (S295 pricing decision D3: "when components exist, show the margin against
  component cost and warn under the floor"): when the tour has bookable components, each ``b2b`` row also gets
  ``component_margin``, AA's margin of the row's price over what the components cost on the row's first day (from
  today) for the band's smallest party: the cost sheet's own net per person (:func:`app.catalog.cost_sheet.compute`,
  no write; its group-size bands and room mix, the same rates a quote reads), whether or not the tour is sellable
  yet: ``1 - card fee - net per person / price per person``, both in USD at the plain rate.
  ``below_floor`` is then also true when that margin is under the b2b rule's floor margin (the existing floor, Pricing
  > Rules; nothing new to set). A row the components cannot price (no rate in force, a currency without a rate) has
  ``component_margin`` null and ``component_reason``. The diff says ``component_basis`` (true when the tour has
  components). Warn only: the price stands (the agency is still quoted from the components for such a tour).
- :func:`impact`: what the version touches, frozen with the diff at submit (moved here from
  :mod:`app.catalog.price_versions`, file size limit, AA-1400).
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

import asyncpg

from app.catalog import cost_sheet
from app.pricing import engine, repository

ONE_DAY = timedelta(days=1)
SHOWN_REFS = 20
COMPONENTS_SQL = "SELECT count(*) FROM booking.trip_plan_components WHERE trip_plan_id = $1::uuid"


def _dec(value: Any) -> Decimal | None:
    return None if value is None else Decimal(str(value))


def _band(row: dict[str, Any]) -> tuple[str, str, int, int | None]:
    return (row["channel"], str(row["currency"]).strip(), int(row["pax_min"]), row["pax_max"])


def diff_rows(
    old: Sequence[dict[str, Any]],
    new: Sequence[dict[str, Any]],
    window: tuple[date, date],
    highlight_pct: Decimal,
    floors: dict[str, Decimal],
) -> dict[str, Any]:
    """The frozen diff of a version (d9). ``old`` = the plan's matrix in force (inclusive ``valid_to``); ``new`` = the
    version's rows (inclusive ``valid_to``); ``window`` = the version's half-open travel window. Per new row: the old
    price of the same channel, currency and pax band in force on its first day (None = added), the change in percent
    (rounded to 0.1), ``highlight`` above ``highlight_pct`` either way, ``below_floor`` when a row priced from a net
    cost sells under its channel's floor margin. ``removed``: rows in force in the window that no new row of the same
    band covers."""
    out_rows: list[dict[str, Any]] = []
    summary = {"added": 0, "changed": 0, "unchanged": 0, "removed": 0, "up": 0, "down": 0, "highlighted": 0}
    for row in new:
        same = [o for o in old if _band(o) == _band(row) and o["valid_from"] <= row["valid_from"] <= o["valid_to"]]
        before = _dec(same[0]["amount"]) if same else None
        after = _dec(row["amount"])
        assert after is not None  # noqa: S101 — amount is NOT NULL
        pct = None
        if before:
            pct = ((after - before) / before * 100).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
        kind = "added" if before is None else ("unchanged" if before == after else "changed")
        margin = _dec(row.get("effective_margin"))
        floor = floors.get(row["channel"])
        below = margin is not None and floor is not None and margin < floor
        highlight = pct is not None and abs(pct) > highlight_pct
        summary[kind] += 1
        summary["up"] += int(pct is not None and pct > 0)
        summary["down"] += int(pct is not None and pct < 0)
        summary["highlighted"] += int(highlight)
        out_rows.append(
            {
                "position": row["position"],
                "channel": row["channel"],
                "currency": str(row["currency"]).strip(),
                "pax_min": row["pax_min"],
                "pax_max": row["pax_max"],
                "season": row.get("season"),
                "valid_from": row["valid_from"],
                "valid_to": row["valid_to"],
                "old_amount": None if before is None else str(before),
                "new_amount": str(after),
                "change_pct": None if pct is None else str(pct),
                "kind": kind,
                "highlight": highlight,
                "below_floor": below,
            }
        )
    removed: list[dict[str, Any]] = []
    last = window[1] - ONE_DAY
    for o in old:
        if o["valid_to"] < window[0] or o["valid_from"] > last:
            continue
        covered = any(
            _band(n) == _band(o) and n["valid_from"] <= o["valid_to"] and o["valid_from"] <= n["valid_to"] for n in new
        )
        if not covered:
            removed.append(
                {
                    "channel": o["channel"],
                    "currency": str(o["currency"]).strip(),
                    "pax_min": o["pax_min"],
                    "pax_max": o["pax_max"],
                    "valid_from": max(o["valid_from"], window[0]),
                    "valid_to": min(o["valid_to"], last),
                    "old_amount": str(_dec(o["amount"])),
                }
            )
    summary["removed"] = len(removed)
    return {"rows": out_rows, "removed": removed, "summary": summary, "highlight_pct": str(highlight_pct)}


async def with_component_margin(
    conn: asyncpg.Connection, plan_id: str, diff: dict[str, Any], new: Sequence[dict[str, Any]], day: date
) -> dict[str, Any]:
    """``diff`` with the component margin of its ``b2b`` rows (see the module doc); unchanged without components."""
    count = int(await conn.fetchval(COMPONENTS_SQL, plan_id) or 0)
    diff = {**diff, "component_basis": count > 0}
    if not count:
        return diff
    pricing = await cost_sheet.load_pricing(conn, day)
    rule = pricing.rules.get(engine.Channel.B2B)
    computed, info = await cost_sheet.compute(conn, plan_id, pricing)
    nets = [r for r in computed if r["channel"] == engine.Channel.B2B.value]
    amounts = {r["position"]: _dec(r.get("amount")) for r in new}
    rows = [dict(r) for r in diff["rows"]]
    for row in rows:
        if row["channel"] != engine.Channel.B2B.value or rule is None:
            continue
        on = max(row["valid_from"], day)
        net = next((n for n in nets if _holds(n, on, int(row["pax_min"]))), None)
        if net is None:
            row["component_margin"] = None
            row["component_reason"] = str(info.get("reason") or "no component cost for this date and band")[:200]
            continue
        amount = amounts.get(row["position"]) or Decimal(row["new_amount"])
        margin, reason = _margin(net, amount, row["currency"], pricing.fx, rule)
        row["component_margin"] = None if margin is None else str(margin)
        if reason:
            row["component_reason"] = reason[:200]
        row["below_floor"] = bool(row["below_floor"]) or (margin is not None and margin < rule.rule.floor_margin)
    return {**diff, "rows": rows}


def _holds(net: dict[str, Any], day: date, party: int) -> bool:
    in_band = net["pax_min"] <= party and (net["pax_max"] is None or party <= net["pax_max"])
    return net["valid_from"] <= day <= net["valid_to"] and in_band


def _margin(
    net: dict[str, Any], amount: Decimal, currency: str, rates: dict[str, engine.FxRate], rule: repository.DatedRule
) -> tuple[Decimal | None, str | None]:
    """AA's margin of ``amount`` (per person, ``currency``) over the cost sheet's net per person."""
    try:
        net_pp = engine.to_usd(Decimal(net["net_amount"]), str(net["net_currency"]).strip(), rates)
        sell_pp = engine.to_usd(amount, currency.strip(), rates)
        margin = engine.effective_margin(net_pp, sell_pp, rule.rule.card_fee_pct)
    except engine.PricingError as exc:
        return None, str(exc)
    return margin.quantize(engine.RATIO, rounding=ROUND_HALF_UP), None


IMPACT_QUOTES_SQL = """
SELECT DISTINCT q.id::text AS id
FROM booking.b2b_quotes q JOIN booking.b2b_quote_lines l ON l.quote_id = q.id
WHERE l.component_id = $1 AND q.valid_until > now() AND l.service_date >= $2 AND l.service_date < $3
"""
IMPACT_DEPARTURES_SQL = """
SELECT d.start_date FROM booking.departures d
WHERE d.trip_plan_id = $1::uuid AND d.status <> 'cancelled' AND d.start_date >= $2 AND d.start_date < $3
ORDER BY d.start_date
"""


async def impact(conn: asyncpg.Connection, plan_id: str, window: tuple[date, date], diff: dict[str, Any]) -> dict:
    """What the version touches (d9): open quotes with a line of the plan in the window (they re-price when they
    expire), the plan's departures in the window and the b2b rows (tariff, RRP) that change."""
    quotes = [r["id"] for r in await conn.fetch(IMPACT_QUOTES_SQL, f"tp:{plan_id}", *window)]
    departures = [r["start_date"] for r in await conn.fetch(IMPACT_DEPARTURES_SQL, plan_id, *window)]
    b2b = [r for r in diff["rows"] if r["channel"] == engine.Channel.B2B.value and r["kind"] != "unchanged"]
    return {
        "open_quotes": len(quotes),
        "open_quote_ids": quotes[:SHOWN_REFS],
        "departures": len(departures),
        "departure_dates": departures[:SHOWN_REFS],
        "b2b_rows_changed": len(b2b),
        "rows_removed": len(diff["removed"]),
    }
