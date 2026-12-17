"""Per-agency assortment (AA-1189 D2, bk-079; S295 pricing decision D2, root ADR 0019 b15 as amended S299).

Which AA tours one agency sees and sells. Booking owns the rule (it owns the agency's commercial terms); every
surface an agency reaches applies the same one:

- Booking, here: ``GET /products``, ``GET /tariff`` (agency and staff), ``GET /price-parity`` and ``GET /departures``
  leave a tour out that is not offered (404 for a one-tour read); ``POST /quotes``, ``POST /holds`` and
  ``POST /holds/{id}/confirm`` refuse a ``tp:`` line of such a tour with 409 ``not_offered`` (:func:`require_offered`);
  ``GET /assortment`` (booking.b2b.v1 1.13) tells the CRM the rules so it filters its platform catalogue cache.
- CIS: the Content studio reads the same rules through ``booking.v_tenant_assortment_v1`` (contract
  booking.assortment.v1) and applies the same order.

**Rule** (:meth:`Assortment.offers`): a tour rule (allow / deny one trip plan) beats a country rule (allow / deny the
tour's catalog country), a country rule beats the mode (``all``: every tour not denied, the default; ``allow_list``:
only allowed countries and tours). A tour whose country cannot be read is decided by its tour rule, else the mode.

**Rows** (``booking.partner_assortment_rules``): append-only; a change is a new row, in force once approved through the
partner price maker-checker (``booking.partner_price_approvals`` entity ``partner_assortment_rule``): a second person,
or the business owner on her own row while the D4 switches are on (kind ``partner_price``, flagged). Per partner and
scope key the approved row created last wins; ``inherit`` removes a rule (back to the level above). Approving a row
older than an approved row of the same scope is refused (409 ``superseded``): it would never be in force.

**Country**: ``catalog.v_tour`` exposes the tour's country as a ``catalog.v_country`` name only (no ISO key; CIS
288 makes it a canonical name), so it is resolved by name; a tour whose country does not resolve is logged
(``assortment_country_unresolved``), counted in the staff preview and, while any country is denied, not offered
(``country_unknown``, fail closed) unless its own tour rule allows it.

**Staff desk**: AA's own sale on the agency's behalf is not refused; :func:`refusals` tells the desk which lines are
off-assortment, recorded on the audit row (``off_assortment``) and shown as a warning.

Only ``tp:`` lines carry a tour: hotel rooms (``rt:``) and services (``sv:``) are supply items that stay quotable on
their own (like :mod:`app.b2b.served`).
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

import asyncpg

from app import audit
from app.auth import owner_reader, self_approval
from app.auth.owner_reader import Reader
from app.auth.staff import Staff
from app.b2b import partners
from app.b2b.components import PREFIX_PLAN, parse_component
from app.b2b.errors import B2BError
from app.catalog.destinations import CATALOG_ERRORS
from app.errors import Conflict, Forbidden, Invalid, NotFound, Unavailable
from app.pricing import policy as pricing_policy

log = logging.getLogger(__name__)

MODE_ALL = "all"
MODE_ALLOW_LIST = "allow_list"
MODES = (MODE_ALL, MODE_ALLOW_LIST)
ALLOW, DENY, INHERIT = "allow", "deny", "inherit"
EFFECTS = (ALLOW, DENY, INHERIT)
SCOPES = ("mode", "country", "trip_plan")
MAX_ROWS = 500  # technical-constant: one staff read's bound (rules or hidden tours), not a business value
SELF_NOTE = ", self-approved by the business owner"
ENTITY = "partner_assortment_rule"

# Why a tour is not offered (the 409 body and the staff preview).
TOUR_DENIED = "tour_denied"
COUNTRY_DENIED = "country_denied"
NOT_IN_ALLOW_LIST = "not_in_allow_list"
COUNTRY_UNKNOWN = "country_unknown"  # a country rule exists but the tour's catalogue country does not resolve

# The rules in force of one partner: per scope key the approved row created last.
IN_FORCE_SQL = """
SELECT DISTINCT ON (r.scope, coalesce(r.country_code, ''), coalesce(r.trip_plan_id::text, ''))
       r.scope, r.country_code::text AS country_code, tp.source_id, r.effect
