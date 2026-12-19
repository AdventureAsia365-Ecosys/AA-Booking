"""The quote of a tour priced by its DMC package (AA-1360, bk-082; :mod:`app.catalog.package_rates`).

:func:`price_lines` is the quote engine's entry point for every line (``POST /quotes``, the staff desk and the agency
tariff call it): the ``tp:`` lines of tours their package prices (:func:`app.catalog.package_rates.effective`, today's
horizon) are priced here, every other line by :func:`app.b2b.components.price_lines`, in the asked order.

**A package line** (one batched rate query for all of them): the package's rates in force on the service date for the
party (adults + children; the pax band matched against it) by pax type, from the DMC's published contract (the same
choice as every rate, :func:`app.supply.rates.rates_in_force_many`):

- ``adult`` = the net per person sharing a twin room, x adults; none in force = 422 ``invalid`` naming the line and
  the date (never a fallback to the tour's other components or to a guessed net). A party below the package's
  smallest group size (one traveller on a package priced from 2) takes that group size's net per person (AA-1355,
  S308, :func:`app.supply.rates.rates_in_force_many`), noted as ``price_note.party``;
- ``single_supplement`` x the travellers in a single room (the rooms asked, else one when the party is odd: the
  quote's default mix, :func:`app.b2b.hand_price.singles`); needed but none in force = 422;
- ``child`` x children and ``infant`` x infants when the DMC gives those rates (with several child bands the rate
  order picks one: a quote line carries no binding ages). A child without a child rate pays the adult net with the
  pricing rule's ``child_pct`` on the sell price, an infant without an infant rate the rule's ``infant_flat_usd``,
  exactly as a component tour (:func:`app.b2b.quotes.pax_sell_usd`); the rule never applies on top of a DMC rate.

The line is **one part** routed to the DMC (``b2b_quote_line_parts``, AA-1149: the package service, the DMC of the
rate, the party, the summed net when the rates share one currency) and one supply ask (the package service on the
service date, under the DMC), so supplier requests (AA-1357) and the availability engine see one item.
:class:`PackageNets` rides on the line's :class:`~app.b2b.components.LineCost` so the sell side can price any
travellers asked of the same line (the tariff's child and infant prices).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

import asyncpg

from app.b2b import components, hand_price, party_note
from app.b2b.components import KIND_PLAN, PREFIX_PLAN, LineAsk, LineCost, PartCost, check_room_types, parse_component
from app.b2b.errors import B2BError
from app.catalog import cost_sheet, package_rates
from app.pricing import engine, repository
from app.supply.rates import RateAsk, rates_in_force_many
from app.supply.restrictions import SupplyAsk

PAX_TYPES = ("adult", "child", "infant", package_rates.SINGLE_SUPPLEMENT)
Net = tuple[Decimal, str]  # (net amount, currency)


@dataclass(frozen=True)
class PackageNets:
    """The package's per-person nets of one line (``None`` = the DMC gives no such rate) and its single rooms."""

    adult: Net
    child: Net | None
    infant: Net | None
    single: Net | None
    pax: tuple[int, int, int]  # the line's adults, children, infants
    singles: int  # travellers in a single room


# AA-1447: the package service of each named DMC for each tour (one per DMC and tour key, bk-082).
DMC_PACKAGES_SQL = """
SELECT p.id::text AS plan_id, s.id::text AS service_id, s.supplier_id::text AS supplier_id, s.status
FROM booking.trip_plans p
JOIN booking.services s ON s.service_type = 'package' AND s.source_id = p.source_id
WHERE p.source_system = 'cis' AND p.id = ANY($1::uuid[]) AND s.supplier_id = ANY($2::uuid[])
"""


def _net(rate: Mapping[str, Any] | None) -> Net | None:
    return None if rate is None else (Decimal(str(rate["net_amount"])), str(rate["currency"]).strip())


def _refuse(line_ref: str, why: str) -> B2BError:
    return B2BError("invalid", f"line {line_ref}: {why}")


def nets_of(ask: LineAsk, found: list[Mapping[str, Any] | None]) -> PackageNets:
    """The nets of one line from its four rates (adult, child, infant, single supplement), or 422."""
    adult, child, infant, single = (_net(r) for r in found)
    on = ask.service_date.isoformat()
    if adult is None:
        raise _refuse(ask.line_ref, f"no package rate in force on {on} for {ask.party} travellers")
    singles = hand_price.singles(ask)
    if singles and single is None:
        raise _refuse(ask.line_ref, f"no single supplement in force on {on}; ask with rooms that are all shared")
    return PackageNets(adult, child, infant, single, (ask.adult, ask.child, ask.infant), singles)


