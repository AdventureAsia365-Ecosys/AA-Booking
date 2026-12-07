"""The one-tour "DMC package price" form (AA-1381; the S304 data-entry plan, option E, slice S3): one tour's DMC
package price typed on Price setup instead of an Excel file. It is the package grid (:mod:`app.supply.rate_sheet_grid`)
with one row, so its rules, error codes and audit rows are the grid's.

- ``GET /booking/suppliers/{ref}/package-price?tour_key=`` (:func:`form`, ``supply.read``): the group sizes of the
  pricing policy ``price_pax_bands`` in force (each with its grid column header), the currency choices (the grid's:
  USD, approved FX currencies, the DMC's earlier contract currencies), the DMC's **open package draft** and the tour's
  values: from that draft when it prices the tour already, else from the DMC's newest published contract that prices
  the tour's package today, else empty. ``periods`` = how many date ranges the source holds (the form edits one).
- ``POST /booking/suppliers/{ref}/package-price[?dry_run=true]`` (:func:`save`, ``supply.write``): the values become one
  grid row (:func:`app.supply.rate_sheet_grid.read_record`: an adult rate per group size, the single supplement, the
  child net with its ages) matched like a rate sheet's (the tour key or SKU; the DMC's package service, created when
  missing: :func:`app.supply.rate_sheet_package.write`) and written with the rate service (``rates.create_rate``,
  ``delete_rate``: maker-checker writers, one audit row per rate).

**The open package draft** of a DMC is its newest draft contract holding nothing but package rates (no hotel or service
rate, hotel child price or inventory term). A save writes into it and replaces only **this tour's** package rates (the
other tours of the draft stay), so the second person reviews and publishes one draft per DMC; its publish switches the
packages on (AA-1380). Without one, the save creates it (:func:`app.supply.package_grid_export.draft_title`, the given
validity and currency). The draft's currency is fixed: another one is refused (``currency_mismatch``).

A DMC still pending activation may be priced (the Quick add DMC result, :mod:`app.suppliers.quick_add`), as with the
supplier pack: its package starts inactive and goes live with the supplier's activation; publishing still needs the
supplier active. Every problem is a 422 ``package_price_invalid`` with ``errors`` (the grid's ``sheet`` / ``row`` /
``column`` / ``code`` / ``message``) plus ``field`` = the form cell (``net:<min>-<max>``, ``single_supplement``,
``child_net``, ``child_age_min``, ``child_age_max``, ``valid_from``, ``valid_to``, ``currency``, ``tour_key``), and
nothing is written. A dry run does the whole save in a savepoint and rolls it back.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from typing import Any

import asyncpg

from app.auth.staff import Staff
from app.catalog import package_rates
from app.errors import Conflict, Invalid, NotFound
from app.pricing import pax_bands, policy_values
from app.suppliers import service as suppliers
from app.supply import package_grid_export, rate_sheet, rate_sheet_grid, rate_sheet_package, rates
from app.supply.rate_sheet_cells import Problem

FORM_ROW = 2  # the grid row number the form's errors carry (a sheet's first data row)
ALLOWED = ("active", "pending")
OPEN_DRAFT_SQL = """
SELECT k.id::text AS id, k.title, k.valid_from, k.valid_to, btrim(k.currency::text) AS currency, k.status
FROM booking.supplier_contracts k
WHERE k.supplier_id = $1::uuid AND k.status = 'draft'
  AND NOT EXISTS (SELECT 1 FROM booking.supplier_rates x LEFT JOIN booking.services s ON s.id = x.service_id
                  WHERE x.supplier_contract_id = k.id AND s.service_type IS DISTINCT FROM 'package')
  AND NOT EXISTS (SELECT 1 FROM booking.hotel_child_policies c WHERE c.supplier_contract_id = k.id)
  AND NOT EXISTS (SELECT 1 FROM booking.supply_restrictions r WHERE r.supplier_contract_id = k.id)
