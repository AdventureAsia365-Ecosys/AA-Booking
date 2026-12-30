"""The tour pack of the price setup workbook (AA-1187 step 3, tech lead S295: "one file per country"): the commercial
columns of the ``Tours`` sheet and the ``Room boards`` and ``Departure meeting`` sheets, read, checked and written
alongside the four sheets of :mod:`app.catalog.price_import` (same upload, same Check then Import, same problem list by
sheet, row and column, same "nothing is written while one problem is left").

**Tours** (per tour, every cell empty = unchanged; a value equal to the plan's = no change):

- ``Supplier code``: the ground handler (DMC) that runs the tour, a ``SUP-`` code (``TEST-``: a test
  supplier). Set or changed, it must be an active supplier (``unknown_supplier`` / ``supplier_inactive``, the commercial
  form's rule :func:`app.catalog.trip_plan_prices.check_commercial`). Booking only: CIS keeps its own supplier link.
- ``Default channel`` (``b2b``, ``fixed_departure``, ``b2c_tailor_made``) and ``Trip style`` (1..60 characters).
- ``Child age max`` (2..17) and ``Infant age max`` (0..4), the infant age below the child age after merging with the
  plan's values (``invalid_age_bands``), written by :func:`app.catalog.age_bands.write_age_bands`.
- ``No-hotel nights`` (``3; 4``, or ``none`` to clear) and ``No-hotel reason`` (20..500 characters, required when the
  nights change): night N is between day N and day N + 1, so 1 .. days - 1 (``invalid_night``), written by
  :func:`app.catalog.sell_exceptions.set_no_hotel_nights` (rule N1 of the can-operate check).

**Room boards** (Tour key, Day, Hotel code, Room type, Meal plan; all required): the board of a hotel night the tour
already has, or gets on the Components sheet of the same file (``unknown_component`` otherwise), without listing the
whole tour on Components. The night's set is then written by ``plan_components.replace_components`` like the
Components sheet (role ``booking`` has no UPDATE on ``trip_plan_components``). A Components row of the same night with
another Meal plan is ``conflicting_meal_plan``.

**Departure meeting** (Tour key, Start date, Meeting point, Meeting time): where and when the group meets, for a
departure the tour has (not cancelled: ``departure_cancelled``) or gets on the Departures sheet of the same file
(``unknown_departure`` otherwise); empty = unchanged. Written by :func:`app.b2b.departure_ops.update_ops`, which tells
every agency on the departure (``departure.updated``); a change needs ``ops.write`` (``forbidden``), an unchanged row
(a prefilled file sent back) does not.

**Export base** (hidden sheet of a prefilled file): the tour pack values as they were at export. A cell the maker did
not edit (still the exported value) keeps the value the database has now, so a stale file never reverts an edit made on
the forms after the export; an edited cell whose value was also changed on the forms since the export is
``changed_since_export`` (the dry run names it). A file without the sheet (the blank template, a hand-made file) works
as before: a value that differs from the database is a change. The dry run lists each change before and after.

**Supplier codes of another series** (AA-1489): bk-115 renumbered the suppliers, so a code of an older file can be
another company's code today. Every workbook made here says its series on a hidden sheet
(:func:`app.suppliers.code_series.mark`); a Supplier code the file sets (not one still equal to the export base) is
``supplier_code_outdated`` when the series is not the database's. The dry run names the company of each code.

The season calendar of a tour stays on its Versions tab (a request a second person approves), not in the file.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time
from typing import Any

import asyncpg

from app import audit
from app.auth.staff import Staff
from app.b2b import departure_ops, plan_span, sale_dmc
from app.catalog import age_bands, sell_exceptions, tour_dmc_suggest, trip_plan_prices
from app.catalog import price_import_cells as cells
from app.errors import Forbidden
from app.pricing import engine
from app.suppliers import code_series
from app.supply import rate_sheet as rs

ROOM_BOARDS, MEETINGS, BASE = "Room boards", "Departure meeting", "Export base"
SHEETS = (ROOM_BOARDS, MEETINGS)
TARGETS = {ROOM_BOARDS: "room_boards", MEETINGS: "meetings"}
CHANNELS = tuple(c.value for c in engine.Channel)
TRIP_STYLE_MAX = 60  # technical-constant: the CHECK trip_plans_trip_style_chk and the commercial form's body
TOUR_COLUMNS = (
    "Supplier code",
    "Default channel",
    "Trip style",
    "Child age max",
    "Infant age max",
    "No-hotel nights",
    "No-hotel reason",
)
TOUR_CONVERTERS: dict[str, tuple[str, Any]] = {
    "Supplier code": ("supplier_code", cells._upper),
    "Default channel": ("default_channel", cells._lower),
    "Trip style": ("trip_style", cells._free_text),
    "Child age max": ("child_age_max", lambda v: cells._count(v, age_bands.CHILD_AGE_MIN, age_bands.CHILD_AGE_MAX)),
    "Infant age max": (
        "infant_age_max",
        lambda v: cells._count(v, age_bands.INFANT_AGE_MIN, age_bands.INFANT_AGE_MAX),
    ),
    "No-hotel nights": ("no_hotel_nights", cells._nights),
    "No-hotel reason": ("no_hotel_reason", cells._free_text),
}
COLUMNS: dict[str, tuple[str, ...]] = {
    ROOM_BOARDS: ("Tour key", "Day", "Hotel code", "Room type", "Meal plan"),
    MEETINGS: ("Tour key", "Start date", "Meeting point", "Meeting time"),
}
REQUIRED: dict[str, tuple[str, ...]] = {
    ROOM_BOARDS: ("Tour key", "Day", "Hotel code", "Room type", "Meal plan"),
    MEETINGS: ("Tour key", "Start date"),
}
CONVERTERS: dict[str, dict[str, tuple[str, Any]]] = {
    ROOM_BOARDS: {
        "Tour key": ("tour_key", rs._text),
        "Day": ("day_no", lambda v: cells._count(v, 1, plan_span.MAX_DAYS)),
        "Hotel code": ("hotel_code", cells._upper),
        "Room type": ("room_type", rs._text),
        "Meal plan": ("meal_plan", cells._meal_plan),
    },
    MEETINGS: {
        "Tour key": ("tour_key", rs._text),
        "Start date": ("start_date", rs._date),
        "Meeting point": ("meeting_point", cells._free_text),
        "Meeting time": ("meeting_time", cells._time),
    },
}
README_LINES = (
    "Tours (tour pack): Supplier code = the ground handler that runs the tour (SUP-...), Default channel (b2b, "
    "fixed_departure, b2c_tailor_made), Trip style, Child age max (2-17), Infant age max (0-4, below the child age). "
    "Empty = unchanged.",
    "Tours: No-hotel nights = the nights that need no hotel (night N is between day N and day N+1), separated by ; "
    "(e.g. 3; 4), or none to clear them. No-hotel reason (20-500 characters) is required when the nights change.",
    "Room boards: Tour key, Day, Hotel code, Room type, Meal plan = the board of a hotel night the tour has (or gets "
    "on Components), without listing the whole tour on Components.",
    "Departure meeting: Tour key, Start date, Meeting point (a public place, never a traveller's address), Meeting "
    "time (HH:MM, local) of a departure the tour has (or gets on Departures). Empty = unchanged. The agencies on the "
    "departure are told.",
)
BASE_COLUMNS = ("Sheet", "Tour key", "Start date", *TOUR_COLUMNS, "Meeting point", "Meeting time")
BASE_CONVERTERS: dict[str, tuple[str, Any]] = {
    "Tour key": ("tour_key", rs._text),
    "Start date": ("start_date", rs._date),
    **TOUR_CONVERTERS,
    "Meeting point": ("meeting_point", cells._free_text),
    "Meeting time": ("meeting_time", cells._time),
}
FACTS_SQL = """
SELECT p.id::text AS id, p.supplier_id::text AS supplier_id, upper(s.code) AS supplier_code,
       s.company_name AS supplier_name, p.default_channel, p.trip_style, p.child_age_max, p.infant_age_max,
       p.no_hotel_nights, p.sellable
