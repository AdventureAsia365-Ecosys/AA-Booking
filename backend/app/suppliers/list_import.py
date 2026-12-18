"""Import the real DMC list (AA-1430): a count-only run, then apply the same file (tech lead 17/12 and 18/12).

``POST /booking/supplier-lists`` reads the workbook (:mod:`app.suppliers.list_sheet`: the current template only, bank
columns never read) and sorts every row:

- ``new``: no supplier matches; apply creates it ``pending`` (a second person activates it, AA-1158 R5).
- ``matched``: one supplier matches (:mod:`app.suppliers.list_match`: Supplier code, then tax code, e-mail domain, and
  cleaned name + country). The row's ``diff`` lists every field whose value differs, old -> new: ``fill`` (the stored
  value is empty), ``add`` (served countries, categories, specialties gain items) or ``replace`` (a filled value
  differs). A blank cell is never a change. ``unchanged``: matched with nothing to change or hide.
- ``possible_duplicate``: several suppliers share the key, or names are only similar (``supplier_name_match_pct``):
  the row lists its ``candidates`` and waits for the person (``match``: ``new`` or a candidate's code). Never merged on
  its own: without a decision apply skips it.
- ``conflicting``: the row repeats another, matches a hidden supplier that names no replacement, or its Replaces
  column makes a chain with another row. Apply skips it; the list shows why.
- ``invalid``: a problem in the row itself (a required field missing, a bad e-mail, phone or country, an unknown
  source, stage or replaced supplier). Skipped with the reason; the drawer downloads them as a CSV report.

Apply takes one decision per row (``decisions``): ``match`` for a possible duplicate, and ``update`` for a matched
supplier: ``all`` (every diff field), a list of fields (only those) or ``skip`` (the row is left out, Replaces too).
Without an ``update`` a matched row writes only its ``fill`` and ``add`` fields: a stored value is replaced only when
the person chose it. A hidden supplier with a replacement is matched through to it (old name -> new). The Replaces
column hides the named old suppliers and maps them to the row's supplier (:mod:`app.suppliers.hiding`), re-pointing
suppliers hidden earlier that point to a replaced one; never deleted.

The count-only run writes nothing and returns the file's sha256; apply needs it back (``expected_sha256``, 409
``supplier_list_changed``), and only ``supply.write`` (operations and admin) applies (403 ``forbidden``); a reader
with ``supply.read`` (pricing, sales, finance) may count. Apply runs in the caller's transaction as one import batch
(:mod:`app.suppliers.list_batches`: who, when, sha256, counts, one change row per supplier write with before / after),
which "Undo this batch" reverts. One refused row rolls the whole import back with its row number.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any

import asyncpg

from app import audit
from app.auth.staff import Staff
from app.errors import Conflict, Forbidden, Invalid, ServiceError
from app.suppliers import hiding, list_batches, list_match, list_sheet, service
from app.supply import rate_sheet

UNION_FIELDS = ("countries_served", "categories", "specialties")
OPTION_FIELDS = {"lead_source": "lead_source", "contact_stage": "contact_stage"}
NEVER_DIFF = ("company_name",)  # the match key: the import never renames a supplier
STATUSES = ("new", "matched", "unchanged", "possible_duplicate", "conflicting", "invalid")
HIDE_KEYS = ("hidden_at", "hidden_by", "hidden_reason", "merged_into")


@dataclass
class Context:
    options: dict[str, dict[str, str]]  # kind -> code or lower-case English label -> code
    countries: dict[str, str]  # ISO-2 or lower-case name -> ISO-2
    suppliers: list[dict[str, Any]]
    settings: list_match.Settings = field(default_factory=lambda: list_match.Settings(85, frozenset()))
    by_id: dict[str, dict[str, Any]] = field(default_factory=dict)
    index: list_match.Index = field(init=False)

    def __post_init__(self) -> None:
        self.by_id = {s["id"]: s for s in self.suppliers}
        self.index = list_match.Index(self.suppliers)


@dataclass
class Result:
    row: int
    company_name: str | None
    payload: dict[str, Any] = field(default_factory=dict)
    status: str = "new"
    supplier: dict[str, Any] | None = None
    matched_by: str | None = None
    diff: list[dict[str, Any]] = field(default_factory=list)
    candidates: list[dict[str, Any]] = field(default_factory=list)
    resolution: str | None = None  # the person's answer to a possible duplicate: "new" or a supplier code
    problems: list[str] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    replaces: list[dict[str, Any]] = field(default_factory=list)
    repoints: list[dict[str, Any]] = field(default_factory=list)  # hidden suppliers pointing to a replaced one
    writes: dict[str, Any] = field(default_factory=dict)  # apply: the fields this row writes
    action: str = "none"  # apply: create | update | skip | none

    @property
    def changes(self) -> dict[str, Any]:
        return {d["field"]: d["new"] for d in self.diff}

    def out(self) -> dict[str, Any]:
        return {
            "row": self.row,
            "status": self.status,
            "company_name": self.company_name,
            "country_code": self.payload.get("country_code"),
            "supplier_code": self.supplier["code"] if self.supplier else None,
            "matched_by": self.matched_by,
            "changes": sorted(self.changes),
            "diff": self.diff,
            "candidates": self.candidates,
            "resolution": self.resolution,
            "problems": self.problems + self.conflicts,
            "notes": self.notes,
            "replaces": [s["code"] for s in self.replaces],
            "action": self.action,
            "written": sorted(self.writes),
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
    return Context(options, countries, [service._row(r) for r in rows], await list_match.settings(conn))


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


def _follow(ctx: Context, supplier: dict[str, Any], result: Result | None) -> dict[str, Any] | None:
    if supplier["hidden_at"] is None:
        return supplier
    target = ctx.by_id.get(supplier["merged_into"] or "")
    if result is not None:
        if target is None:
            result.conflicts.append(f"matches the hidden supplier {supplier['code']}, which names no replacement")
        else:
            result.notes.append(f"{supplier['code']} {supplier['company_name']} is replaced by {target['code']}")
    return target


def _candidates(ctx: Context, result: Result, found: list[tuple[dict[str, Any], int]], by: str) -> None:
    seen: set[str] = set()
    for supplier, score in found:
        target = _follow(ctx, supplier, None)
        if target is None or target["id"] in seen:
            continue
        seen.add(target["id"])
        result.candidates.append(
            {"code": target["code"], "company_name": target["company_name"],
             "country_code": target["country_code"], "similarity": score, "by": by}
        )  # fmt: skip


def _by_code(ctx: Context, code: str, result: Result) -> dict[str, Any] | None:
    found = [s for s in ctx.suppliers if s["code"] == code]
    if not found:
        result.problems.append(f"Supplier code {code} does not exist")
        return None
    result.matched_by = "code"
    return _follow(ctx, found[0], result)


def _match(ctx: Context, values: dict[str, Any], result: Result) -> dict[str, Any] | None:
    code = str(values.get("code") or "").strip().upper()
    if code:
        return _by_code(ctx, code, result)
    by, hits = list_match.exact(ctx.index, result.payload, ctx.settings)
    if len(hits) == 1:
        result.matched_by = by
        return _follow(ctx, hits[0], result)
    if hits:
        scored = [(s, list_match.score(ctx.index, result.payload, s)) for s in hits]
        _candidates(ctx, result, scored, by or "name")
    else:
        _candidates(ctx, result, list_match.near(ctx.index, result.payload, ctx.settings), "similar_name")
    if len(result.candidates) == 1 and by is not None:  # several hits that all lead to one supplier
        only = result.candidates[0]["code"]
        result.matched_by, result.candidates = by, []
        return next(s for s in ctx.suppliers if s["code"] == only)
    return None


def _resolve(ctx: Context, result: Result, decision: dict[str, Any]) -> None:
    """The person's answer to a possible duplicate: create a new supplier or link the row to one candidate."""
    match = decision.get("match")
    if not result.candidates or not match:
        return
    if match == "new":
        result.resolution = "new"
        return
    codes = {c["code"] for c in result.candidates}
    if str(match).upper() not in codes:
        raise Invalid("supplier_list_bad_decision", f"row {result.row}: {match} is not one of its possible duplicates")
    result.resolution = str(match).upper()
    result.matched_by = "linked"
    result.supplier = next(s for s in ctx.suppliers if s["code"] == result.resolution)


