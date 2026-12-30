"""Supplier pack import (AA-1187 step 2): one workbook per supplier (:mod:`app.suppliers.pack_sheet`) -> the supplier
pending activation, its hotels and room types (or links to hotels already in Booking), its services, a draft contract
with its rates and structured terms. ``POST /booking/supplier-packs[?dry_run=true]`` (``supply.write``).

Every write goes through the service code of the forms (``suppliers.create_supplier`` / ``update_supplier``,
``records.create_record`` / ``create_room_type``, ``hotel_master.add_link`` / ``update_link`` / ``add_alias``,
``suppliers.create_contract`` / ``update_contract``, ``contract_terms.put_terms``, ``rates.create_rate``): the same
rules and one audit row each. The importer is the maker of all of it; a second person activates the supplier (its
pack hotels and services go live with it, :mod:`app.suppliers.pack_activation`) and publishes the contract (bk-008 /
bk-064, unchanged). Bank details never come from a file (the parser refuses them).

**Check, then Import.** Both run the whole import inside a savepoint, each row in its own nested savepoint so one
refusal names its sheet, row and column and the next rows are still checked; the Check (``dry_run``) and any import
with a problem roll the savepoint back (422 ``supplier_pack_invalid`` lists every problem; nothing is written). So a
Check that passes is the Import that will run. Side effect of that choice: a Check takes numbers from the code
sequences (``SUP-`` / ``HTL-`` / ``SVC-``), so codes may skip; the Check answer shows no code for a new record.

**Re-import (idempotent: the same file twice gives the same state, nothing is duplicated):**

- supplier: by ``Supplier code``, else company name + country (the bk-008 unique key). New: created pending. Pending:
  the file's values replace the stored ones (a label left empty clears its field). Active: never changed by a pack
  (the differences are listed as notes; edit it on its page). Inactive: refused.
- hotel: by ``AA hotel code``, else the supplier's own Hotel code on its DMC link, else created (the duplicate check
  of the hotel master runs: a near hotel needs ``Not a duplicate because``, a duplicate is refused naming the hotel
  to link). The facts of an existing hotel are never changed (other DMCs share them); its link takes the file's code
  and preferred flag, except that a supplier pending activation never becomes the preferred DMC of a hotel the run did
  not create (that would clear another DMC's live flag before any approval; a note says so). Room types: by name or
  alias, else added; ``Supplier room name`` is added as the supplier's alias once.
- service: by ``SVC-`` code (of this supplier), else type + title + place (the bk-010 unique key), else created.
- payment terms (AA-1362, bk-086): they live on the contract. The Supplier sheet's Payment basis / Deposit % / Payment
  due days go into the draft contract's terms (:func:`app.supply.contract_terms.from_profile`) when the Terms sheet
  sets no payment term; the Terms sheet wins otherwise, and without a contract they are not stored (a note says so).
  The basis is checked against the administrator's choices (``supplier_profile_option`` kind ``terms_basis``, active
  only, 422 ``invalid_payment_terms`` otherwise, like the profile form did); an active code with no contract mapping
  is not stored (a note asks for the Terms sheet). The template's Payment basis list is the active codes the import
  maps. Payment method and note are not stored (a note says so; the contract's free-text Payment terms hold the
  wording).
- contract: by title + valid from. None: a draft is created. A draft: its rates are replaced by the file's and its
  terms by the Terms sheet's (the contract fields too), and its import record by this file's (bk-077: the second
  person reviews the file, rows, checks and previous contract the draft now holds). Published or expired: refused
  (new terms are a new contract: change the Title or Valid from).
- rates: a rate may price an inactive room type or service (like the rate form): the draft prices nothing until a
  second person publishes it; for an active supplier a note counts the records still waiting for their activation.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import asyncpg

from app.auth.staff import Staff
from app.errors import Conflict, Invalid, ServiceError, Unavailable
from app.suppliers import list_match, pack_sheet, profile_options
from app.suppliers import service as suppliers
from app.suppliers.pack_sheet import HOTELS, RATES, SERVICES, SUPPLIER, TERMS, Hotel, Pack, Room, Service
from app.supply import (
    activity_import,
    contract_terms,
    hotel_master,
    rate_checks,
    rate_review,
    rate_sheet,
    rate_sheet_match,
    rates,
    records,
    template_lists,
)
from app.supply.rate_sheet_cells import Problem

MAX_ERRORS = rate_sheet.MAX_ERRORS
SUPPLIER_KEYS = (
    "company_name",
    "categories",
    "website",
    "address",
    "region",
    "postal_code",
    "contact_name",
    "contact_title",
    "contact_email",
    "contact_phone",
    "legal_entity",
    "tax_code",
    "internal_notes",
)
# A refusal of the supplier's service code -> the Supplier sheet label it is about (by code fragment, first match).
SUPPLIER_LABELS = (
    ("company_name", "company_name"),
    ("supplier_exists", "company_name"),
    ("categor", "categories"),
    ("payment_terms", "terms_basis"),
    ("terms", "terms_basis"),
    ("country", "country"),
    ("destination", "place"),
    ("email", "contact_email"),
    ("website", "website"),
    ("legal_entity", "legal_entity"),
    ("tax_code", "tax_code"),
)
LINK_SQL = (
    "SELECT supplier_hotel_code, is_preferred FROM booking.hotel_supplier_links"
    " WHERE hotel_id = $1::uuid AND supplier_id = $2::uuid"
)
HOTEL_BY_CODE_SQL = (
    "SELECT hotel_id::text FROM booking.hotel_supplier_links"
    " WHERE supplier_id = $1::uuid AND upper(btrim(supplier_hotel_code)) = $2"
)
ROOM_SQL = """
SELECT t.id::text AS id FROM booking.hotel_room_types t
WHERE t.hotel_id = $1::uuid AND (lower(btrim(t.name)) = lower($2) OR EXISTS (
    SELECT 1 FROM booking.hotel_room_type_aliases a WHERE a.room_type_id = t.id AND lower(btrim(a.alias)) = lower($2)
      AND (a.supplier_id IS NULL OR a.supplier_id = $3::uuid)))
