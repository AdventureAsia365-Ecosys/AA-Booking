"""Import the real DMC list (AA-1430): a count-only run, then apply the same file.

``POST /booking/supplier-lists`` reads the workbook (:mod:`app.suppliers.list_sheet`) and sorts every row:

- ``new``: no supplier matches; apply creates it ``pending`` (a second person activates it, AA-1158 R5).
- ``matched``: a supplier matches (by Supplier code, else by name + country, else by a name that only one supplier
  has) and the row only adds to it: it fills empty fields and adds served countries, categories and specialties;
  or the row replaces old suppliers. ``unchanged``: matched with nothing to add.
- ``conflicting``: the row disagrees with the stored supplier on a filled field, matches several suppliers, repeats
  another row, or matches a hidden supplier that names no replacement; or its Replaces column names a supplier that
  another row of the file matches (a chain inside one file) or that another row also replaces. Apply skips it; the
  list shows why.
- ``invalid``: a problem in the row itself (no name, unknown country, source, stage or replaced supplier). Skipped.

A hidden supplier with a replacement (``merged_into``) is matched through to its replacement (old name -> new). The
Replaces column hides the named old suppliers and maps them to the row's supplier (:mod:`app.suppliers.hiding`): never
deleted. Suppliers hidden earlier that point to a replaced one are re-pointed to the row's supplier first (the hiding
rules allow no chain), and the row's notes name them. The checks across rows run in the count-only run, so apply meets
no chain it did not count. The count-only run writes nothing and returns the file's sha256; apply needs that sha256 back
(``expected_sha256``, 409 ``supplier_list_changed`` otherwise), so what is applied is what was counted. Apply runs in
the caller's transaction: one refused row (a 4xx of the supplier service) rolls the whole import back. Each supplier
write keeps its own audit row; the import adds one ``supplier_list.imported`` row with the counts.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any

import asyncpg

from app import audit
from app.auth.staff import Staff
from app.errors import Conflict, Invalid, ServiceError
from app.suppliers import hiding, list_sheet, service
from app.supply import rate_sheet

UNION_FIELDS = ("countries_served", "categories", "specialties")
OPTION_FIELDS = {"lead_source": "lead_source", "contact_stage": "contact_stage"}
STATUSES = ("new", "matched", "unchanged", "conflicting", "invalid")


@dataclass
class Context:
    options: dict[str, dict[str, str]]  # kind -> code or lower-case English label -> code
    countries: dict[str, str]  # ISO-2 or lower-case name -> ISO-2
    suppliers: list[dict[str, Any]]
    by_id: dict[str, dict[str, Any]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.by_id = {s["id"]: s for s in self.suppliers}


@dataclass
class Result:
    row: int
    company_name: str | None
    payload: dict[str, Any] = field(default_factory=dict)
    status: str = "new"
    supplier: dict[str, Any] | None = None
    changes: dict[str, Any] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    replaces: list[dict[str, Any]] = field(default_factory=list)
    repoints: list[dict[str, Any]] = field(default_factory=list)  # hidden suppliers pointing to a replaced one

    def out(self) -> dict[str, Any]:
        return {
            "row": self.row,
            "status": self.status,
            "company_name": self.company_name,
            "country_code": self.payload.get("country_code"),
            "supplier_code": self.supplier["code"] if self.supplier else None,
            "changes": sorted(self.changes),
            "problems": self.problems + self.conflicts,
            "notes": self.notes,
            "replaces": [s["code"] for s in self.replaces],
        }


def _key(text: Any) -> str:
    return " ".join(str(text or "").split()).lower()


async def context(conn: asyncpg.Connection) -> Context:
    options: dict[str, dict[str, str]] = {kind: {} for kind in OPTION_FIELDS.values()}
    for r in await conn.fetch(
        "SELECT kind, code, label_en FROM booking.supplier_profile_option WHERE active AND kind = ANY($1::text[])",
        list(options),
    ):
        options[r["kind"]].update({r["code"]: r["code"], _key(r["label_en"]): r["code"]})
    countries: dict[str, str] = {}
    for r in await conn.fetch("SELECT iso2::text AS iso2, name FROM booking.countries WHERE active"):
        countries.update({r["iso2"]: r["iso2"], _key(r["name"]): r["iso2"]})
    rows = await conn.fetch(f"SELECT {service.SUPPLIER_COLUMNS} FROM {service.SUPPLIER_FROM}")  # noqa: S608 — constants
    return Context(options, countries, [service._row(r) for r in rows])


def _country(ctx: Context, value: str, result: Result, column: str) -> str | None:
    code = ctx.countries.get(value.strip().upper()) or ctx.countries.get(_key(value))
    if code is None:
        result.problems.append(f"{column}: {value} is not in the Booking country list")
    return code


def _payload(ctx: Context, values: dict[str, Any], result: Result) -> dict[str, Any]:
    skip = {"code", "country", "countries_served", "categories", "replaces", *OPTION_FIELDS}
    payload = {k: v for k, v in values.items() if k not in skip}
    if values.get("country"):
        payload["country_code"] = _country(ctx, values["country"], result, "Country")
    served = [_country(ctx, c, result, "Countries served") for c in values.get("countries_served") or []]
    if served:
        payload["countries_served"] = [c for c in served if c]
    if values.get("categories"):  # a new supplier without categories is a DMC (_apply_row)
        payload["categories"] = [c.lower() for c in values["categories"]]
    for column, kind in OPTION_FIELDS.items():
        if values.get(column):
            code = ctx.options[kind].get(values[column]) or ctx.options[kind].get(_key(values[column]))
            if code is None:
                result.problems.append(f"{column.replace('_', ' ')}: {values[column]} is not an active choice")
            payload[column] = code
    try:
        return service.normalize(payload)
    except ServiceError as exc:
        result.problems.append(exc.message)
        return payload


def _follow(ctx: Context, supplier: dict[str, Any], result: Result) -> dict[str, Any] | None:
    if supplier["hidden_at"] is None:
        return supplier
    target = ctx.by_id.get(supplier["merged_into"] or "")
    if target is None:
        result.conflicts.append(f"matches the hidden supplier {supplier['code']}, which names no replacement")
        return None
    result.notes.append(f"{supplier['code']} {supplier['company_name']} is replaced by {target['code']}")
    return target


def _match(ctx: Context, values: dict[str, Any], result: Result) -> dict[str, Any] | None:
    code = str(values.get("code") or "").strip().upper()
    if code:
        found = [s for s in ctx.suppliers if s["code"] == code]
        if not found:
            result.problems.append(f"Supplier code {code} does not exist")
            return None
        return _follow(ctx, found[0], result)
    name, country = _key(values.get("company_name")), result.payload.get("country_code")
    found = [s for s in ctx.suppliers if _key(s["company_name"]) == name]
    if country:
        found = [s for s in found if s["country_code"] in (country, None)]
    if len(found) > 1:
        result.conflicts.append(f"{len(found)} suppliers have this name: add the Supplier code or the Country")
        return None
    return _follow(ctx, found[0], result) if found else None


def _same(stored: Any, given: Any) -> bool:
    return _key(stored).rstrip("/") == _key(given).rstrip("/")


def _diff(supplier: dict[str, Any], payload: dict[str, Any], result: Result) -> None:
    for column, value in payload.items():
        stored = supplier.get(column)
        if column in UNION_FIELDS:
            extra = [v for v in value or [] if v not in (stored or [])]
            if extra:
                result.changes[column] = [*(stored or []), *extra]
        elif column == "company_name" or value in (None, ""):
            continue
        elif stored in (None, "", [], {}):
            result.changes[column] = value
        elif not _same(stored, value):
            result.conflicts.append(f"{column.replace('_', ' ')} differs from the stored value")


def _replaces(ctx: Context, refs: list[str], result: Result) -> None:
    target_id = result.supplier["id"] if result.supplier else None
    for ref in refs:
        found = [s for s in ctx.suppliers if s["code"] == ref.strip().upper() or _key(s["company_name"]) == _key(ref)]
        if len(found) != 1:
            result.problems.append(f"Replaces: {ref} names {len(found)} suppliers (use its code)")
        elif found[0]["id"] == target_id:
            result.problems.append(f"Replaces: {ref} is the row's own supplier")
        elif found[0]["hidden_at"] is not None and found[0]["merged_into"] not in (None, target_id):
            result.conflicts.append(f"Replaces: {found[0]['code']} is already mapped to another supplier")
        elif found[0] in result.replaces:
            continue
        elif not (found[0]["hidden_at"] is not None and target_id and found[0]["merged_into"] == target_id):
            result.replaces.append(found[0])


def _status(result: Result, seen: dict[str, int]) -> str:
    key = (
        result.supplier["id"]
        if result.supplier
        else f"{_key(result.company_name)}|{result.payload.get('country_code')}"
    )
    if key in seen and not result.problems:
        result.conflicts.append(f"the same supplier as row {seen[key]}")
    seen.setdefault(key, result.row)
    if result.problems:
        return "invalid"
    if result.conflicts:
        return "conflicting"
    if result.supplier is None:
        return "new"
    return "matched" if result.changes or result.replaces else "unchanged"


def _claims(results: list[Result]) -> dict[str, list[int]]:
    claims: dict[str, list[int]] = {}
    for r in results:
        if r.status in ("new", "matched"):
            for old in r.replaces:
                claims.setdefault(old["id"], []).append(r.row)
    return claims


def _pointing(ctx: Context) -> dict[str, list[dict[str, Any]]]:
    pointing: dict[str, list[dict[str, Any]]] = {}
    for s in ctx.suppliers:
        if s["hidden_at"] is not None and s["merged_into"]:
            pointing.setdefault(s["merged_into"], []).append(s)
    return pointing


def _replace_conflicts(result: Result, targets: dict[str, int], claims: dict[str, list[int]]) -> None:
    for old in result.replaces:
        if old["id"] in targets:
            result.conflicts.append(f"Replaces: {old['code']} is the supplier of row {targets[old['id']]}")
        others = ", ".join(str(n) for n in claims[old["id"]] if n != result.row)
        if others:
            result.conflicts.append(f"Replaces: {old['code']} is also replaced by row {others}")


def _across_rows(ctx: Context, results: list[Result]) -> None:
    """The Replaces checks between rows and with the stored merge links, so apply meets no chain the count missed.

    A replaced supplier that another row matches (a chain inside the file) or that two rows replace makes the replacing
    rows conflicting. Hidden suppliers that already point to a replaced one are re-pointed to the row's supplier.
    """
    targets = {r.supplier["id"]: r.row for r in results if r.supplier and r.status != "invalid"}
    claims, pointing = _claims(results), _pointing(ctx)
    for r in (r for r in results if r.status in ("new", "matched")):
        _replace_conflicts(r, targets, claims)
        if r.conflicts:
            r.status = "conflicting"
            continue
        for old in r.replaces:
            for hidden in pointing.get(old["id"], []):
                r.repoints.append(hidden)
                r.notes.append(f"{hidden['code']} pointed to {old['code']}: it will point to the row's supplier")


def classify(ctx: Context, sheet: list_sheet.Sheet) -> list[Result]:
    results: list[Result] = []
    seen: dict[str, int] = {}
    for row in sheet.rows:
        result = Result(row.number, row.values.get("company_name"), problems=list(row.problems))
        result.payload = _payload(ctx, row.values, result)
        if not result.problems:
            result.supplier = _match(ctx, row.values, result)
            if result.supplier:
                _diff(result.supplier, result.payload, result)
            _replaces(ctx, row.values.get("replaces") or [], result)
        result.status = _status(result, seen)
        results.append(result)
    _across_rows(ctx, results)
    return results


async def _apply_row(conn: asyncpg.Connection, staff: Staff, result: Result) -> None:
    if result.status == "new":
        created = await service.create_supplier(conn, staff, {"categories": ["dmc"], **result.payload})
        result.supplier = {"id": created["id"], "code": created["code"]}
    elif result.changes:
        await service.update_supplier(conn, staff, result.supplier["id"], result.changes)  # type: ignore[index]
    assert result.supplier is not None  # noqa: S101 — new or matched rows only
    for hidden in result.repoints:  # first: a supplier others point to is not hidden (no chains)
        reason = hidden.get("hidden_reason") or f"Replaced by {result.supplier['code']} (DMC list import)"
        await hiding.hide(conn, staff, hidden["id"], reason=reason, merged_into=result.supplier["id"])
    for old in result.replaces:
        reason = f"Replaced by {result.supplier['code']} (DMC list import)"
        await hiding.hide(conn, staff, old["id"], reason=reason, merged_into=result.supplier["id"])


async def apply(conn: asyncpg.Connection, staff: Staff, results: list[Result]) -> None:
    for result in results:
        if result.status not in ("new", "matched"):
            continue
        try:
            await _apply_row(conn, staff, result)
        except ServiceError as exc:
            exc.message = f"row {result.row}: {exc.message}"
            raise


def _counts(sheet: list_sheet.Sheet, results: list[Result]) -> dict[str, int]:
    counts = {status: sum(1 for r in results if r.status == status) for status in STATUSES}
    counts.update(rows=len(results), skipped=sheet.skipped, to_hide=sum(len(r.replaces) for r in results
                  if r.status in ("new", "matched")))  # fmt: skip
    return counts


async def run(
    conn: asyncpg.Connection,
    staff: Staff,
    data: bytes,
    *,
    dry_run: bool,
    expected_sha256: str | None = None,
    filename: str | None = None,
) -> dict[str, Any]:
    """The count-only run (``dry_run``) or the apply of the same file; returns the counts and every row's result."""
    sha256 = hashlib.sha256(data).hexdigest()
    if not dry_run and expected_sha256 != sha256:
        raise Conflict("supplier_list_changed", "run the count-only check on this file first, then apply it")
    sheet = list_sheet.parse(data, await rate_sheet.max_rows(conn))
    if not sheet.rows:
        raise Invalid("supplier_list_empty", "the sheet has no supplier rows")
    results = classify(await context(conn), sheet)
    counts = _counts(sheet, results)
    if not dry_run:
        await apply(conn, staff, results)
        await audit.record(
            conn,
            actor_type="staff",
            actor_ref=staff.cis_user_id,
            action="supplier_list.imported",
            entity_type="supplier_list",
            entity_id=None,
            after={"sha256": sha256, "filename": filename, "counts": counts},
            entity_label=(filename or "DMC list")[:80],
            summary=f"Imported the DMC list: {counts['new']} new, {counts['matched']} matched, "
            f"{counts['to_hide']} old suppliers hidden",
        )
    return {
        "dry_run": dry_run,
        "sha256": sha256,
        "filename": filename,
        "counts": counts,
        "ignored_headers": sheet.ignored_headers,
        "rows": [r.out() for r in results],
    }