def costs_of(nets: PackageNets) -> list[Net]:
    """The line's net cost lines for its own travellers (a child without a child rate at the adult net)."""
    adults, children, infants = nets.pax
    out = [(nets.adult[0] * adults, nets.adult[1])] if adults else []
    if children:
        child = nets.child or nets.adult
        out.append((child[0] * children, child[1]))
    if infants and nets.infant is not None:
        out.append((nets.infant[0] * infants, nets.infant[1]))
    if nets.singles and nets.single is not None:
        out.append((nets.single[0] * nets.singles, nets.single[1]))
    return out


def _fallbacks(
    nets: PackageNets, pax: tuple[int, int, int], margin: Decimal, rule: repository.DatedRule, rates: Mapping[str, Any]
) -> tuple[Decimal, Decimal]:
    """``(sell, net)`` USD of the travellers the DMC gives no rate for: children at the adult net with the rule's
    ``child_pct`` on the sell price, infants at the rule's ``infant_flat_usd`` (as a component tour)."""
    _, children, infants = pax
    fee = rule.rule.card_fee_pct
    sell = net = engine.ZERO
    if children and nets.child is None:
        adult = engine.to_usd(nets.adult[0], nets.adult[1], rates)
        pct = rule.child_pct if rule.child_pct is not None else Decimal(1)
        sell += engine.sell_price_usd(adult, margin, fee) * children * pct
        net += adult * children
    if infants and nets.infant is None and rule.infant_flat_usd:
        extra = rule.infant_flat_usd * infants
        sell += engine.sell_price_usd(extra, margin, fee)
        net += extra
    return sell, net


def sell_usd(
    nets: PackageNets,
    pax: tuple[int, int, int] | None,
    margin: Decimal,
    rule: repository.DatedRule,
    rates: Mapping[str, Any],
) -> tuple[Decimal, Decimal]:
    """``(sell USD, net USD)`` of a package line for ``pax`` (adults, children, infants; None = the line's own) at
    ``margin``: the DMC's nets summed and priced by the rule, plus :func:`_fallbacks`. Raises ``engine.PricingError``
    (a missing FX rate, a bad rule)."""
    asked = pax or nets.pax
    adults, children, infants = asked
    net = engine.to_usd(nets.adult[0], nets.adult[1], rates) * adults
    for count, rate in ((children, nets.child), (infants, nets.infant), (nets.singles, nets.single)):
        if count and rate is not None:
            net += engine.to_usd(rate[0], rate[1], rates) * count
    sell = engine.sell_price_usd(net, margin, rule.rule.card_fee_pct)
    extra_sell, extra_net = _fallbacks(nets, asked, margin, rule, rates)
    return sell + extra_sell, net + extra_net


def _line_cost(ask: LineAsk, pkg: package_rates.PlanPackage, found: list[Mapping[str, Any] | None]) -> LineCost:
    nets = nets_of(ask, found)
    costs = costs_of(nets)
    used = [r for r, n in zip(found, (1, ask.child, ask.infant, nets.singles), strict=True) if r is not None and n]
    rate_ids = list(dict.fromkeys(str(r["id"]) for r in used))
    dmc = str(found[0]["supplier_id"] if found[0] and found[0].get("supplier_id") else pkg.supplier_id)
    currencies = {c for _, c in costs}
    one = len(currencies) == 1
    part = PartCost(
        part_no=1,
        day_no=package_rates.PACKAGE_DAY,
        service_date=ask.service_date,
        room_type_id=None,
        service_id=pkg.service_id,
        supplier_id=dmc,
        quantity=max(1, min(ask.party, 999)),
        pax=max(1, min(ask.party, 120)),
        rooms=None,
        net=sum((a for a, _ in costs), Decimal("0")) if one else None,
        currency=next(iter(currencies)) if one else None,
        rate_ids=rate_ids,
    )
    supply = SupplyAsk(None, pkg.service_id, ask.service_date, ask.party, units=max(ask.party, 1), supplier_id=dmc)
    return LineCost(
        kind=KIND_PLAN,
        costs=costs,
        rate_ids=rate_ids,
        supply=[supply],
        parts=[part],
        package=nets,
        party=party_note.of_rate(None, found[0]),  # AA-1355: a party below the package's smallest group size
    )


