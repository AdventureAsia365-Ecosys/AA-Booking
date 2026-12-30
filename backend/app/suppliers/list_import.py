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
  its own: without a decision apply skips it. ``create_blocked`` says why ``new`` cannot be chosen (AA-1489: no
  category, or a supplier, hidden ones included, already has the same name and country); chosen anyway, the row is
  invalid in the count and in the load alike, and the other rows still load.
  A Supplier code of another company (AA-1489: codes were renumbered by bk-115) waits the same way, with the suppliers
  the row's own keys find and the one the code names: a clearly different name (under ``supplier_name_match_pct``), or
  another country while a supplier in the row's country has the name (:func:`app.suppliers.list_match.same_company`).
- ``conflicting``: the row repeats another, matches a hidden supplier that names no replacement, or its Replaces
  column makes a chain with another row. Apply skips it; the list shows why.
- ``invalid``: a problem in the row itself (a required field missing, a bad e-mail, phone or country, an unknown
  source, stage or replaced supplier, a website with no address, a cell too long, a new supplier without a category).
  Every problem of the row is listed. Skipped with the reason; the drawer downloads them as a CSV report.

Apply takes one decision per row (``decisions``): ``match`` for a possible duplicate, and ``update`` for a matched
supplier: ``all`` (every diff field), a list of fields (only those) or ``skip`` (the row is left out, Replaces too).
Without an ``update`` a matched row writes only its ``fill`` and ``add`` fields: a stored value is replaced only when
the person chose it. A hidden supplier with a replacement is matched through to it (old name -> new). The Replaces
column hides the named old suppliers and maps them to the row's supplier (:mod:`app.suppliers.hiding`), re-pointing
suppliers hidden earlier that point to a replaced one; never deleted. It takes exact company names, and codes only when
the file's code series is the database's (AA-1489): an older code can be another company's today.

The count-only run writes nothing and returns the file's sha256; apply needs it back (``expected_sha256``, 409
``supplier_list_changed``), and only ``supply.write`` (operations and admin) applies (403 ``forbidden``); a reader
with ``supply.read`` (pricing, sales, finance) may count. Apply runs in the caller's transaction as one import batch
(:mod:`app.suppliers.list_batches`: who, when, sha256, counts, one change row per supplier write with before / after),
which "Undo this batch" reverts. One refused row rolls the whole import back with its row number (a value only the
database refuses too: 422 ``supplier_list_row_refused``, the rule named, never the value).

Place, the payment columns and a website remark become labelled lines of the supplier's notes (``note_lines``;
:mod:`app.suppliers.list_cells`): the profile takes no payment terms since AA-1362, and the list names no contract.

Consent (review 18/12): the drawer sends one decision per row with what it showed (``expect``: the bucket, the diff
fields with their kind, the ids of the suppliers to hide or re-point: a code can change company) and the explicit
field list. Apply re-sorts the file on suppliers locked ``FOR UPDATE`` and refuses (409
``supplier_list_changed_since_count``: count again) a row whose bucket, diff or hides differ from what was shown. A
hidden supplier without a replacement that a row matches exactly is offered as a candidate: linking the row shows it
again (one ``hidden`` change row, undone like the others).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any

import asyncpg

from app import audit
from app.auth.staff import Staff
from app.errors import Conflict, Forbidden, Invalid, ServiceError
from app.suppliers import code_series, hiding, list_batches, list_cells, list_match, list_sheet, service
from app.supply import rate_sheet

UNION_FIELDS = ("countries_served", "categories", "specialties")
OPTION_FIELDS = {"lead_source": "lead_source", "contact_stage": "contact_stage"}
TERMS_FIELDS = {"terms_basis": "terms_basis", "terms_method": "terms_method"}
LINE_FIELDS = ("place", "deposit", "balance", "terms_note", "website_remark")  # kept as lines of the notes
NO_CATEGORY = "Categories is blank: a new supplier needs at least one category"
OLD_REPLACES = (  # one fixed text: the drawer shows it in Vietnamese too
    "Replaces: a supplier code from an older template can be another company today. Write the company name, or use a"
    " new blank template with the code the supplier has now"
)
NEVER_DIFF = ("company_name", "internal_notes")  # the import never renames a supplier; notes: _merge_notes
STATUSES = ("new", "matched", "unchanged", "possible_duplicate", "conflicting", "invalid")
HIDE_KEYS = ("hidden_at", "hidden_by", "hidden_reason", "merged_into")


