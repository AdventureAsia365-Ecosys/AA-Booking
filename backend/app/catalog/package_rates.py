"""DMC package rates (AA-1360, bk-082; Jira PR-33 pipeline step 0): a ground handler (DMC) prices a whole tour as one
package, with no day-by-day breakdown into hotels and services.

**Model.** A package is a service of the DMC (``booking.services.service_type = 'package'``, one per DMC and tour:
``source_id`` = the tour key, priced per person; bk-082 checks it) with net rates in the DMC's supplier contract like
any other service: the ``adult`` rate is the net per person **sharing a twin room**, ``single_supplement`` the extra per
traveller in a single room, ``child`` / ``infant`` rates (with an age band when the DMC gives one) as on any per-person
service, each by season and validity, published by a second person (maker-checker). A rate sheet's ``Package`` sheet
creates the package service and its rates in a **draft** contract (:mod:`app.supply.rate_sheet_package`); the service
starts ``active`` only for a holder of ``supplier.activate`` (as any new service, AA-1155 T4.1), and an import never
changes the status of an existing one. A draft never changes how a live tour prices: the tour gets the package as one
component on day 1 (:data:`PACKAGE_DAY`) only when the package is **ready** (:func:`link_ready`: the service is active
and has a published adult rate from today to the readiness horizon), checked when its contract is published
(:func:`publish_contract`, from ``app.suppliers.service``) and when the package service is activated
(``app.supply.records.set_status``). A tour holds at most one package component: its **chosen DMC** (AA-1447). A
ready package of a new DMC replaces the old link (audited) only when the linked package is no longer ready (inactive,
or no published adult rate in the horizon); otherwise the tour has one DMC more, offered to agencies per the tour's
and the agency's choice (:mod:`app.b2b.dmc_choice`), and staff move the tour to it with :func:`choose`. The admin
component editor never sets or removes a package, and the generic service editor never changes a package's type,
unit, tour key or title (``package_managed_by_rate_sheet``).

**One-step approval** (AA-1380, the S304 data-entry plan slice S2): publishing a draft is the one approval of its new
DMC packages. :func:`publish_contract` runs in the publish's transaction: each package service of the contract that
still waits for its first approval (``inactive`` and never activated or deactivated since it was created, read from
its audit rows: an approver's deactivation is never undone) becomes ``active`` (audited ``service.activated``,
``with_contract``, ``owner_self_approved`` when the publish was the business owner's self-approval), each ready package
is linked to its tour (AA-1447: unless the tour keeps another DMC's ready package, see above), and the linked tours are
recomputed at once (at most :data:`MAX_RECOMPUTE`; the nightly
``bk_price_recompute`` job does the rest), so they show as priced right after the publish. The maker-checker rule is
the contract's (its writers never publish it, 403 ``maker_checker``); activating still needs ``supplier.activate``,
so a publisher without it leaves the packages waiting (``waiting`` in the answer) for an approver.

**Precedence** (:func:`effective`): a package and component pricing are never counted together for the same tour.
A tour whose only component is its package is priced by the package. A tour with a package **and** other components
is priced by the package while the package has a published adult rate on some day from today to 365 days ahead
(the readiness horizon, :mod:`app.catalog.rate_horizon`), else by its other components, and the unused set counts
nowhere (cost sheet, readiness, can-operate check, quote). A quote date the chosen package has no rate for is refused
(422); it never falls back to the components. The cost sheet, the readiness report, the can-operate check and the
quote all take the decision through :func:`effective` on the same horizon, so they cannot disagree.

**Supply feed.** Package services stay out of the CIS supply feed (bk-082): they are a price anchor, not content.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Container, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

import asyncpg

from app import audit
from app.auth import self_approval
from app.auth.staff import Staff
from app.catalog import cost_sheet
from app.catalog.rate_horizon import rated_items
from app.errors import Invalid

log = logging.getLogger(__name__)

PACKAGE = "package"
SINGLE_SUPPLEMENT = "single_supplement"
PACKAGE_DAY = 1
TITLE_MAX = 200  # technical-constant: the services_title_chk bound (bk-010)
MAX_RECOMPUTE = 50  # technical-constant: tours recomputed inside one publish request; the nightly job does the rest
# A package service still waiting for its first approval: inactive, and no approver ever decided its status.
WAITS_FIRST_APPROVAL = """s.status = 'inactive' AND NOT EXISTS (SELECT 1 FROM booking.audit_logs l
    WHERE l.entity_type = 'service' AND l.entity_id = s.id AND l.action = ANY(ARRAY['service.activated',
    'service.deactivated']))"""

# The package component of each plan (the oldest when an old row left two) and whether the plan has other components.
PLAN_PACKAGES_SQL = """
SELECT DISTINCT ON (c.trip_plan_id)
       c.trip_plan_id::text AS plan_id, s.id::text AS service_id, s.supplier_id::text AS supplier_id, s.status,
       EXISTS (SELECT 1 FROM booking.trip_plan_components o
               LEFT JOIN booking.services os ON os.id = o.service_id
               WHERE o.trip_plan_id = c.trip_plan_id AND os.service_type IS DISTINCT FROM 'package') AS others
