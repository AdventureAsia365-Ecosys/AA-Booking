"""The sellable gate of the workbook import (AA-1158 Q9; split out of :mod:`app.catalog.price_import`: file size).

**Price basis** (:func:`check_basis`, AA-1256): a tour made sellable needs its components after the import (the file's
set, else the plan's) or must be quoted from a published hand price version today (``Plan.hand_quotable``,
:data:`app.b2b.hand_price.QUOTABLE_CONDITION`, the bulk action's rule), and be in the catalog.

A tour made sellable by the workbook needs an approved price once the import is applied: a matrix row still valid
today (:func:`app.catalog.trip_plan_prices.price_ready`: computed by the cost sheet, or from a published price
version), or rates the cost sheet prices it from when the import's own recompute runs (readiness status ``priced``
after the import, and the plan within the import's recompute budget:
:func:`recompute_queue` takes the plans going sellable first). The draft price versions the
import makes never count: nothing prices until a second person approves them. The check runs in the dry run (a
problem on the Tours sheet) and again after the recompute, on the matrix it left, before the switch is written.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Mapping
from datetime import date
from typing import Any

import asyncpg

from app.auth.staff import Staff
from app.catalog import price_readiness, price_workbench, trip_plan_prices
from app.errors import Invalid
from app.supply.rate_sheet import Problem

COLUMN = "Sellable"
NO_BASIS = "a sellable tour needs its components (hotels and services) or a published price version"
MESSAGE = "a sellable tour needs an approved price (an approved price version or supplier rates)"
OVER_BUDGET = MESSAGE + "; one import computes the price of a limited number of tours: import it in a smaller workbook"


def check_basis(
    tours: Iterable[Mapping[str, Any]],
    plans: Mapping[str, Any],
    current: Mapping[str, list[dict[str, Any]]],
    problem: Callable[..., None],
) -> None:
    """Read each Tours row's Sellable into ``sellable_after`` and report (``problem(row, column, code, message)``) a
    tour made sellable with no price basis or out of the catalog (see the module doc)."""
    for t in tours:
        plan = plans.get(t.get("tour_key") or "")
        if plan is None or t.get("sellable") is None:
            continue
        plan.sellable_after = t["sellable"]
        if not t["sellable"] or plan.sellable:
            continue
        parts = plan.components if plan.components is not None else current.get(plan.id, [])
        if not parts and not plan.hand_quotable:
            problem(t, COLUMN, "no_components", NO_BASIS)
        elif plan.in_catalog is False:
            problem(t, COLUMN, "not_in_catalog", "the tour is no longer in the CIS catalog")
        elif plan.in_catalog is None:
            problem(t, COLUMN, "catalog_unreadable", "the catalog cannot be read right now; try again")


def recompute_queue(plans: Mapping[str, Any], limit: int) -> list[Any]:
    """The plans the workbook import recomputes, at most ``limit``: those going sellable first (this gate counts on
    their recompute, in the dry run too), then the others in workbook order; a plan without components never."""
    with_parts = [p for p in plans.values() if (p.components if p.components is not None else p.components_now)]
    going = [p for p in with_parts if p.sellable_after and not p.sellable]
    return [*going, *(p for p in with_parts if not (p.sellable_after and not p.sellable))][:limit]


async def check_import(
    conn: asyncpg.Connection,
    sheets: Any,
    plans: Mapping[str, Any],
    after: Mapping[str, str | None],
    today: date,
    recomputed: Collection[str],
    *,
    sheet: str,
    refuse: Callable[[Any], None],
) -> None:
    """Add ``no_approved_price`` for every tour going sellable without a price after the import, then ``refuse``.
    A ``priced`` prediction counts only for a plan in ``recomputed`` (the ids the apply recomputes)."""
    going = {p.id for p in plans.values() if p.sellable_after and not p.sellable}
    if not going:
        return
    ready = await trip_plan_prices.price_ready(conn, sorted(going), today)
    for row in sheets.tours:
        plan = plans.get(row.get("tour_key") or "")
        if plan is None or plan.id not in going or plan.id in ready:
            continue
        priced = after.get(plan.key) == price_readiness.PRICED
        if priced and plan.id in recomputed:
            continue
        message = OVER_BUDGET if priced else MESSAGE
        sheets.problems.append(Problem(sheet, row.get("_row"), COLUMN, trip_plan_prices.NO_APPROVED_PRICE, message))
    if sheets.problems:
        refuse(sheets)


async def apply_import(
    conn: asyncpg.Connection, staff: Staff, plans: Mapping[str, Any], today: date, *, sheet: str
) -> None:
    """Write the sellable switch after the recompute, re-checked against the matrix it left (nothing is written when
    one tour still has no price: the import's transaction rolls back)."""
    going = [p for p in plans.values() if p.sellable_after is not None and p.sellable_after != p.sellable]
    ready = await trip_plan_prices.price_ready(conn, [p.id for p in going if p.sellable_after], today)
    for plan in going:
        if plan.sellable_after and plan.id not in ready:
            problem = Problem(sheet, None, COLUMN, trip_plan_prices.NO_APPROVED_PRICE, f"{plan.key}: {MESSAGE}")
            raise Invalid(
                "price_import_invalid", f"{plan.key}: {MESSAGE}; nothing was imported", errors=[problem.out()]
            )
        await price_workbench.set_sellable(
            conn, staff, {"id": plan.id, "source_id": plan.key, "sellable": plan.sellable}, bool(plan.sellable_after)
        )