def _name_key(name: Any, country: str | None) -> tuple[str, str | None]:
    return str(name or "").strip().lower(), country


@dataclass
class Context:
    options: dict[str, dict[str, str]]  # kind -> code or lower-case English label -> code
    countries: dict[str, str]  # ISO-2 or lower-case name -> ISO-2
    suppliers: list[dict[str, Any]]
    settings: list_match.Settings = field(default_factory=lambda: list_match.Settings(85, frozenset()))
    by_id: dict[str, dict[str, Any]] = field(default_factory=dict)
    labels: dict[str, dict[str, str]] = field(default_factory=dict)  # kind -> code -> English label
    include_test: bool = False  # AA-1489: else a row meets a test supplier only by its code
    code_series: str = code_series.FIRST  # AA-1489: the numbering of the database's supplier codes
    index: list_match.Index = field(init=False)
    taken: dict[tuple[str, str | None], str] = field(init=False)  # the suppliers_name_country_uq key -> code

    def __post_init__(self) -> None:
        self.taken = {_name_key(s["company_name"], s["country_code"]): s["code"] for s in self.suppliers}
        self.by_id = {s["id"]: s for s in self.suppliers}
        self.index = list_match.Index(
            [s for s in self.suppliers if self.include_test or not code_series.is_test(s["code"])]
        )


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
    note_lines: list[str] = field(default_factory=list)  # what the row states that is kept in the supplier's notes
    create_blocked: str | None = None  # a possible duplicate: why "new" is refused
    unhide: bool = False  # linked to a hidden supplier without a replacement: apply shows it again

    @property
    def bucket(self) -> str:
        """The status as counted before any decision (a resolved possible duplicate stays one)."""
        refused = (
            self.resolution == "new" and self.create_blocked is not None and self.problems == [self.create_blocked]
        )
        resolvable = refused or self.status in ("new", "matched", "unchanged", "possible_duplicate")
        return "possible_duplicate" if self.candidates and resolvable else self.status

    def shown(self) -> dict[str, Any]:
        """What the confirmation dialog shows for the row (compared with the decision's ``expect`` at apply). The
        suppliers to hide are named by id: a code can name another company after a renumbering (AA-1489)."""
        diff = sorted(f"{d['field']}:{d['kind']}" for d in self.diff) if self.bucket == "matched" else []
        return {
            "bucket": self.bucket,
            "diff": diff,
            "hides": self.hide_ids,
        }

    @property
    def hide_ids(self) -> list[str]:
        return sorted(s["id"] for s in [*self.replaces, *self.repoints])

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
            "note_lines": self.note_lines,
            "create_blocked": self.create_blocked,
            "replaces": [s["code"] for s in self.replaces],
            "repoints": [s["code"] for s in self.repoints],
            "names": {s["code"]: s["company_name"] for s in [*self.replaces, *self.repoints]},
            "hide_ids": self.hide_ids,
            "bucket": self.bucket,
            "unhide": self.unhide,
            "action": self.action,
            "written": sorted(self.writes),
        }


def _key(text: Any) -> str:
    return " ".join(str(text or "").split()).lower()


async def context(conn: asyncpg.Connection, *, lock: bool = False, include_test: bool = False) -> Context:
    """The choices, countries and suppliers; ``lock`` (apply): every supplier row is locked ``FOR UPDATE`` in id order,
    so the values compared, the diff and every change row's ``before`` come from rows nobody else can change."""
    options: dict[str, dict[str, str]] = {kind: {} for kind in (*OPTION_FIELDS.values(), *TERMS_FIELDS.values())}
    labels: dict[str, dict[str, str]] = {kind: {} for kind in options}
    for r in await conn.fetch(
        "SELECT kind, code, label_en FROM booking.supplier_profile_option WHERE active AND kind = ANY($1::text[])",
        list(options),
    ):
        options[r["kind"]].update({r["code"]: r["code"], _key(r["label_en"]): r["code"]})
        labels[r["kind"]][r["code"]] = r["label_en"]
    countries: dict[str, str] = {}
    for r in await conn.fetch("SELECT iso2::text AS iso2, name FROM booking.countries WHERE active"):
        countries.update({r["iso2"]: r["iso2"], _key(r["name"]): r["iso2"]})
    sql = f"SELECT {service.SUPPLIER_COLUMNS} FROM {service.SUPPLIER_FROM} ORDER BY s.id"  # noqa: S608 — constants
    rows = await conn.fetch(sql + (" FOR UPDATE OF s" if lock else ""))
    stored, cfg = [service._row(r) for r in rows], await list_match.settings(conn)
    numbering = await code_series.series(conn)  # after the codes: a renumbering in between refuses, never mixes
    return Context(options, countries, stored, cfg, labels=labels, include_test=include_test, code_series=numbering)