ORDER BY (lower(btrim(t.name)) = lower($2)) DESC, t.id LIMIT 1
"""
ALIAS_SQL = """
SELECT 1 FROM booking.hotel_room_types t WHERE t.id = $1::uuid AND (lower(btrim(t.name)) = lower($2) OR EXISTS (
    SELECT 1 FROM booking.hotel_room_type_aliases a WHERE a.room_type_id = t.id AND lower(btrim(a.alias)) = lower($2)
      AND (a.supplier_id IS NULL OR a.supplier_id = $3::uuid)))
"""
SERVICE_SQL = """
SELECT id::text AS id FROM booking.services
WHERE supplier_id = $1::uuid AND service_type = $2 AND lower(btrim(title)) = lower(btrim($3))
  AND coalesce(destination_id::text, '-') = coalesce($4::text, '-')
"""
CONTRACT_SQL = """
SELECT k.id::text AS id, k.status, EXISTS (SELECT 1 FROM booking.supplier_contract_terms t
    WHERE t.supplier_contract_id = k.id) AS has_terms
FROM booking.supplier_contracts k
WHERE k.supplier_id = $1::uuid AND lower(btrim(k.title)) = lower(btrim($2)) AND k.valid_from = $3
ORDER BY k.created_at DESC LIMIT 1
"""
IMPORT_SQL = (
    "INSERT INTO booking.rate_sheet_imports (supplier_id, supplier_contract_id, previous_contract_id, file_sha256,"
    " file_name, rate_rows, checks, diff, imported_by)"
    " VALUES ($1::uuid, $2::uuid, $3::uuid, $4, $5, $6, $7::jsonb, $8::jsonb, $9)"
    # A re-import that replaces a draft replaces the draft's import record too (bk-077 grants the UPDATE): the
    # publisher's review shows the file, rows, checks and previous contract of the rates the draft now holds.
    " ON CONFLICT (supplier_contract_id) DO UPDATE SET supplier_id = EXCLUDED.supplier_id,"
    " previous_contract_id = EXCLUDED.previous_contract_id, file_sha256 = EXCLUDED.file_sha256,"
    " file_name = EXCLUDED.file_name, rate_rows = EXCLUDED.rate_rows, checks = EXCLUDED.checks, diff = EXCLUDED.diff,"
    " imported_by = EXCLUDED.imported_by, imported_at = now()"
)
SVC_CODE = re.compile(r"^SVC-\d+$")


@dataclass
class Run:
    conn: asyncpg.Connection
    staff: Staff
    pack: Pack
    dry_run: bool
    supplier: dict[str, Any] = field(default_factory=dict)
    hotels: dict[str, str] = field(default_factory=dict)  # the pack's Hotel code -> hotel id
    services: dict[str, dict[str, Any]] = field(default_factory=dict)  # the pack's Service code -> {id, unit, status}
    waiting: set[str] = field(default_factory=set)  # rate targets still inactive (an active supplier's records)
    results: list[dict[str, Any]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    sheet_terms: dict[str, Any] = field(default_factory=dict)  # AA-1362: the Supplier sheet's terms, contract-shaped

    def problem(self, sheet: str, row: int | None, column: str | None, code: str, message: str) -> None:
        self.pack.problems.append(Problem(sheet, row, column, code, message))

    def result(self, sheet: str, row: int | None, kind: str, item: str, action: str, record: Any = None) -> None:
        hide = self.dry_run and action == "created"  # a code a Check took from the sequence is not the import's
        code = None if hide or record is None else record.get("code")
        self.results.append({"sheet": sheet, "row": row, "kind": kind, "item": item, "action": action, "code": code})


async def _try(
    run: Run,
    where: tuple[str, int | None, str | None],
    step: Callable[[], Awaitable[Any]],
    label: Callable[[ServiceError], tuple[int | None, str | None]] | None = None,
) -> Any:
    """One row's writes in a nested savepoint: a refusal becomes a problem of that sheet, row and column (the label
    callback may name a better row and column) and the run goes on; 503s stop it."""
    sheet, row, column = where
    try:
        async with run.conn.transaction():
            return await step()
    except Unavailable:
        raise
    except ServiceError as exc:
        if label is not None:
            row, column = label(exc)
        run.problem(sheet, row, column, exc.code, exc.message)
    except asyncpg.PostgresError as exc:  # the DB backstop (CHECK, unique, guard triggers)
        run.problem(sheet, row, column, "refused", str(exc).splitlines()[0])
    return None


# ── Places ────────────────────────────────────────────────────────────────────


async def _country(conn: asyncpg.Connection, text: str | None) -> str | None:
    if not text:
        return None
    if re.fullmatch(r"[A-Za-z]{2}", text):
        return text.upper()
    iso = await conn.fetchval("SELECT iso2::text FROM booking.countries WHERE lower(name) = lower($1)", text)
    if iso is None:
        raise Invalid("unknown_country", f"{text} is not in the Booking country list (give the ISO code or the name)")
    return iso


async def _place(conn: asyncpg.Connection, text: str | None) -> dict[str, Any] | None:
    """A CIS place by exact name or id (the activity import's lookup); None when the cell is empty."""
    if not text:
        return None
    place, problem = await activity_import._place(conn, text)
    if problem:
        raise Invalid("unknown_place", problem)
    return place


async def _where(conn: asyncpg.Connection, place_text: str | None, country_text: str | None) -> dict[str, Any]:
    """``destination_id`` and ``country_code`` of a row (the country follows the place when the cell is empty)."""
    place = await _place(conn, place_text)
    country = await _country(conn, country_text) or (place["country_code"] if place else None)
    out: dict[str, Any] = {}
    if place:
        out["destination_id"] = place["destination_id"]
    if country:
        out["country_code"] = country
    return out


# ── Supplier ──────────────────────────────────────────────────────────────────


def _supplier_data(pack: Pack, where: dict[str, Any]) -> dict[str, Any]:
    s = pack.supplier
    data = {k: s[k] for k in SUPPLIER_KEYS if k in s}
    if "country" in s or "place" in s:
        data["country_code"] = where.get("country_code")
    if "place" in s:
        data["destination_id"] = where.get("destination_id")
    return data


def _supplier_label(pack: Pack) -> Callable[[ServiceError], tuple[int | None, str | None]]:
    labels = {key: label for label, key in pack_sheet.SUPPLIER_FIELDS.items()}

    def label(exc: ServiceError) -> tuple[int | None, str | None]:
        key = next((k for fragment, k in SUPPLIER_LABELS if fragment in exc.code), None)
        return (pack.supplier_rows.get(key), labels[key]) if key else (None, None)

    return label


async def _find_supplier(conn: asyncpg.Connection, code: str | None, name: str, country: str | None) -> Any:
    if code:
        named = await suppliers.resolve_supplier(conn, code)
        others = await conn.fetch(
            "SELECT id::text AS id, company_name, country_code, merged_into::text AS merged_into"
            " FROM booking.suppliers WHERE country_code = $1",
            country,
        )
        if not list_match.same_company(name, country, named, others, await list_match.settings(conn)):
            raise Conflict(  # AA-1489: a code from before bk-115, or a typing slip
                "supplier_name_mismatch",
                f"{named['code']} is {list_match.label(named['company_name'], named['country_code'])}, not "
                f"{list_match.label(name, country)}: check the code, or change the name or the country on the "
                "supplier's page first",
            )
        return named
    found = await conn.fetchval(
        "SELECT id::text FROM booking.suppliers WHERE lower(btrim(company_name)) = lower(btrim($1))"
        " AND coalesce(country_code, '--') = coalesce($2, '--')",
        name,
        country,
    )
    return await suppliers.resolve_supplier(conn, found) if found else None


async def _supplier(run: Run) -> bool:
    """The pack's supplier (created, updated while pending, or kept); False when it is refused (the run stops)."""
    pack, conn = run.pack, run.conn
    label = _supplier_label(pack)
    s = pack.supplier
    where = await _try(run, (SUPPLIER, None, None), lambda: _where(conn, s.get("place"), s.get("country")), label)
    if where is None:
        return False
    data = _supplier_data(pack, where)
    terms = await _try(
        run, (SUPPLIER, pack.supplier_rows.get("terms_basis"), "Payment basis"), lambda: _sheet_terms(run, s)
    )
    run.sheet_terms = terms or {}
    found = await _try(
        run,
        (SUPPLIER, pack.supplier_rows.get("code"), "Supplier code"),
        lambda: _find_supplier(conn, s.get("code"), s["company_name"], where.get("country_code")),
    )
    if pack.problems:
        return False
    action = await _supplier_write(run, found, data, label)
    if action is None:
        return False
    run.result(SUPPLIER, None, "supplier", pack.supplier["company_name"], action, run.supplier)
    return True


async def _supplier_write(run: Run, found: Any, data: dict[str, Any], label: Any) -> str | None:
    conn, staff = run.conn, run.staff
    if found is None:
        made = await _try(run, (SUPPLIER, None, None), lambda: suppliers.create_supplier(conn, staff, data), label)
        if made is None:
            return None
        run.supplier = await suppliers.resolve_supplier(conn, made["id"])
        return "created"
    if found["status"] == "inactive":
        why = f"supplier {found['code']} is inactive: a second person reactivates it before a pack adds to it"
        run.problem(SUPPLIER, run.pack.supplier_rows.get("company_name"), "Company name", "supplier_inactive", why)
        return None
    if found["status"] == "active":
        run.supplier = found
        differs = sorted(k for k, v in data.items() if found.get(k) != v)
        if differs:
            run.notes.append(
                f"Supplier {found['code']} is active: the pack does not change it ({', '.join(differs)} differ in "
                "the file; edit them on the supplier's page)."
            )
        return "unchanged"
    updated = await _try(
        run, (SUPPLIER, None, None), lambda: suppliers.update_supplier(conn, staff, found["id"], data), label
    )
    if updated is None:
        return None
    run.supplier = await suppliers.resolve_supplier(conn, found["id"])
    return "updated" if updated.get("changed") else "unchanged"


async def _sheet_terms(run: Run, s: dict[str, Any]) -> dict[str, Any]:
    """AA-1362: the Supplier sheet's payment columns as contract terms. The basis is an active administrator choice
    (422 otherwise); an active basis with no contract mapping, a payment method and a note are not stored (notes)."""
    if s.get("terms_method") is not None or s.get("terms_note") is not None:
        run.notes.append(
            "Payment method and Payment note are not stored: write them in the Terms sheet's Payment terms text."
        )
    basis = s.get("terms_basis")
    if basis is None:
        return {}
    if basis not in (await profile_options.active_codes(run.conn)).get("terms_basis", set()):
        raise Invalid("invalid_payment_terms", f"not an active terms basis: {basis} (Suppliers > Profile choices)")
    if basis not in contract_terms.PROFILE_BASES:
        run.notes.append(
            f"Payment basis {basis} has no contract payment fields: fill the Terms sheet's deposit and balance days."
        )
        return {}
    shaped = {"basis": basis, "deposit_percent": s.get("terms_deposit"), "due_days": s.get("terms_due_days")}
    return contract_terms.from_profile(shaped)


def _contract_terms(run: Run) -> dict[str, Any]:
    """The terms written on the draft: the Terms sheet's, with the Supplier sheet's payment terms when it sets none."""
    terms = dict(run.pack.terms or {})
    if run.sheet_terms and not any(k in terms for k in contract_terms.PAYMENT_FIELDS):
        terms.update(run.sheet_terms)
        run.notes.append("The Supplier sheet's payment terms were written on the contract (the Terms sheet sets none).")
    return terms


# ── Hotels and room types ─────────────────────────────────────────────────────


def _preferred_held(run: Run, h: Hotel, preferred_now: bool) -> bool:
    """True (and a note) when the file makes a supplier still pending activation the preferred DMC of a hotel the pack
    did not create in this run: making it preferred clears the flag of the hotel's other DMC links, a live tiebreak
    of trip costs (``rates.RATES_MANY_SQL``), before anyone approved the supplier. Set it after the activation."""
    if not h.preferred or preferred_now or run.supplier["status"] != "pending":
        return False
    who = run.supplier.get("code") or run.supplier["company_name"]
    run.notes.append(
        f"{h.code}: Preferred is not set while supplier {who} is pending activation (it would replace the preferred "
        "DMC of a hotel other suppliers sell); set it on the hotel's page, or import the pack again, after activation."
    )
    return True


async def _link(run: Run, hotel_id: str, h: Hotel) -> None:
    """The supplier's link to an existing hotel takes the file's code and (when given) preferred flag."""
    sid = run.supplier["id"]
    link = await run.conn.fetchrow(LINK_SQL, hotel_id, sid)
    changes: dict[str, Any] = {}
    if (link["supplier_hotel_code"] or "").strip().upper() != h.code:
        changes["supplier_hotel_code"] = h.code
    if h.preferred is not None and link["is_preferred"] != h.preferred and not _preferred_held(run, h, False):
        changes["is_preferred"] = h.preferred
    if changes:
        await hotel_master.update_link(run.conn, run.staff, hotel_id, sid, changes)


async def _hotel_record(run: Run, h: Hotel) -> tuple[dict[str, Any], str]:
    conn, staff, sid = run.conn, run.staff, run.supplier["id"]
    if h.aa_code:
        record = await records.resolve(conn, records.HOTEL, h.aa_code)
        if await conn.fetchrow(LINK_SQL, record["id"], sid) is None:
            preferred = bool(h.preferred) and not _preferred_held(run, h, False)
            link = {"supplier_id": sid, "supplier_hotel_code": h.code, "is_preferred": preferred}
            await hotel_master.add_link(conn, staff, record["id"], link, allow_pending=True)
            return record, "linked"
        await _link(run, record["id"], h)
        return record, "matched"
    known = await conn.fetchval(HOTEL_BY_CODE_SQL, sid, h.code)
    if known:
        await _link(run, known, h)
        return await records.resolve(conn, records.HOTEL, known), "matched"
    data = {**h.facts, **await _where(conn, h.place, h.country), "name": h.name, "supplier_id": sid}
    if h.reason:
        data["not_duplicate_reason"] = h.reason
    record = await records.create_record(conn, records.HOTEL, staff, data, allow_pending=True)
    link = {"supplier_hotel_code": h.code, "is_preferred": bool(h.preferred)}
    await hotel_master.update_link(conn, staff, record["id"], sid, link)
    return record, "created"


async def _room(run: Run, hotel_id: str, room: Room) -> str:
    conn, staff, sid = run.conn, run.staff, run.supplier["id"]
    room_id = await conn.fetchval(ROOM_SQL, hotel_id, room.name, sid)
    action = "matched"
    if room_id is None:
        made = await records.create_room_type(conn, staff, hotel_id, room.values, allow_inactive=True)
        room_id, action = made["id"], "added"
    if room.alias and not await conn.fetchval(ALIAS_SQL, room_id, room.alias, sid):
        await hotel_master.add_alias(conn, staff, room_id, room.alias, sid)
    return action


async def _hotels(run: Run) -> None:
    for h in run.pack.hotels:
        found = await _try(run, (HOTELS, h.row, "Hotel code"), lambda h=h: _hotel_record(run, h))
        if found is None:
            continue
        record, action = found
        run.hotels[h.code] = record["id"]
        run.result(HOTELS, h.row, "hotel", f"{h.code} {record['name']}", action, record)
        hotel_id = record["id"]
        for room in h.rooms:
            done = await _try(run, (HOTELS, room.row, "Room type"), lambda r=room, i=hotel_id: _room(run, i, r))
            if done is not None:
                run.result(HOTELS, room.row, "room_type", f"{h.code} · {room.name}", done)


# ── Services ──────────────────────────────────────────────────────────────────


async def _service_record(run: Run, sv: Service) -> tuple[dict[str, Any], str]:
    conn, sid = run.conn, run.supplier["id"]
    if SVC_CODE.match(sv.ref):
        record = await records.resolve(conn, records.SERVICE, sv.ref)
        if record["supplier_id"] != sid:
            raise Invalid("service_other_supplier", f"{sv.ref} is a service of {record['supplier_code']}")
        return record, "matched"
    where = await _where(conn, sv.place, sv.country)
    v = sv.values
    known = await conn.fetchval(SERVICE_SQL, sid, v["service_type"], v["title"], where.get("destination_id"))
    if known:
        record = await records.resolve(conn, records.SERVICE, known)
        if v.get("unit") and record["unit"] != v["unit"]:
            why = f"{record['code']} {record['title']} is priced per {record['unit']}; a new unit is a new service"
            raise Conflict("unit_differs", why)
        return record, "matched"
    data = {**v, **where, "supplier_id": sid}
    return await records.create_record(conn, records.SERVICE, run.staff, data, allow_pending=True), "created"


async def _services(run: Run) -> None:
    for sv in run.pack.services:
        found = await _try(run, (SERVICES, sv.row, "Service code"), lambda sv=sv: _service_record(run, sv))
        if found is None:
            continue
        record, action = found
        run.services[sv.ref] = {"id": record["id"], "unit": record["unit"], "status": record["status"]}
        run.result(SERVICES, sv.row, "service", f"{sv.ref} {record['title']}", action, record)


# ── Contract, terms and rates ─────────────────────────────────────────────────


async def _contract(run: Run) -> tuple[str, str] | None:
    """The draft the rates go to: ``(id, action)``; a published or expired contract of the same title and start is
    refused (new terms are a new contract)."""
    conn, staff, c = run.conn, run.staff, run.pack.contract
    found = await conn.fetchrow(CONTRACT_SQL, run.supplier["id"], c["title"], c["valid_from"])
    if found is None:
        fields_ = {k: v for k, v in c.items() if v is not None}
        made = await suppliers.create_contract(conn, staff, run.supplier["id"], fields_, allow_pending=True)
        cid, action = made["id"], "created"
    elif found["status"] == "draft":
        cid, action = found["id"], "replaced"
        old = await conn.fetch("SELECT id::text AS id FROM booking.supplier_rates WHERE supplier_contract_id = $1", cid)
        for r in old:
            await rates.delete_rate(conn, staff, r["id"])
        await suppliers.update_contract(conn, staff, cid, dict(c))
    else:
        why = f"'{c['title']}' from {c['valid_from']} is {found['status']}: new terms are a new contract"
        why += " (change the Title or Valid from)"
        raise Conflict("contract_not_draft", why)
    terms = _contract_terms(run)
    if terms or (found is not None and found["has_terms"]):
        await contract_terms.put_terms(conn, staff, cid, terms)
    return cid, action


def _rate_target(run: Run, rooms: Any, existing: dict[str, Any], rate: Any) -> tuple[dict[str, Any], Any]:
    """The room type or service a rate prices, or why not. An inactive one is accepted, as the rate form does
    (``rates.create_rate``): the rate goes to a draft that prices nothing until a second person publishes it, and the
    same file imported twice gives the same answer (a maker without ``supplier.activate`` creates inactive records).
    For an active supplier the import notes how many rates wait for such a record's activation."""
    if rate.hotel_code:
        hotel, found = rooms.find(rate.hotel_code, rate.room_type)
        if hotel is None or found is None:
            return rooms.target(rate.hotel_code, rate.room_type)  # its "unknown item" answer names the closest rooms
        if found["status"] != "active" or found["hotel_status"] != "active":
            run.waiting.add(found["id"])
        return {"hotel_room_type_id": found["id"], "unit": "room_night"}, None
    svc = run.services.get(rate.service_code or "") or existing.get(rate.service_code or "")
    if svc is None:
        why = f"no service {rate.service_code} on the Services sheet or of this supplier"
        return {}, ("Service code", "unknown_item", why)
    if svc["status"] != "active":
        run.waiting.add(svc["id"])
    return {"service_id": svc["id"], "unit": svc["unit"]}, None


async def _matched_rates(run: Run) -> list[dict[str, Any]]:
    sid, currency = run.supplier["id"], run.pack.contract.get("currency")
    rooms = await rate_sheet_match.load(run.conn, sid)
    existing = {r["code"]: dict(r) for r in await run.conn.fetch(rate_sheet.SERVICES_SQL, sid)}
    out = []
    for rate in run.pack.rates:
        target, why = _rate_target(run, rooms, existing, rate)
        given = rate.values.pop("currency", None)
        if why is None and given and currency and given.upper() != currency:
            why = ("Currency", "currency_mismatch", f"the contract is in {currency}; this row says {given}")
        if why is not None:
            run.problem(RATES, rate.row, *why)
            continue
        out.append({"sheet": RATES, "row": rate.row, **target, **rate.values})
    if run.waiting and run.supplier["status"] != "pending":  # a pending supplier's records go live with it
        run.notes.append(
            f"{len(run.waiting)} room type(s) or service(s) the rates price are inactive (or on an inactive hotel): "
            "their rates price nothing until a second person activates each record on its page."
        )
    return out


async def _rates(run: Run, cid: str, data: bytes, filename: str | None) -> dict[str, Any]:
    conn = run.conn
    matched = await _matched_rates(run)
    contract = run.pack.contract
    findings, diff, previous = await rate_review.checks(conn, run.supplier["id"], contract, matched, [], exclude=cid)
    for f in rate_checks.errors(findings):
        run.problem(RATES, f.get("row"), None, f["code"], f["message"])
    if run.pack.problems:
        return {"checks": findings, "diff": diff, "rates": 0}
    for r in matched:
        row = {k: v for k, v in r.items() if k not in ("sheet", "row", "unit")}
        await _try(run, (RATES, r["row"], None), lambda row=row: rates.create_rate(conn, run.staff, cid, row))
    await conn.execute(
        IMPORT_SQL,
        run.supplier["id"],
        cid,
        previous["id"] if previous else None,
        hashlib.sha256(data).hexdigest(),
        (filename or "").strip()[:200] or None,
        len(matched),
        json.dumps(rate_review.json_ready(findings)),
        json.dumps(rate_review.json_ready(diff)),
        run.staff.cis_user_id,
    )
    return {"checks": findings, "diff": diff, "rates": len(matched)}


async def _contract_part(run: Run, data: bytes, filename: str | None) -> dict[str, Any]:
    if not run.pack.contract:
        if run.sheet_terms:
            run.notes.append(
                "Payment terms are stored on a contract: fill the Terms sheet to keep the Supplier sheet's."
            )
        return {"contract": None, "checks": [], "diff": {}, "rates": 0}
    rows = run.pack.contract_rows
    made = await _try(run, (TERMS, rows.get("title"), "Title"), lambda: _contract(run))
    if made is None:
        return {"contract": None, "checks": [], "diff": {}, "rates": 0}
    cid, action = made
    out = await _rates(run, cid, data, filename)
    contract = await suppliers.get_contract(run.conn, cid)
    keys = ("title", "reference", "valid_from", "valid_to", "currency", "status")
    out["contract"] = {
        "id": None if run.dry_run and action == "created" else cid,
        "action": action,
        "terms": bool(run.pack.terms),
        **{k: contract[k] for k in keys},
    }
    return out


# ── Entry points ──────────────────────────────────────────────────────────────


def _invalid(pack: Pack) -> Invalid:
    return Invalid(
        "supplier_pack_invalid",
        f"{len(pack.problems)} problem(s) in the supplier pack; nothing was imported",
        errors=[p.out() for p in pack.problems[:MAX_ERRORS]],
        ignored_sheets=pack.ignored_sheets,
        skipped_example_rows=pack.examples,
    )


async def _write(run: Run, data: bytes, filename: str | None) -> dict[str, Any]:
    if not await _supplier(run):
        return {}
    await _hotels(run)
    await _services(run)
    part = await _contract_part(run, data, filename)
    s = run.supplier
    created = run.dry_run and any(r["kind"] == "supplier" and r["action"] == "created" for r in run.results)
    counts = Counter(f"{r['kind']}_{r['action']}" for r in run.results)
    return {
        "dry_run": run.dry_run,
        "supplier": {
            "id": None if created else s["id"],
            "code": None if created else s["code"],
            "company_name": s["company_name"],
            "status": s["status"],
            "action": run.results[0]["action"],
        },
        "results": run.results,
        "counts": dict(sorted(counts.items())),
        **part,
        "notes": run.notes,
        "skipped_example_rows": run.pack.examples,
        "ignored_sheets": run.pack.ignored_sheets,
    }


async def import_pack(
    conn: asyncpg.Connection, staff: Staff, data: bytes, *, dry_run: bool, filename: str | None = None
) -> dict[str, Any]:
    """Check (``dry_run``) or import a supplier pack (call inside the route's transaction). 422
    ``supplier_pack_invalid`` lists every problem by sheet, row and column; nothing is written then, nor by a Check."""
    pack = pack_sheet.parse(data, await rate_sheet.max_rows(conn))
    if pack.problems:
        raise _invalid(pack)
    run = Run(conn, staff, pack, dry_run)
    savepoint = conn.transaction()
    await savepoint.start()
    try:
        out = await _write(run, data, filename)
    except BaseException:
        await savepoint.rollback()
        raise
    if pack.problems or dry_run:
        await savepoint.rollback()
    else:
        await savepoint.commit()
    if pack.problems:
        raise _invalid(pack)
    return out


async def lists(conn: asyncpg.Connection) -> dict[str, list[str]]:
    """The codes the template's Lists sheet shows: live countries and payment choices, and the fixed vocabularies."""
    countries = await conn.fetch("SELECT iso2::text AS iso2, name FROM booking.countries WHERE active ORDER BY name")
    options = await conn.fetch(
        "SELECT kind, code FROM booking.supplier_profile_option"
        " WHERE active AND kind IN ('terms_basis', 'terms_method') ORDER BY kind, position, code"
    )
    return {
        "Categories": list(suppliers.CATEGORIES),
        "Service types": list(records.SERVICE_TYPES),
        "Units": list(records.SERVICE_UNITS),
        "Meal plans": list(rates.MEAL_PLANS),
        "Pax types": list(rates.PAX_TYPES),
        "Country codes": [r["iso2"] for r in countries],
        "Country names": [r["name"] for r in countries],
        # AA-1362: only the active bases the import turns into contract terms (contract_terms.from_profile).
        "Payment basis": [
            r["code"] for r in options if r["kind"] == "terms_basis" and r["code"] in contract_terms.PROFILE_BASES
        ],
        "Payment method": [r["code"] for r in options if r["kind"] == "terms_method"],
        "Currencies": await template_lists.supplier_currencies(conn),  # AA-1382: the Rates / Terms dropdowns
        "Yes / no": list(template_lists.YES_NO),
    }