def _same(stored: Any, given: Any) -> bool:
    return _key(stored).rstrip("/") == _key(given).rstrip("/")


def _diff(supplier: dict[str, Any], payload: dict[str, Any], result: Result) -> None:
    """Every field whose value differs, old -> new. A blank cell is never a change (it never clears a value)."""
    for column, value in payload.items():
        stored = supplier.get(column)
        if column in UNION_FIELDS:
            extra = [v for v in value or [] if v not in (stored or [])]
            if extra:
                result.diff.append({"field": column, "old": stored or [], "new": [*(stored or []), *extra],
                                    "kind": "add"})  # fmt: skip
        elif column in NEVER_DIFF or value in (None, "", []):
            continue
        elif stored in (None, "", [], {}):
            result.diff.append({"field": column, "old": stored, "new": value, "kind": "fill"})
        elif not _same(stored, value):
            result.diff.append({"field": column, "old": stored, "new": value, "kind": "replace"})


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
        else f"{list_match.clean_name(result.company_name)}|{result.payload.get('country_code')}"
    )
    if key in seen and not result.problems:
        result.conflicts.append(f"the same supplier as row {seen[key]}")
    seen.setdefault(key, result.row)
    if result.problems:
        return "invalid"
    if result.conflicts:
        return "conflicting"
    if result.candidates and result.resolution is None:
        return "possible_duplicate"
    if result.supplier is None:
        return "new"
    return "matched" if result.diff or result.replaces else "unchanged"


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