def _country(ctx: Context, value: str, result: Result, column: str) -> str | None:
    code = ctx.countries.get(value.strip().upper()) or ctx.countries.get(_key(value))
    if code is None:
        result.problems.append(f"{column}: {value} is not in the Booking country list")
    return code


def _option(ctx: Context, values: dict[str, Any], column: str, kind: str, result: Result) -> str | None:
    """The code of an administrator choice named by its code or English label; an unknown one is a row problem."""
    given = values.get(column)
    if not given:
        return None
    known = ctx.options.get(kind, {})
    code = known.get(given) or known.get(_key(given))
    if code is None:
        label = list_sheet.LABELS[column]
        result.problems.append(f"{label}: {given} is not an active choice (Suppliers > Profile choices)")
    return code


def _note_lines(ctx: Context, values: dict[str, Any], result: Result) -> list[str]:
    """Place, the payment columns and the website remark, one labelled line each (:mod:`app.suppliers.list_cells`)."""
    terms = [f"{name} {values[name]}" for name in ("deposit", "balance") if values.get(name)]
    for column, word in (("terms_basis", "basis"), ("terms_method", "method")):
        code = _option(ctx, values, column, TERMS_FIELDS[column], result)
        if code:
            terms.append(f"{word} {ctx.labels.get(column, {}).get(code, code)}")
    if values.get("terms_note"):
        terms.append(f"note {values['terms_note']}")
    lines = [
        (list_cells.PLACE_LINE, values.get("place")),
        (list_cells.TERMS_LINE, "; ".join(terms)),
        (list_cells.WEBSITE_LINE, values.get("website_remark")),
    ]
    return [f"{label}{text}" for label, text in lines if text]


def _payload(ctx: Context, values: dict[str, Any], result: Result) -> dict[str, Any]:
    skip = {
        "code",
        "country",
        "countries_served",
        "categories",
        "replaces",
        *OPTION_FIELDS,
        *TERMS_FIELDS,
        *LINE_FIELDS,
    }
    payload = {k: v for k, v in values.items() if k not in skip}
    if values.get("country"):
        payload["country_code"] = _country(ctx, values["country"], result, "Country")
    served = [_country(ctx, c, result, "Countries served") for c in values.get("countries_served") or []]
    if served:
        payload["countries_served"] = [c for c in served if c]
    if values.get("categories"):  # blank: never defaulted (_blocked)
        payload["categories"] = [c.lower() for c in values["categories"]]
    for column, kind in OPTION_FIELDS.items():
        if values.get(column):
            payload[column] = _option(ctx, values, column, kind, result)
    result.note_lines = _note_lines(ctx, values, result)
    out: dict[str, Any] = {}
    for key, value in payload.items():  # one field at a time: every problem of the row is reported
        try:
            out.update(service.normalize({key: value}))
        except ServiceError as exc:
            result.problems.append(exc.message)
            out[key] = value
    return out


def _blocked(ctx: Context, payload: dict[str, Any]) -> str | None:
    """Why the row cannot become a new supplier, or None."""
    if not payload.get("categories"):
        return NO_CATEGORY
    same = ctx.taken.get(_name_key(payload.get("company_name"), payload.get("country_code")))
    if same:
        return f"{same} already has this name in this country: link the row to it, it cannot be created a second time"
    return None


