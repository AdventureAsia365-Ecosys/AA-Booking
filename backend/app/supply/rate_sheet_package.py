"""The ``Package`` sheet of a supplier rate sheet (AA-1360, bk-082; :mod:`app.catalog.package_rates`): a DMC's net
price of a whole tour, per person, with no day-by-day breakdown.

Columns (row 1, matched by name, any order; the other optional columns of every service sheet apply): ``Tour key``
(the tour's catalog key, as on the price workbook, or AA-1382 its CIS SKU; required), ``Season``, ``Valid from``,
``Valid to``, ``Pax min`` / ``Pax max`` (a group-size band when the DMC prices by it), ``Pax type`` (``adult`` = the
net per person sharing a twin room, the default; ``single supplement`` = the extra per traveller in a single room;
``child`` / ``infant`` with ``Age min`` / ``Age max``), ``Net`` (or ``Published`` + ``Commission %``), ``Notes``.

- AA-1379: the ``Package grid`` sheet (:mod:`app.supply.rate_sheet_grid`, one tour per row) is read into the same
  package rows; everything below applies to both sheets (:data:`SHEETS`).
- A row's tour must be a trip plan of the catalog (``unknown_tour`` otherwise); the contract's supplier is the DMC.
- A dry run lists every package (``packages``: the tour key and its catalog title (``title``, null when the catalog
  cannot be read), whether its package service is new, its status (a new one: the status it will get), and the DMC
  package it will replace when the tour has another DMC's); a new package service gets a preview id there, never
  stored. AA-1380: ``activates_on_publish`` = the package waits for its first approval, which the contract's publish
  gives (:func:`app.catalog.package_rates.publish_contract`); ``replaces_components`` = the tour is priced by hotels
  and services today, which the package replaces once it is ready (AA-1378 conclusion 3).
- The import creates the DMC's package service for each tour when missing (:func:`app.catalog.package_rates.
  ensure_service`: titled "Package: <tour title>" (the key when the title is unknown), ``active`` only for a holder of
  ``supplier.activate``, audited ``service.created``; an existing one keeps its status and its title) and writes
  the rates like any other row of the draft. It never links the package to the tour, so a draft never changes how a
  live tour prices: the link (and the replacement of another DMC's) happens when a second person publishes the
  contract, or when an approver activates the package service, whichever comes last
  (:func:`app.catalog.package_rates.link_ready`); the tour then moves to priced at the next recompute.
"""

from __future__ import annotations

from typing import Any

import asyncpg

from app.audit_names import tour_titles
from app.auth.staff import Staff
from app.catalog import cost_sheet, package_rates
from app.catalog.destinations import CATALOG_ERRORS
from app.catalog.rate_horizon import rated_items

SHEET = "Package"
GRID_SHEET = "Package grid"  # AA-1379: one tour per row (app.supply.rate_sheet_grid)
SHEETS = frozenset({SHEET, GRID_SHEET})
KEY_COLUMN = "Tour key"
SINGLE_LABELS = {"single supplement", "single_supplement", "single"}

# The catalog's trip plans for the sheet's tour keys (case ignored), with this DMC's package service and the
# package component the tour has today (any DMC).
TOURS_SQL = f"""
SELECT upper(p.source_id) AS key, p.id::text AS plan_id, p.source_id,
       s.id::text AS service_id, s.status AS service_status, coalesce({package_rates.WAITS_FIRST_APPROVAL}, false)
       AS waiting,
       (SELECT os.supplier_id::text FROM booking.trip_plan_components c
          JOIN booking.services os ON os.id = c.service_id AND os.service_type = 'package'
         WHERE c.trip_plan_id = p.id ORDER BY c.created_at LIMIT 1) AS linked_supplier_id,
       (SELECT os.id::text FROM booking.trip_plan_components c
          JOIN booking.services os ON os.id = c.service_id AND os.service_type = 'package' AND os.status = 'active'
         WHERE c.trip_plan_id = p.id ORDER BY c.created_at LIMIT 1) AS linked_active_service_id,
       EXISTS (SELECT 1 FROM booking.trip_plan_components c LEFT JOIN booking.services os ON os.id = c.service_id
               WHERE c.trip_plan_id = p.id AND os.service_type IS DISTINCT FROM 'package') AS has_components
FROM booking.trip_plans p
LEFT JOIN booking.services s
       ON s.supplier_id = $1::uuid AND s.service_type = 'package' AND s.source_id = p.source_id
WHERE p.source_system = 'cis' AND upper(p.source_id) = ANY($2::text[])
"""  # noqa: S608 — WAITS_FIRST_APPROVAL is a constant
SKU_SQL = """
SELECT upper(btrim(sku)) AS sku, source_id FROM catalog.v_tour
WHERE source_system = 'cis' AND sku IS NOT NULL AND upper(btrim(sku)) = ANY($1::text[])
"""


def pax_type(text: str) -> str | None:
    """The stored pax type of a ``Pax type`` cell's text (lower case), or None when it is not a single supplement."""
    return package_rates.SINGLE_SUPPLEMENT if text in SINGLE_LABELS else None