FROM booking.trip_plans p LEFT JOIN booking.suppliers s ON s.id = p.supplier_id WHERE p.id = ANY($1::uuid[])
"""
SUPPLIERS_SQL = (  # AA-1430: a hidden old DMC is never picked
    "SELECT upper(code) AS code, id::text AS id, company_name,"
    " CASE WHEN hidden_at IS NULL THEN status ELSE 'hidden' END AS status"
    " FROM booking.suppliers WHERE upper(code) = ANY($1::text[])"
)
ROOMS_SQL = """
SELECT upper(h.code) AS hotel_code, lower(regexp_replace(btrim(t.name), '\\s+', ' ', 'g')) AS room_type,
       t.id::text AS id, t.status, h.status AS hotel_status
FROM booking.hotel_room_types t JOIN booking.hotels h ON h.id = t.hotel_id
WHERE upper(h.code) = ANY($1::text[])
"""
INACTIVE_ITEMS_SQL = """
SELECT rt.id::text AS id, 'room type ' || ho.code || ' ' || rt.name AS label
FROM booking.hotel_room_types rt JOIN booking.hotels ho ON ho.id = rt.hotel_id
WHERE rt.id = ANY($1::uuid[]) AND (rt.status <> 'active' OR ho.status <> 'active')
UNION ALL
SELECT id::text, 'service ' || code FROM booking.services WHERE id = ANY($2::uuid[]) AND status <> 'active'
"""
DEPARTURES_SQL = """
SELECT id::text AS id, trip_plan_id::text AS plan_id, start_date, status, meeting_point, meeting_time
FROM booking.departures WHERE trip_plan_id = ANY($1::uuid[])
"""
NEW_DEPARTURE_SQL = (
    "SELECT d.id::text FROM booking.departures d JOIN booking.trip_plans p ON p.id = d.trip_plan_id"
    " WHERE p.source_system = 'cis' AND p.source_id = $1 AND d.start_date = $2"
)
EXPORT_FACTS_SQL = """
SELECT p.source_id, s.code AS supplier_code, p.default_channel, p.trip_style, p.child_age_max, p.infant_age_max,
       p.no_hotel_nights, p.no_hotel_nights_reason