def _check_new(ctx: Context, values: dict[str, Any], result: Result) -> None:
    """A row that becomes a new supplier has a category and a free name; a possible duplicate says it beforehand. A row
    with a Supplier code can become one only when the code names a hidden supplier (then a candidate)."""
    if result.supplier is not None or (values.get("code") and not result.candidates):
        return
    if result.problems:  # not matched: a row that names no known supplier still says its category is missing
        asked = not values.get("code") and not values.get("categories")  # a code names its supplier
        if asked and not list_match.exact(ctx.index, result.payload, ctx.settings)[1]:
            result.problems.append(NO_CATEGORY)
        return
    reason = _blocked(ctx, result.payload)
    if result.candidates:
        result.create_blocked = reason
    if reason and (not result.candidates or result.resolution == "new"):
        result.problems.append(reason)


def _merge_notes(result: Result) -> None:
    """The row's labelled lines join its Notes cell and the supplier's stored notes (nothing stored is lost unless the
    person chooses the replacement)."""
    stored = result.supplier.get("internal_notes") if result.supplier else None
    text, kind = list_cells.merge_notes(stored, result.payload.get("internal_notes"), result.note_lines)
    limit = list_cells.MAX_LENGTH["internal_notes"]
    if kind is None:
        result.payload.pop("internal_notes", None)
        return
    if text and len(text) > limit:
        result.problems.append(f"Notes: at most {limit} characters with the lines added from the list")
    result.payload["internal_notes"] = text
    if result.supplier:
        result.diff.append({"field": "internal_notes", "old": stored, "new": text, "kind": kind})


def _candidate(supplier: dict[str, Any], score: int, by: str) -> dict[str, Any]:
    return {"code": supplier["code"], "company_name": supplier["company_name"],
            "country_code": supplier["country_code"], "similarity": score, "by": by,
            "hidden": supplier["hidden_at"] is not None}  # fmt: skip


def _follow(ctx: Context, supplier: dict[str, Any], result: Result | None, by: str = "code") -> dict[str, Any] | None:
    """A hidden supplier leads to its replacement; one without a replacement becomes a candidate to show again."""
    if supplier["hidden_at"] is None:
        return supplier
    target = ctx.by_id.get(supplier["merged_into"] or "")
    if result is not None and target is None:
        result.candidates.append(_candidate(supplier, 100, by))
        result.notes.append(
            f"matches the hidden supplier {supplier['code']}: link the row to show it again, or create a new supplier"
        )
    elif result is not None:
        result.notes.append(f"{supplier['code']} {supplier['company_name']} is replaced by {target['code']}")
    return target


def _candidates(ctx: Context, result: Result, found: list[tuple[dict[str, Any], int]], by: str) -> None:
    seen: set[str] = set()
    for supplier, score in found:
        target = _follow(ctx, supplier, None) or (supplier if supplier["merged_into"] is None else None)
        if target is None or target["id"] in seen:
            continue
        seen.add(target["id"])
        result.candidates.append(_candidate(target, score, by))


def _by_code(ctx: Context, code: str, result: Result) -> dict[str, Any] | None:
    found = [s for s in ctx.suppliers if s["code"] == code]
    if not found:
        result.problems.append(f"Supplier code {code} does not exist")
        return None
    if _names_another(ctx, found[0], result):
        return None
    result.matched_by = "code"
    return _follow(ctx, found[0], result)


def _names_another(ctx: Context, named: dict[str, Any], result: Result) -> bool:
    """AA-1489: the row's company is not the one its code names (a code from before bk-115, a typing slip). The row
    waits for the person: the suppliers its own keys and name find, then the one of the code (a hidden one without a
    replacement is offered to show again)."""
    target = _follow(ctx, named, None) or named
    name, country = result.company_name, result.payload.get("country_code")
    known = ctx.index.suppliers
    if any(list_match.same_company(name, country, s, known, ctx.settings) for s in (named, target)):
        return False
    result.notes.append(
        f"Supplier code {named['code']} is {list_match.label(named['company_name'], named['country_code'])}, not "
        f"{list_match.label(name, country)}: link the row to the right supplier, or create a new one"
    )
    _, hits = list_match.exact(ctx.index, result.payload, ctx.settings)
    found = [(s, list_match.score(ctx.index, result.payload, s)) for s in hits]
    shown = {s["id"] for s in hits}
    found += [(s, pct) for s, pct in list_match.near(ctx.index, result.payload, ctx.settings) if s["id"] not in shown]
    shown = {s["id"] for s, _ in found}
    if target["id"] not in shown:
        own = list_match.similarity(
            list_match.clean_name(result.company_name), list_match.clean_name(target["company_name"])
        )
        found.append((target, own))
    _candidates(ctx, result, found, "similar_name")
    return True


