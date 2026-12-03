"""What an AA tour price includes, and whether the CIS inclusions match it (AA-1369; root business owner answer #2 of
2026-12-02: each AA tour price already includes its hotels and meals, and the price is a reference for the buyer).

**The basis** (:class:`Basis`): what prices a tour, as hotel nights with their board and meal services. Today it is
read from the trip plan's components (:func:`basis_from_components`): a room component on day ``n`` is night ``n`` on
the component's board (``trip_plan_components.meal_plan``), else on the pricing policy's default board
(``hotel_default_board``, the board the quote asks the rates for, ``app.b2b.components``); several room types on one
day are one night (the first board in component order). A ``meal`` service is a meal of its day, its kind read from
its title (breakfast, lunch, dinner, else ``other``). The basis is the one seam the rest reads: a DMC package rate
(a later slice) can feed the same :class:`Night` and :class:`Meal` lists from its own basis and board, and the block
and the checks below stay as they are. A tour without components (hand-priced) has the basis ``none``: its block
carries the CIS lines only.

**The block** (:func:`block`, ``booking.b2b.v1`` 1.16 ``TariffItem.includes``): ``summary`` ("4 nights BB, 2
dinners"; null without nights and meals), ``hotel_nights`` per board in order of the first night, ``meal_services``
counted by kind, and the CIS ``inclusions`` and ``exclusions`` lines (``catalog.v_tour`` text split at line breaks,
bullet characters and semicolons; at most :data:`MAX_LINES` lines of :data:`MAX_LINE_CHARS`). Read live from CIS,
never copied into a Booking table (O7).

**The check** (:func:`coverage`, the price workbench's ``inclusions`` check): with a basis from components and CIS
inclusions text, the reasons the two disagree, both ways: the CIS inclusions mention a hotel, breakfast, lunch, dinner
or meals that no priced night or meal service covers (``inclusion_not_priced``); a priced hotel night or meal the CIS
inclusions do not mention (``priced_not_included``); a meal the CIS exclusions list while it is priced
(``excluded_but_priced``). A board covers its meals (BB breakfast, HB breakfast and dinner, FB and AI all three). A
warning only: it never changes a price or a step.

Vocabulary only (words, never a threshold): the mention words below are matched case-insensitively on whole words
("half board" and "half-board" alike); a meal count ("3B", "2L", "1D") only in capitals with no space, never a
decimal or a bottle size ("0.5L", "1L water"). CIS text is split into lines at line breaks, bullets and semicolons,
never at a spaced hyphen (a route "Hanoi - Halong Bay" stays one line).

**Hard-wrapped CIS text** (S303 live check): many CIS inclusions are wrapped at a fixed width, so a sentence runs over
two or more line breaks ("Transfer and" / "airport pick-up"). Before the split, a line break inside a sentence is
read as a space (:func:`unwrap`): the line does not end a sentence (no ``. ! ? : ;`` at its end) and the next line is
not a bullet, and the line is visibly mid-phrase: the next line starts with "and" / "or" / "&" (any case,
:data:`_LEAD_WORDS`), or the line ends with a word that cannot end an item ("and", "of", "the"…, :data:`_TRAIL_WORDS`),
or the next line starts lower case and either the line ends with a comma or the next line starts with a connective
("with", "including", "plus", "per"…, :data:`_LOWER_LEAD_WORDS`). A lower-case start alone is not enough: a list
written in lower case without full stops ("international flights" / "visa fees") keeps one item per line, just as a
capitalised next line ("Daily breakfast") does, since CIS lists often carry no full stops. Bullets and every other
line break stay. A doubled full stop left by the wrap ("person. .") reads as one.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import asyncpg

from app.catalog.destinations import CATALOG_ERRORS

SOURCE_COMPONENTS = "components"
SOURCE_NONE = "none"
MEAL_KINDS: tuple[str, ...] = ("breakfast", "lunch", "dinner", "other")
BOARD_MEALS: dict[str, frozenset[str]] = {
    "RO": frozenset(),
    "BB": frozenset({"breakfast"}),
    "HB": frozenset({"breakfast", "dinner"}),
    "FB": frozenset({"breakfast", "lunch", "dinner"}),
    "AI": frozenset({"breakfast", "lunch", "dinner"}),
}
BOARDS_WITH: dict[str, str] = {"breakfast": "BB, HB, FB or AI", "lunch": "FB or AI", "dinner": "HB, FB or AI"}
MAX_LINES = 30  # technical-constant: lines of CIS text an answer carries (a response bound), not a policy
MAX_LINE_CHARS = 300  # technical-constant: characters per CIS line (a response bound), not a policy
BATCH = 500

INCLUSION_NOT_PRICED = "inclusion_not_priced"
PRICED_NOT_INCLUDED = "priced_not_included"
EXCLUDED_BUT_PRICED = "excluded_but_priced"

# Never a spaced hyphen: "Hanoi - Halong Bay" is one line (a leading "- " is a bullet, _BULLET strips it).
_SPLIT = re.compile(r"[\r\n;•·]+")
_BULLET = re.compile(r"^[\s\-*•·–—>]+")
# Hard-wrapped CIS text (see the module doc): a line break inside a sentence reads as a space.
_BREAK = re.compile(r"\r\n|\r|\n")
_BULLET_START = re.compile(r"^\s*[\-*•·–—>]")
_SENTENCE_END = re.compile(r"[.!?:;]\s*$")
_DOUBLE_STOP = re.compile(r"\.(?:\s+\.)+")
_LEAD = re.compile(r"[A-Za-z]+|&")
# Vocabulary only (words, never a threshold). A next line that starts with one of these (any case) carries the
# sentence on; so does a line that ends with one of the trailing words (lower case only, so "Plan A" ends a line).
_LEAD_WORDS: frozenset[str] = frozenset({"and", "or", "&"})
# A next line that starts with one of these in lower case carries the sentence on ("Transfers by car" / "with driver");
# capitalised ("With driver") it is a new item, like any capitalised line.
_LOWER_LEAD_WORDS: frozenset[str] = frozenset({"with", "without", "including", "excluding", "plus", "per"})
_TRAIL_WORDS: frozenset[str] = frozenset(
    "and or & with without for of to in on at by from per plus the a an as into via during between than including "
    "includes".split()
)


def _words(pattern: str) -> re.Pattern[str]:
    return re.compile(rf"\b({pattern})\b", re.IGNORECASE)


def _meal_count(letter: str) -> re.Pattern[str]:
    """A meal count such as "3B" / "2L" / "1D" (case-sensitive, no space, never a decimal such as "0.5L" or a size
    followed by water or bottle such as "1L water")."""
    return re.compile(rf"(?<![\d.,])\b\d{{1,2}}{letter}\b(?![^;,\n]{{0,20}}\b(?:[Ww]ater|[Bb]ottles?)\b)")


_BOARD_WORDS = r"half[- ]board|full[- ]board|all[- ]inclusive"
_MENTIONS: dict[str, tuple[re.Pattern[str], ...]] = {
    "hotel": (
        _words(
            r"hotels?|accommodations?|lodges?|resorts?|homestays?|guest ?houses?|hostels?|twin share|twin sharing|"
            r"rooms?|overnights?"
        ),
    ),
    "breakfast": (_words(rf"breakfasts?|{_BOARD_WORDS}"), _meal_count("B")),
    "lunch": (_words(r"lunch(es)?|full[- ]board|all[- ]inclusive"), _meal_count("L")),
    "dinner": (_words(rf"dinners?|suppers?|{_BOARD_WORDS}"), _meal_count("D")),
    "meals": (_words(r"meals?"),),
}
_MEAL_TITLE: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("breakfast", re.compile(r"\bbreakfast", re.IGNORECASE)),
    ("lunch", re.compile(r"\blunch", re.IGNORECASE)),
    ("dinner", re.compile(r"\b(dinner|supper)", re.IGNORECASE)),
)


# ── Pure part ────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Night:
    day_no: int
    board: str


@dataclass(frozen=True)
class Meal:
    day_no: int
    kind: str  # one of MEAL_KINDS


@dataclass(frozen=True)
class Basis:
    """What prices a tour: hotel nights with their board and meal services (see the module doc)."""

    source: str = SOURCE_NONE
    nights: tuple[Night, ...] = ()
    meals: tuple[Meal, ...] = ()


@dataclass(frozen=True)
class Tour:
    """One tour's basis and its CIS text (``catalog`` False = the CIS text could not be read)."""

    basis: Basis
    inclusions: str = ""
    exclusions: str = ""
    catalog: bool = True