FROM booking.services s
JOIN booking.trip_plan_components c ON c.service_id = s.id
WHERE s.service_type = 'package' AND c.trip_plan_id = ANY($1::uuid[])
ORDER BY c.trip_plan_id, c.created_at, s.id
"""
FIND_SQL = """
SELECT id::text AS id, status FROM booking.services
WHERE supplier_id = $1::uuid AND service_type = 'package' AND source_id = $2
"""
# A package title the DMC already uses (services_supplier_title_place_uq: supplier, type, lower(btrim(title)), place).
TITLE_TAKEN_SQL = """
SELECT 1 FROM booking.services
WHERE supplier_id = $1::uuid AND service_type = 'package' AND lower(btrim(title)) = lower(btrim($2))
  AND destination_id IS NULL
"""
INSERT_SQL = """
INSERT INTO booking.services (supplier_id, service_type, title, unit, source_system, source_id, status, created_by,
                              updated_by)
VALUES ($1::uuid, 'package', $2, 'person', 'cis', $3, $5, $4, $4)
RETURNING id::text, code
"""
# The package services a contract has rates for, and whether each still waits for its first approval (AA-1380).
CONTRACT_PACKAGES_SQL = f"""
SELECT DISTINCT s.id::text AS service_id, s.code, s.title, s.status, s.source_id AS tour_key,
       ({WAITS_FIRST_APPROVAL}) AS waiting
FROM booking.supplier_rates x
JOIN booking.services s ON s.id = x.service_id AND s.service_type = 'package'
WHERE x.supplier_contract_id = $1::uuid
ORDER BY 1
"""  # noqa: S608 — WAITS_FIRST_APPROVAL is a constant
LINKED_PLANS_SQL = """
SELECT DISTINCT p.id::text AS id FROM booking.services s
JOIN booking.trip_plans p ON p.source_system = 'cis' AND p.source_id = s.source_id
WHERE s.id = ANY($1::uuid[]) ORDER BY 1
"""
SERVICE_SQL = """
SELECT s.id::text AS service_id, s.supplier_id::text AS supplier_id, s.source_id, s.status, s.service_type,
       p.id::text AS plan_id