async def _ready_links(conn: asyncpg.Connection, rows: list[Any]) -> set[str]:
    """AA-1447: the linked package services (active) that still have a published adult rate in the horizon."""
    linked = sorted({s for r in rows if (s := r.get("linked_active_service_id"))})
    if not linked:
        return set()
    spans = await conn.fetch(cost_sheet.SPANS_SQL, [], linked)
    return set(rated_items(spans, cost_sheet.today()))


async def targets(conn: asyncpg.Connection, supplier_id: str, keys: set[str]) -> dict[str, dict[str, Any]]:
    """``{tour key or SKU (upper case): target}`` of the tours the sheet names that are trip plans of the catalog
    (AA-1382: a cell that is no tour key is looked up as a CIS SKU)."""
    if not keys:
        return {}
    out: dict[str, dict[str, Any]] = {}
    rows = list(await conn.fetch(TOURS_SQL, supplier_id, sorted(keys)))
    skus = await by_sku(conn, keys - {r["key"] for r in rows})
    if skus:
        rows += await conn.fetch(TOURS_SQL, supplier_id, sorted({k.upper() for k in skus.values()}))
    titles = await tour_titles(conn, [r["source_id"] for r in rows])  # savepointed: no catalog = no title
    kept = await _ready_links(conn, rows)
    for r in rows:
        out[r["key"]] = {
            "service_id": r["service_id"] or package_rates.package_service_id(supplier_id, r["source_id"]),
            "unit": "person",
            "plan_id": r["plan_id"],
            "tour_key": r["source_id"],
            "tour_title": titles.get(r["source_id"]),
            "package_new": r["service_id"] is None,
            "package_status": r["service_status"],
            "package_waiting": bool(r.get("waiting")),
            "replaces_components": bool(r.get("has_components")),
            # AA-1447: a still ready package of another DMC is kept (the tour gets one DMC more, never replaced).
            "replaces_supplier_id": r["linked_supplier_id"]
            if r["linked_supplier_id"] not in (None, supplier_id) and r.get("linked_active_service_id") not in kept
            else None,
            "joins_supplier_id": r["linked_supplier_id"]
            if r["linked_supplier_id"] not in (None, supplier_id) and r.get("linked_active_service_id") in kept
            else None,
        }
    for sku, key in skus.items():
        if key.upper() in out:
            out[sku] = out[key.upper()]
    return out


async def by_sku(conn: asyncpg.Connection, keys: set[str]) -> dict[str, str]:
    """``{SKU (upper case): tour key}`` of the cells that are a CIS SKU of exactly one tour (a SKU two tours share is
    left out: it names no tour). Empty when the catalog cannot be read (a savepoint keeps the import alive)."""
    if not keys:
        return {}
    try:
        async with conn.transaction():
            rows = await conn.fetch(SKU_SQL, sorted(keys))
    except CATALOG_ERRORS:
        return {}
    found: dict[str, list[str]] = {}
    for r in rows:
        found.setdefault(r["sku"], []).append(r["source_id"])
    return {sku: ids[0] for sku, ids in found.items() if len(ids) == 1}


def target(found: dict[str, dict[str, Any]], key: str | None) -> tuple[dict[str, Any], tuple[str, str, str] | None]:
    """The package of a ``Package`` row, or why not (column, code, message)."""
    hit = found.get(key or "")
    if hit is None:
        why = f"no tour {key} in the catalog (use the tour key of Price setup, or the tour SKU)"
        return {}, (KEY_COLUMN, "unknown_tour", why)
    return dict(hit), None


def preview(matched: list[dict[str, Any]], new_status: str) -> list[dict[str, Any]]:
    """One entry per tour of the sheet's ``Package`` rows (a dry run's ``packages``); ``new_status`` = the status a
    new package service would get (:func:`app.catalog.package_rates.new_status`). An ``inactive`` package links to its
    tour only after an approver activates it."""
    seen: dict[str, dict[str, Any]] = {}
    for rate in matched:
        if rate.get("sheet") not in SHEETS:
            continue
        if rate["tour_key"] not in seen:
            status = rate.get("package_status") or new_status
            seen[rate["tour_key"]] = {
                "tour_key": rate["tour_key"],
                "title": rate.get("tour_title"),
                "package_new": rate["package_new"],
                "package_status": status,
                "activates_on_publish": bool(
                    rate.get("package_waiting") or (rate["package_new"] and status != "active")
                ),
                "replaces_supplier_id": rate["replaces_supplier_id"],
                "joins_supplier_id": rate.get("joins_supplier_id"),  # AA-1447: the tour keeps that DMC, gains this one
                "replaces_components": bool(rate.get("replaces_components")),
                "rates": 0,
            }
        seen[rate["tour_key"]]["rates"] += 1
    return list(seen.values())


async def write(
    conn: asyncpg.Connection, staff: Staff, supplier: dict[str, Any], matched: list[dict[str, Any]]
) -> None:
    """Create or reuse each tour's package service and point the tour's rows at it (call inside the import's
    transaction, before the rates are written). Never links it to the tour (that waits for the publish)."""
    done: dict[str, str] = {}
    for rate in matched:
        if rate.get("sheet") not in SHEETS:
            continue
        if rate["tour_key"] not in done:
            done[rate["tour_key"]] = await package_rates.ensure_service(
                conn, staff, supplier=supplier, tour_key=rate["tour_key"], title=rate.get("tour_title")
            )
        rate["service_id"] = done[rate["tour_key"]]