def meal_kind(title: str | None) -> str:
    """A meal service's kind from its title (breakfast, lunch, dinner; else ``other``)."""
    for kind, pattern in _MEAL_TITLE:
        if pattern.search(title or ""):
            return kind
    return "other"


def basis_from_components(rows: Iterable[Mapping[str, Any]], default_board: str | None) -> Basis:
    """The basis of a tour priced by its components (rows: ``day_no``, ``room_type_id``, ``meal_plan``,
    ``service_type``, ``service_title``). No component = the basis ``none``."""
    nights: dict[int, str] = {}
    meals: list[Meal] = []
    seen = False
    for row in rows:
        seen = True
        day = int(row["day_no"])
        if row.get("room_type_id"):
            nights.setdefault(day, str(row.get("meal_plan") or default_board or "RO"))
        elif row.get("service_type") == "meal":
            meals.append(Meal(day, meal_kind(row.get("service_title"))))
    if not seen:
        return Basis()
    ordered = tuple(Night(day, board) for day, board in sorted(nights.items()))
    return Basis(SOURCE_COMPONENTS, ordered, tuple(sorted(meals, key=lambda m: (m.day_no, m.kind))))


def _lead_word(line: str) -> str:
    found = _LEAD.match(line)
    return found.group(0) if found else ""


