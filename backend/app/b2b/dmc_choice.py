"""Several DMCs per tour: which DMC prices an agency sees (AA-1447, bk-103; business owner 18/12/2026).

**The DMCs of a tour.** A DMC prices a whole tour through its **package** (AA-1360, :mod:`app.catalog.package_rates`:
one package service per DMC and tour key, its net rates in the DMC's supplier contracts). The tour's **chosen DMC** is
the one whose package is linked to the tour and prices it today (:func:`app.catalog.package_rates.priced_by_package`);
staff choose another with :func:`set_tour` (:func:`app.catalog.package_rates.choose`, audited, the tour recomputed).
The tour's other DMCs are the active, not hidden suppliers whose active package for the tour has a published adult
rate in the readiness horizon (:mod:`app.catalog.rate_horizon`). A tour priced by its components or by a hand price
version has no DMC choice (none of this applies; its line names no DMC).

**What an agency sees** (:func:`resolve`, pure):

- the tour's ``trip_plans.dmc_display``: ``one`` (the default: the chosen DMC only) or ``all`` (the chosen DMC first,
  then every other DMC of the tour);
- an agency override (``booking.partner_dmc_display``) beats it: a row for that tour beats the agency's every-tour row.
  An override's ``dmc_display`` replaces the tour's; a one-tour ``one`` row may name the DMC that agency is shown
  (``supplier_id``) instead of the chosen one.
- The first option is the agency's **default** (a quote line naming no DMC is priced by it). When the DMC an override
  names has no ready package, the agency is offered **no** option for the tour (a quote line is 422 ``invalid``):
  never a fallback to a DMC AA did not choose for that agency.

**Hidden stays hidden.** Every agency surface asks :func:`for_partner`: ``GET /products`` lists only the agency's
options (``price_options``); ``POST /quotes`` and the staff desk's entries for the agency (:func:`ask_lines`) accept
only one of its ``price_option_ref`` (anything else, a hidden DMC's included, is the same 422 ``invalid`` as an unknown
ref) and price a line naming none by the default; the tariff prices each row by the agency's options only. An option's
ref is opaque (:func:`option_ref`): the agency API never carries the DMC's identity (name, code or id; root ADR 0024
d13 and the contract's field policy), so an option is told apart by its price only. The agency price keeps AA's margin
rules whichever DMC prices it: the same quote engine prices every option.

**Audit.** Every change of a tour's choice and of an agency override writes ``booking.audit_logs`` with before and
after (``trip_plan.dmc_display_set``, ``partner_dmc_display.set`` / ``.removed``); a change of the chosen DMC also
writes the package link's own ``trip_plan.package_set`` row. Staff routes: ``app.routers.agency_pricing``
(``pricing.read`` / ``pricing.write``).
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from typing import Any

import asyncpg

from app import audit, simulated
from app.auth.staff import Staff
from app.b2b import hotel_choice, quotes, sale_dmc
from app.b2b.components import PREFIX_PLAN, PREFIX_ROOM, PREFIX_SERVICE, ask_from_request, parse_component
from app.b2b.errors import B2BError
from app.catalog import cost_sheet, package_rates
from app.catalog.rate_horizon import rated_items
from app.errors import Invalid, NotFound

ONE = "one"
ALL = "all"
MODES = (ONE, ALL)
NOTE_MAX = 500  # technical-constant: the partner_dmc_display_note_chk bound (bk-103)
REF_PREFIX = "opt_"

# Every DMC with an active package for the tours (the chosen one is added from the link even when its supplier is
# hidden: it prices the tour today), with the tour's choice.
CANDIDATES_SQL = """
SELECT p.id::text AS plan_id, p.dmc_display, s.id::text AS service_id, s.supplier_id::text AS supplier_id,
       s.status AS service_status, sp.company_name, sp.code AS supplier_code, sp.status AS supplier_status,
       sp.hidden_at IS NOT NULL AS hidden
FROM booking.trip_plans p
JOIN booking.services s ON s.service_type = 'package' AND s.source_id = p.source_id
JOIN booking.suppliers sp ON sp.id = s.supplier_id
WHERE p.source_system = 'cis' AND p.id = ANY($1::uuid[])
ORDER BY p.id, lower(sp.company_name), s.id
"""
OVERRIDES_SQL = """
SELECT id::text AS id, partner_id::text AS partner_id, trip_plan_id::text AS trip_plan_id, dmc_display,
       supplier_id::text AS supplier_id, note, updated_by, updated_at