def _match(ctx: Context, values: dict[str, Any], result: Result) -> dict[str, Any] | None:
    code = str(values.get("code") or "").strip().upper()
    if code:
        return _by_code(ctx, code, result)
    by, hits = list_match.exact(ctx.index, result.payload, ctx.settings)
    if len(hits) == 1:
        result.matched_by = by
        return _follow(ctx, hits[0], result, by or "name")
    if hits:
        scored = [(s, list_match.score(ctx.index, result.payload, s)) for s in hits]
        _candidates(ctx, result, scored, by or "name")
    else:
        _candidates(ctx, result, list_match.near(ctx.index, result.payload, ctx.settings), "similar_name")
    if len(result.candidates) == 1 and by is not None and not result.candidates[0]["hidden"]:  # all lead to one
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
    result.unhide = result.supplier["hidden_at"] is not None


def _same(stored: Any, given: Any) -> bool:
    return _key(stored).rstrip("/") == _key(given).rstrip("/")


def _country_kept(ctx: Context, supplier: dict[str, Any], country: str) -> str | None:
    """Why the supplier's stored country cannot become ``country`` (the load would refuse it), or None."""
    stored = supplier["country_code"]
    other = ctx.taken.get(_name_key(supplier["company_name"], country))
    if other and other != supplier["code"]:
        return f"Country: stays {stored or 'empty'}, {other} has the same name in {country}"
    if supplier.get("destination_id") and stored:
        return f"Country: stays {stored}, the supplier's place is there (change its place first)"
    return None


def _diff(ctx: Context, supplier: dict[str, Any], payload: dict[str, Any], result: Result) -> None:
    """Every field whose value differs, old -> new. A blank cell is never a change (it never clears a value)."""
    for column, value in payload.items():
        stored = supplier.get(column)
        if column in UNION_FIELDS:
            extra = [v for v in value or [] if v not in (stored or [])]
            if extra:
                result.diff.append({"field": column, "old": stored or [], "new": [*(stored or []), *extra],
                                    "kind": "add"})  # fmt: skip
        elif column in NEVER_DIFF or value in (None, "", []) or _same(stored, value):
            continue
        elif column == "country_code" and (kept := _country_kept(ctx, supplier, value)):
            result.notes.append(kept)
        elif stored in (None, "", [], {}):
            result.diff.append({"field": column, "old": stored, "new": value, "kind": "fill"})
        else:
            result.diff.append({"field": column, "old": stored, "new": value, "kind": "replace"})


def _replaces(ctx: Context, refs: list[str], outdated: bool, result: Result) -> None:
    """The suppliers the row replaces; ``outdated``: the file's codes are of another series, only names are taken."""
    target_id = result.supplier["id"] if result.supplier else None
    if outdated and any(code_series.CODE_RE.fullmatch(ref.strip().upper()) for ref in refs):
        result.problems.append(OLD_REPLACES)
        return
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
    return "matched" if result.diff or result.replaces or result.unhide else "unchanged"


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


def _sort_row(
    ctx: Context, row: list_sheet.Row, decision: dict[str, Any], seen: dict[str, int], outdated: bool
) -> Result:
    result = Result(row.number, row.values.get("company_name"), problems=list(row.problems), notes=list(row.notes))
    if row.bank_ignored:
        result.notes.append(list_sheet.bank_note(row.bank_ignored))
    result.payload = _payload(ctx, row.values, result)
    if not result.problems:
        result.supplier = _match(ctx, row.values, result)
        _resolve(ctx, result, decision)
        if result.supplier:
            _diff(ctx, result.supplier, result.payload, result)
        _merge_notes(result)
        _replaces(ctx, row.values.get("replaces") or [], outdated, result)
    _check_new(ctx, row.values, result)
    result.status = _status(result, seen)
    return result