FROM booking.partner_assortment_rules r
JOIN booking.partner_price_approvals a ON a.partner_assortment_rule_id = r.id
LEFT JOIN booking.trip_plans tp ON tp.id = r.trip_plan_id
WHERE r.partner_id = $1::uuid
ORDER BY r.scope, coalesce(r.country_code, ''), coalesce(r.trip_plan_id::text, ''), r.created_at DESC, r.id DESC
"""
# The catalog country (ISO-2) of tours: catalog.v_tour.country is a catalog.v_country name since CIS 288.
TOUR_COUNTRY_SQL = """
SELECT t.source_id, c.iso2::text AS iso2
FROM catalog.v_tour t
LEFT JOIN catalog.v_country c ON lower(c.name) = lower(t.country)
WHERE t.source_system = 'cis' AND ($1::text[] IS NULL OR t.source_id = ANY($1::text[]))
"""
# S300 (AA-1189 D2 follow-up): the titles of the tours the staff preview lists as left out (the key alone means
# nothing to staff). A tour without a catalog title keeps title None; the page shows a fallback.
TOUR_TITLES_SQL = """
SELECT t.source_id, t.title FROM catalog.v_tour t
WHERE t.source_system = 'cis' AND t.source_id = ANY($1::text[])
"""
PLAN_KEYS_SQL = (
    "SELECT id::text AS id, source_id FROM booking.trip_plans WHERE id = ANY($1::uuid[]) AND source_system = 'cis'"
)


@dataclass(frozen=True)
class Assortment:
    """The rules in force of one partner. ``countries`` / ``tours``: ``{iso2 | source_id: 'allow' | 'deny'}``."""

    mode: str = MODE_ALL
    countries: Mapping[str, str] = field(default_factory=dict)
    tours: Mapping[str, str] = field(default_factory=dict)

    @property
    def restricted(self) -> bool:
        return self.mode != MODE_ALL or bool(self.countries) or bool(self.tours)

    def refusal(self, source_id: str | None, country: str | None) -> str | None:
        """None when the tour is offered, else why not (:data:`TOUR_DENIED`, :data:`COUNTRY_DENIED`,
        :data:`NOT_IN_ALLOW_LIST`, :data:`COUNTRY_UNKNOWN`). A tour whose catalogue country does not resolve is not
        offered while any country is denied (unless its own tour rule allows it), and follows the mode otherwise."""
        tour = self.tours.get(source_id) if source_id else None
        if tour is not None:
            return None if tour == ALLOW else TOUR_DENIED
        if not country and DENY in self.countries.values():
            return COUNTRY_UNKNOWN  # fail closed: a country deny cannot be checked on a tour without a known country
        place = self.countries.get(country.upper()) if country else None
        if place is not None:
            return None if place == ALLOW else COUNTRY_DENIED
        return None if self.mode == MODE_ALL else NOT_IN_ALLOW_LIST

    def offers(self, source_id: str | None, country: str | None) -> bool:
        return self.refusal(source_id, country) is None

    def rules(self) -> dict[str, Any]:
        """The contract ``Assortment`` body (booking.b2b.v1 1.13) without the partner."""
        return {
            "mode": self.mode,
            "restricted": self.restricted,
            "countries": [{"country_code": k, "effect": v} for k, v in sorted(self.countries.items())],
            "tours": [{"source_system": "cis", "source_id": k, "effect": v} for k, v in sorted(self.tours.items())],
        }


OPEN = Assortment()


def from_rows(rows: Iterable[Mapping[str, Any]]) -> Assortment:
    mode, countries, tours = MODE_ALL, {}, {}
    for r in rows:
        if r["scope"] == "mode":
            mode = r["effect"]
        elif r["effect"] == INHERIT:
            continue
        elif r["scope"] == "country" and r["country_code"]:
            countries[str(r["country_code"]).strip().upper()] = r["effect"]
        elif r["scope"] == "trip_plan" and r["source_id"]:
            tours[str(r["source_id"])] = r["effect"]
    return Assortment(mode=mode, countries=countries, tours=tours)


async def for_partner(conn: asyncpg.Connection, partner_id: str) -> Assortment:
    return from_rows(await conn.fetch(IN_FORCE_SQL, partner_id))


async def countries_of(conn: asyncpg.Connection, source_ids: Iterable[str] | None) -> dict[str, str | None]:
    """``{source_id: iso2 or None}`` of catalog tours (all of them when ``source_ids`` is None). Raises the catalog
    errors (:data:`app.catalog.destinations.CATALOG_ERRORS`) to the caller."""
    keys = None if source_ids is None else sorted({k for k in source_ids if k})
    if keys == []:
        return {}
    found = {r["source_id"]: r["iso2"] for r in await conn.fetch(TOUR_COUNTRY_SQL, keys)}
    unresolved = sum(1 for iso2 in found.values() if not iso2)
    if unresolved:  # catalog.v_tour.country is a catalog.v_country name since CIS 288; a miss is CIS data to fix
        log.warning("assortment_country_unresolved tours=%s", unresolved)
    return found


async def offered_keys(conn: asyncpg.Connection, offer: Assortment, source_ids: Iterable[str]) -> set[str]:
    """The keys of ``source_ids`` this assortment offers (all of them when it is not restricted)."""
    keys = {k for k in source_ids if k}
    if not offer.restricted or not keys:
        return keys
    try:
        country = await countries_of(conn, keys)
    except CATALOG_ERRORS:
        raise B2BError("unavailable", "the catalog is not readable right now", retry_after_s=60) from None
    return {k for k in keys if offer.offers(k, country.get(k))}


async def offered_count(conn: asyncpg.Connection, offer: Assortment) -> int:
    """How many catalog tours this (restricted) assortment offers: the M of "priced tours N of M"."""
    country = await countries_of(conn, None)
    return sum(1 for k, iso2 in country.items() if offer.offers(k, iso2))


async def keep_offered(conn: asyncpg.Connection, offer: Assortment, rows: list[Any]) -> list[Any]:
    """The rows (mappings with ``source_id``) whose tour this assortment offers, in order (all when not restricted)."""
    if not offer.restricted:
        return rows
    offered = await offered_keys(conn, offer, {r["source_id"] for r in rows})
    return [r for r in rows if r["source_id"] in offered]


async def count_or(
    conn: asyncpg.Connection, offer: Assortment, count_all: Callable[[asyncpg.Connection], Awaitable[int]]
) -> int:
    """The M of "priced tours N of M": ``count_all`` (the served catalog) when not restricted, else the offered
    catalog tours."""
    if not offer.restricted:
        return await count_all(conn)
    try:
        return await offered_count(conn, offer)
    except CATALOG_ERRORS:
        raise B2BError("unavailable", "the catalog is not readable right now", retry_after_s=60) from None


WORDS = {
    TOUR_DENIED: "is not offered to your agency",
    COUNTRY_DENIED: "is in a country not offered to your agency",
    NOT_IN_ALLOW_LIST: "is not in your agency's assortment",
    COUNTRY_UNKNOWN: "has no known country and your agency's assortment restricts countries",
}


def _plan_lines(lines: Iterable[tuple[str, str]]) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for line_ref, component_id in lines:
        try:
            prefix, ident = parse_component(component_id)
        except ValueError:
            continue  # the pricing check names it
        if prefix == PREFIX_PLAN:
            out.append((line_ref, ident))
    return out


async def refusals(conn: asyncpg.Connection, partner_id: str, lines: Iterable[tuple[str, str]]) -> list[dict[str, Any]]:
    """``lines`` = ``(line_ref, component_id)``: every ``tp:`` line (request order) whose tour the partner's
    assortment does not offer, as ``{line_ref, tour, reason}``; empty when all are offered. 503 ``unavailable`` when
    the catalog cannot be read and a rule needs a country (fail closed). An unknown plan id is left to the pricing
    check."""
    plan_lines = _plan_lines(lines)
    if not plan_lines:
        return []
    offer = await for_partner(conn, partner_id)
    if not offer.restricted:
        return []
    keys = {r["id"]: r["source_id"] for r in await conn.fetch(PLAN_KEYS_SQL, sorted({p for _, p in plan_lines}))}
    try:
        country = await countries_of(conn, keys.values())
    except CATALOG_ERRORS:
        raise B2BError("unavailable", "the catalog is not readable right now", retry_after_s=60) from None
    out = []
    for line_ref, plan_id in plan_lines:
        source_id = keys.get(plan_id)
        why = offer.refusal(source_id, country.get(source_id)) if source_id else None
        if why is not None:
            out.append({"line_ref": line_ref, "tour": {"source_system": "cis", "source_id": source_id}, "reason": why})
    return out


async def require_offered(conn: asyncpg.Connection, partner_id: str, lines: Iterable[tuple[str, str]]) -> None:
    """409 ``not_offered`` for the first ``tp:`` line whose tour the partner is not offered (:func:`refusals`)."""
    found = await refusals(conn, partner_id, lines)
    if found:
        first = found[0]
        raise B2BError(
            "not_offered",
            f"line {first['line_ref']}: tour {first['tour']['source_id']} {WORDS[first['reason']]};"
            " remove the line or offer another tour",
            tour=first["tour"],
            reason=first["reason"],
        )


# ── Staff admin: rule rows with maker-checker ───────────────────────────────────────────────────────────────────

ROWS_SQL = """
WITH in_force AS (
    SELECT DISTINCT ON (r.partner_id, r.scope, coalesce(r.country_code, ''), coalesce(r.trip_plan_id::text, '')) r.id
    FROM booking.partner_assortment_rules r
    JOIN booking.partner_price_approvals ap ON ap.partner_assortment_rule_id = r.id
    ORDER BY r.partner_id, r.scope, coalesce(r.country_code, ''), coalesce(r.trip_plan_id::text, ''),
             r.created_at DESC, r.id DESC
)
SELECT p.id::text AS id, p.partner_id::text AS partner_id, bp.agency_name, p.scope,
       p.country_code::text AS country_code, p.trip_plan_id::text AS trip_plan_id, tp.source_id, p.effect, p.note,
       p.created_at, p.created_by,
       cs.name AS created_by_name, a.approved_by, aps.name AS approved_by_name, a.approved_at,
       coalesce(a.owner_self_approved, false) AS owner_self_approved,
       CASE WHEN a.id IS NULL THEN 'pending' WHEN p.id IN (SELECT id FROM in_force) THEN 'in_force'
            ELSE 'superseded' END AS status