FROM booking.partner_dmc_display
WHERE partner_id = $1::uuid AND (trip_plan_id IS NULL OR trip_plan_id = ANY($2::uuid[]))
"""
PLAN_SQL = """
SELECT id::text AS id, source_id, dmc_display FROM booking.trip_plans WHERE source_system = 'cis' AND source_id = $1
"""
PARTNER_SQL = "SELECT agency_name FROM booking.b2b_partners WHERE id = $1::uuid"
LIST_OVERRIDES_SQL = """
SELECT o.id::text AS id, o.partner_id::text AS partner_id, o.trip_plan_id::text AS trip_plan_id,
       p.source_id, o.dmc_display, o.supplier_id::text AS supplier_id, sp.company_name AS supplier_name,
       o.note, o.updated_by, o.updated_at
FROM booking.partner_dmc_display o
LEFT JOIN booking.trip_plans p ON p.id = o.trip_plan_id
LEFT JOIN booking.suppliers sp ON sp.id = o.supplier_id
WHERE ($1::uuid IS NULL OR o.partner_id = $1::uuid) AND ($2::uuid IS NULL OR o.trip_plan_id = $2::uuid)
ORDER BY o.partner_id, p.source_id NULLS FIRST
"""
UPSERT_SQL = """
INSERT INTO booking.partner_dmc_display (partner_id, trip_plan_id, dmc_display, supplier_id, note, updated_by)
VALUES ($1::uuid, $2::uuid, $3, $4::uuid, $5, $6)
ON CONFLICT (partner_id, trip_plan_id) DO UPDATE
   SET dmc_display = EXCLUDED.dmc_display, supplier_id = EXCLUDED.supplier_id, note = EXCLUDED.note,
       updated_by = EXCLUDED.updated_by, updated_at = now()
RETURNING id::text AS id
"""
ONE_OVERRIDE_SQL = """
SELECT id::text AS id, partner_id::text AS partner_id, trip_plan_id::text AS trip_plan_id, dmc_display,
       supplier_id::text AS supplier_id, note
FROM booking.partner_dmc_display
WHERE partner_id = $1::uuid AND trip_plan_id IS NOT DISTINCT FROM $2::uuid
FOR UPDATE
"""
OVERRIDE_BY_ID_SQL = """
SELECT id::text AS id, partner_id::text AS partner_id, trip_plan_id::text AS trip_plan_id, dmc_display,
       supplier_id::text AS supplier_id, note
FROM booking.partner_dmc_display WHERE id = $1::uuid FOR UPDATE
"""


# ── Pure part ────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Dmc:
    """A DMC of a tour: its supplier, its package service and its company name (staff only unless the setting)."""

    supplier_id: str
    service_id: str
    name: str
    code: str | None = None


@dataclass(frozen=True)
class TourDmcs:
    """One tour priced by a DMC package: its choice, its chosen DMC (the linked package) and every DMC with a ready
    package (the chosen one first)."""

    plan_id: str
    dmc_display: str
    chosen: str
    dmcs: tuple[Dmc, ...]


@dataclass(frozen=True)
class Override:
    trip_plan_id: str | None
    dmc_display: str
    supplier_id: str | None = None


@dataclass(frozen=True)
class Option:
    """One DMC price an agency is offered for a tour; ``default`` prices a quote line that names no DMC. AA-1448: or
    one hotel source price of a tour priced by components (no supplier; ``hotel_swaps`` = the AA hotel nights, () =
    the DMC hotels)."""

    ref: str
    supplier_id: str
    service_id: str
    name: str
    default: bool
    hotel_swaps: tuple[tuple[int, str], ...] = ()


def option_ref(plan_id: str, supplier_id: str) -> str:
    """The opaque, stable reference of one DMC price option of one tour on the agency API (never the supplier's id,
    code or name)."""
    digest = hashlib.sha256(f"aa-1447:{plan_id}:{supplier_id}".encode()).hexdigest()
    return REF_PREFIX + digest[:20]


def pick_override(plan_id: str, overrides: Sequence[Override]) -> Override | None:
    """The override in force for one tour: the agency's row for that tour, else its every-tour row, else None."""
    tour = next((o for o in overrides if o.trip_plan_id == plan_id), None)
    return tour or next((o for o in overrides if o.trip_plan_id is None), None)