FROM booking.services s
LEFT JOIN booking.trip_plans p ON p.source_system = 'cis' AND p.source_id = s.source_id
WHERE s.id = $1::uuid
"""
ACTIVE_SQL = "SELECT id::text AS id FROM booking.services WHERE id = ANY($1::uuid[]) AND status = 'active'"
PLAN_LINKS_SQL = """
SELECT c.id::text AS id, c.service_id::text AS service_id FROM booking.trip_plan_components c
JOIN booking.services s ON s.id = c.service_id AND s.service_type = 'package'
WHERE c.trip_plan_id = $1::uuid
"""


def is_package(service_type: Any) -> bool:
    return service_type == PACKAGE


def _field(item: Any, name: str) -> Any:
    return item.get(name) if isinstance(item, Mapping) else getattr(item, name, None)


def effective[T](components: Sequence[T], rated: Container[str]) -> list[T]:
    """The components that price the tour (see the module doc): the package alone, or the other components alone.
    ``components`` are rows or objects with ``service_type`` and ``service_id``; ``rated`` = the item ids with a
    published adult rate in the horizon."""
    packages = [c for c in components if is_package(_field(c, "service_type"))]
    if not packages:
        return list(components)
    others = [c for c in components if not is_package(_field(c, "service_type"))]
    if not others or _field(packages[0], "service_id") in rated:
        return packages[:1]
    return others


def package_only(components: Sequence[Any]) -> bool:
    """The tour is priced by its package alone (no night, transfer or guide rule applies to it)."""
    return bool(components) and all(is_package(_field(c, "service_type")) for c in components)


@dataclass(frozen=True)
class PlanPackage:
    """The package that prices a plan (only plans :func:`effective` gives to their package)."""

    plan_id: str
    service_id: str
    supplier_id: str
    active: bool


async def priced_by_package(conn: asyncpg.Connection, plan_ids: Sequence[str], on: date) -> dict[str, PlanPackage]:
    """``{plan id: package}`` of the given plans their package prices on ``on`` (two queries whatever the count)."""
    rows = await conn.fetch(PLAN_PACKAGES_SQL, sorted(set(plan_ids))) if plan_ids else []
    if not rows:
        return {}
    spans = await conn.fetch(cost_sheet.SPANS_SQL, [], sorted({r["service_id"] for r in rows}))
    rated = rated_items(spans, on)
    return {
        r["plan_id"]: PlanPackage(r["plan_id"], r["service_id"], r["supplier_id"], r["status"] == "active")
        for r in rows
        if not r["others"] or r["service_id"] in rated
    }


def package_title(tour_key: str, tour_title: str | None, *, with_key: bool = False) -> str:
    """A new package service's title, as staff read it in the supplier's services and the rates: "Package: <tour
    title>", the tour key when the title is unknown (S303 live check). ``with_key`` adds the key in brackets, for a
    DMC that already has a package of that title (two tours with one title: the title is unique per DMC). An existing
    package keeps its title (no rename, no migration)."""
    title = (tour_title or "").strip()
    if not title:
        return f"Package: {tour_key}"[:TITLE_MAX]
    suffix = f" ({tour_key})" if with_key else ""
    return f"Package: {title[: TITLE_MAX - len('Package: ') - len(suffix)]}{suffix}"


async def free_title(conn: asyncpg.Connection, supplier_id: str, tour_key: str, tour_title: str | None) -> str:
    """:func:`package_title`, with the key added when the DMC already uses the plain title."""
    name = package_title(tour_key, tour_title)
    if await conn.fetchval(TITLE_TAKEN_SQL, supplier_id, name):
        return package_title(tour_key, tour_title, with_key=True)
    return name


def package_service_id(supplier_id: str, tour_key: str) -> str:
    """A stable preview id of a package service not created yet (a dry run lists it; never stored)."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"aa-booking:package:{supplier_id}:{tour_key}"))


async def ensure_service(
    conn: asyncpg.Connection, staff: Staff, *, supplier: Mapping[str, Any], tour_key: str, title: str | None
) -> str:
    """The DMC's package service for the tour, created when missing (call inside the import's transaction). A new one
    starts ``active`` only for a holder of ``supplier.activate`` with the supplier active (as
    ``app.supply.records.create_record``), else ``inactive`` until an approver activates it; an existing one keeps its
    status (a package an approver deactivated stays inactive). Never links it to the tour (:func:`link_ready`)."""
    found = await conn.fetchrow(FIND_SQL, supplier["id"], tour_key)
    if found is not None:
        return str(found["id"])
    status = new_status(staff, supplier)
    name = await free_title(conn, supplier["id"], tour_key, title)
    row = await conn.fetchrow(INSERT_SQL, supplier["id"], name, tour_key, staff.cis_user_id, status)
    await audit.record(
        conn,
        actor_type="staff",
        actor_ref=staff.cis_user_id,
        action="service.created",
        entity_type="service",
        entity_id=row["id"],
        after={
            "code": row["code"],
            "supplier_id": supplier["id"],
            "status": status,
            "service_type": PACKAGE,
            "unit": "person",
            "source_id": tour_key,
            "title": name,
        },
        entity_label=f"{row['code']} {name}",
        summary=f"Created DMC package {name} ({supplier.get('code') or supplier['id']})"
        + ("" if status == "active" else " (inactive until approved)"),
    )
    return str(row["id"])


