"""The real DMC list fields of a supplier and its hidden state (AA-1430, bk-100).

Kept next to :mod:`app.suppliers.service` (file size limit): the service reads :data:`COLUMNS` with every supplier,
edits :data:`FIELDS` like the other supplier fields (:func:`normalize` on create / update, :func:`check` from
:func:`app.suppliers.profile_options.check_profile`) and filters its list with :func:`filters`.

- ``countries_served``: ISO-2 codes of the countries the supplier sells (a DMC often serves several); each must be in
  the Booking country list. Its own country stays ``country_code``.
- ``lead_source`` (+ ``lead_source_note``): where the contact came from; ``contact_stage``: how far the talks went.
  Both are codes of ``booking.supplier_profile_option`` (kinds ``lead_source`` / ``contact_stage``), edited by an
  administrator; the check lives in :mod:`app.suppliers.profile_options`.
- ``specialties``: short free labels; ``contact_channel2``: a second way to reach the contact; ``document_url``: a link
  to the supplier's documents.
- Hidden (read only here; :mod:`app.suppliers.hiding` writes it): an old supplier taken out of every picker, never
  deleted; ``merged_into`` names the supplier of the new list that replaces it.
"""

from __future__ import annotations

import re
from typing import Any

import asyncpg

from app.errors import Invalid
from app.suppliers import code_series, profile

FIELDS = (
    "countries_served",
    "lead_source",
    "lead_source_note",
    "contact_stage",
    "specialties",
    "contact_channel2",
    "document_url",
)
EXTRA = (*profile.FIELDS, *FIELDS)  # every supplier field after the bk-008 ones, in edit order
CODE_FIELDS = {"lead_source": "lead_source", "contact_stage": "contact_stage"}  # column -> option kind
MAX_COUNTRIES = 60  # technical-constant: the bk-100 CHECK bound (suppliers_list_fields_chk)
MAX_SPECIALTIES = 20  # technical-constant: the bk-100 CHECK bound
SPECIALTY_MAX = 60  # technical-constant: a label shape bound, not a policy
TEXT_MAX = {"lead_source_note": 200, "contact_channel2": 200}  # technical-constant: the bk-100 CHECK bounds
URL_RE = re.compile(r"^https?://\S+$", re.IGNORECASE)
ISO2_RE = re.compile(r"^[A-Z]{2}$")
CODE_RE = re.compile(r"^[a-z][a-z0-9_]{1,39}$")

# A supplier a picker may offer: live and not hidden (``s`` = booking.suppliers).
PICKABLE = "s.status = 'active' AND s.hidden_at IS NULL"
VISIBLE = "s.hidden_at IS NULL"
HIDDEN_FILTERS = {"exclude": VISIBLE, "only": "s.hidden_at IS NOT NULL", "include": None}

COLUMNS = """s.countries_served, s.lead_source, s.lead_source_note, s.contact_stage, s.specialties,
    s.contact_channel2, s.document_url, s.hidden_at, s.hidden_by, s.hidden_reason, s.merged_into::text AS merged_into,
    (SELECT m.code FROM booking.suppliers m WHERE m.id = s.merged_into) AS merged_into_code"""


def _text(value: Any, key: str) -> str | None:
    text = " ".join(str(value).split()) if value is not None else ""
    if not text:
        return None
    if len(text) > TEXT_MAX[key]:
        raise Invalid(f"{key}_too_long", f"{key.replace('_', ' ')} is at most {TEXT_MAX[key]} characters")
    return text


def countries(value: Any) -> list[str]:
    """ISO-2 codes, upper case, de-duplicated in the given order."""
    items = value if isinstance(value, list) else ([] if value is None else [value])
    out: list[str] = []
    for item in items:
        code = str(item or "").strip().upper()
        if not code:
            continue
        if not ISO2_RE.fullmatch(code):
            raise Invalid("invalid_countries_served", f"{item!r} is not an ISO-2 country code")
        if code not in out:
            out.append(code)
    if len(out) > MAX_COUNTRIES:
        raise Invalid("invalid_countries_served", f"at most {MAX_COUNTRIES} countries")
    return out