def _trail_word(line: str) -> str:
    words = line.split()
    return words[-1] if words else ""


def _continues(previous: str, line: str) -> bool:
    """True when the line break between ``previous`` and ``line`` is inside a sentence (see the module doc)."""
    if not previous.strip() or not line.strip() or _SENTENCE_END.search(previous) or _BULLET_START.match(line):
        return False
    head = line.lstrip()
    lead = _lead_word(head)
    if lead.lower() in _LEAD_WORDS or _trail_word(previous) in _TRAIL_WORDS:
        return True
    # A lower-case start alone is a lower-case list item; it carries on only after a comma or with a connective.
    return head[0].islower() and (previous.rstrip().endswith(",") or lead in _LOWER_LEAD_WORDS)


def unwrap(text: str | None) -> str:
    """Hard-wrapped CIS text with its in-sentence line breaks read as spaces and a doubled full stop as one; bullets
    and every other line break stay (see the module doc)."""
    joined: list[str] = []
    for line in _BREAK.split(text or ""):
        if joined and _continues(joined[-1], line):
            joined[-1] = f"{joined[-1].rstrip()} {line.strip()}"
        else:
            joined.append(line)
    return _DOUBLE_STOP.sub(".", "\n".join(joined))


def lines(text: str | None) -> list[str]:
    """CIS free text as lines (wrapped lines joined by :func:`unwrap`, then split at line breaks, bullets and
    semicolons), bounded (:data:`MAX_LINES`)."""
    out: list[str] = []
    for piece in _SPLIT.split(unwrap(text)):
        line = " ".join(_BULLET.sub("", piece).split())
        if line:
            out.append(line[:MAX_LINE_CHARS])
        if len(out) == MAX_LINES:
            break
    return out


def hotel_nights(basis: Basis) -> list[dict[str, Any]]:
    """Nights per board, in order of the board's first night."""
    counts: dict[str, int] = {}
    for night in basis.nights:
        counts[night.board] = counts.get(night.board, 0) + 1
    return [{"meal_plan": board, "nights": n} for board, n in counts.items()]


def meal_services(basis: Basis) -> dict[str, int]:
    counts = dict.fromkeys(MEAL_KINDS, 0)
    for meal in basis.meals:
        counts[meal.kind] += 1
    return counts


def _count(n: int, word: str) -> str:
    return f"{n} {word if n == 1 else word + ('es' if word.endswith('ch') else 's')}"


def summary_text(basis: Basis) -> str | None:
    """ "4 nights BB, 1 night HB, 2 dinners, 1 other meal"; None without nights and meals."""
    parts = [f"{_count(h['nights'], 'night')} {h['meal_plan']}" for h in hotel_nights(basis)]
    for kind, n in meal_services(basis).items():
        if n:
            parts.append(_count(n, "other meal") if kind == "other" else _count(n, kind))
    return ", ".join(parts) or None