def new_status(staff: Staff, supplier: Mapping[str, Any]) -> str:
    """The status a new package service gets (AA-1155 T4.1: activating is an approval)."""
    return "active" if staff.can("supplier.activate") and supplier.get("status") == "active" else "inactive"


async def publish_contract(
    conn: asyncpg.Connection, staff: Staff, contract: Mapping[str, Any], *, flagged: bool
) -> dict[str, int]:
    """After ``contract`` is published (same transaction; AA-1380, see the module doc): activate its packages still
    waiting for their first approval (the publisher needs ``supplier.activate``; ``flagged`` = the publish was a
    business-owner self-approval, recorded on each package's row), link each ready package to its tour, recompute the
    linked tours. Returns the counts (``activated``, ``linked``, ``waiting``, ``recomputed``)."""
    rows = await conn.fetch(CONTRACT_PACKAGES_SQL, contract["id"])
    may_activate = staff.can("supplier.activate")
    activated: set[str] = set()
    linked: list[str] = []
    for row in rows:
        if row["waiting"] and may_activate:
            await _activate(conn, staff, row, contract, flagged)
            activated.add(row["service_id"])
        # One row per package: the activation carries the self-approval flag, else the link does.
        extra = {"with_contract": contract["id"]}
        if row["service_id"] not in activated:
            extra |= self_approval.flag(flagged)
        if await link_ready(conn, staff, row["service_id"], audit_extra=extra):
            linked.append(row["service_id"])
    waiting = sum(1 for r in rows if r["waiting"] and r["service_id"] not in activated)
    recomputed = await _recompute(conn, linked)
    return {"activated": len(activated), "linked": len(linked), "waiting": waiting, "recomputed": recomputed}


async def _activate(
    conn: asyncpg.Connection, staff: Staff, row: Mapping[str, Any], contract: Mapping[str, Any], flagged: bool
) -> None:
    """A waiting package goes live with its contract's publish (the second person's approval of both)."""
    await conn.execute(
        "UPDATE booking.services SET status = 'active', updated_by = $2 WHERE id = $1::uuid",
        row["service_id"],
        staff.cis_user_id,
    )
    await audit.record(
        conn,
        actor_type="staff",
        actor_ref=staff.cis_user_id,
        action="service.activated",
        entity_type="service",
        entity_id=row["service_id"],
        before={"status": row["status"]},
        after={"status": "active", "with_contract": contract["id"], **self_approval.flag(flagged)},
        entity_label=f"{row['code']} {row['title']}"[:200],
        summary=f"Activated with the publish of contract {contract.get('title') or contract['id']}"
        + (" (business-owner self-approval)" if flagged else ""),
    )


async def _recompute(conn: asyncpg.Connection, service_ids: Sequence[str]) -> int:
    """Recompute the tours of the newly linked packages now (each in a savepoint: a failure leaves that tour to the
    nightly ``bk_price_recompute`` job and never undoes the publish). Returns how many were recomputed."""
    if not service_ids:
        return 0
    plans = [r["id"] for r in await conn.fetch(LINKED_PLANS_SQL, list(service_ids))][:MAX_RECOMPUTE]
    pricing = await cost_sheet.load_pricing(conn, cost_sheet.today())
    done = 0
    for plan_id in plans:
        try:
            async with conn.transaction():
                await cost_sheet.recompute_plan(conn, plan_id, pricing)
            done += 1
        except Exception as exc:  # noqa: BLE001 — the publish stands; the nightly job retries this tour
            log.warning("package publish recompute skipped plan=%s: %s", plan_id, type(exc).__name__)
    return done