async def _package_costs(
    conn: asyncpg.Connection, items: list[tuple[LineAsk, package_rates.PlanPackage]]
) -> list[LineCost]:
    plans = {r["id"]: r for r in await conn.fetch(components.PLANS_SQL, sorted({p.plan_id for _, p in items}))}
    asks: list[RateAsk] = []
    for ask, pkg in items:
        plan = plans.get(pkg.plan_id)
        if plan is None or not plan["sellable"]:
            raise _refuse(ask.line_ref, "unknown or unsellable trip plan")
        if not pkg.active:
            raise _refuse(ask.line_ref, "the tour's DMC package is inactive")
        check_room_types(ask, set())
        asks += [RateAsk(None, pkg.service_id, ask.service_date, ask.party, t) for t in PAX_TYPES]
    found = await rates_in_force_many(conn, asks)
    n = len(PAX_TYPES)
    return [_line_cost(ask, pkg, found[i * n : (i + 1) * n]) for i, (ask, pkg) in enumerate(items)]


def _plan_of(ask: LineAsk) -> str | None:
    try:
        prefix, ident = parse_component(ask.component_id)
    except ValueError:
        return None  # components.price_lines names the unknown id
    return ident if prefix == PREFIX_PLAN else None


async def _chosen(
    conn: asyncpg.Connection, asks: list[LineAsk], plan_of: list[str | None], packaged: dict[str, Any]
) -> dict[int, package_rates.PlanPackage]:
    """AA-1447: ``{line index: package}`` of the ``tp:`` lines priced by a package, each by the DMC its ask names
    (``dmc_supplier_id``, an agency's chosen option) else by the tour's chosen DMC. A DMC named on a tour no package
    prices, or without a package for the tour, is 422 ``invalid`` (the agency path checked it against the agency's
    options first: never a hidden DMC)."""
    out: dict[int, package_rates.PlanPackage] = {}
    wanted: list[tuple[int, str, str]] = []
    for n, (ask, plan) in enumerate(zip(asks, plan_of, strict=True)):
        if ask.dmc_supplier_id is not None and plan not in packaged:
            raise _refuse(ask.line_ref, "this tour is not priced by a DMC package")
        if plan in packaged:
            pkg = packaged[plan]
            if ask.dmc_supplier_id is None or ask.dmc_supplier_id == pkg.supplier_id:
                out[n] = pkg
            else:
                wanted.append((n, plan, ask.dmc_supplier_id))
    if wanted:
        rows = await conn.fetch(DMC_PACKAGES_SQL, sorted({p for _, p, _ in wanted}), sorted({d for _, _, d in wanted}))
        found = {(r["plan_id"], r["supplier_id"]): r for r in rows}
        for n, plan, dmc in wanted:
            r = found.get((plan, dmc))
            if r is None:
                raise _refuse(asks[n].line_ref, "this DMC has no package for the tour")
            out[n] = package_rates.PlanPackage(plan, r["service_id"], dmc, r["status"] == "active")
    return out


async def price_lines(
    conn: asyncpg.Connection, asks: list[LineAsk], *, on: date | None = None, **kwargs: Any
) -> list[LineCost]:
    """Every quote line's kind and net cost (same order), or B2BError 422: package lines here, the others by
    :func:`app.b2b.components.price_lines` (``kwargs`` passed through). ``on`` = the day of the precedence horizon
    (today, UTC, by default). AA-1447: a package line is priced by the DMC its ask names (:func:`_chosen`)."""
    plan_of = [_plan_of(ask) for ask in asks]
    plan_ids = sorted({p for p in plan_of if p})
    packaged = await package_rates.priced_by_package(conn, plan_ids, on or cost_sheet.today()) if plan_ids else {}
    if not packaged and not any(ask.dmc_supplier_id for ask in asks):
        return await components.price_lines(conn, asks, **kwargs)
    chosen = await _chosen(conn, asks, plan_of, packaged)
    mine = sorted(chosen)
    rest = [ask for n, ask in enumerate(asks) if n not in chosen]
    others = iter(await components.price_lines(conn, rest, **kwargs) if rest else [])
    done = dict(zip(mine, await _package_costs(conn, [(asks[n], chosen[n]) for n in mine]), strict=True))
    return [done[n] if n in done else next(others) for n in range(len(asks))]