def specialties(value: Any) -> list[str]:
    items = value if isinstance(value, list) else ([] if value is None else [value])
    out: list[str] = []
    for item in items:
        label = " ".join(str(item or "").split())
        if not label:
            continue
        if len(label) > SPECIALTY_MAX:
            raise Invalid("invalid_specialties", f"a specialty is at most {SPECIALTY_MAX} characters")
        if label.lower() not in {x.lower() for x in out}:
            out.append(label)
    if len(out) > MAX_SPECIALTIES:
        raise Invalid("invalid_specialties", f"at most {MAX_SPECIALTIES} specialties")
    return out


def _code(value: Any, key: str) -> str | None:
    code = str(value).strip() if value is not None else ""
    if not code:
        return None
    if not CODE_RE.fullmatch(code):
        raise Invalid(f"invalid_{key}", f"{key.replace('_', ' ')} is a code (Suppliers > Profile choices)")
    return code


def _url(value: Any) -> str | None:
    url = str(value).strip() if value is not None else ""
    if not url:
        return None
    if len(url) > 2000 or not URL_RE.fullmatch(url):  # noqa: PLR2004 — the bk-100 CHECK bound
        raise Invalid("invalid_document_url", "the document link is an http(s) address")
    return url


def normalize(out: dict[str, Any]) -> dict[str, Any]:
    """The list fields of a create / update body, checked and trimmed (empty -> NULL, lists de-duplicated)."""
    if "countries_served" in out:
        out["countries_served"] = countries(out["countries_served"])
    if "specialties" in out:
        out["specialties"] = specialties(out["specialties"])
    for key in TEXT_MAX:
        if key in out:
            out[key] = _text(out[key], key)
    for key in CODE_FIELDS:
        if key in out:
            out[key] = _code(out[key], key)
    if "document_url" in out:
        out["document_url"] = _url(out["document_url"])
    return out


def wanted_codes(values: dict[str, Any]) -> dict[str, set[str]]:
    """The option codes ``values`` names, by kind (for :func:`app.suppliers.profile_options.check_profile`)."""
    return {kind: {values[col]} for col, kind in CODE_FIELDS.items() if values.get(col)}


def held_codes(current: dict[str, Any] | None) -> dict[str, set[str]]:
    return {kind: {(current or {}).get(col)} - {None} for col, kind in CODE_FIELDS.items()}


async def check(conn: asyncpg.Connection, values: dict[str, Any], current: dict[str, Any] | None = None) -> None:
    """422 ``unknown_country`` when a served country is not an active Booking country (a code the supplier already
    serves stays valid)."""
    wanted = set(values.get("countries_served") or []) - set((current or {}).get("countries_served") or [])
    if not wanted:
        return
    rows = await conn.fetch("SELECT iso2::text AS iso2 FROM booking.countries WHERE iso2 = ANY($1::text[]) AND active",
                            sorted(wanted))  # fmt: skip
    unknown = sorted(wanted - {r["iso2"] for r in rows})
    if unknown:
        raise Invalid("unknown_country", f"not in the Booking country list: {', '.join(unknown)}")


def filters(add: Any, where: list[str], *, hidden: str | None, serves: str | None, include_test: bool = False) -> None:
    """``hidden`` exclude (default) | include | only; ``serves``: suppliers whose own or served countries include it;
    ``include_test``: the reader works with test suppliers (:func:`app.suppliers.code_series.sees`)."""
    key = hidden or "exclude"
    if key not in HIDDEN_FILTERS:
        raise Invalid("unknown_hidden", "hidden must be exclude, include or only")
    if HIDDEN_FILTERS[key]:
        where.append(HIDDEN_FILTERS[key])
    if not include_test:
        where.append(code_series.REAL)
    if serves:
        add("(s.country_code = {p} OR s.countries_served @> ARRAY[{p}]::text[])", serves.strip().upper())