def block(tour: Tour) -> dict[str, Any]:
    """The ``includes`` block of a tariff row (contract 1.16)."""
    return {
        "source": tour.basis.source,
        "summary": summary_text(tour.basis),
        "hotel_nights": hotel_nights(tour.basis),
        "meal_services": meal_services(tour.basis),
        "inclusions": lines(tour.inclusions),
        "exclusions": lines(tour.exclusions),
    }


def mentions(text: str | None) -> set[str]:
    """What a CIS text mentions: ``hotel``, ``breakfast``, ``lunch``, ``dinner``, ``meals`` (generic)."""
    return {name for name, patterns in _MENTIONS.items() if any(p.search(text or "") for p in patterns)}


def priced(basis: Basis) -> dict[str, list[str]]:
    """``{item: what prices it}``: ``hotel`` (the nights) and each meal kind (the boards and meal services)."""
    out: dict[str, list[str]] = {}
    if basis.nights:
        out["hotel"] = [_count(len(basis.nights), "hotel night")]
    for board in dict.fromkeys(n.board for n in basis.nights):
        for kind in sorted(BOARD_MEALS.get(board, frozenset())):
            out.setdefault(kind, []).append(f"{board} nights")
    for kind, n in meal_services(basis).items():
        if n:
            out.setdefault(kind, []).append(_count(n, f"{kind} service" if kind != "other" else "other meal service"))
    return out


def _not_priced(item: str) -> str:
    if item == "hotel":
        return "The CIS inclusions mention a hotel, but no hotel night is priced"
    if item == "meals":
        return "The CIS inclusions mention meals, but no meal is priced (no hotel board with meals, no meal service)"
    return (
        f"The CIS inclusions mention {item}, but no priced hotel night includes {item} ({BOARDS_WITH[item]}) "
        f"and no {item} service is priced"
    )


def _finding(code: str, item: str, reason: str) -> dict[str, str]:
    return {"code": code, "item": item, "reason": reason}


def _unpriced_mentions(said: set[str], have: Mapping[str, list[str]]) -> list[dict[str, str]]:
    """What the CIS inclusions mention that nothing priced covers."""
    unpriced = said - set(have)
    found = [_finding(INCLUSION_NOT_PRICED, i, _not_priced(i)) for i in ("hotel", *MEAL_KINDS[:3]) if i in unpriced]
    if "meals" in said and not said & set(MEAL_KINDS) and not any(k in have for k in MEAL_KINDS):
        found.append(_finding(INCLUSION_NOT_PRICED, "meals", _not_priced("meals")))
    return found


def _priced_unsaid(said: set[str], excluded: set[str], have: Mapping[str, list[str]]) -> list[dict[str, str]]:
    """What is priced that the CIS exclusions list, or that the CIS inclusions do not mention (a generic "meals"
    mention covers every meal)."""
    found: list[dict[str, str]] = []
    for item, how in have.items():
        what = "a hotel" if item == "hotel" else ("meals" if item == "other" else item)
        via = ", ".join(how)
        if item in excluded and item != "hotel":
            reason = f"The CIS exclusions list {what}, but it is priced ({via})"
            found.append(_finding(EXCLUDED_BUT_PRICED, item, reason))
        elif item not in said and (item == "hotel" or "meals" not in said):
            reason = f"{what[0].upper()}{what[1:]} is priced ({via}), but the CIS inclusions do not mention it"
            found.append(_finding(PRICED_NOT_INCLUDED, item, reason))
    return found


def coverage(tour: Tour) -> list[dict[str, str]]:
    """The reasons the CIS inclusions and exclusions disagree with the priced nights and meals (see the module doc);
    empty when they agree or when there is nothing to compare (no components, no inclusions text)."""
    if tour.basis.source == SOURCE_NONE or not tour.inclusions.strip():
        return []
    said, excluded, have = mentions(tour.inclusions), mentions(tour.exclusions), priced(tour.basis)
    return [*_unpriced_mentions(said, have), *_priced_unsaid(said, excluded, have)]