FROM booking.trip_plans p LEFT JOIN booking.suppliers s ON s.id = p.supplier_id
WHERE p.source_system = 'cis' AND p.source_id = ANY($1::text[])
"""
EXPORT_MEETINGS_SQL = """
SELECT p.source_id, d.start_date, d.meeting_point, d.meeting_time
FROM booking.departures d JOIN booking.trip_plans p ON p.id = d.trip_plan_id
WHERE p.source_system = 'cis' AND p.source_id = ANY($1::text[]) AND d.status <> 'cancelled' AND d.start_date > $2
ORDER BY p.source_id, d.start_date
"""
TOUR_FIELDS = tuple(name for name, _ in TOUR_CONVERTERS.values())
OUTDATED_TEXT = (
    "{code} was written before the supplier codes were renumbered and may name another company today: export a new"
    " file, or download the blank one, and set the code there"
)
COMMERCIAL = ("supplier_id", "default_channel", "trip_style")


@dataclass
class TourFacts:
    """What the tour pack changes on one plan (only what differs from the plan today)."""

    commercial: dict[str, Any] = field(default_factory=dict)  # supplier_id / default_channel / trip_style -> new
    ages: tuple[int | None, int | None] | None = None  # (child, infant) after the merge, when they change
    nights: tuple[list[int], str] | None = None  # (nights, reason), when they change
    boards: int = 0  # hotel nights whose board changes
    meetings: list[dict[str, Any]] = field(default_factory=list)  # {departure_id | start_date, changes, before}
    diff: dict[str, dict[str, Any]] = field(default_factory=dict)  # fact -> {before, after}, for the dry run
    kept: list[str] = field(default_factory=list)  # cells a prefilled file carried over: the newer value stays

    def changed(self) -> list[str]:
        out = [("supplier" if k == "supplier_id" else k) for k in COMMERCIAL if k in self.commercial]
        return out + (["age_bands"] if self.ages else []) + (["no_hotel_nights"] if self.nights else [])


Report = Callable[[str, Mapping[str, Any], str | None, str, str], None]


def _same_text(value: Any) -> Any:
    """A stored text as the file reads it back (single spaces), so a meeting point typed on the form with two spaces
    is not a change when the prefilled file comes back unchanged."""
    return " ".join(value.split()) if isinstance(value, str) else value


def _filled(row: Mapping[str, Any]) -> bool:
    return any(row.get(name) is not None for name in TOUR_FIELDS)


# ── Checks without a database ────────────────────────────────────────────────


def check_shapes(sheets: Any, report: Report) -> None:
    """Channel and trip style, a night board or a meeting given twice, a Components board that says otherwise."""
    for t in sheets.tours:
        if t.get("default_channel") and t["default_channel"] not in CHANNELS:
            report("Tours", t, "Default channel", "invalid_value", f"the channel is one of {', '.join(CHANNELS)}")
        if t.get("trip_style") and len(t["trip_style"]) > TRIP_STYLE_MAX:
            report("Tours", t, "Trip style", "invalid_value", f"a trip style has at most {TRIP_STYLE_MAX} characters")
    explicit = {_night(c): c["meal_plan"] for c in sheets.components if c.get("meal_plan")}
    seen: set[tuple[Any, ...]] = set()
    for b in sheets.room_boards:
        key = _night(b)
        if key in seen:
            report(ROOM_BOARDS, b, "Day", "duplicate_component", "the same hotel night is listed twice")
        seen.add(key)
        if b.get("meal_plan") and explicit.get(key, b["meal_plan"]) != b["meal_plan"]:
            report(
                ROOM_BOARDS,
                b,
                "Meal plan",
                "conflicting_meal_plan",
                f"the Components sheet gives this night {explicit[key]}",
            )
    dates: set[tuple[Any, ...]] = set()
    for m in sheets.meetings:
        key = (m.get("tour_key"), m.get("start_date"))
        if key in dates:
            report(MEETINGS, m, "Start date", "duplicate_departure", "the same departure is listed twice")
        dates.add(key)
        if m.get("meeting_point") and len(m["meeting_point"]) > departure_ops.MAX_POINT:
            report(
                MEETINGS,
                m,
                "Meeting point",
                "invalid_meeting_point",
                f"a meeting point of at most {departure_ops.MAX_POINT} characters",
            )


def _night(row: Mapping[str, Any]) -> tuple[Any, ...]:
    return (row.get("tour_key"), row.get("day_no"), row.get("hotel_code"), rs._key(row.get("room_type")))


# ── Matching against the database ────────────────────────────────────────────


async def match(conn: asyncpg.Connection, sheets: Any, plans: Mapping[str, Any], staff: Staff, report: Report) -> None:
    """Resolve the tour pack against the plans :func:`app.catalog.price_import.match` returned (call it after that:
    the Room boards apply to the components it resolved and the meetings may name its new departures). Each plan
    gets ``plan.pack`` (:class:`TourFacts`); problems go through ``report``. No query runs for an empty column."""
    for plan in plans.values():
        plan.pack = TourFacts()
    base = Base.of(getattr(sheets, "base", ()))
    await _match_tours(conn, sheets, plans, base, report)
    await _match_boards(conn, sheets, plans, report)
    await _match_meetings(conn, sheets, plans, staff, base, report)


@dataclass
class Base:
    """The export base of a prefilled file (hidden sheet :data:`BASE`): the tour pack values at export time."""

    tours: dict[str, dict[str, Any]] = field(default_factory=dict)  # tour key -> Tours values
    meetings: dict[tuple[str, date], dict[str, Any]] = field(default_factory=dict)  # (tour key, start) -> values

    @classmethod
    def of(cls, rows: Sequence[Mapping[str, Any]]) -> Base:
        out = cls()
        for r in rows:
            if not r.get("tour_key"):
                continue
            if r.get("sheet") == "Tours":
                out.tours[r["tour_key"]] = dict(r)
            elif r.get("start_date") is not None:
                out.meetings[(r["tour_key"], r["start_date"])] = dict(r)
        return out


@dataclass
class Cell:
    """One cell of the file compared three ways: the file's value, the export base row (None = no base) and now."""

    sheet: str
    row: Mapping[str, Any]
    column: str
    name: str
    base: Mapping[str, Any] | None
    now: Any