def classify(ctx: Context, sheet: list_sheet.Sheet, decisions: dict[int, dict[str, Any]] | None = None) -> list[Result]:
    decisions = decisions or {}
    unknown = sorted(set(decisions) - {r.number for r in sheet.rows})
    if unknown:
        raise Invalid("supplier_list_bad_decision", f"no supplier row {', '.join(map(str, unknown))} in the file")
    seen: dict[str, int] = {}
    outdated = sheet.code_series != ctx.code_series
    results = [_sort_row(ctx, row, decisions.get(row.number, {}), seen, outdated) for row in sheet.rows]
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


def _check_shown(results: list[Result], decisions: dict[int, dict[str, Any]]) -> None:
    """409 when a decision says what the dialog showed and the row now differs (consent drift); once one decision
    carries ``expect``, every row needs one."""
    if not any(d.get("expect") for d in decisions.values()):
        return
    for r in results:
        expect = decisions.get(r.row, {}).get("expect")
        shown = r.shown()
        counted = expect and {k: sorted(expect.get(k) or []) if k != "bucket" else expect.get(k) for k in shown}
        if counted != shown:
            raise Conflict(
                "supplier_list_changed_since_count",
                f"row {r.row} changed since the count (now {shown['bucket']}): count again and confirm",
            )


def plan(results: list[Result], decisions: dict[int, dict[str, Any]]) -> None:
    """What apply writes per row: a new supplier, the chosen fields of a matched one, or nothing (skip)."""
    _check_shown(results, decisions)
    for r in results:
        update = decisions.get(r.row, {}).get("update")
        if r.status == "new":
            r.action = "create"
        elif r.status == "matched" and update == "skip":
            r.action = "skip"
        elif r.status == "matched":
            r.writes = _chosen(r, update)
            r.action = "update" if r.writes or r.replaces or r.repoints or r.unhide else "none"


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
        created = await service.create_supplier(conn, staff, r.payload)
        r.supplier = {"id": created["id"], "code": created["code"]}
        await rec.add(created["id"], r.row, "created", None, {"code": created["code"], **r.payload})
    if r.unhide and r.supplier is not None:  # first: a replacement must be visible
        await hiding.unhide(conn, staff, r.supplier["id"])
        await rec.add(r.supplier["id"], r.row, "hidden", {k: r.supplier.get(k) for k in HIDE_KEYS}, {"hidden_at": None})
    if r.action == "update" and r.writes:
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
        except (asyncpg.IntegrityConstraintViolationError, asyncpg.DataError) as exc:
            rule = getattr(exc, "constraint_name", None) or type(exc).__name__
            # "from None": the database's own text holds the refused values
            raise Invalid("supplier_list_row_refused", f"row {result.row}: a value is refused ({rule})") from None


def _counts(sheet: list_sheet.Sheet, results: list[Result]) -> dict[str, int]:
    counts = {status: sum(1 for r in results if r.status == status) for status in STATUSES}
    counts.update(
        rows=len(results),
        skipped=sheet.skipped,
        to_hide=sum(len(r.replaces) for r in results if r.status in ("new", "matched")),
        bank_ignored=sum(1 for r in sheet.rows if r.bank_ignored),
    )
    return counts


def _applied(results: list[Result], rec: list_batches.Recorder) -> dict[str, int]:
    """What apply really wrote, from the batch's change rows (an update that changed nothing is not counted)."""
    kinds = [(kind, after) for _, _, kind, _, after in rec.rows]
    return {
        "created": sum(1 for kind, _ in kinds if kind == "created"),
        "updated": sum(1 for kind, _ in kinds if kind == "updated"),
        "hidden": sum(1 for kind, after in kinds if kind == "hidden" and after != {"hidden_at": None}),
        "shown_again": sum(1 for kind, after in kinds if kind == "hidden" and after == {"hidden_at": None}),
        "repointed": sum(1 for kind, _ in kinds if kind == "repointed"),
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
    results = classify(await context(conn, lock=not dry_run, include_test=code_series.sees(staff)), sheet, by_row)
    plan(results, by_row)
    counts = _counts(sheet, results)
    batch = None
    if not dry_run:
        rec = list_batches.Recorder(conn)
        await apply(conn, staff, results, rec)
        counts["applied"] = _applied(results, rec)  # type: ignore[assignment]
        await rec.save(staff, sha256, filename, counts)
        batch = {"id": rec.batch_id, "changes": len(rec.rows)}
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
