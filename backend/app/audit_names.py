"""AA-1226: display names for the ids an audit page shows (the record of each row and the ids inside its diffs).

The audit log stores ``entity_id`` and ``before`` / ``after`` snapshots. Many rows carry no human label, or a label
that is an id fragment (``hold 1e629798``) or a tour key, and their diffs hold foreign keys (``supplier_id``,
``trip_plan_id``, ``created_by``). ``resolve`` turns the ids of one page into names at read time, so old rows and new
rows read the same way, without rewriting history:

- one ``UNION ALL`` read of the Booking tables by primary key (trip case, proposal version, supplier, supplier
  contract, hotel, service, agency by partner id and by tenant id, trip plan, departure, B2B hold, desk booking) and
  of staff names by CIS user id;
- one savepointed read of tour titles from ``catalog.v_tour`` (for the tour keys of those rows and for the page's ids
  themselves, which may be CIS tour ids) (the read of ``app.b2b.desk.tour_titles``, kept here
  because ``desk`` imports ``app.audit``): a missing catalog grant leaves tour-based names out, never fails the page.

A record deleted since the write simply has no name; the UI then falls back to the stored label or the record type.
"""

from __future__ import annotations

import logging
import re
import uuid
from typing import Any

import asyncpg

from app.catalog.destinations import CATALOG_ERRORS

log = logging.getLogger(__name__)

MAX_IDS = 400  # technical-constant: ids resolved per page (50 rows x a few foreign keys)
NAME_MAX = 160  # technical-constant: display length of one name
_UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")

# kind, id, label, tour key (catalog source_id), date (departure start), agency.
# Back-office read: b2b_partners has RLS, and a staff connection has no app.tenant_id, so every partner is visible.
NAMES_SQL = """
WITH ids AS (SELECT DISTINCT unnest($1::uuid[]) AS id)
SELECT 'trip_case' AS kind, c.id::text AS id, c.code AS label, NULL::text AS tour_key, NULL::date AS day,
       NULL::text AS agency
  FROM booking.trip_cases c WHERE c.id IN (SELECT id FROM ids)
UNION ALL
SELECT 'trip_case_version', v.id::text, c.code || ' V' || v.version_number, NULL, NULL, NULL
  FROM booking.trip_case_versions v JOIN booking.trip_cases c ON c.id = v.trip_case_id
 WHERE v.id IN (SELECT id FROM ids)
UNION ALL
SELECT 'supplier', s.id::text, s.company_name, NULL, NULL, NULL
  FROM booking.suppliers s WHERE s.id IN (SELECT id FROM ids)
UNION ALL
SELECT 'supplier_contract', k.id::text, k.title, NULL, NULL, s.company_name
  FROM booking.supplier_contracts k JOIN booking.suppliers s ON s.id = k.supplier_id
 WHERE k.id IN (SELECT id FROM ids)
UNION ALL
SELECT 'hotel', h.id::text, h.name, NULL, NULL, NULL FROM booking.hotels h WHERE h.id IN (SELECT id FROM ids)
UNION ALL
SELECT 'service', v.id::text, v.title, NULL, NULL, NULL FROM booking.services v WHERE v.id IN (SELECT id FROM ids)
UNION ALL
SELECT 'agency', p.id::text, p.agency_name, NULL, NULL, NULL
  FROM booking.b2b_partners p WHERE p.id IN (SELECT id FROM ids)
UNION ALL
SELECT 'agency', p.tenant_id::text, p.agency_name, NULL, NULL, NULL
  FROM booking.b2b_partners p WHERE p.tenant_id IN (SELECT id FROM ids)
UNION ALL
SELECT 'trip_plan', t.id::text, NULL, t.source_id, NULL, NULL
  FROM booking.trip_plans t WHERE t.id IN (SELECT id FROM ids)
UNION ALL
SELECT 'departure', d.id::text, NULL, t.source_id, d.start_date, NULL
  FROM booking.departures d JOIN booking.trip_plans t ON t.id = d.trip_plan_id
 WHERE d.id IN (SELECT id FROM ids)
UNION ALL
SELECT 'b2b_hold', h.id::text, c.code, (
         SELECT t.source_id FROM booking.b2b_hold_lines l
           JOIN booking.departures d ON d.id = l.departure_id
           JOIN booking.trip_plans t ON t.id = d.trip_plan_id
          WHERE l.hold_id = h.id ORDER BY l.line_no LIMIT 1
       ), NULL, p.agency_name
  FROM booking.b2b_holds h JOIN booking.b2b_partners p ON p.id = h.partner_id
  LEFT JOIN booking.trip_cases c ON c.id = h.trip_case_id
 WHERE h.id IN (SELECT id FROM ids)
UNION ALL
SELECT 'desk_booking', b.id::text, c.code, NULL, NULL, p.agency_name
  FROM booking.b2b_desk_bookings b JOIN booking.b2b_partners p ON p.id = b.partner_id
  LEFT JOIN booking.trip_cases c ON c.id = b.trip_case_id
 WHERE b.id IN (SELECT id FROM ids)
UNION ALL
SELECT 'staff', u.cis_user_id, u.name, NULL, NULL, NULL
  FROM booking.staff_users u WHERE u.cis_user_id = ANY($2::text[]) AND u.name IS NOT NULL
"""