FROM booking.partner_assortment_rules p
JOIN booking.b2b_partners bp ON bp.id = p.partner_id
LEFT JOIN booking.trip_plans tp ON tp.id = p.trip_plan_id
LEFT JOIN booking.partner_price_approvals a ON a.partner_assortment_rule_id = p.id
LEFT JOIN booking.staff_users cs ON cs.cis_user_id = p.created_by
LEFT JOIN booking.staff_users aps ON aps.cis_user_id = a.approved_by
WHERE ($1::uuid IS NULL OR p.partner_id = $1) AND ($2::uuid IS NULL OR p.id = $2)
ORDER BY p.created_at DESC, p.id DESC
LIMIT $3
"""
APPROVAL_SQL = """
SELECT p.created_by, p.partner_id::text AS partner_id, p.scope, p.country_code, p.trip_plan_id, p.created_at,
       a.id AS approval_id,
       EXISTS (SELECT 1 FROM booking.partner_assortment_rules n
                 JOIN booking.partner_price_approvals na ON na.partner_assortment_rule_id = n.id
                WHERE n.partner_id = p.partner_id AND n.scope = p.scope
                  AND coalesce(n.country_code, '') = coalesce(p.country_code, '')
                  AND coalesce(n.trip_plan_id::text, '') = coalesce(p.trip_plan_id::text, '')
                  AND (n.created_at, n.id) > (p.created_at, p.id)) AS superseded
