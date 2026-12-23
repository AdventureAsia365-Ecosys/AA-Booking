"""Can a tour be operated: the B2B sale check of a trip plan (AA-1149 B13; S285 advisory r2 item B13, bk-065).

A tour sold to an agency must be bookable with AA suppliers night by night. The check reads the plan's components
(``booking.trip_plan_components``), its nights that need no hotel (``trip_plans.no_hotel_nights``), the published rate
spans of its items and its live sale exception, and gives findings:

- **N1** (blocks): every night ``n`` of the tour (``1 .. days - 1``; night ``n`` is between day ``n`` and day
  ``n + 1``) has a room component on day ``n``, unless the night is marked "no hotel needed" (a night train, a cruise
  not modelled as a room type). Key ``N1:night:<n>``.
- **N2** (blocks): every component has a published rate covering some day from today to 365 days ahead
  (``app.catalog.rate_horizon.rated_items`` on ``cost_sheet.SPANS_SQL``, so the readiness report and this check agree).
  This is "has a published rate in the next 365 days", not "the price is valid on every date": the quote checks the
  exact dates and refuses a day with no rate in force. At the quote gate the window reaches at least the end of each
  line's dates (``max(today + 365, service date + days)``), so a tour quoted for a season past the horizon is judged
  on that season's rates. Key ``N2:day:<d>:<code>``; never covered by an exception.
- **N3** (blocks): every component's supplier is ``active`` (a pending, inactive or any later suspended status
  blocks; key ``N3:supplier:<code>``, the only N3 finding an exception may cover) and its room type, hotel or service is
  active (key ``N3:item:<d>:<code>``; the quote refuses an inactive item whatever an exception says). AA-1455 (S318
  tech lead decision 21/12): the tour's **operating DMC** (``trip_plans.supplier_id``, the supplier staff set or
  confirmed from the CIS suggestion) must be ``active`` too, whatever prices the tour (components, a DMC package or a
  hand price version) and on every ``tp:`` quote line (see the gate): key ``N3:operator:<code>``, never covered by an
  exception (the sale waits until the DMC is active or the tour moves to another DMC). A plan with no operating DMC set
  has no such finding.
- **N4** (warns): the hotel's destination changes between night ``n`` and night ``n + 1`` and day ``n + 1`` has no
  ``transfer`` service. Key ``N4:day:<d>``.
- **N5** (warns): the tour has a guide on some days but not on every day. Key ``N5:guide``.
- A plan without a component: ``N2:none`` (blocks; the quote refuses it too).
- AA-1360 (bk-082): a tour with a DMC package is checked on the components that price it
  (:func:`app.catalog.package_rates.effective`): its package alone (N2 and N3 on the package; no N1, the package
  holds the nights), or its other components alone.

**Days** = the larger of the catalog length (``catalog.v_tour.duration_days``), the highest component day and 1, the
rule of :mod:`app.b2b.plan_span`.

**Status**: ``blocked`` (a blocking finding no exception covers), ``exception`` (every blocking finding is covered by
the live sale exception), ``warnings`` (only warnings) or ``ready``. An exception (``trip_plan_operable_overrides``,
:mod:`app.catalog.sell_exceptions`) covers a finding only while it is live (not revoked, ``expires_at`` later than now)
and only when the finding's key is in its list: a new finding is never covered.

**The gate** (:func:`require_for_quote`): a ``tp:`` quote line without a departure (tailor-made) whose tour is
``blocked`` is refused 422 ``invalid`` naming the line and the findings; a line on a fixed departure or priced from a
published version (AA-1189 D3, no component to check) gets only the operating DMC check (AA-1455: a pending or
inactive operating DMC blocks every sale of the tour; the advisory's other rules block tailor-made sales only). The
refusal is agency-facing: a supplier or operator finding reads without the supplier's code (root ADR 0024 d13, the B2B
data filter policy); staff read the full findings on the workbench and the tour page. AA-1466 (BK-06): placing and
confirming a hold run the same gate again on the stored quote lines, fixed-departure and hand-priced lines included
(:mod:`app.b2b.sale_dmc`), and refuse 409 ``not_operable``: a tour that changed since the quote is never held or sold.
There a line is judged as it was sold (``sold``, :class:`SoldBy`): its operator check reads the DMC the line stores
(``b2b_quote_lines.operating_supplier_id``, not the tour's), and a line priced by another DMC's package than the tour's
(the agency's price option, AA-1447) is judged on that package alone (N2 and N3), never on the tour's.
The ids of the exceptions that covered a line are returned for ``b2b_quote_lines.operable_override_id``.

**Sellable today** (AA-1465): :func:`sale_blocking` gives the findings the gate refuses a tailor-made sale of the plan
for today (a hand-priced plan: the operating DMC check alone, as the gate does), and :func:`piece_of` the missing piece
each one stands for. The price workbench adds the price, the sale switch and the served state
(``app.catalog.price_workbench.sale_missing``); the count per country is :mod:`app.catalog.sellable_today`.

Bounded: one query each for the plans, their components, their live exceptions and their items' rate spans (batched
by :data:`BATCH`), plus one for the operating DMCs of the lines checked on that alone, whatever the number of plans
(and, at a hold or a confirm, one each for the DMCs and the packages its lines store).
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from typing import Any

import asyncpg

from app.b2b import plan_span
from app.b2b.errors import B2BError
from app.catalog import cost_sheet, package_rates
from app.catalog.rate_horizon import HORIZON_DAYS, horizon, rated_items

BLOCK = "block"
WARN = "warn"
READY = "ready"
WARNINGS = "warnings"
BLOCKED = "blocked"
EXCEPTION = "exception"
STATUSES: tuple[str, ...] = (READY, WARNINGS, BLOCKED, EXCEPTION)
OVERRIDABLE_RULES: tuple[str, ...] = ("N1", "N3")
OVERRIDABLE_PREFIXES: tuple[str, ...] = ("N1:night:", "N3:supplier:")
BATCH = 500
OPERATOR_AGENCY_TEXT = "the tour's operator is not active"
SUPPLIER_AGENCY_TEXT = "a supplier of the tour is not active"
# AA-1465: what a blocking finding says the tour still misses (keys of ``price_workbench.SALE_PIECES``)
PIECE_COMPONENTS = "components"
PIECE_NIGHTS = "hotel_nights"
PIECE_PRICE = "price"
PIECE_SUPPLIER = "supplier"
PIECE_OPERATING_DMC = "operating_dmc"
PIECE_OF_PREFIX: tuple[tuple[str, str], ...] = (
    ("N1:", PIECE_NIGHTS),
    ("N2:none", PIECE_COMPONENTS),
    ("N2:", PIECE_PRICE),
    ("N3:operator:", PIECE_OPERATING_DMC),
    ("N3:supplier:", PIECE_SUPPLIER),
    ("N3:item:", PIECE_COMPONENTS),
)
MAX_FINDINGS_OUT = 10  # technical-constant: how many findings a report row shows (the page links to all), not a policy

PLANS_SQL = """
SELECT p.id::text AS plan_id, p.source_id, p.no_hotel_nights_reason, p.no_hotel_nights, op.code AS operator_code,
       op.status AS operator_status