def resolve(tour: TourDmcs, override: Override | None) -> list[Option]:
    """The options one agency is offered for one tour (see the module doc): the default first; empty when the DMC
    the override names has no ready package."""
    mode = override.dmc_display if override is not None else tour.dmc_display
    default_id = override.supplier_id if override is not None and override.supplier_id else tour.chosen
    by_id = {d.supplier_id: d for d in tour.dmcs}
    first = by_id.get(default_id)
    if first is None:
        return []
    shown = [first] + ([d for d in tour.dmcs if d.supplier_id != default_id] if mode == ALL else [])
    return [
        Option(option_ref(tour.plan_id, d.supplier_id), d.supplier_id, d.service_id, d.name, n == 0)
        for n, d in enumerate(shown)
    ]


def option_out(option: Option) -> dict[str, Any]:
    """One option as the agency API shows it (contract ``PriceOption``): no DMC identity."""
    return {"price_option_ref": option.ref, "default": option.default}


def tours_of(rows: Sequence[Mapping[str, Any]], packaged: Mapping[str, package_rates.PlanPackage],
             rated: set[str]) -> dict[str, TourDmcs]:  # fmt: skip
    """``{plan id: TourDmcs}`` of the packaged plans from :data:`CANDIDATES_SQL` rows: the chosen DMC (the linked
    package, whatever its supplier's state) first, then every other DMC whose active supplier, not hidden, has an
    active package with a rate in the horizon (``rated``: the package service ids)."""
    out: dict[str, TourDmcs] = {}
    by_plan: dict[str, list[Mapping[str, Any]]] = {}
    for r in rows:
        by_plan.setdefault(r["plan_id"], []).append(r)
    for plan_id, pkg in packaged.items():
        plan_rows = by_plan.get(plan_id, [])
        mode = next((r["dmc_display"] for r in plan_rows), ONE)
        chosen_row = next((r for r in plan_rows if r["service_id"] == pkg.service_id), None)
        chosen = Dmc(pkg.supplier_id, pkg.service_id, _name(chosen_row), _code(chosen_row))
        others = [
            Dmc(r["supplier_id"], r["service_id"], _name(r), _code(r))
            for r in plan_rows
            if r["supplier_id"] != pkg.supplier_id
            and r["service_status"] == "active"
            and r["supplier_status"] == "active"
            and not r["hidden"]
            and r["service_id"] in rated
        ]
        out[plan_id] = TourDmcs(plan_id, mode if mode in MODES else ONE, pkg.supplier_id, (chosen, *others))
    return out


def _name(row: Mapping[str, Any] | None) -> str:
    return str(row["company_name"]) if row is not None and row["company_name"] else ""


def _code(row: Mapping[str, Any] | None) -> str | None:
    return str(row["supplier_code"]) if row is not None and row["supplier_code"] else None


def plan_of(component_id: str) -> str | None:
    try:
        prefix, ident = parse_component(component_id)
    except ValueError:
        return None
    return ident if prefix == PREFIX_PLAN else None


# ── Reads ────────────────────────────────────────────────────────────────────


async def tours(conn: asyncpg.Connection, plan_ids: Sequence[str], on: date) -> dict[str, TourDmcs]:
    """``{plan id: TourDmcs}`` of the plans priced by a DMC package on ``on`` (three queries whatever the count)."""
    plans = sorted(set(plan_ids))
    if not plans:
        return {}
    packaged = {p: pkg for p, pkg in (await package_rates.priced_by_package(conn, plans, on)).items() if pkg.active}
    if not packaged:
        return {}
    rows = await conn.fetch(CANDIDATES_SQL, sorted(packaged))
    services = sorted({r["service_id"] for r in rows})
    spans = await conn.fetch(cost_sheet.SPANS_SQL, [], services) if services else []
    return tours_of(rows, packaged, set(rated_items(spans, on)))