def line_warnings(price_note: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    """1.16 (AA-1369): a quote line's ``double_dinner`` warnings (``price_note.board.warnings``, set by
    ``app.b2b.components``) for its answer line and the staff views; never a price."""
    board = (price_note or {}).get("board") or {}
    return [dict(w) for w in board.get("warnings") or [] if w.get("code") == "double_dinner"]


def stored_warnings(raw: Any) -> list[dict[str, Any]]:
    """A stored ``b2b_quote_lines.price_note -> 'board' -> 'warnings'`` (JSON text from asyncpg, or already parsed)
    as :func:`line_warnings` (the case's confirmation and the B2B desk's on-request rows)."""
    found = json.loads(raw) if isinstance(raw, str) else raw
    return line_warnings({"board": {"warnings": found or []}})


# ── Database part ────────────────────────────────────────────────────────────

COMPONENTS_SQL = """
SELECT c.trip_plan_id::text AS plan_id, c.day_no, c.hotel_room_type_id::text AS room_type_id, c.meal_plan,
       s.service_type, s.title AS service_title
FROM booking.trip_plan_components c
LEFT JOIN booking.services s ON s.id = c.service_id
WHERE c.trip_plan_id = ANY($1::uuid[])
ORDER BY c.trip_plan_id, c.day_no, coalesce(c.hotel_room_type_id, c.service_id)
"""
TEXT_SQL = """
SELECT DISTINCT ON (t.source_id) t.source_id, t.inclusions, t.exclusions
FROM catalog.v_tour t
WHERE t.source_system = 'cis' AND t.source_id = ANY($1::text[])
ORDER BY t.source_id
"""


def _batches(values: Sequence[str]) -> list[Sequence[str]]:
    return [values[i : i + BATCH] for i in range(0, len(values), BATCH)]


async def _texts(conn: asyncpg.Connection, keys: Sequence[str]) -> dict[str, Any] | None:
    """``{tour key: row}`` of the CIS text, or None when the catalog cannot be read (own savepoint, so a caller's
    transaction stays usable)."""
    out: dict[str, Any] = {}
    try:
        async with conn.transaction():
            for batch in _batches(sorted(set(keys))):
                out.update({r["source_id"]: r for r in await conn.fetch(TEXT_SQL, list(batch)) or []})
    except CATALOG_ERRORS:
        return None
    return out


async def for_plans(conn: asyncpg.Connection, plans: Mapping[str, str], default_board: str | None) -> dict[str, Tour]:
    """``{plan id: Tour}`` for ``plans`` (``{plan id: tour key}``): one components query per :data:`BATCH` plans and
    one CIS text query per batch of keys. Without a readable catalog the tours carry no CIS text (``catalog`` False)."""
    rows: dict[str, list[Any]] = {plan: [] for plan in plans}
    for batch in _batches(sorted(plans)):
        for r in await conn.fetch(COMPONENTS_SQL, list(batch)) or []:
            rows[r["plan_id"]].append(r)
    texts = await _texts(conn, list(plans.values())) if plans else {}
    out: dict[str, Tour] = {}
    for plan, key in plans.items():
        text = (texts or {}).get(key)
        out[plan] = Tour(
            basis=basis_from_components((dict(r) for r in rows[plan]), default_board),
            inclusions=(text["inclusions"] if text else None) or "",
            exclusions=(text["exclusions"] if text else None) or "",
            catalog=texts is not None,
        )
    return out


def attach(items: list[dict[str, Any]], rows: Sequence[Any], tours: dict[str, Tour]) -> list[dict[str, Any]]:
    """The tariff's rows with their ``includes`` block (:func:`block`, the same for every row of a tour; None for a
    tour without a read). ``rows`` are the tariff's matrix rows (``source_id``, ``plan_id``)."""
    plan_of = {r["source_id"]: r["plan_id"] for r in rows}
    blocks = {key: block(tours[plan]) for key, plan in plan_of.items() if plan in tours}
    for item in items:
        item["includes"] = blocks.get(item["tour"]["source_id"])
    return items


def csv_cells(found: dict[str, Any] | None) -> tuple[str | None, str, str]:
    """The tariff CSV's ``includes``, ``cis_inclusions`` and ``cis_exclusions`` cells (lines joined with " | ")."""
    if not found:
        return None, "", ""
    return found["summary"], " | ".join(found["inclusions"]), " | ".join(found["exclusions"])