def _same(value: Any) -> Any:
    return _same_text(value.upper() if isinstance(value, str) else value)


def _nights_of(value: Any) -> list[int]:
    return sorted(value or [])


def _wanted(cell: Cell, facts: TourFacts, report: Report, norm: Callable[[Any], Any] = _same_text) -> Any:
    """The file's value of one cell when it is a change to write, else None. Without an export base a value that
    differs from now is a change. With one, a cell still equal to the exported value was not edited: the value of now
    stays (``facts.kept``), and an edited cell whose value also changed since the export is ``changed_since_export``."""
    wanted = cell.row.get(cell.name)
    if wanted is None or norm(wanted) == norm(cell.now):
        return None
    if cell.base is not None:
        exported = cell.base.get(cell.name)
        if norm(wanted) == norm(exported):
            facts.kept.append(cell.name)
            return None
        if norm(exported) != norm(cell.now):
            report(
                cell.sheet,
                cell.row,
                cell.column,
                "changed_since_export",
                f"changed on the form after this file was exported (now {_show(cell.now)}): export a new file, "
                "or set it on the form",
            )
            return None
    return wanted


def _show(value: Any) -> str:
    if isinstance(value, time):
        return value.strftime("%H:%M")
    if isinstance(value, list):
        return "; ".join(str(n) for n in value) or "none"
    return "empty" if value is None else str(value)


async def _match_tours(
    conn: asyncpg.Connection, sheets: Any, plans: Mapping[str, Any], base: Base, report: Report
) -> None:
    rows = [t for t in sheets.tours if t.get("tour_key") in plans and _filled(t)]
    if not rows:
        return
    now = {r["id"]: r for r in await conn.fetch(FACTS_SQL, [plans[t["tour_key"]].id for t in rows])}
    codes = sorted({t["supplier_code"] for t in rows if t.get("supplier_code")})
    suppliers = {r["code"]: r for r in await conn.fetch(SUPPLIERS_SQL, codes)} if codes else {}
    # After the lookup: a renumbering in between is seen here.
    outdated = bool(codes) and sheets.code_series != await code_series.series(conn)
    for t in rows:
        plan = plans[t["tour_key"]]
        current = now.get(plan.id)
        if current is None:
            continue
        exported = base.tours.get(t["tour_key"])
        cell = _tour_cells(t, current, exported)
        if outdated and _sets_supplier(t, exported):
            code = t["supplier_code"]
            report("Tours", t, "Supplier code", code_series.OUTDATED, OUTDATED_TEXT.format(code=code))
            t = {**t, "supplier_code": None}
            cell = _tour_cells(t, current, exported)
        _commercial(t, current, suppliers, plan.pack, cell, report)
        _ages(t, current, plan.pack, cell, report)
        _no_hotel(t, current, plan, cell, report)