def _sort_row(ctx: Context, row: list_sheet.Row, decision: dict[str, Any], seen: dict[str, int]) -> Result:
    result = Result(row.number, row.values.get("company_name"), problems=list(row.problems))
    if row.bank_ignored:
        result.notes.append(list_sheet.BANK_NOTE)
    result.payload = _payload(ctx, row.values, result)
    if not result.problems:
        result.supplier = _match(ctx, row.values, result)
        _resolve(ctx, result, decision)
        if result.supplier:
            _diff(result.supplier, result.payload, result)
        _replaces(ctx, row.values.get("replaces") or [], result)
    result.status = _status(result, seen)
    return result


def classify(ctx: Context, sheet: list_sheet.Sheet, decisions: dict[int, dict[str, Any]] | None = None) -> list[Result]:
    decisions = decisions or {}
    unknown = sorted(set(decisions) - {r.number for r in sheet.rows})
    if unknown:
        raise Invalid("supplier_list_bad_decision", f"no supplier row {', '.join(map(str, unknown))} in the file")
    seen: dict[str, int] = {}
    results = [_sort_row(ctx, row, decisions.get(row.number, {}), seen) for row in sheet.rows]
    _across_rows(ctx, results)
    return results


def _chosen(result: Result, update: Any) -> dict[str, Any]:
    changes = result.changes
    if update == "all":
        return changes
    if isinstance(update, list):
        unknown = sorted(set(update) - set(changes))
        if unknown:
            raise Invalid("supplier_list_bad_decision", f"row {result.row}: {', '.join(unknown)} is not a change")
        return {f: changes[f] for f in update}
    kept = {d["field"]: d["new"] for d in result.diff if d["kind"] != "replace"}
    held = sorted(set(changes) - set(kept))
    if held:
        result.notes.append(f"not updated (choose them to replace the stored value): {', '.join(held)}")
    return kept


def plan(results: list[Result], decisions: dict[int, dict[str, Any]]) -> None:
    """What apply writes per row: a new supplier, the chosen fields of a matched one, or nothing (skip)."""
    for r in results:
        update = decisions.get(r.row, {}).get("update")
        if r.status == "new":
            r.action = "create"
        elif r.status == "matched" and update == "skip":
            r.action = "skip"
        elif r.status == "matched":
            r.writes = _chosen(r, update)
            r.action = "update" if r.writes or r.replaces else "none"


async def _hide(
    conn: asyncpg.Connection, staff: Staff, rec: list_batches.Recorder, r: Result, old: dict[str, Any], kind: str
) -> None:
    assert r.supplier is not None  # noqa: S101 — new or matched rows only
    reason = old.get("hidden_reason") if kind == "repointed" else None
    reason = reason or f"Replaced by {r.supplier['code']} (DMC list import)"
    await hiding.hide(conn, staff, old["id"], reason=reason, merged_into=r.supplier["id"])
    after = {"hidden_reason": reason, "merged_into": r.supplier["id"]}
    await rec.add(old["id"], r.row, kind, {k: old.get(k) for k in HIDE_KEYS}, after)