FROM booking.trip_plans p
LEFT JOIN booking.suppliers op ON op.id = p.supplier_id
WHERE p.id = ANY($1::uuid[])
"""
COMPONENTS_SQL = """
SELECT c.trip_plan_id::text AS plan_id, c.day_no, c.hotel_room_type_id::text AS room_type_id,
       c.service_id::text AS service_id, coalesce(rt.status, s.status) AS status,
       coalesce(h.status, 'active') AS hotel_status, coalesce(h.code, s.code) AS code, rt.name AS room_type,
       s.service_type, h.destination_id::text AS destination_id, su.code AS supplier_code,
       su.status AS supplier_status
FROM booking.trip_plan_components c
LEFT JOIN booking.hotel_room_types rt ON rt.id = c.hotel_room_type_id
LEFT JOIN booking.hotels h ON h.id = rt.hotel_id
LEFT JOIN booking.services s ON s.id = c.service_id
LEFT JOIN booking.suppliers su ON su.id = coalesce(h.supplier_id, s.supplier_id)
WHERE c.trip_plan_id = ANY($1::uuid[])
ORDER BY c.trip_plan_id, c.day_no, coalesce(c.hotel_room_type_id, c.service_id)
"""
EXCEPTIONS_SQL = """
SELECT o.id::text AS id, o.trip_plan_id::text AS plan_id, o.rules, o.findings, o.reason, o.expires_at, o.created_by,
       o.created_at, su.name AS created_by_name