def _tour_cells(
    t: Mapping[str, Any], current: Mapping[str, Any], exported: Mapping[str, Any] | None
) -> Callable[[str], Cell]:
    def cell(column: str) -> Cell:
        name = TOUR_CONVERTERS[column][0]
        return Cell("Tours", t, column, name, exported, current.get(name))

    return cell


def _sets_supplier(t: Mapping[str, Any], exported: Mapping[str, Any] | None) -> bool:
    """The row gives a Supplier code that is not the one it was exported with (a suggested one is not either)."""
    code = t.get("supplier_code")
    return code is not None and (exported is None or _same(code) != _same(exported.get("supplier_code")))


def _company(code: str | None, name: str | None) -> str | None:
    return " ".join(filter(None, (code, name))) or None


def _commercial(
    t: Mapping[str, Any],
    current: Mapping[str, Any],
    suppliers: Mapping[str, Any],
    facts: TourFacts,
    cell: Callable[[str], Cell],
    report: Report,
) -> None:
    code = _wanted(cell("Supplier code"), facts, report, _same)
    if code:
        found = suppliers.get(code)
        if found is None:
            report("Tours", t, "Supplier code", "unknown_supplier", f"no supplier {code}")
        elif found["id"] != current["supplier_id"] and found["status"] != "active":
            report("Tours", t, "Supplier code", "supplier_inactive", f"{code} is {found['status']}: pick an active one")
        elif found["id"] != current["supplier_id"]:
            facts.commercial["supplier_id"] = found["id"]
            facts.diff["supplier"] = {
                "before": _company(current["supplier_code"], current["supplier_name"]),
                "after": _company(code, found["company_name"]),
            }
    for column in ("Default channel", "Trip style"):
        name = TOUR_CONVERTERS[column][0]
        value = _wanted(cell(column), facts, report)
        if value is not None:
            facts.commercial[name] = value
            facts.diff[name] = {"before": current[name], "after": value}


def _ages(
    t: Mapping[str, Any], current: Mapping[str, Any], facts: TourFacts, cell: Callable[[str], Cell], report: Report
) -> None:
    if t.get("child_age_max") is None and t.get("infant_age_max") is None:
        return
    child_new = _wanted(cell("Child age max"), facts, report)
    infant_new = _wanted(cell("Infant age max"), facts, report)
    child = current["child_age_max"] if child_new is None else child_new
    infant = current["infant_age_max"] if infant_new is None else infant_new
    if (child, infant) == (current["child_age_max"], current["infant_age_max"]):
        return
    if child is not None and infant is not None and infant >= child:
        report("Tours", t, "Infant age max", "invalid_age_bands", "the infant age must be below the child age")
        return
    facts.ages = (child, infant)
    facts.diff["age_bands"] = {
        "before": {"child_age_max": current["child_age_max"], "infant_age_max": current["infant_age_max"]},
        "after": {"child_age_max": child, "infant_age_max": infant},
    }


def _days(plan: Any) -> int:
    """The tour's days (the ``app.catalog.operability.days_of`` rule): catalog length, highest component day, 1."""
    parts = plan.components if plan.components is not None else plan.components_now
    top = max((int(c["day_no"]) for c in parts), default=1)
    return min(max(int(plan.duration_days or 1), top, 1), plan_span.MAX_DAYS)


def _no_hotel(
    t: Mapping[str, Any], current: Mapping[str, Any], plan: Any, cell: Callable[[str], Cell], report: Report
) -> None:
    wanted = _wanted(cell("No-hotel nights"), plan.pack, report, _nights_of)
    if wanted is None:
        return
    days = _days(plan)
    bad = [n for n in wanted if not 1 <= n < days]
    reason = t.get("no_hotel_reason") or ""
    if bad:
        report("Tours", t, "No-hotel nights", "invalid_night", f"a {days}-day tour has nights 1 to {days - 1}")
    elif not sell_exceptions.REASON_MIN <= len(reason) <= sell_exceptions.REASON_MAX:
        report(
            "Tours",
            t,
            "No-hotel reason",
            "required" if not reason else "invalid_value",
            f"say why in {sell_exceptions.REASON_MIN} to {sell_exceptions.REASON_MAX} characters",
        )
    else:
        plan.pack.nights = (wanted, reason)
        plan.pack.diff["no_hotel_nights"] = {"before": _nights_of(current["no_hotel_nights"]), "after": wanted}


def _items(plan: Any) -> list[dict[str, Any]]:
    """The set the board applies to: the file's new set, else a copy of the plan's set today."""
    if plan.components is not None:
        return plan.components
    keys = ("day_no", "hotel_room_type_id", "service_id", "meal_plan")
    return [{k: c.get(k) for k in keys} for c in plan.components_now]