async def link_ready(
    conn: asyncpg.Connection, staff: Staff, service_id: str, *, audit_extra: Mapping[str, Any] | None = None
) -> bool:
    """Link a package service to its tour as the tour's package component when it is ready: active, its tour is a
    trip plan of the catalog, and it has a published adult rate on a day from today to the readiness horizon. An
    older package link (another DMC's) is replaced, audited (``audit_extra`` added to the row's ``after``). True when
    the link changed. Call inside a transaction."""
    svc = await conn.fetchrow(SERVICE_SQL, service_id)
    if svc is None or not is_package(svc["service_type"]) or svc["status"] != "active" or svc["plan_id"] is None:
        return False
    spans = await conn.fetch(cost_sheet.SPANS_SQL, [], [service_id])
    if service_id not in rated_items(spans, cost_sheet.today()):
        return False
    if await _keeps_ready_link(conn, svc["plan_id"], service_id):
        return False  # AA-1447: the tour now has two DMCs; AA's chosen DMC stays until staff choose another
    return await _link(conn, staff, plan_id=svc["plan_id"], service_id=service_id, supplier_id=svc["supplier_id"],
                       tour_key=svc["source_id"], extra=audit_extra or {})  # fmt: skip


async def _keeps_ready_link(conn: asyncpg.Connection, plan_id: str, service_id: str) -> bool:
    """AA-1447: the tour already links another DMC's package that is still ready (active, a published adult rate in
    the horizon): a newly ready package never replaces it (the tour's chosen DMC is AA's decision,
    :func:`choose`)."""
    linked = [r["service_id"] for r in await conn.fetch(PLAN_LINKS_SQL, plan_id) if r["service_id"] != service_id]
    if not linked:
        return False
    active = {r["id"] for r in await conn.fetch(ACTIVE_SQL, linked)}
    spans = await conn.fetch(cost_sheet.SPANS_SQL, [], linked)
    rated = rated_items(spans, cost_sheet.today())
    return any(s in active and s in rated for s in linked)


async def choose(conn: asyncpg.Connection, staff: Staff, service_id: str) -> bool:
    """AA-1447: make the ready package ``service_id`` the tour's chosen DMC (its price source), replacing the link of
    any other DMC, audited, and recompute the tour at once. Refused (Invalid ``dmc_not_ready``) unless the package is
    active, its tour is a trip plan and it has a published adult rate in the horizon. True when the link changed.
    Call inside a transaction."""
    svc = await conn.fetchrow(SERVICE_SQL, service_id)
    if svc is None or not is_package(svc["service_type"]) or svc["plan_id"] is None:
        raise Invalid("dmc_not_ready", "this DMC has no package for the tour")
    spans = await conn.fetch(cost_sheet.SPANS_SQL, [], [service_id])
    if svc["status"] != "active" or service_id not in rated_items(spans, cost_sheet.today()):
        raise Invalid("dmc_not_ready", "this DMC's package is not active or has no published rate ahead")
    changed = await _link(conn, staff, plan_id=svc["plan_id"], service_id=service_id, supplier_id=svc["supplier_id"],
                          tour_key=svc["source_id"], extra={"chosen_by_staff": True})  # fmt: skip
    if changed:
        await _recompute(conn, [service_id])
    return changed


async def _link(conn: asyncpg.Connection, staff: Staff, *, plan_id: str, service_id: str, supplier_id: str,
                tour_key: str, extra: Mapping[str, Any]) -> bool:  # fmt: skip
    await conn.execute("SELECT 1 FROM booking.trip_plans WHERE id = $1::uuid FOR UPDATE", plan_id)
    links = await conn.fetch(PLAN_LINKS_SQL, plan_id)
    if [r["service_id"] for r in links] == [service_id]:
        return False
    await conn.execute("DELETE FROM booking.trip_plan_components WHERE id = ANY($1::uuid[])", [r["id"] for r in links])
    await conn.execute(
        "INSERT INTO booking.trip_plan_components (trip_plan_id, day_no, service_id, created_by)"
        " VALUES ($1::uuid, $2, $3::uuid, $4)",
        plan_id,
        PACKAGE_DAY,
        service_id,
        staff.cis_user_id,
    )
    await conn.execute("UPDATE booking.trip_plans SET updated_at = now() WHERE id = $1::uuid", plan_id)
    await audit.record(
        conn,
        actor_type="staff",
        actor_ref=staff.cis_user_id,
        action="trip_plan.package_set",
        entity_type="trip_plan",
        entity_id=plan_id,
        before={"package_service_ids": [r["service_id"] for r in links]},
        after={"package_service_id": service_id, "supplier_id": supplier_id, "source_id": tour_key, **extra},
        entity_label=tour_key[:80],
        summary="DMC package rate set as the tour's price source",
    )
    return True