async def overrides_of(conn: asyncpg.Connection, partner_id: str, plan_ids: Sequence[str]) -> list[Override]:
    rows = await conn.fetch(OVERRIDES_SQL, partner_id, sorted(set(plan_ids)))
    return [Override(r["trip_plan_id"], r["dmc_display"], r["supplier_id"]) for r in rows]


async def offer(
    conn: asyncpg.Connection, partner_id: str, plan_ids: Sequence[str], on: date
) -> dict[str, tuple[TourDmcs, list[Option]]]:
    """``{plan id: (the tour's DMCs, the options one agency is offered)}`` for the given plans priced by a DMC package
    (a plan missing from the answer has no DMC choice). AA-1448: a plan priced by components with AA hotel options
    (:func:`app.b2b.hotel_choice.offers`) is answered too, with no DMC (``chosen`` empty) and its hotel options."""
    found = await tours(conn, plan_ids, on)
    out: dict[str, tuple[TourDmcs, list[Option]]] = {}
    if found:
        overrides = await overrides_of(conn, partner_id, list(found))
        out = {plan: (tour, resolve(tour, pick_override(plan, overrides))) for plan, tour in found.items()}
    hotels = await hotel_choice.offers(conn, partner_id, [p for p in plan_ids if p not in found], on)
    for plan, offered in hotels.items():
        options = [Option(o.ref, "", "", "", o.default, o.swaps) for o in offered]
        out[plan] = (TourDmcs(plan, ONE, "", ()), options)
    return out


async def for_partner(
    conn: asyncpg.Connection, partner_id: str, plan_ids: Sequence[str], on: date
) -> dict[str, list[Option]]:
    """``{plan id: options}`` one agency is offered (:func:`offer`)."""
    return {plan: options for plan, (_, options) in (await offer(conn, partner_id, plan_ids, on)).items()}


async def pick_for_quote(
    conn: asyncpg.Connection,
    partner_id: str,
    lines: Sequence[tuple[str, str, str | None]],
    on: date,
    *,
    offered: Mapping[str, list[Option]] | None = None,
) -> dict[str, Option]:
    """``{line_ref: option}`` for the agency's ``(line_ref, component_id, price_option_ref)`` quote lines on tours
    priced by a DMC package: the named option, else the agency's default. B2BError 422 ``invalid`` for a ref that is
    not one of the agency's options for that tour (unknown and hidden alike), a ref on a line with no DMC choice, and
    a tour the agency is offered no DMC price for. ``offered``: :func:`for_partner` when the caller already read it."""
    plans = {ref: p for ref, component_id, _ in lines if (p := plan_of(component_id))}
    if offered is None:
        offered = await for_partner(conn, partner_id, list(plans.values()), on)
    out: dict[str, Option] = {}
    for ref, _component_id, asked in lines:
        plan = plans.get(ref)
        if plan is None or plan not in offered:
            if asked is not None:
                raise B2BError("invalid", f"line {ref}: price_option_ref is not offered for this line")
            continue
        options = offered[plan]
        if not options:
            raise B2BError("invalid", f"line {ref}: no DMC price is offered for this tour; ask AA")
        pick = next((o for o in options if o.ref == asked), None) if asked is not None else options[0]
        if pick is None:
            raise B2BError("invalid", f"line {ref}: price_option_ref is not offered for this line")
        out[ref] = pick
    return out


def withdrawn_of(
    asked: Sequence[tuple[str, str, str | None]],
    offered: Mapping[str, list[Option]],
    known: Mapping[str, set[str]],
) -> dict[str, list[Option]]:
    """AA-1466: ``{line_ref: the tour's options the agency may pick now}`` of the lines naming a price option AA no
    longer offers it: a ref that was an option of that tour (a DMC with a package for it, :data:`CANDIDATES_SQL`,
    whatever its state now) but is not among the agency's options today. Any other ref stays the 422 of
    :func:`pick_for_quote` (an unknown ref and a hidden DMC's alike)."""
    out: dict[str, list[Option]] = {}
    for line_ref, component_id, ref in asked:
        plan = plan_of(component_id)
        if ref is None or plan is None:
            continue
        options = offered.get(plan) or []
        if any(o.ref == ref for o in options):
            continue
        if ref in known.get(plan, set()):
            out[line_ref] = list(options)
    return out