async def _match_boards(conn: asyncpg.Connection, sheets: Any, plans: Mapping[str, Any], report: Report) -> None:
    rows = [b for b in sheets.room_boards if b.get("hotel_code") and b.get("room_type") and b.get("day_no")]
    if not rows:
        return
    codes = sorted({b["hotel_code"] for b in rows})
    rooms = {(r["hotel_code"], r["room_type"]): r for r in await conn.fetch(ROOMS_SQL, codes)}
    copied = {key for key, plan in plans.items() if plan.components is None}  # sets the file does not list
    sets: dict[str, list[dict[str, Any]]] = {}
    first: dict[str, Mapping[str, Any]] = {}  # the first Room boards row that changes a copied set
    for b in rows:
        plan = plans.get(b.get("tour_key") or "")
        if plan is None:
            report(ROOM_BOARDS, b, "Tour key", "unknown_tour", f"no trip plan with the key {b['tour_key']}")
            continue
        room = rooms.get((b["hotel_code"], rs._key(b["room_type"])))
        if room is not None and (room["status"] != "active" or room["hotel_status"] != "active"):
            report(ROOM_BOARDS, b, "Room type", "inactive_item", "the room type or hotel is inactive")
            continue
        items = sets.setdefault(plan.key, _items(plan))
        room_id = room["id"] if room is not None else None
        night = next((c for c in items if c["day_no"] == b["day_no"] and c["hotel_room_type_id"] == room_id), None)
        if room is None or night is None:
            report(
                ROOM_BOARDS,
                b,
                "Room type",
                "unknown_component",
                f"the tour has no {b['room_type']} at {b['hotel_code']} on day {b['day_no']}: add it on Components",
            )
            continue
        if night.get("meal_plan") != b["meal_plan"]:
            night["meal_plan"] = b["meal_plan"]
            plan.pack.boards += 1
            plan.components = items
            if plan.key in copied:
                first.setdefault(plan.key, b)
    await _check_copied_sets(conn, plans, first, report)


async def _check_copied_sets(
    conn: asyncpg.Connection, plans: Mapping[str, Any], first: Mapping[str, Mapping[str, Any]], report: Report
) -> None:
    """A board change writes the tour's whole set again (``plan_components.replace_components``), which refuses an
    inactive room type or service: say so here, on the Room boards row, so Check finds what Import would refuse."""
    if not first:
        return
    parts = [c for key in first for c in plans[key].components]
    rooms = sorted({c["hotel_room_type_id"] for c in parts if c.get("hotel_room_type_id")})
    services = sorted({c["service_id"] for c in parts if c.get("service_id")})
    inactive = {r["id"]: r["label"] for r in await conn.fetch(INACTIVE_ITEMS_SQL, rooms, services)}
    for key, row in first.items():
        ids = [c.get("hotel_room_type_id") or c.get("service_id") for c in plans[key].components]
        bad = sorted({inactive[i] for i in ids if i in inactive})
        if bad:
            report(
                ROOM_BOARDS,
                row,
                "Tour key",
                "inactive_component",
                f"the tour has an inactive item ({', '.join(bad)}): replace it on Components (the whole tour) first",
            )


async def _match_meetings(
    conn: asyncpg.Connection, sheets: Any, plans: Mapping[str, Any], staff: Staff, base: Base, report: Report
) -> None:
    rows = [m for m in sheets.meetings if m.get("start_date")]
    if not rows:
        return
    allowed = staff.can("ops.write")
    ids = [p.id for p in plans.values()]
    existing = {(r["plan_id"], r["start_date"]): r for r in await conn.fetch(DEPARTURES_SQL, ids)}
    for m in rows:
        plan = plans.get(m.get("tour_key") or "")
        if plan is None:
            report(MEETINGS, m, "Tour key", "unknown_tour", f"no trip plan with the key {m['tour_key']}")
            continue
        dep = existing.get((plan.id, m["start_date"]))
        new = dep is None and any(d["start_date"] == m["start_date"] for d in plan.new_departures)
        if dep is None and not new:
            report(MEETINGS, m, "Start date", "unknown_departure", "the tour has no departure on this date")
            continue
        exported = base.meetings.get((plan.key, m["start_date"])) if dep is not None else None
        changes: dict[str, Any] = {}
        for column, name in (("Meeting point", "meeting_point"), ("Meeting time", "meeting_time")):
            value = _wanted(Cell(MEETINGS, m, column, name, exported, dep[name] if dep else None), plan.pack, report)
            if value is not None:
                changes[name] = value
        if changes and not allowed:
            # An unchanged row (a prefilled file sent back) needs no permission: only a change does.
            report(MEETINGS, m, None, "forbidden", "changing the meeting of a departure needs the ops.write permission")
        elif changes and dep is not None and dep["status"] == "cancelled":
            report(MEETINGS, m, "Start date", "departure_cancelled", "a cancelled departure has no meeting point")
        elif changes:
            before = {k: dep[k] for k in ("meeting_point", "meeting_time")} if dep else None
            plan.pack.meetings.append(
                {
                    "departure_id": dep["id"] if dep else None,
                    "start_date": m["start_date"],
                    "changes": changes,
                    "before": before,
                }
            )