ORDER BY k.created_at DESC, k.id DESC
LIMIT 1
"""
# The tour's package rates in one contract.
RATES_SQL = """
SELECT x.id::text AS id, x.pax_type, x.pax_min, x.pax_max, x.age_min, x.age_max, x.net_amount, x.valid_from,
       x.valid_to, x.notes
FROM booking.supplier_rates x
WHERE x.supplier_contract_id = $1::uuid AND x.service_id = $2::uuid
ORDER BY x.valid_from, x.pax_type, x.pax_min NULLS FIRST
"""
# The DMC's newest published contract with a rate of the package in force today (the newest-contract rule).
PUBLISHED_SQL = """
SELECT k.id::text AS id, k.title, k.valid_from, k.valid_to, btrim(k.currency::text) AS currency, k.status
FROM booking.supplier_contracts k
WHERE k.supplier_id = $1::uuid AND k.status = 'published'
  AND EXISTS (SELECT 1 FROM booking.supplier_rates x WHERE x.supplier_contract_id = k.id AND x.service_id = $2::uuid
              AND x.valid_from <= $3 AND (x.valid_to IS NULL OR x.valid_to >= $3))
ORDER BY k.published_at DESC NULLS LAST, k.id DESC
LIMIT 1
"""
FIELDS = {
    rate_sheet_grid.SINGLE: "single_supplement",
    rate_sheet_grid.CHILD: "child_net",
    rate_sheet_grid.CHILD_MIN: "child_age_min",
    rate_sheet_grid.CHILD_MAX: "child_age_max",
    "Valid from": "valid_from",
    "Valid to": "valid_to",
    rate_sheet_grid.NOTES: "notes",
    rate_sheet_package.KEY_COLUMN: "tour_key",
    "Currency": "currency",
}


def band_field(band: pax_bands.Band) -> str:
    """The form cell of a group size: ``net:5-7``, ``net:11-`` (open ended)."""
    low, high = band
    return f"net:{low}-{'' if high is None else high}"


def field_of(column: str | None) -> str | None:
    """The form cell a grid column names (None for a problem of the whole form)."""
    if column is None:
        return None
    band = rate_sheet_grid.header_band(column)
    return band_field(band) if band else FIELDS.get(column)


def _bands_out(bands: Sequence[pax_bands.Band]) -> list[dict[str, Any]]:
    return [
        {"pax_min": low, "pax_max": high, "field": band_field((low, high)),
         "column": rate_sheet_grid.band_header((low, high))}
        for low, high in bands
    ]  # fmt: skip


async def _supplier(conn: asyncpg.Connection, ref: str, *, lock: bool = False) -> dict[str, Any]:
    supplier = await suppliers.resolve_supplier(conn, ref, lock=lock)
    if supplier["status"] not in ALLOWED:
        raise Conflict("supplier_inactive", "the DMC is inactive: activate it before entering its prices")
    return supplier


async def open_draft(conn: asyncpg.Connection, supplier_id: str) -> dict[str, Any] | None:
    """The DMC's open package draft (see the module doc), or None."""
    row = await conn.fetchrow(OPEN_DRAFT_SQL, supplier_id)
    return dict(row) if row else None