TITLES_SQL = "SELECT source_id, title FROM catalog.v_tour WHERE source_system = 'cis' AND source_id = ANY($1)"


async def tour_titles(conn: asyncpg.Connection, source_ids: list[str]) -> dict[str, str]:
    """CIS catalog titles by source_id; empty when the catalog cannot be read (a savepoint keeps the page alive)."""
    if not source_ids:
        return {}
    try:
        async with conn.transaction():
            rows = await conn.fetch(TITLES_SQL, sorted(set(source_ids)))
    except CATALOG_ERRORS as exc:
        log.warning("audit names: tour titles skipped: %s", type(exc).__name__)
        return {}
    return {r["source_id"]: r["title"] for r in rows if r["title"]}


def is_uuid(value: Any) -> bool:
    return isinstance(value, str) and bool(_UUID_RE.match(value))


NEST_DEPTH = 3  # technical-constant: levels of nested objects / lists searched for ids (after.lines[].departure_id)
LIST_MAX = 20  # technical-constant: items of one stored list searched for ids


def _uuids(value: Any, depth: int = 0) -> list[str]:
    """The UUIDs of one stored value (normalised): the value itself, or the values inside a list or nested object, up
    to ``NEST_DEPTH`` levels and ``LIST_MAX`` items per list (``b2b_hold.placed`` stores ``lines[].departure_id``)."""
    if is_uuid(value):
        return [str(uuid.UUID(value))]
    if depth >= NEST_DEPTH:
        return []
    if isinstance(value, list):
        return [i for v in value[:LIST_MAX] for i in _uuids(v, depth + 1)]
    if isinstance(value, dict):
        return [i for v in value.values() for i in _uuids(v, depth + 1)]
    return []


def page_ids(items: list[dict[str, Any]]) -> list[str]:
    """The ids worth naming on a page: each row's ``entity_id``, then every UUID-shaped value of its ``before`` /
    ``after`` (also inside lists and nested objects, see ``_uuids``), in page order, deduplicated, at most
    ``MAX_IDS``."""
    found = [i for item in items for i in _uuids(item.get("entity_id"), NEST_DEPTH)]
    for item in items:
        for snap in (item.get("before"), item.get("after")):
            if isinstance(snap, dict):
                found.extend(i for value in snap.values() for i in _uuids(value, 1))
    return list(dict.fromkeys(found))[:MAX_IDS]


def _join(*parts: Any) -> str | None:
    text = " · ".join(str(p).strip() for p in parts if p is not None and str(p).strip())
    return text[:NAME_MAX] or None


def _name(row: Any, titles: dict[str, str]) -> str | None:
    kind = row["kind"]
    title = titles.get(row["tour_key"] or "")
    if kind == "trip_plan":
        return _join(title)
    if kind == "departure":
        # A departure reads "<tour title> · <start day>"; the UI formats the ISO day in the viewer's language.
        return _join(title or "Departure", row["day"].isoformat() if row["day"] else None)
    if kind in ("b2b_hold", "desk_booking"):
        return _join(row["agency"], row["label"] or title)
    if kind == "supplier_contract":
        return _join(row["label"], row["agency"])
    return _join(row["label"])


async def resolve(conn: asyncpg.Connection, items: list[dict[str, Any]]) -> dict[str, str]:
    """``{id: name}`` for the ids of one audit page (``page_ids``); ids with no record or no name are left out."""
    ids = page_ids(items)
    if not ids:
        return {}
    rows = await conn.fetch(NAMES_SQL, ids, ids)
    # Tour keys of the named plans / departures / holds, and the page's ids themselves: a diff or label may hold a CIS
    # tour id (a trip plan's ``source_id``) directly.
    keys = [r["tour_key"] for r in rows if r["tour_key"]] + ids
    titles = await tour_titles(conn, keys)
    names: dict[str, str] = {}
    for r in rows:
        name = _name(r, titles)
        if name and not is_uuid(name):
            names.setdefault(r["id"], name)
    for key in ids:
        title = _join(titles.get(key))
        if title and key not in names:
            names[key] = title
    return names