async def known_refs(conn: asyncpg.Connection, plan_ids: Sequence[str]) -> dict[str, set[str]]:
    """AA-1466: ``{plan id: every option ref the tour ever had}`` (one per DMC with a package for it, any state)."""
    ids = sorted(set(plan_ids))
    out: dict[str, set[str]] = {}
    for r in await conn.fetch(CANDIDATES_SQL, ids) if ids else []:
        out.setdefault(r["plan_id"], set()).add(option_ref(r["plan_id"], r["supplier_id"]))
    return out


async def ask_lines(
    conn: asyncpg.Connection,
    partner_id: str,
    lines: Sequence[Any],
    on: date,
    *,
    repick: bool = False,
) -> tuple[list[quotes.AskLine], dict[str, Option], dict[str, list[Option]]]:
    """The quote engine's lines for one agency's ``QuoteLineRequest`` lines, and ``{line_ref: option}``: a tp: line
    of a tour priced by DMC packages is priced by the option it names, else the agency's default
    (:func:`pick_for_quote`, its 422s). The agency's own quote and the staff desk's entries for that agency alike, so a
    DMC hidden from the agency never prices a quote, hold, booking or invoice the agency API shows it.

    Third: ``{line_ref: options}`` (AA-1466, ``repick``: the agency's ``POST /quotes`` only): a line naming an option
    AA no longer offers (:func:`withdrawn_of`) is left out of the engine's lines, with the options the agency may pick
    now; it is never priced at another option (no price switch). Without ``repick`` (the staff desk) it stays 422."""
    asked = [(x.line_ref, x.component_id, x.price_option_ref) for x in lines]
    offered: dict[str, list[Option]] | None = None
    withdrawn: dict[str, list[Option]] = {}
    if repick:
        plans = sorted({p for _, c, ref in asked if ref is not None and (p := plan_of(c))})
        if plans:
            offered = await for_partner(conn, partner_id, [p for _, c, _ in asked if (p := plan_of(c))], on)
            withdrawn = withdrawn_of(asked, offered, await known_refs(conn, plans))
            asked = [a for a in asked if a[0] not in withdrawn]
            lines = [x for x in lines if x.line_ref not in withdrawn]
    picked = await pick_for_quote(conn, partner_id, asked, on, offered=offered)
    out: list[quotes.AskLine] = []
    for line in lines:
        ask = ask_from_request(line)
        if (option := picked.get(line.line_ref)) is not None:
            ask = replace(ask, dmc_supplier_id=option.supplier_id or None, hotel_swaps=option.hotel_swaps)
        out.append(quotes.AskLine(ask=ask, rooms=[r.model_dump() for r in line.rooms], departure_id=line.departure_id))
    return out, picked, withdrawn


def name_options(quote: dict[str, Any], picked: Mapping[str, Option]) -> dict[str, Any]:
    """The agency's quote answer with each picked line's ``price_option_ref`` (never the DMC's identity)."""
    for line in quote["lines"]:
        if (option := picked.get(line["line_ref"])) is not None:
            line["price_option_ref"] = option.ref
    return quote


async def finish_quote(
    pool: asyncpg.Pool,
    lines: Sequence[Any],
    quote: dict[str, Any],
    picked: Mapping[str, Option],
    *,
    withdrawn: Mapping[str, list[Option]] | None = None,
    partner_id: str = "",
) -> dict[str, Any]:
    """:func:`name_options`, and (1.25, AA-1471) each line's ``simulated_label``: its price version is simulated, its
    tour has a simulated price, or its room or service is the synthetic supply's. (1.26, AA-1466) the lines that wait
    for a new pick (``withdrawn``, :func:`ask_lines`): ``lines_to_repick`` (:func:`app.b2b.repick.lines_out`)."""
    if withdrawn:
        from app.b2b import repick  # noqa: PLC0415 — repick imports this module

        waiting = [x for x in lines if x.line_ref in withdrawn]
        quote["lines_to_repick"] = await repick.lines_out(pool, partner_id, quote["currency"], waiting, withdrawn)
    asked = {x.line_ref: parse_component(x.component_id) for x in lines}
    ids = {
        prefix: [i for p, i in asked.values() if p == prefix] for prefix in (PREFIX_PLAN, PREFIX_ROOM, PREFIX_SERVICE)
    }
    async with pool.acquire() as conn:
        labels = await simulated.plan_labels(conn, ids[PREFIX_PLAN])
        labels |= await simulated.item_labels(conn, ids[PREFIX_ROOM], ids[PREFIX_SERVICE])
        for line in quote["lines"]:
            line["simulated_label"] = labels.get(asked[line["line_ref"]][1])
        await simulated.label_versions(conn, quote["lines"])
    return name_options(quote, picked)


