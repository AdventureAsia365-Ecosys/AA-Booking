"""The cost sheet of a tour priced by its DMC package (AA-1360, bk-082; :mod:`app.catalog.package_rates`).

:func:`app.catalog.cost_sheet.compute` hands a plan here when its package prices it (the precedence rule of
:func:`app.catalog.package_rates.effective`); it then never reads the plan's other components. Same shape and rules as
the component cost sheet, so the readiness report, the recompute job and the stored matrix treat it alike:

- **windows** = the package's published rate validity (every pax type: a child or single supplement rate that changes
  mid-season cuts a window too) and the plan's season calendar, without the windows over before the recompute day
  (:func:`app.catalog.cost_sheet.windows`, at most ``MAX_SEGMENTS``);
- **net per person** per window x pax band = the package's ``adult`` rate for the band's smallest party (the net per
  person sharing a twin room); a window or band without one gets no row (never a guessed net);
- the row's **single supplement** = the ``single_supplement`` rate; its **child** and **infant** nets = the package's
  child and infant rates when the DMC gives them (else the pricing rule's child % and infant flat, as every computed
  row), each priced by the channel's rule (:func:`app.catalog.cost_sheet.priced_rows`);
- neighbouring windows with the same nets, season and peak are merged; the season label = the adult rate's label.

Reasons as the component cost sheet: ``inactive_component`` (the package service is inactive), ``no_rule``, then
``no_rates``.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import timedelta
from decimal import Decimal
from typing import Any

import asyncpg

from app.catalog import cost_sheet, package_rates
from app.catalog.cost_sheet import NetRow, Part, Pricing, Span
from app.pricing import engine, seasons
from app.supply.rates import RateAsk, rates_in_force_many

# Validity spans of every published rate of one package service (every pax type).
SPANS_SQL = """
SELECT greatest(x.valid_from, k.valid_from) AS start,
       least(coalesce(x.valid_to, '9999-12-31'::date), coalesce(k.valid_to, '9999-12-31'::date)) AS stop
FROM booking.supplier_rates x JOIN booking.supplier_contracts k ON k.id = x.supplier_contract_id
WHERE k.status = 'published' AND x.service_id = $1::uuid
"""
EXTRA_TYPES = ("child", "infant", package_rates.SINGLE_SUPPLEMENT)
Net = tuple[Decimal, str]


@dataclass(frozen=True)
class Entry:
    """One row of the package sheet before pricing: the adult row and the child and infant nets beside it."""

    row: NetRow
    child: Net | None
    infant: Net | None

    def same(self, other: Entry) -> bool:
        a, b = self.row, other.row
        return (
            (a.pax_min, a.net_amount, a.net_currency, a.single_net, a.season, a.season_code)
            == (b.pax_min, b.net_amount, b.net_currency, b.single_net, b.season, b.season_code)
            and (self.child, self.infant) == (other.child, other.infant)
            and a.valid_to + timedelta(days=1) == b.valid_from
        )


def _net(rate: Any) -> Net | None:
    return None if rate is None else (Decimal(str(rate["net_amount"])), str(rate["currency"]).strip())


def _code(cal: seasons.Calendar, start: Any, label: str | None) -> str:
    if cal.configured:
        return cal.season_on(start).code
    return seasons.legacy_code(seasons.LEGACY_PEAK in (label or "").lower())


def _entry(
    service_id: str, win: cost_sheet.Window, band: tuple[int, int | None], found: dict[RateAsk, Any], pricing: Pricing,
    cal: seasons.Calendar,
) -> Entry | None:  # fmt: skip
    """One window x band: None without an adult rate."""
    low, high = band
    rate = found.get(RateAsk(None, service_id, win.start, low, "adult"))
    adult = _net(rate)
    if rate is None or adult is None:
        return None
    label = (rate["season"] or "").strip() or None
    child, infant, single = (_net(found.get(RateAsk(None, service_id, win.start, low, t))) for t in EXTRA_TYPES)
    code = _code(cal, win.start, label)
    single_net = cost_sheet.in_currency(single[0], single[1], adult[1], pricing.fx) if single else None
    row = NetRow(win.start, win.end, low, high, adult[0], adult[1], label, code in seasons.PEAK_CODES, single_net, code)
    return Entry(row, child, infant)


def entries(
    service_id: str,
    wins: list[cost_sheet.Window],
    found: dict[RateAsk, Any],
    pricing: Pricing,
    cal: seasons.Calendar,
) -> tuple[list[Entry], int]:
    """Every window x band with an adult rate (merged with its neighbour when nothing differs) and the count of the
    cells without one."""
    out: list[Entry] = []
    last: dict[int, int] = {}  # band low -> index in out of its latest entry
    unpriced = 0
    for win in wins:
        for band in pricing.bands:
            entry = _entry(service_id, win, band, found, pricing, cal)
            if entry is None:
                unpriced += 1
            elif band[0] in last and out[last[band[0]]].same(entry):
                i = last[band[0]]
                out[i] = replace(out[i], row=replace(out[i].row, valid_to=win.end))
            else:
                last[band[0]] = len(out)
                out.append(entry)
    return out, unpriced


def _patch(row: dict[str, Any], entry: Entry, pricing: Pricing) -> None:
    """The DMC's child and infant nets (when it gives them) and their prices on one priced row."""
    rule = pricing.rules[engine.Channel(row["channel"])]
    for name, net in (("child", entry.child), ("infant", entry.infant)):
        if net is None:
            continue
        amount = cost_sheet.in_currency(net[0], net[1], entry.row.net_currency, pricing.fx)
        row[f"{name}_net_amount"] = amount
        row[f"{name}_amount"] = cost_sheet._sell(amount, entry.row, rule, pricing)