# ── Dry run and import ───────────────────────────────────────────────────────


def _out(value: Any) -> Any:
    return value.strftime("%H:%M") if isinstance(value, time) else value


def _meeting_out(m: Mapping[str, Any]) -> dict[str, Any]:
    before = m.get("before") or {}
    after = {k: m["changes"].get(k, before.get(k)) for k in ("meeting_point", "meeting_time")}
    return {
        "start_date": m["start_date"],
        "before": {k: _out(before.get(k)) for k in after},
        "after": {k: _out(v) for k, v in after.items()},
    }


def preview(plan: Any) -> dict[str, Any]:
    """What the tour pack changes on one tour, before and after (so a maker sees a value the file would replace),
    and the cells a prefilled file carried over while the form has a newer value (kept, not reverted)."""
    facts: TourFacts = plan.pack or TourFacts()
    return {
        "facts_changed": facts.changed(),
        "facts": facts.diff,
        "boards_changed": facts.boards,
        "meetings_changed": len(facts.meetings),
        "meetings": [_meeting_out(m) for m in facts.meetings],
        "kept_since_export": sorted(set(facts.kept)),
    }


def totals(tours: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    return {
        "facts_changed": sum(1 for t in tours if t["facts_changed"]),
        "boards_changed": sum(t["boards_changed"] for t in tours),
        "meetings_changed": sum(t["meetings_changed"] for t in tours),
    }


async def apply(conn: asyncpg.Connection, staff: Staff, plan: Any) -> None:
    """Write one plan's tour pack, after its components and new departures (call inside the import transaction)."""
    facts: TourFacts | None = plan.pack
    if facts is None:
        return
    if facts.commercial:
        await _save_commercial(conn, staff, plan, facts.commercial)
    if facts.ages:
        child, infant = facts.ages
        await age_bands.write_age_bands(conn, staff, plan.key, child_age_max=child, infant_age_max=infant)
    if facts.nights:
        nights, reason = facts.nights
        await sell_exceptions.set_no_hotel_nights(conn, staff, plan.key, nights, reason=reason)
    if facts.meetings and not staff.can("ops.write"):
        raise Forbidden("forbidden", "the meeting point of a departure needs the ops.write permission")
    for m in facts.meetings:
        dep_id = m["departure_id"] or await conn.fetchval(NEW_DEPARTURE_SQL, plan.key, m["start_date"])
        await departure_ops.update_ops(conn, staff, dep_id, m["changes"])


async def _save_commercial(conn: asyncpg.Connection, staff: Staff, plan: Any, changes: Mapping[str, Any]) -> None:
    """Supplier, channel and trip style only (the rest of the commercial row is untouched, unlike the form's PUT),
    re-checked under the row lock with the form's rule; one ``trip_plan.updated`` audit row (via the workbook)."""
    row = await conn.fetchrow(
        "SELECT id::text AS id, sellable, supplier_id::text AS supplier_id, default_channel, trip_style"
        " FROM booking.trip_plans WHERE id = $1::uuid FOR UPDATE",
        plan.id,
    )
    before = dict(row)
    after = {**before, **changes}
    await trip_plan_prices.check_commercial(conn, after, before, plan.id)
    # AA-1466: the operating DMC never changes under an agency's hold
    await sale_dmc.guard_change(conn, plan.id, before["supplier_id"], after["supplier_id"], datetime.now(UTC).date())
    await conn.execute(
        "UPDATE booking.trip_plans SET supplier_id = $2::uuid, default_channel = $3, trip_style = $4, updated_by = $5"
        " WHERE id = $1::uuid",
        plan.id,
        after["supplier_id"],
        after["default_channel"],
        after["trip_style"],
        staff.cis_user_id,
    )
    await audit.record(
        conn,
        actor_type="staff",
        actor_ref=staff.cis_user_id,
        action="trip_plan.updated",
        entity_type="trip_plan",
        entity_id=plan.id,
        before={k: before[k] for k in changes},
        after={"source_id": plan.key, **dict(changes), "via": "price_setup_workbook"},
        entity_label=plan.key[:80],
        summary=f"Updated {', '.join(sorted(changes))} (price setup workbook)",
    )


# ── Template ─────────────────────────────────────────────────────────────────


def _nights_cell(nights: Sequence[int] | None) -> str | None:
    return "; ".join(str(n) for n in sorted(nights)) if nights else None


def tour_cells(t: Mapping[str, Any], *, base: bool = False) -> list[Any]:
    """The tour pack cells of a Tours row (in :data:`TOUR_COLUMNS` order) from the plan's values. AA-1438: a plan
    without a supplier shows the suggested DMC's code (``suggested_supplier_code``); the export ``base`` keeps the
    empty value, so uploading the file unchanged sets the suggestion like any edited cell."""
    return [
        t.get("supplier_code") if base else (t.get("supplier_code") or t.get("suggested_supplier_code")),
        t.get("default_channel"),
        t.get("trip_style"),
        t.get("child_age_max"),
        t.get("infant_age_max"),
        _nights_cell(t.get("no_hotel_nights")),
        t.get("no_hotel_reason") if t.get("no_hotel_nights") else None,
    ]


def write_sheets(
    sheets: dict[str, Any],
    meetings: Sequence[Mapping[str, Any]],
    tours: Sequence[Mapping[str, Any]] = (),
    *,
    export_base: bool = False,
) -> None:
    """Fill the Departure meeting sheet (Room boards stays empty: the Components sheet already carries each board)
    and, for a prefilled export, the hidden :data:`BASE` sheet with the same values (added to ``sheets`` so the
    caller's date format and formula guard cover it)."""
    ws = sheets[MEETINGS]
    for m in meetings:
        ws.append([m["source_id"], m["start_date"], m.get("meeting_point"), m.get("meeting_time")])
    if export_base:
        base = ws.parent.create_sheet(BASE)
        base.append(list(BASE_COLUMNS))
        for t in tours:
            if any(name in t for name in TOUR_FIELDS):
                base.append(["Tours", t["tour_key"], None, *tour_cells(t, base=True), None, None])
        for m in meetings:
            blank = [None] * len(TOUR_COLUMNS)
            base.append(
                [MEETINGS, m["source_id"], m["start_date"], *blank, m.get("meeting_point"), m.get("meeting_time")]
            )
        base.sheet_state = "hidden"
        sheets[BASE] = base
    for sheet in filter(None, (ws, sheets.get(BASE))):
        for row in sheet.iter_rows(min_row=2):
            for cell in row:
                if isinstance(cell.value, time):
                    cell.number_format = "hh:mm"


def read_base(ws: Any, max_rows: int) -> list[dict[str, Any]]:
    """The rows of the :data:`BASE` sheet (at most ``max_rows``). A row with a cell that does not read back is left
    out: that tour or departure then compares with the database alone, like a file without the sheet."""
    rows = ws.iter_rows(values_only=True, max_col=len(BASE_COLUMNS) * 2)
    header = next(rows, None) or ()
    columns = {rs._key(h): i for i, h in enumerate(header) if h is not None}
    out: list[dict[str, Any]] = []
    for row in rows:
        if len(out) >= max_rows:
            break
        try:
            values = {name: conv(_at(row, columns, label)) for label, (name, conv) in BASE_CONVERTERS.items()}
        except ValueError:
            continue
        values["sheet"] = _at(row, columns, "Sheet")
        out.append(values)
    return out


def _at(row: Sequence[Any], columns: Mapping[str, int], label: str) -> Any:
    i = columns.get(rs._key(label))
    return row[i] if i is not None and i < len(row) else None


async def export_facts(
    conn: asyncpg.Connection, keys: Sequence[str], *, include_test: bool = False
) -> dict[str, dict[str, Any]]:
    """The tour pack values of the plans to prefill, by tour key; AA-1438: with the suggested DMC's code of a plan
    that has no supplier (:func:`app.catalog.tour_dmc_suggest.suggested_codes`)."""
    out: dict[str, dict[str, Any]] = {}
    for r in await conn.fetch(EXPORT_FACTS_SQL, list(keys)):
        row = dict(r)
        row["no_hotel_reason"] = row.pop("no_hotel_nights_reason")
        out[row.pop("source_id")] = row
    codes = await tour_dmc_suggest.suggested_codes(conn, list(out), include_test=include_test)
    for key, code in codes.items():
        out[key]["suggested_supplier_code"] = code
    return out


def suggestion_note(facts: Mapping[str, Mapping[str, Any]]) -> str | None:
    """The workbook note saying how many Supplier code cells hold a suggested DMC (AA-1438), or None."""
    n = sum(1 for f in facts.values() if f.get("suggested_supplier_code"))
    if not n:
        return None
    return (
        f"Supplier code of {n} tour(s) without a supplier is prefilled with the DMC suggested from the CIS "
        "tour-supplier link: upload the file to confirm it, or clear the cell to leave the tour without a supplier."
    )


async def export_meetings(conn: asyncpg.Connection, keys: Sequence[str], today: date) -> list[dict[str, Any]]:
    return [dict(r) for r in await conn.fetch(EXPORT_MEETINGS_SQL, list(keys), today)]