# ── Staff: the tour's choice ─────────────────────────────────────────────────


async def _plan(conn: asyncpg.Connection, source_id: str) -> Mapping[str, Any]:
    plan = await conn.fetchrow(PLAN_SQL, source_id)
    if plan is None:
        raise NotFound("trip_plan_not_found", "no trip plan for this tour key")
    return plan


async def tour_view(conn: asyncpg.Connection, source_id: str, on: date) -> dict[str, Any]:
    """Staff read of one tour: its choice, its chosen DMC, every DMC with a ready package and the agency overrides
    for this tour. ``priced_by_package`` false = the tour has no DMC choice (components or a hand price version)."""
    plan = await _plan(conn, source_id)
    found = (await tours(conn, [plan["id"]], on)).get(plan["id"])
    overrides = [dict(r) for r in await conn.fetch(LIST_OVERRIDES_SQL, None, plan["id"])]
    return {
        "source_id": plan["source_id"],
        "trip_plan_id": plan["id"],
        "dmc_display": plan["dmc_display"],
        "priced_by_package": found is not None,
        "simulated_label": (await simulated.plan_labels(conn, [plan["id"]])).get(plan["id"]),  # AA-1471
        "chosen_supplier_id": found.chosen if found else None,
        "dmcs": [
            {
                "supplier_id": d.supplier_id,
                "supplier_code": d.code,
                "name": d.name,
                "service_id": d.service_id,
                "chosen": found.chosen == d.supplier_id,
            }
            for d in (found.dmcs if found else ())
        ],  # fmt: skip
        "overrides": overrides,
    }


async def set_tour(
    conn: asyncpg.Connection, staff: Staff, source_id: str, data: Mapping[str, Any], on: date
) -> dict[str, Any]:
    """Set one tour's ``dmc_display`` and, with ``supplier_id``, its chosen DMC (that DMC's ready package becomes the
    tour's price source: :func:`app.catalog.package_rates.choose`). Audited before / after. Call inside a
    transaction."""
    mode = data.get("dmc_display")
    if mode not in MODES:
        raise Invalid("invalid", "dmc_display is one or all")
    plan = await conn.fetchrow(PLAN_SQL + " FOR UPDATE", source_id)
    if plan is None:
        raise NotFound("trip_plan_not_found", "no trip plan for this tour key")
    before = await tours(conn, [plan["id"]], on)
    chosen_before = before[plan["id"]].chosen if plan["id"] in before else None
    supplier = data.get("supplier_id")
    if supplier and supplier != chosen_before:
        await sale_dmc.require_no_live_sale(conn, [plan["id"]], on)  # AA-1466: never under an agency's hold
        service_id = await conn.fetchval(
            "SELECT id::text FROM booking.services WHERE supplier_id = $1::uuid AND service_type = 'package'"
            " AND source_id = $2",
            supplier,
            plan["source_id"],
        )
        if service_id is None:
            raise Invalid("dmc_not_ready", "this DMC has no package for the tour")
        await package_rates.choose(conn, staff, service_id)
    if mode != plan["dmc_display"]:
        await conn.execute("UPDATE booking.trip_plans SET dmc_display = $2 WHERE id = $1::uuid", plan["id"], mode)
    after_chosen = supplier or chosen_before
    if mode != plan["dmc_display"] or after_chosen != chosen_before:
        await audit.record(
            conn,
            actor_type="staff",
            actor_ref=staff.cis_user_id,
            action="trip_plan.dmc_display_set",
            entity_type="trip_plan",
            entity_id=plan["id"],
            before={"dmc_display": plan["dmc_display"], "chosen_supplier_id": chosen_before},
            after={"dmc_display": mode, "chosen_supplier_id": after_chosen},
            entity_label=plan["source_id"][:80],
            summary=f"DMC prices shown to agencies: {mode}",
        )
    return await tour_view(conn, source_id, on)