def _contract_out(row: dict[str, Any] | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {k: row[k] for k in ("id", "title", "valid_from", "valid_to", "currency", "status")}


def _values(found: list[dict[str, Any]], contract: dict[str, Any]) -> dict[str, Any]:
    """The form values of a tour's package rates (the first date range; ``periods`` = how many there are)."""
    spans = sorted({(r["valid_from"], r["valid_to"]) for r in found}, key=lambda s: (s[0], s[1] or date.max))
    first = [r for r in found if (r["valid_from"], r["valid_to"]) == spans[0]]
    child = next((r for r in first if r["pax_type"] == "child"), None)
    single = next((r for r in first if r["pax_type"] == package_rates.SINGLE_SUPPLEMENT), None)
    vf, vt = spans[0]
    return {
        "nets": [
            {"pax_min": r["pax_min"], "pax_max": r["pax_max"], "net": str(r["net_amount"])}
            for r in first
            if r["pax_type"] == "adult"
        ],  # fmt: skip
        "single_supplement": str(single["net_amount"]) if single else None,
        "child_net": str(child["net_amount"]) if child else None,
        "child_age_min": child["age_min"] if child else None,
        "child_age_max": child["age_max"] if child else None,
        "valid_from": None if vf == contract["valid_from"] else vf,
        "valid_to": None if vt == contract["valid_to"] else vt,
        "notes": next((r["notes"] for r in first if r["notes"]), None),
        "periods": len(spans),
    }


async def form(conn: asyncpg.Connection, supplier_ref: str, tour_key: str) -> dict[str, Any]:
    """What the drawer needs for one tour of one DMC (see the module doc)."""
    supplier = await _supplier(conn, supplier_ref)
    today = await policy_values.today_utc(conn)
    policy = await policy_values.require_staff(conn, today, pax_bands.KEY)
    key = tour_key.strip().upper()
    tour = (await rate_sheet_package.targets(conn, supplier["id"], {key})).get(key)
    if tour is None:
        raise NotFound("unknown_tour", f"no tour {tour_key} in the catalog")
    currencies, default = await package_grid_export.currency_choices(conn, supplier["id"])
    draft = await open_draft(conn, supplier["id"])
    source, contract, found = await _source(conn, supplier["id"], tour, draft, today)
    return {
        "supplier": {k: supplier[k] for k in ("id", "code", "company_name", "status")},
        "tour": {"tour_key": tour["tour_key"], "title": tour["tour_title"], "package_status": tour["package_status"]},
        "bands": _bands_out(policy.pax_bands),
        "currencies": currencies,
        "default_currency": draft["currency"] if draft else default,
        "draft": _contract_out(draft),
        "new_draft": {"title": package_grid_export.draft_title(today), "valid_from": today},
        "source": source,
        "source_contract": _contract_out(contract),
        "values": _values(found, contract) if contract else None,
    }


async def _source(
    conn: asyncpg.Connection, supplier_id: str, tour: dict[str, Any], draft: dict[str, Any] | None, on: date
) -> tuple[str | None, dict[str, Any] | None, list[dict[str, Any]]]:
    """Where the form's values come from: the open draft when it prices the tour, else the newest published contract
    pricing the tour's package today, else nowhere (a new package: nothing)."""
    if tour["package_new"]:
        return None, None, []
    if draft is not None and (found := await _rates(conn, draft["id"], tour["service_id"])):
        return "draft", draft, found
    row = await conn.fetchrow(PUBLISHED_SQL, supplier_id, tour["service_id"], on)
    if row is not None and (found := await _rates(conn, row["id"], tour["service_id"])):
        return "published", dict(row), found
    return None, None, []


async def _rates(conn: asyncpg.Connection, contract_id: str, service_id: str) -> list[dict[str, Any]]:
    return [dict(r) for r in await conn.fetch(RATES_SQL, contract_id, service_id)]


def _record(body: dict[str, Any]) -> dict[str, Any]:
    """The form as one grid row ``{column header: value}``."""
    record: dict[str, Any] = {
        rate_sheet_package.KEY_COLUMN: body.get("tour_key"),
        "Valid from": body.get("valid_from"),
        "Valid to": body.get("valid_to"),
    }
    for net in body.get("nets") or []:
        record[rate_sheet_grid.band_header((net["pax_min"], net.get("pax_max")))] = net.get("net")
    for column, name in FIELDS.items():
        if name not in ("tour_key", "currency", "valid_from", "valid_to"):
            record[column] = body.get(name)
    return record


def _refuse(problems: list[Problem]) -> Invalid:
    errors = [{**p.out(), "field": field_of(p.column)} for p in problems[: rate_sheet.MAX_ERRORS]]
    return Invalid("package_price_invalid", f"{len(problems)} problem(s) in the package price; nothing was saved",
                   errors=errors)  # fmt: skip


def _contract_problems(body: dict[str, Any], draft: dict[str, Any] | None) -> list[Problem]:
    currency = (body.get("currency") or "").strip().upper() or None
    if draft is not None and currency and currency != draft["currency"]:
        why = f"the DMC's open draft '{draft['title']}' is in {draft['currency']}; its prices are in that currency"
        return [Problem("Contract", None, "Currency", "currency_mismatch", why)]
    if draft is None and currency is None:
        return [Problem("Contract", None, "Currency", "required", "Currency is required")]
    return []


async def save(
    conn: asyncpg.Connection, staff: Staff, supplier_ref: str, body: dict[str, Any], *, dry_run: bool
) -> dict[str, Any]:
    """Write the tour's package price into the DMC's open draft (call inside a transaction; see the module doc)."""
    savepoint = conn.transaction()
    await savepoint.start()
    try:
        out = await _save(conn, staff, supplier_ref, body)
    except BaseException:
        await savepoint.rollback()
        raise
    await (savepoint.rollback() if dry_run else savepoint.commit())
    return {**out, "dry_run": dry_run}


async def _save(conn: asyncpg.Connection, staff: Staff, supplier_ref: str, body: dict[str, Any]) -> dict[str, Any]:
    supplier = await _supplier(conn, supplier_ref, lock=True)
    draft = await open_draft(conn, supplier["id"])
    problems = _contract_problems(body, draft)
    rows = rate_sheet_grid.read_record(_record(body), problems, rate_sheet.RateRow, FORM_ROW)
    if not rows and not problems:  # nothing typed at all (a grid row with no price is skipped, a form is refused)
        nets = body.get("nets") or [{"pax_min": 1, "pax_max": 1}]
        first = rate_sheet_grid.band_header((nets[0]["pax_min"], nets[0].get("pax_max")))
        why = "a package needs the net per person for at least one group size"
        problems.append(Problem(rate_sheet_grid.SHEET, FORM_ROW, first, "adult_net_required", why))
    sheet = rate_sheet.Sheet({"currency": (draft or {}).get("currency")}, rows, problems, [])
    matched = await rate_sheet._match(conn, supplier["id"], sheet) if rows else []
    if problems:
        raise _refuse(problems)
    today = await policy_values.today_utc(conn)
    created = draft is None
    contract = draft or await suppliers.create_contract(
        conn, staff, supplier["id"], _new_contract(body, today), allow_pending=True
    )
    await rate_sheet_package.write(conn, staff, supplier, matched)
    service_id = matched[0]["service_id"]
    old = [r["id"] for r in await _rates(conn, contract["id"], service_id)]
    for rate_id in old:
        await rates.delete_rate(conn, staff, rate_id)
    for rate in matched:
        data = {k: v for k, v in rate.items() if k in (*rates.EDITABLE, "service_id")}
        try:
            async with conn.transaction():
                await rates.create_rate(conn, staff, contract["id"], data)
        except Invalid as exc:  # a rule of the rate service (validity inside the contract, pax band): name the cell
            problems.append(Problem(rate_sheet_grid.SHEET, FORM_ROW, rate.get("column"), exc.code, exc.message))
    if problems:
        raise _refuse(problems)
    preview = rate_sheet_package.preview(matched, package_rates.new_status(staff, supplier))
    return {
        "supplier": {k: supplier[k] for k in ("id", "code", "status")},
        "contract": {**_contract_out(await _contract(conn, contract["id"])), "created": created},
        "package": preview[0] if preview else None,
        "rates": len(matched),
        "replaced": len(old),
    }


def _new_contract(body: dict[str, Any], today: date) -> dict[str, Any]:
    return {
        "title": package_grid_export.draft_title(today),
        "valid_from": body.get("valid_from") or today,
        "valid_to": body.get("valid_to"),
        "currency": (body.get("currency") or "").strip().upper(),
    }


async def _contract(conn: asyncpg.Connection, contract_id: str) -> dict[str, Any]:
    row = await suppliers.get_contract(conn, contract_id)
    return {**row, "currency": (row["currency"] or "").strip()}