FROM booking.partner_assortment_rules p
LEFT JOIN booking.partner_price_approvals a ON a.partner_assortment_rule_id = p.id
WHERE p.id = $1::uuid
"""
APPROVE_SQL = (
    "INSERT INTO booking.partner_price_approvals (entity_type, partner_assortment_rule_id, approved_by,"
    " owner_self_approved) VALUES ('partner_assortment_rule', $1::uuid, $2, $3)"
)
COUNTRY_SQL = "SELECT iso2::text AS iso2, name FROM catalog.v_country WHERE iso2 = $1"


def _approval_fields(row: Any, staff: Reader, may_self: bool) -> dict[str, Any]:
    out = pricing_policy._common(row, staff)
    own = row["status"] == "pending" and row["created_by"] == owner_reader.key(staff)
    mine = own and may_self and staff.can(pricing_policy.APPROVE)
    out["can_approve"] = bool(out["can_approve"] or mine)
    out["self_approval"] = bool(mine)
    out["owner_self_approved"] = bool(row.get("owner_self_approved"))
    return out


async def _may_self(conn: asyncpg.Connection, staff: Reader, rows: Any) -> bool:
    if not any(r["status"] == "pending" and r["created_by"] == owner_reader.key(staff) for r in rows):
        return False
    return await owner_reader.may_approve_own(conn, staff, self_approval.PARTNER_PRICE)


def _row(row: Any, staff: Reader, may_self: bool = False) -> dict[str, Any]:
    return {
        **_approval_fields(row, staff, may_self),
        "partner_id": row["partner_id"],
        "agency_name": row["agency_name"],
        "scope": row["scope"],
        "country_code": row["country_code"],
        "trip_plan_id": row["trip_plan_id"],
        "source_id": row["source_id"],
        "effect": row["effect"],
        "note": row["note"],
    }


async def list_rules(
    conn: asyncpg.Connection, staff: Reader, *, partner_id: str | None = None, limit: int = MAX_ROWS
) -> list[dict[str, Any]]:
    """The assortment rules (one partner's with ``partner_id``: 404 ``partner_not_found`` for an unknown id)."""
    if partner_id is not None:
        await partners.require_exists(conn, partner_id)
    rows = await conn.fetch(ROWS_SQL, partner_id, None, min(limit, MAX_ROWS))
    may_self = await _may_self(conn, staff, rows)
    return [_row(r, staff, may_self) for r in rows]


async def _by_id(conn: asyncpg.Connection, staff: Staff, row_id: str) -> dict[str, Any]:
    row = await conn.fetchrow(ROWS_SQL, None, row_id, 1)
    if row is None:
        raise NotFound("assortment_rule_not_found", "no assortment rule with this id")
    return _row(row, staff, await _may_self(conn, staff, [row]))


def describe(scope: str, effect: str, country: str | None, source_id: str | None) -> str:
    """One line for the audit log: what the rule does."""
    if scope == "mode":
        return "every tour unless denied" if effect == MODE_ALL else "only allowed countries and tours"
    target = f"country {country}" if scope == "country" else f"tour {source_id}"
    if effect == INHERIT:
        return f"{target}: rule removed (back to the level above)"
    return f"{target}: {effect}"


def _check_shape(scope: str, effect: str, country: str | None, source_id: str | None) -> None:
    if scope not in SCOPES:
        raise Invalid("invalid_scope", "scope is mode, country or trip_plan")
    if scope == "mode":
        if effect not in MODES or country or source_id:
            raise Invalid("invalid_rule", "a mode rule is all or allow_list, with no country or tour")
    elif effect not in EFFECTS:
        raise Invalid("invalid_rule", "a country or tour rule is allow, deny or inherit")
    elif scope == "country" and (not country or source_id):
        raise Invalid("invalid_rule", "a country rule names a country_code and no tour")
    elif scope == "trip_plan" and (not source_id or country):
        raise Invalid("invalid_rule", "a tour rule names a source_id and no country")


async def create_rule(conn: asyncpg.Connection, staff: Staff, data: dict[str, Any]) -> dict[str, Any]:
    """A new pending rule row. ``data``: partner_id, scope, effect, country_code, source_id, note."""
    scope, effect = data["scope"], data["effect"]
    country = (data.get("country_code") or "").strip().upper() or None
    source_id = (data.get("source_id") or "").strip() or None
    _check_shape(scope, effect, country, source_id)
    partner = await conn.fetchrow(
        "SELECT agency_name FROM booking.b2b_partners WHERE id = $1::uuid", data["partner_id"]
    )
    if partner is None:
        raise NotFound("partner_not_found", "no B2B partner with this id")
    plan_id = None
    if source_id:
        plan_id = await conn.fetchval(
            "SELECT id::text FROM booking.trip_plans WHERE source_system = 'cis' AND source_id = $1", source_id
        )
        if plan_id is None:
            raise NotFound("trip_plan_not_found", "no trip plan for this tour key")
    if country:
        try:
            known = await conn.fetchrow(COUNTRY_SQL, country)
        except CATALOG_ERRORS:
            known = None
        if known is None:
            raise Invalid("invalid_country", f"{country} is not a catalog country (ISO 3166-1 alpha-2)")
    note = (data.get("note") or "").strip() or None
    try:
        row_id = await conn.fetchval(
            "INSERT INTO booking.partner_assortment_rules (partner_id, scope, country_code, trip_plan_id, effect, note,"
            " created_by) VALUES ($1::uuid, $2, $3, $4::uuid, $5, $6, $7) RETURNING id::text",
            data["partner_id"],
            scope,
            country,
            plan_id,
            effect,
            note,
            staff.cis_user_id,
        )
    except asyncpg.CheckViolationError:
        raise Invalid("invalid_rule", "the rule breaks a partner_assortment_rules check") from None
    row = await _by_id(conn, staff, row_id)
    what = describe(scope, effect, country, source_id)
    await audit.record(
        conn,
        actor_type="staff",
        actor_ref=staff.cis_user_id,
        action="partner_assortment_rule.created",
        entity_type=ENTITY,
        entity_id=row_id,
        after={k: row[k] for k in ("partner_id", "scope", "country_code", "source_id", "effect", "note")},
        entity_label=f"{str(partner['agency_name'])[:60]} · {what}"[:120],
        summary=f"New assortment rule for {str(partner['agency_name'])[:60]}: {what} (pending approval)",
    )
    return row


async def approve_rule(conn: asyncpg.Connection, staff: Staff, row_id: str) -> dict[str, Any]:
    """Approve one pending rule (a second person, or the business owner flagged); 409 ``superseded`` when an approved
    rule of the same scope was created after it (it would never be in force)."""
    pricing_policy.require_approve(staff)
    row = await conn.fetchrow(APPROVAL_SQL, row_id)
    if row is None:
        raise NotFound("assortment_rule_not_found", "no assortment rule with this id")
    if row["approval_id"] is not None:
        raise Conflict("already_approved", "this row is already approved")
    if row["superseded"]:
        raise Conflict("superseded", "a newer approved rule of the same scope is in force; enter a new rule instead")
    own = row["created_by"] == staff.cis_user_id
    if own and not await self_approval.may_self_approve(conn, staff, self_approval.PARTNER_PRICE):
        raise Forbidden("own_row", "maker-checker: a second person must approve a row you created")
    try:
        await conn.execute(APPROVE_SQL, row_id, staff.cis_user_id, own)
    except asyncpg.UniqueViolationError:
        raise Conflict("already_approved", "this row is already approved") from None
    except asyncpg.CheckViolationError:
        raise Forbidden("own_row", "maker-checker: a second person must approve a row you created") from None
    out = await _by_id(conn, staff, row_id)
    what = describe(out["scope"], out["effect"], out["country_code"], out["source_id"])
    await audit.record(
        conn,
        actor_type="staff",
        actor_ref=staff.cis_user_id,
        action="partner_assortment_rule.approved",
        entity_type=ENTITY,
        entity_id=row_id,
        before={"status": "pending"},
        after={"status": out["status"], "created_by": (out["created_by"] or {}).get("id"), **self_approval.flag(own)},
        entity_label=f"{str(out['agency_name'])[:60]} · {what}"[:120],
        summary=f"Approved assortment rule for {str(out['agency_name'])[:60]}: {what}{SELF_NOTE if own else ''}",
    )
    return out


async def _titles(conn: asyncpg.Connection, keys: list[str]) -> dict[str, str | None]:
    """``{source_id: title}`` of catalog tours; empty when the catalog cannot be read (the preview still answers)."""
    if not keys:
        return {}
    try:
        return {r["source_id"]: r["title"] for r in await conn.fetch(TOUR_TITLES_SQL, keys)}
    except CATALOG_ERRORS:
        log.warning("assortment_preview_titles_unavailable tours=%s", len(keys))
        return {}


async def preview(conn: asyncpg.Connection, partner_id: str) -> dict[str, Any]:
    """What the agency sees under the rules in force today: the mode, the rules, how many catalog tours it is offered
    out of all, and the tours left out by country / tour rule (at most :data:`MAX_ROWS`, with their reason and catalog
    title)."""
    partner = await conn.fetchrow(
        "SELECT id::text AS id, agency_name, status FROM booking.b2b_partners WHERE id = $1::uuid", partner_id
    )
    if partner is None:
        raise NotFound("partner_not_found", "no B2B partner with this id")
    offer = await for_partner(conn, partner_id)
    try:
        country = await countries_of(conn, None)
    except CATALOG_ERRORS:
        raise Unavailable("catalog_unavailable", "the catalog is not readable right now") from None
    hidden = []
    for key, iso2 in sorted(country.items()):
        why = offer.refusal(key, iso2)
        if why is not None:
            hidden.append({"source_id": key, "country_code": iso2, "reason": why})
    shown = hidden[:MAX_ROWS]
    titles = await _titles(conn, [h["source_id"] for h in shown])
    for h in shown:
        h["title"] = titles.get(h["source_id"])
    return {
        "partner": dict(partner),
        **offer.rules(),
        "catalog_tours": len(country),
        "offered_tours": len(country) - len(hidden),
        "unresolved_country_tours": sum(1 for iso2 in country.values() if not iso2),
        "hidden": shown,
        "hidden_truncated": len(hidden) > MAX_ROWS,
    }