async def _apply_row(conn: asyncpg.Connection, staff: Staff, rec: list_batches.Recorder, r: Result) -> None:
    if r.action == "create":
        created = await service.create_supplier(conn, staff, {"categories": ["dmc"], **r.payload})
        r.supplier = {"id": created["id"], "code": created["code"]}
        await rec.add(created["id"], r.row, "created", None, {"code": created["code"], **r.payload})
    elif r.writes:
        current = r.supplier
        assert current is not None  # noqa: S101 — matched rows only
        updated = await service.update_supplier(conn, staff, current["id"], r.writes)
        if updated["changed"]:
            before = {f: current.get(f) for f in updated["changed"]}
            await rec.add(current["id"], r.row, "updated", before, {f: updated[f] for f in updated["changed"]})
    for hidden in r.repoints:  # first: a supplier others point to is not hidden (no chains)
        await _hide(conn, staff, rec, r, hidden, "repointed")
    for old in r.replaces:
        await _hide(conn, staff, rec, r, old, "hidden")


async def apply(conn: asyncpg.Connection, staff: Staff, results: list[Result], rec: list_batches.Recorder) -> None:
    for result in results:
        if result.action not in ("create", "update"):
            continue
        try:
            await _apply_row(conn, staff, rec, result)
        except ServiceError as exc:
            exc.message = f"row {result.row}: {exc.message}"
            raise


def _counts(sheet: list_sheet.Sheet, results: list[Result]) -> dict[str, int]:
    counts = {status: sum(1 for r in results if r.status == status) for status in STATUSES}
    counts.update(
        rows=len(results),
        skipped=sheet.skipped,
        to_hide=sum(len(r.replaces) for r in results if r.status in ("new", "matched")),
        bank_ignored=sum(1 for r in sheet.rows if r.bank_ignored),
    )
    return counts


def _applied(results: list[Result]) -> dict[str, int]:
    acting = [r for r in results if r.action in ("create", "update")]
    return {
        "created": sum(1 for r in acting if r.action == "create"),
        "updated": sum(1 for r in acting if r.writes),
        "hidden": sum(len(r.replaces) for r in acting),
        "repointed": sum(len(r.repoints) for r in acting),
        "skipped_by_choice": sum(1 for r in results if r.action == "skip"),
    }


def decisions_by_row(raw: list[dict[str, Any]] | None) -> dict[int, dict[str, Any]]:
    out: dict[int, dict[str, Any]] = {}
    for d in raw or []:
        if d["row"] in out:
            raise Invalid("supplier_list_bad_decision", f"row {d['row']} has two decisions")
        out[d["row"]] = d
    return out


async def run(
    conn: asyncpg.Connection,
    staff: Staff,
    data: bytes,
    *,
    dry_run: bool,
    expected_sha256: str | None = None,
    filename: str | None = None,
    decisions: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """The count-only run (``dry_run``) or the apply of the same file; returns the counts and every row's result."""
    if not dry_run and not staff.can("supply.write"):
        raise Forbidden("forbidden", "applying a DMC list needs supply.write (operations and admin staff)")
    sha256 = hashlib.sha256(data).hexdigest()
    if not dry_run and expected_sha256 != sha256:
        raise Conflict("supplier_list_changed", "run the count-only check on this file first, then apply it")
    sheet = list_sheet.parse(data, await rate_sheet.max_rows(conn))
    if not sheet.rows:
        raise Invalid("supplier_list_empty", "the sheet has no supplier rows")
    by_row = decisions_by_row(decisions)
    results = classify(await context(conn), sheet, by_row)
    plan(results, by_row)
    counts = _counts(sheet, results)
    batch = None
    if not dry_run:
        counts["applied"] = _applied(results)  # type: ignore[assignment]
        rec = await list_batches.open_batch(conn, staff, sha256, filename, counts)
        await apply(conn, staff, results, rec)
        batch = {"id": rec.batch_id, "changes": rec.seq}
        await audit.record(
            conn,
            actor_type="staff",
            actor_ref=staff.cis_user_id,
            action="supplier_list.imported",
            entity_type="supplier_list",
            entity_id=rec.batch_id,
            after={"sha256": sha256, "filename": filename, "counts": counts, "batch_id": rec.batch_id},
            entity_label=(filename or "DMC list")[:80],
            summary=f"Imported the DMC list: {counts['applied']['created']} new, "  # type: ignore[index]
            f"{counts['applied']['updated']} updated, {counts['applied']['hidden']} old suppliers hidden",  # type: ignore[index]
        )
    return {
        "dry_run": dry_run,
        "sha256": sha256,
        "filename": filename,
        "counts": counts,
        "batch": batch,
        "ignored_headers": sheet.ignored_headers,
        "bank_headers": sheet.bank_headers,
        "template_version": list_sheet.TEMPLATE_VERSION,
        "rows": [r.out() for r in results],
    }