FROM booking.trip_plan_operable_overrides o
LEFT JOIN booking.staff_users su ON su.cis_user_id = o.created_by
WHERE o.trip_plan_id = ANY($1::uuid[]) AND o.revoked_at IS NULL
"""
# AA-1455: the operating DMC of the plans whose quote lines get the operator check alone (fixed departure, hand price)
OPERATORS_SQL = """
SELECT p.id::text AS plan_id, op.code, op.status
FROM booking.trip_plans p
JOIN booking.suppliers op ON op.id = p.supplier_id
WHERE p.id = ANY($1::uuid[])
"""

# AA-1466: the DMCs and the DMC packages the quote lines of a hold store (:class:`SoldBy`)
SOLD_OPERATORS_SQL = "SELECT id::text AS id, code, status FROM booking.suppliers WHERE id = ANY($1::uuid[])"
SOLD_PACKAGES_SQL = """
SELECT s.id::text AS service_id, s.code, s.status, su.code AS supplier_code, su.status AS supplier_status
FROM booking.services s
JOIN booking.suppliers su ON su.id = s.supplier_id
WHERE s.id = ANY($1::uuid[]) AND s.service_type = 'package'
"""


# ── Pure part ────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Finding:
    rule: str
    level: str
    key: str
    detail: str
    agency: str | None = None  # AA-1455: the refusal text an agency may read (None = ``detail`` names no supplier)

    @property
    def overridable(self) -> bool:
        return self.key.startswith(OVERRIDABLE_PREFIXES)

    def out(self, covered: bool = False) -> dict[str, Any]:
        return {
            "rule": self.rule,
            "level": self.level,
            "key": self.key,
            "detail": self.detail,
            "overridable": self.overridable,
            "covered": covered,
        }


@dataclass(frozen=True)
class Comp:
    day_no: int
    room_type_id: str | None
    service_id: str | None
    active: bool
    code: str | None
    room_type: str | None = None
    service_type: str | None = None
    destination_id: str | None = None
    supplier_code: str | None = None
    supplier_status: str | None = None

    @property
    def item(self) -> str:
        return self.room_type_id or self.service_id or ""

    @property
    def name(self) -> str:
        return f"{self.code} {self.room_type}" if self.room_type else str(self.code)


@dataclass(frozen=True)
class LiveException:
    id: str
    rules: tuple[str, ...]
    findings: frozenset[str]
    expires_at: datetime
    reason: str
    created_by: str
    created_by_name: str | None
    created_at: datetime

    def live(self, now: datetime) -> bool:
        return self.expires_at > now

    def out(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "rules": list(self.rules),
            "findings": sorted(self.findings),
            "reason": self.reason,
            "expires_at": self.expires_at,
            "created_by": {"id": self.created_by, "name": self.created_by_name},
            "created_at": self.created_at,
        }


@dataclass
class PlanFacts:
    plan_id: str
    source_id: str
    days: int
    no_hotel_nights: frozenset[int] = frozenset()
    components: list[Comp] = field(default_factory=list)
    exception: LiveException | None = None
    rate_until: date | None = None  # the quote gate's N2 window end when past the horizon (the line's dates)
    no_hotel_nights_reason: str | None = None
    operator_code: str | None = None  # AA-1455: the tour's operating DMC (trip_plans.supplier_id), None = not set
    operator_status: str | None = None


@dataclass(frozen=True)
class SoldBy:
    """AA-1466: what one quote line stores about its sale: the DMC that operates it and the DMC package that priced it
    (None: the tour's own, as for a line stored before bk-107)."""

    supplier_id: str | None
    package_id: str | None = None


@dataclass(frozen=True)
class Verdict:
    status: str
    findings: tuple[Finding, ...]
    covered: frozenset[str]
    exception: LiveException | None

    @property
    def blocking(self) -> tuple[Finding, ...]:
        return tuple(f for f in self.findings if f.level == BLOCK and f.key not in self.covered)

    def out(self, limit: int | None = MAX_FINDINGS_OUT) -> dict[str, Any]:
        shown = self.findings if limit is None else self.findings[:limit]
        live = self.exception if self.covered else None
        return {
            "status": self.status,
            "findings": [f.out(f.key in self.covered) for f in shown],
            "findings_total": len(self.findings),
            "exception_until": live.expires_at if live else None,
        }


def days_of(duration_days: Any, components: Iterable[Comp]) -> int:
    """The tour's days: catalog length, highest component day, 1 (the :mod:`app.b2b.plan_span` rule)."""
    top = max((c.day_no for c in components), default=1)
    try:
        catalog_days = int(duration_days or 1)
    except (TypeError, ValueError):
        catalog_days = 1
    return min(max(catalog_days, top, 1), plan_span.MAX_DAYS)


def _n1(plan: PlanFacts) -> list[Finding]:
    hotel_days = {c.day_no for c in plan.components if c.room_type_id}
    return [
        Finding("N1", BLOCK, f"N1:night:{n}", f"night {n} has no hotel")
        for n in range(1, plan.days)
        if n not in hotel_days and n not in plan.no_hotel_nights
    ]


def _n2(plan: PlanFacts, rated: Mapping[str, Any]) -> list[Finding]:
    if not plan.components:
        return [Finding("N2", BLOCK, "N2:none", "the tour has no bookable components")]
    window = f"from today to {plan.rate_until.isoformat()}" if plan.rate_until else f"in the next {HORIZON_DAYS} days"
    return [
        Finding("N2", BLOCK, f"N2:day:{c.day_no}:{c.code}", f"day {c.day_no}: {c.name} has no published rate {window}")
        for c in plan.components
        if c.item not in rated
    ]


def _n3_operator(plan: PlanFacts) -> list[Finding]:
    """AA-1455: the tour's operating DMC must be active (a pending, inactive or suspended DMC blocks the sale)."""
    if plan.operator_code is None or plan.operator_status == "active":
        return []
    status = plan.operator_status or "missing"
    return [
        Finding(
            "N3",
            BLOCK,
            f"N3:operator:{plan.operator_code}",
            f"the operating DMC {plan.operator_code} is not active ({status})",
            OPERATOR_AGENCY_TEXT,
        )  # fmt: skip
    ]


def _n3(plan: PlanFacts) -> list[Finding]:
    out: list[Finding] = _n3_operator(plan)
    seen: set[str] = set()
    for c in plan.components:
        if c.supplier_status != "active" and c.supplier_code not in seen:
            seen.add(str(c.supplier_code))
            status = c.supplier_status or "missing"
            out.append(
                Finding(
                    "N3",
                    BLOCK,
                    f"N3:supplier:{c.supplier_code}",
                    f"supplier {c.supplier_code} is not active ({status})",
                    SUPPLIER_AGENCY_TEXT,
                )  # fmt: skip
            )
        if not c.active:
            out.append(Finding("N3", BLOCK, f"N3:item:{c.day_no}:{c.code}", f"day {c.day_no}: {c.name} is inactive"))
    return out


def _n4(plan: PlanFacts) -> list[Finding]:
    dest = {c.day_no: c.destination_id for c in plan.components if c.room_type_id and c.destination_id}
    transfers = {c.day_no for c in plan.components if c.service_type == "transfer"}
    return [
        Finding("N4", WARN, f"N4:day:{n + 1}", f"day {n + 1}: the hotel moves to another destination with no transfer")
        for n in range(1, plan.days)
        if n in dest and n + 1 in dest and dest[n] != dest[n + 1] and n + 1 not in transfers
    ]


def _n5(plan: PlanFacts) -> list[Finding]:
    guided = {c.day_no for c in plan.components if c.service_type == "guide"}
    missing = [d for d in range(1, plan.days + 1) if d not in guided]
    if not guided or not missing:
        return []
    days = ", ".join(str(d) for d in missing[:20])
    return [Finding("N5", WARN, "N5:guide", f"a guide on some days but not on day {days}")]


def findings(plan: PlanFacts, rated: Mapping[str, Any]) -> list[Finding]:
    """AA-1360: the components that price the tour (its DMC package or the others, never both) are checked; a tour
    priced by its package alone needs no hotel night (the package holds them)."""
    plan = replace(plan, components=package_rates.effective(plan.components, rated))
    nights = [] if package_rates.package_only(plan.components) else _n1(plan)
    return [*nights, *_n2(plan, rated), *_n3(plan), *_n4(plan), *_n5(plan)]


def evaluate(plan: PlanFacts, rated: Mapping[str, Any], now: datetime) -> Verdict:
    """The plan's status and findings (see the module doc)."""
    found = tuple(findings(plan, rated))
    live = plan.exception if plan.exception is not None and plan.exception.live(now) else None
    covered = frozenset(
        f.key for f in found if live is not None and f.level == BLOCK and f.overridable and f.key in live.findings
    )
    blocking = [f for f in found if f.level == BLOCK and f.key not in covered]
    if blocking:
        status = BLOCKED
    elif covered:
        status = EXCEPTION
    elif found:
        status = WARNINGS
    else:
        status = READY
    return Verdict(status, found, covered, plan.exception)


def sale_blocking(verdict: Verdict, *, hand: bool) -> tuple[Finding, ...]:
    """AA-1465: the findings :func:`require_for_quote` refuses a tailor-made line of the plan for: every blocking one,
    or the operating DMC alone when the plan is priced from a published version (``hand``: no component to check)."""
    if hand:
        return tuple(f for f in verdict.blocking if f.key.startswith("N3:operator:"))
    return verdict.blocking


def package_comp(row: Mapping[str, Any]) -> Comp:
    """AA-1466: a DMC package as a component of the tour it prices (a :data:`SOLD_PACKAGES_SQL` row)."""
    return Comp(
        day_no=package_rates.PACKAGE_DAY,
        room_type_id=None,
        service_id=row["service_id"],
        active=row["status"] == "active",
        code=row["code"],
        service_type=package_rates.PACKAGE,
        supplier_code=row["supplier_code"],
        supplier_status=row["supplier_status"],
    )


def as_sold(plan: PlanFacts, operator: Mapping[str, Any] | None, package: Comp | None) -> PlanFacts:
    """AA-1466: the facts of a tour as one quote line sold it: ``operator`` (a :data:`SOLD_OPERATORS_SQL` row, None =
    the tour's operating DMC) operates it, and ``package`` (None = the tour's own components) prices it alone when it
    is not one of the tour's components (another DMC's package: the agency's price option)."""
    out = plan
    if operator is not None:
        out = replace(out, operator_code=operator["code"], operator_status=operator["status"])
    if package is not None and all(c.service_id != package.service_id for c in plan.components):
        out = replace(out, components=[package])
    return out


def piece_of(finding: Finding) -> str:
    """AA-1465: the missing piece a blocking finding stands for."""
    return next(piece for prefix, piece in PIECE_OF_PREFIX if finding.key.startswith(prefix))


def refusal(line_ref: str, verdict: Verdict, *, sale: bool = False) -> B2BError:
    """The agency-facing 422 of a blocked line: a supplier or operator finding reads without the supplier's code
    (root ADR 0024 d13), and the same text is said once. ``sale`` (AA-1466): the same findings at a hold or a confirm
    are 409 ``not_operable`` (the quote was valid; the tour changed since), with the line named in ``line_refs``."""
    said = list(dict.fromkeys(f"{f.agency or f.detail} ({f.rule})" for f in verdict.blocking))
    shown = said[:5]
    more = len(said) - len(shown)
    text = "; ".join(shown) + (f"; and {more} more" if more > 0 else "")
    if sale:
        return B2BError(
            "not_operable", f"line {line_ref}: this tour can no longer be sold: {text}", line_refs=[line_ref]
        )
    return B2BError("invalid", f"line {line_ref}: this tour cannot be sold to agencies yet: {text}")


# ── Database part ────────────────────────────────────────────────────────────


def _comp(row: Mapping[str, Any]) -> Comp:
    return Comp(
        day_no=int(row["day_no"]),
        room_type_id=row["room_type_id"],
        service_id=row["service_id"],
        active=cost_sheet.component_active(row),
        code=row["code"],
        room_type=row["room_type"],
        service_type=row["service_type"],
        destination_id=row["destination_id"],
        supplier_code=row["supplier_code"],
        supplier_status=row["supplier_status"],
    )


def _exception(row: Mapping[str, Any]) -> LiveException:
    return LiveException(
        id=row["id"],
        rules=tuple(row["rules"] or ()),
        findings=frozenset(row["findings"] or ()),
        expires_at=row["expires_at"],
        reason=row["reason"],
        created_by=row["created_by"],
        created_by_name=row["created_by_name"],
        created_at=row["created_at"],
    )


async def _spans(conn: asyncpg.Connection, plans: Iterable[PlanFacts]) -> list[Any]:
    """The published rate spans of the plans' items (batched)."""
    rooms = sorted({c.room_type_id for p in plans for c in p.components if c.room_type_id})
    services = sorted({c.service_id for p in plans for c in p.components if c.service_id})
    out: list[Any] = []
    for start in range(0, max(len(rooms), len(services)), BATCH):
        out.extend(
            await conn.fetch(cost_sheet.SPANS_SQL, rooms[start : start + BATCH], services[start : start + BATCH])
        )
    return out


async def rated_for(conn: asyncpg.Connection, plans: Iterable[PlanFacts], on: date) -> dict[str, set[str]]:
    """``{item id: currencies}`` of the plans' items with a published rate in the horizon."""
    return rated_items(await _spans(conn, list(plans)), on)


def quote_window(on: date, days: int, service_dates: Iterable[date]) -> date | None:
    """The N2 window end of a quote's lines of one tour: ``max(today + 365, service date + days)``; None when the
    horizon already covers every line."""
    end = max((d + timedelta(days=days) for d in service_dates), default=None)
    return end if end is not None and end > horizon(on) else None


async def load_many(
    conn: asyncpg.Connection, plan_ids: Sequence[str], *, duration: Mapping[str, Any] | None = None
) -> dict[str, PlanFacts]:
    """The facts of the given plans. ``duration``: ``{plan id: catalog duration_days}`` when the caller already read
    the catalog (the readiness report); else the days come from :func:`app.b2b.plan_span.plan_days`."""
    ids = sorted(set(plan_ids))
    if not ids:
        return {}
    out: dict[str, PlanFacts] = {}
    for start in range(0, len(ids), BATCH):
        batch = ids[start : start + BATCH]
        for row in await conn.fetch(PLANS_SQL, batch):
            nights = frozenset(int(n) for n in (row["no_hotel_nights"] or ()))
            out[row["plan_id"]] = PlanFacts(row["plan_id"], row["source_id"], 1, nights)
            out[row["plan_id"]].no_hotel_nights_reason = row["no_hotel_nights_reason"]
            out[row["plan_id"]].operator_code = row["operator_code"]
            out[row["plan_id"]].operator_status = row["operator_status"]
        for row in await conn.fetch(COMPONENTS_SQL, batch):
            out[row["plan_id"]].components.append(_comp(row))
        for row in await conn.fetch(EXCEPTIONS_SQL, batch):
            out[row["plan_id"]].exception = _exception(row)
    if duration is None:
        days, _ = await plan_span.plan_days(conn, list(out))
        for plan_id, plan in out.items():
            plan.days = days.get(plan_id, 1)
    else:
        for plan_id, plan in out.items():
            plan.days = days_of(duration.get(plan_id), plan.components)
    return out


async def verdicts(
    conn: asyncpg.Connection,
    plan_ids: Sequence[str],
    *,
    on: date,
    now: datetime,
    duration: Mapping[str, Any] | None = None,
    rated: Mapping[str, Any] | None = None,
) -> dict[str, Verdict]:
    """``{plan id: verdict}`` of the given plans (``rated`` reused when the caller already read the rate spans)."""
    plans = await load_many(conn, plan_ids, duration=duration)
    have = rated if rated is not None else await rated_for(conn, plans.values(), on)
    return {plan_id: evaluate(plan, have, now) for plan_id, plan in plans.items()}


async def operator_findings(conn: asyncpg.Connection, plan_ids: Sequence[str]) -> dict[str, list[Finding]]:
    """AA-1455: ``{plan id: [N3:operator finding]}`` of the given plans whose operating DMC is not active."""
    ids = sorted(set(plan_ids))
    out: dict[str, list[Finding]] = {}
    for start in range(0, len(ids), BATCH):
        for row in await conn.fetch(OPERATORS_SQL, ids[start : start + BATCH]):
            facts = PlanFacts(row["plan_id"], "", 1, operator_code=row["code"], operator_status=row["status"])
            if found := _n3_operator(facts):
                out[row["plan_id"]] = found
    return out


async def sold_facts(
    conn: asyncpg.Connection, sold: Mapping[str, SoldBy]
) -> dict[str, tuple[Mapping[str, Any] | None, Comp | None]]:
    """AA-1466: ``{line_ref: (the row of the DMC it stores, the package it stores)}`` (None: the tour's own)."""
    if not sold:
        return {}
    ids = sorted({s.supplier_id for s in sold.values() if s.supplier_id})
    pkgs = sorted({s.package_id for s in sold.values() if s.package_id})
    operators = {r["id"]: r for r in await conn.fetch(SOLD_OPERATORS_SQL, ids)} if ids else {}
    packages = {r["service_id"]: package_comp(r) for r in await conn.fetch(SOLD_PACKAGES_SQL, pkgs)} if pkgs else {}
    return {ref: (operators.get(s.supplier_id or ""), packages.get(s.package_id or "")) for ref, s in sold.items()}


def _alone_findings(
    ref: str, plan: str, operator: Mapping[str, list[Finding]], sold_of: Mapping[str, tuple[Any, Any]]
) -> list[Finding]:
    """The operator findings of a line checked on that alone: the DMC it stores, else the tour's (AA-1455)."""
    stored = sold_of.get(ref, (None, None))[0]
    if stored is None:
        return list(operator.get(plan, ()))
    return _n3_operator(PlanFacts(plan, "", 1, operator_code=stored["code"], operator_status=stored["status"]))


async def _line_verdicts(
    conn: asyncpg.Connection,
    lines: Sequence[tuple[str, str | None, str | None, date | None]],
    full: Callable[[str, str | None, str | None], bool],
    sold_of: Mapping[str, tuple[Mapping[str, Any] | None, Comp | None]],
    *,
    on: date,
    now: datetime,
) -> dict[str, Verdict]:
    """``{line_ref: verdict}`` of the tailor-made ``tp:`` lines: one per tour, or per DMC and package a line stores."""
    checked = sorted({plan for ref, plan, dep, _ in lines if plan is not None and full(ref, plan, dep)})
    plans = await load_many(conn, checked)
    for plan_id, plan in plans.items():
        dates = [d for ref, p, dep, d in lines if p == plan_id and full(ref, p, dep) and d is not None]
        plan.rate_until = quote_window(on, plan.days, dates)
    stored = PlanFacts("", "", 1, components=[c for _, c in sold_of.values() if c is not None])
    spans = await _spans(conn, [*plans.values(), stored])
    out: dict[str, Verdict] = {}
    seen: dict[Any, Verdict] = {}
    for ref, plan_id, dep, _ in lines:
        if plan_id not in plans or not full(ref, plan_id, dep):
            continue
        operator, package = sold_of.get(ref, (None, None))
        key = (plan_id, operator["id"] if operator else None, package.service_id if package else None)
        if key not in seen:
            facts = as_sold(plans[plan_id], *sold_of[ref]) if ref in sold_of else plans[plan_id]
            seen[key] = evaluate(facts, rated_items(spans, on, facts.rate_until), now)
        out[ref] = seen[key]
    return out


async def require_for_quote(
    conn: asyncpg.Connection,
    lines: Sequence[tuple[str, str | None, str | None, date | None]],
    *,
    on: date,
    now: datetime,
    hand: Collection[str] = (),
    sale: bool = False,
    sold: Mapping[str, SoldBy] | None = None,
) -> list[str | None]:
    """The gate of a quote: ``lines`` = ``(line_ref, tp: plan id or None, departure id or None, service date)`` per
    line; ``hand`` = the refs of the lines priced from a published version (AA-1189 D3). A tailor-made tp: line (no
    departure, not hand-priced) of a blocked tour is refused 422 ``invalid``; N2 looks for rates up to the end of the
    tour's quoted dates when that is past the horizon (:func:`quote_window`). A tp: line on a departure or hand-priced
    gets the operating DMC check alone (AA-1455). Returns per line the id of the sale exception that covered one of its
    findings (None otherwise). ``sale`` (AA-1466): the same gate run again at a hold or a confirm, refusing 409
    ``not_operable`` (:func:`refusal`); ``sold``: ``{line_ref: what the line stores}``, judged as sold
    (:func:`as_sold`)."""

    def full(ref: str, plan: str | None, dep: str | None) -> bool:
        return plan is not None and dep is None and ref not in hand

    alone = sorted({plan for ref, plan, dep, _ in lines if plan is not None and not full(ref, plan, dep)})
    if not alone and not any(full(ref, plan, dep) for ref, plan, dep, _ in lines):
        return [None] * len(lines)
    sold_of = await sold_facts(conn, sold or {})
    operator = await operator_findings(conn, alone) if alone else {}
    found = await _line_verdicts(conn, lines, full, sold_of, on=on, now=now)
    out: list[str | None] = []
    for ref, plan, dep, _ in lines:
        if plan is not None and not full(ref, plan, dep):
            if blocked := _alone_findings(ref, plan, operator, sold_of):
                raise refusal(ref, Verdict(BLOCKED, tuple(blocked), frozenset(), None), sale=sale)
            out.append(None)
            continue
        verdict = found.get(ref)
        if verdict is None:
            out.append(None)
            continue
        if verdict.status == BLOCKED:
            raise refusal(ref, verdict, sale=sale)
        out.append(verdict.exception.id if verdict.covered and verdict.exception else None)
    return out