# ── Staff: agency overrides ──────────────────────────────────────────────────


async def _partner(conn: asyncpg.Connection, partner_id: str) -> Mapping[str, Any]:
    partner = await conn.fetchrow(PARTNER_SQL, partner_id)
    if partner is None:
        raise NotFound("partner_not_found", "no B2B partner with this id")
    return partner


async def list_overrides(conn: asyncpg.Connection, partner_id: str) -> list[dict[str, Any]]:
    """One agency's overrides (404 ``partner_not_found`` for an id that is no B2B partner, never an empty list)."""
    await _partner(conn, partner_id)
    return [dict(r) for r in await conn.fetch(LIST_OVERRIDES_SQL, partner_id, None)]


def _override_state(row: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {k: row[k] for k in ("trip_plan_id", "dmc_display", "supplier_id", "note")}


async def set_override(conn: asyncpg.Connection, staff: Staff, data: Mapping[str, Any]) -> dict[str, Any]:
    """Create or replace one agency's override for one tour (``source_id``) or every tour (none). Audited before /
    after. Call inside a transaction."""
    partner = await _partner(conn, data["partner_id"])
    mode = data.get("dmc_display")
    if mode not in MODES:
        raise Invalid("invalid", "dmc_display is one or all")
    note = (data.get("note") or "").strip() or None
    if note is not None and len(note) > NOTE_MAX:
        raise Invalid("invalid", f"note is at most {NOTE_MAX} characters")
    source_id = (data.get("source_id") or "").strip() or None
    supplier = data.get("supplier_id")
    plan_id = (await _plan(conn, source_id))["id"] if source_id else None
    if supplier and (plan_id is None or mode != ONE):
        raise Invalid("invalid", "supplier_id is only for one tour in mode one")
    if supplier:
        known = await conn.fetchval(
            "SELECT 1 FROM booking.services s JOIN booking.trip_plans p ON p.source_id = s.source_id"
            " WHERE p.id = $1::uuid AND s.supplier_id = $2::uuid AND s.service_type = 'package'",
            plan_id,
            supplier,
        )
        if not known:
            raise Invalid("dmc_not_ready", "this DMC has no package for the tour")
    before = await conn.fetchrow(ONE_OVERRIDE_SQL, data["partner_id"], plan_id)
    row_id = await conn.fetchval(UPSERT_SQL, data["partner_id"], plan_id, mode, supplier, note, staff.cis_user_id)
    after = {"trip_plan_id": plan_id, "dmc_display": mode, "supplier_id": supplier, "note": note}
    await audit.record(
        conn,
        actor_type="staff",
        actor_ref=staff.cis_user_id,
        action="partner_dmc_display.set",
        entity_type="b2b_partner",
        entity_id=data["partner_id"],
        before=_override_state(before),
        after=after,
        entity_label=str(partner["agency_name"])[:200],
        summary=f"DMC prices shown to the agency for {source_id or 'every tour'}: {mode}",
    )
    return {"id": row_id, "partner_id": data["partner_id"], "source_id": source_id, **after}


async def remove_override(conn: asyncpg.Connection, staff: Staff, override_id: str) -> dict[str, Any]:
    """Remove one override (the tour's or the agency's every-tour choice applies again). Audited."""
    row = await conn.fetchrow(OVERRIDE_BY_ID_SQL, override_id)
    if row is None:
        raise NotFound("override_not_found", "no such DMC override")
    partner = await _partner(conn, row["partner_id"])
    await conn.execute("DELETE FROM booking.partner_dmc_display WHERE id = $1::uuid", override_id)
    await audit.record(
        conn,
        actor_type="staff",
        actor_ref=staff.cis_user_id,
        action="partner_dmc_display.removed",
        entity_type="b2b_partner",
        entity_id=row["partner_id"],
        before=_override_state(row),
        after=None,
        entity_label=str(partner["agency_name"])[:200],
        summary="DMC override removed",
    )
    return {"id": override_id, "removed": True}