async def compute(
    conn: asyncpg.Connection, plan_id: str, pricing: Pricing, calendar: seasons.Calendar | None = None
) -> tuple[list[dict[str, Any]], dict[str, Any]] | None:
    """The computed rows of a plan its package prices and why some are missing; None = the package does not price
    this plan (the component cost sheet does)."""
    pkg = (await package_rates.priced_by_package(conn, [plan_id], pricing.on)).get(plan_id)
    if pkg is None:
        return None
    info: dict[str, Any] = {"windows": 0, "unpriced_cells": 0, "refused": 0, "reason": None, "package": True}
    if reason := cost_sheet.blocking_reason(1, pkg.active, pricing.can_price):
        info["reason"] = reason
        return [], info
    spans = [Span(pkg.service_id, r["start"], r["stop"]) for r in await conn.fetch(SPANS_SQL, pkg.service_id)]
    cal = calendar if calendar is not None else await seasons.for_plan(conn, plan_id)
    parts = [Part(package_rates.PACKAGE_DAY, None, pkg.service_id)]
    wins = cost_sheet.windows(pricing.on, parts, spans, cal)[: cost_sheet.MAX_SEGMENTS]
    if not wins:
        info["reason"] = cost_sheet.NO_RATES
        return [], info
    info["windows"] = len(wins)
    wanted = [
        RateAsk(None, pkg.service_id, w.start, low, t)
        for w in wins
        for low, _ in pricing.bands
        for t in ("adult", *EXTRA_TYPES)
    ]
    found = dict(zip(wanted, await rates_in_force_many(conn, wanted), strict=True))
    built, info["unpriced_cells"] = entries(pkg.service_id, wins, found, pricing, cal)
    rows, info["refused"] = cost_sheet.priced_rows([e.row for e in built], pricing)
    by_key = {(e.row.valid_from, e.row.pax_min): e for e in built}
    for row in rows:
        _patch(row, by_key[(row["valid_from"], row["pax_min"])], pricing)
    if not rows:
        info["reason"] = cost_sheet.NO_RATES
    return rows, info
