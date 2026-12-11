"""The agency's hold after a price change (root ADR 0024 decisions 5, 7c and 12; AA-1355, bk-089).

When a final quote (:mod:`app.b2b.final_quote`, AA-1359) applies the suppliers' confirmed nets to an agency hold, the
agency keeps its hold at the new price for a while, and releasing it stays free (tech lead decisions of 05/12/2026):

- **Agency side**: ``b2b_hold_after_price_change_hours`` (Pricing > Policy, seeded 48 by bk-087, editable by the
  pricing group with the usual maker-checker). Per-agency overrides are a later slice of ADR 0024 (decision 3), so
  the source is the AA default today.
- **DMC side** (decision 12, "AA bears no gap"): each DMC that confirmed a **new net** holds that net for the price
  hold it stated (``supplier_contract_terms.price_hold_hours``, frozen on the supplier request as ``terms_basis`` when
  the request was sent), **counted from its answer** (``supplier_requests.answered_at``): the DMC's price lapses at
  ``answered_at + hours``. Only a new net needs a held price: a request confirmed at an unchanged net carries no price
  AA passes on, so it adds no limit. The new-net requests counted are every one the hold's quote carries (an earlier
  final quote's too: its price is still inside the total), except a hand-priced tour's first net
  (:func:`app.b2b.final_quote.unpriced_tour_requests`: never passed on). The earliest lapse limits the agency's hold.
- **A price hold given with the answer** (AA-1411, bk-096): when the contract states none, the DMC may state how long
  it holds its new net when it answers (the answer link page asks for it; ``supplier_requests.answer_price_hold_hours``,
  source :data:`ANSWER_SOURCE`); it counts like a contract hold, from the answer. The contract's value wins.
- **A DMC that stated no hold** adds no limit: it is counted in the basis (``dmc_not_stated``) and shown to staff on
  "Waiting for suppliers" ("stated no price hold"), the contract drawer already warns ``price_hold_not_stated``.
  ADR 0024's "asked again before the price is passed on" is not enforced yet (a tech lead question in the
  implementation notes): a block could clear (staff publish ``price_hold_hours`` on the DMC contract, withdraw the
  request and ask again: the new request freezes the new terms), but every Dev DMC states none today, so it would
  hold back every new net until each contract is filled in.
- **A DMC price hold that already lapsed** (:func:`lapsed_lines`): its price is no longer held, so AA does not pass it
  on (no final quote, :func:`kept_until` raises :class:`PriceHoldLapsed`) and the supplier gate blocks the confirm on
  its lines (:mod:`app.b2b.confirm_gate`) until staff ask the DMC again (withdraw the request, then "Ask suppliers").
- **The new expiry** (:func:`kept_until`): at least the agency hours from now (the hold is never cut short by the
  agency rule: a later expiry the agency already had stays), then never later than the earliest DMC price lapse (that
  one may shorten the hold), and a hold's growth never passes the first departure start (like the hold and its
  extension). The extension fields are never touched (``b2b_holds_extend_chk``). Once a final quote passed a new
  price on, an extension never passes the DMC lapse that final quote was kept on either (:func:`extend_ceiling`,
  ADR 0024 consequences: "the agency's hold after a price change"). Before any price was passed on (the hold still
  holds its provisional quote, some suppliers may still be pending) nothing caps an extension: the agency has seen no
  new price, the supplier gate already keeps a lapsed DMC price from being passed on, and the final quote made later
  sets its own ceiling.
- **Which rule wins** (ADR 0024, Note S307): 7c's "never shorter" yields to decision 12: the DMC lapse may shorten a
  longer expiry the hold already had, because AA never carries a gap.

The result and the values it came from are stored on the final quote row (``hold_kept_until``, ``terms_basis``;
decision 5): the agency sees the time (contract ``FinalQuote.hold_kept_until``), staff also see the basis.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

import asyncpg

from app.b2b.errors import B2BError
from app.pricing import policy_values
from app.pricing.policy_params_supplier_requests import HOLD_AFTER_PRICE_CHANGE_HOURS
from app.terms import registry
from app.terms.resolve import basis_value

DMC_KEY = "price_hold_hours"
# AA-1411 (bk-096): the source of a price hold the DMC stated with its answer (its contract, frozen in terms_basis,
# states none): supplier_requests.answer_price_hold_hours, counted from the answer like a contract hold.
ANSWER_SOURCE = "dmc_answer"
# A stored value under the registry's lower bound for price_hold_hours (the contract API and its DB CHECK refuse
# less) is refused, never applied: a 0 would read as "held until its answer".
MIN_DMC_HOURS = int(registry.RULES[DMC_KEY].minimum or 1)  # technical-constant: mirrors the registry bound
# Which rule set the new expiry: the agency hours, the hold's own later expiry, the DMC's price hold, or the first
# departure start.
AGENCY, HOLD, DMC, DEPARTURE = "agency", "hold", "dmc", "departure"
# How a new-net request's DMC price hold stands now (staff view on "Waiting for suppliers").
HELD, LAPSED = "held", "lapsed"

# The new-net requests of a quote with their frozen terms, answer time and lines; ``unpriced_tour``: a hand-priced
# tour's first net (a trip_plan item with no net), never passed on (app.b2b.final_quote.unpriced_tour_requests).
QUOTE_REQUESTS_SQL = """
SELECT r.id::text AS id, r.terms_basis, r.answered_at, r.answer_price_hold_hours,
       array_agg(DISTINCT i.line_no ORDER BY i.line_no) AS line_nos,
       bool_or(i.trip_plan_id IS NOT NULL AND i.net_amount IS NULL) AS unpriced_tour
FROM booking.supplier_requests r
JOIN booking.supplier_request_items i ON i.supplier_request_id = r.id
WHERE r.status = 'confirmed_new_net' AND i.quote_id = $1::uuid
GROUP BY r.id, r.terms_basis, r.answered_at, r.answer_price_hold_hours
ORDER BY r.id
"""
# The DMC price lapse a final quote kept the agency's hold on (bk-089; NULL: none stated, or made before bk-089). A
# provisional quote has no row here: no ceiling. Filtered by the hold too, so a final quote never caps another hold.
KEPT_DMC_UNTIL_SQL = """
SELECT terms_basis -> 'dmc' ->> 'until' FROM booking.b2b_final_quotes
WHERE final_quote_id = $1::uuid AND hold_id = $2::uuid
ORDER BY created_at DESC, id DESC LIMIT 1
"""
DEPARTURE_START_SQL = """
SELECT min(d.start_date) FROM booking.b2b_hold_lines l JOIN booking.departures d ON d.id = l.departure_id
WHERE l.hold_id = $1::uuid
"""


class PriceHoldLapsed(Exception):
    """A DMC's price hold for its new net lapsed before AA passed the price on: the DMC is asked again first."""

    def __init__(self, hold: DmcHold) -> None:
        super().__init__(f"the price hold of request {hold.request_id} lapsed")
        self.hold = hold


@dataclass(frozen=True)
class DmcHold:
    """The price hold one new-net request was sent under (``hours`` None: the DMC stated none), counted from the
    DMC's answer (``answered_at``; a confirmed request always has one, None only for a row written by hand)."""

    request_id: str
    hours: int | None
    source: str
    contract_id: str | None
    answered_at: datetime | None = None
    line_nos: tuple[int, ...] = ()

    def __post_init__(self) -> None:
        if self.hours is not None and self.hours < MIN_DMC_HOURS:
            raise ValueError(f"price_hold_hours is at least {MIN_DMC_HOURS} (request {self.request_id})")

    def until(self, now: datetime) -> datetime | None:
        """When the DMC's price lapses (None: stated none). No answer time on record: counted from ``now``."""
        if self.hours is None:
            return None
        return (self.answered_at or now) + timedelta(hours=self.hours)

    def lapsed(self, now: datetime) -> bool:
        until = self.until(now)
        return until is not None and until <= now

    def state(self, now: datetime) -> str:
        """``held`` / ``lapsed`` / ``not_stated`` (staff view)."""
        if self.hours is None:
            return registry.NOT_STATED
        return LAPSED if self.lapsed(now) else HELD


def dmc_hold(
    request_id: str,
    stored: Mapping[str, Any] | None,
    answered_at: datetime | None = None,
    line_nos: Iterable[int] = (),
    answered_hours: int | None = None,
) -> DmcHold:
    """The DMC price hold of a request's stored ``terms_basis`` (a request sent before bk-087 has none); when the
    contract states none, the hours the DMC gave with its answer (AA-1411, ``answered_hours``: the contract wins)."""
    value = basis_value(stored, DMC_KEY)
    if value is None and answered_hours is not None:
        return DmcHold(request_id, int(answered_hours), ANSWER_SOURCE, None, answered_at, tuple(line_nos))
    entry = ((stored or {}).get("rules") or {}).get(DMC_KEY) if stored else None
    source = entry.get("source") if isinstance(entry, Mapping) and value is not None else registry.NOT_STATED
    contract = (stored or {}).get("contract_id") if value is not None else None
    return DmcHold(
        request_id,
        int(value) if value is not None else None,
        source or registry.NOT_STATED,
        contract,
        answered_at,
        tuple(line_nos),
    )


def first_lapse(holds: Iterable[DmcHold], now: datetime) -> DmcHold | None:
    """The stated hold that lapses first (ties: the lower request id), or None when none stated one."""
    stated = [h for h in holds if h.hours is not None]
    return min(stated, key=lambda h: (h.until(now), h.request_id)) if stated else None


@dataclass(frozen=True)
class Kept:
    until: datetime
    basis: dict[str, Any]


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def kept_until(
    now: datetime,
    expires_at: datetime,
    agency_hours: int,
    holds: Iterable[DmcHold],
    departure_start: datetime | None = None,
) -> Kept:
    """The hold's expiry after a final quote, and the basis it was set on (pure; see the module text). Raises
    :class:`PriceHoldLapsed` when the earliest DMC price hold already lapsed (the price is not passed on)."""
    holds = list(holds)
    first = first_lapse(holds, now)
    dmc_until = first.until(now) if first is not None else None
    if first is not None and dmc_until is not None and dmc_until <= now:
        raise PriceHoldLapsed(first)
    floor = now + timedelta(hours=agency_hours)
    until, limited_by = (floor, AGENCY) if floor >= expires_at else (expires_at, HOLD)
    if dmc_until is not None and dmc_until < until:
        until, limited_by = dmc_until, DMC
    if departure_start is not None and until > expires_at and departure_start < until:
        until, limited_by = max(expires_at, departure_start), DEPARTURE
    basis = {
        "agency": {"key": HOLD_AFTER_PRICE_CHANGE_HOURS, "value": agency_hours, "source": registry.DEFAULT,
                   "ref": None},
        "dmc": (
            {"value": first.hours, "source": first.source, "ref": first.contract_id, "request_id": first.request_id,
             "answered_at": _iso(first.answered_at), "until": _iso(dmc_until)}
            if first is not None
            else {"value": None, "source": registry.NOT_STATED, "ref": None, "request_id": None,
                  "answered_at": None, "until": None}
        ),
        "dmc_not_stated": sum(1 for h in holds if h.hours is None),
        "previous_expires_at": expires_at.isoformat(),
        "limited_by": limited_by,
    }  # fmt: skip
    return Kept(until, basis)


async def agency_hours(conn: asyncpg.Connection, on: date) -> int:
    """The agency's hold-after-change hours in force on ``on`` (AA default; :class:`PolicyUnavailable` when none)."""
    policy = await policy_values.require(conn, on, HOLD_AFTER_PRICE_CHANGE_HOURS)
    return int(policy.get(HOLD_AFTER_PRICE_CHANGE_HOURS))


async def quote_holds(conn: asyncpg.Connection, quote_id: str) -> list[DmcHold]:
    """The DMC price holds behind a quote's price: one per new-net request it carries, a hand-priced tour's first
    net left out (see the module text)."""
    rows = await conn.fetch(QUOTE_REQUESTS_SQL, quote_id)
    return [
        dmc_hold(
            r["id"], _json(r["terms_basis"]), r["answered_at"], r["line_nos"] or (), r.get("answer_price_hold_hours")
        )
        for r in rows
        if not r["unpriced_tour"]
    ]


def lapsed_in(holds: Iterable[DmcHold], now: datetime) -> set[int]:
    """The lines of ``holds`` whose DMC price hold for a new net already lapsed (pure)."""
    return {n for h in holds if h.lapsed(now) for n in h.line_nos}


async def lapsed_lines(conn: asyncpg.Connection, quote_id: str, now: datetime) -> set[int]:
    """The quote lines whose DMC price hold for a new net already lapsed (the supplier gate blocks them)."""
    return lapsed_in(await quote_holds(conn, quote_id), now)


async def extend_ceiling(conn: asyncpg.Connection, hold_id: str, quote_id: str) -> datetime | None:
    """The latest time an extension may run the hold ``hold_id``, holding ``quote_id``, to: when ``quote_id`` is a
    final quote made for that hold, the DMC price lapse it was kept on (its ``terms_basis.dmc.until``: the earliest
    lapse among the new nets inside the price the agency holds). None: the hold still holds its provisional quote
    (no price was passed on; ADR 0024 caps only "the agency's hold after a price change"), the final quote was kept
    on no DMC hold (none stated), or it was made before bk-089 (no basis)."""
    stored = await conn.fetchval(KEPT_DMC_UNTIL_SQL, quote_id, hold_id)
    return datetime.fromisoformat(stored) if stored else None


async def capped_extension(
    conn: asyncpg.Connection, hold_id: str, quote_id: str, expires_at: datetime, wanted: datetime
) -> datetime:
    """An extension's new expiry ``wanted`` (already capped by the departure start), never past
    :func:`extend_ceiling`; 409 ``extend_limit`` when the hold already runs until the DMC's price lapses. A capped
    extension still uses up the hold's one extension, however little time the ceiling leaves (booking.b2b.v1 1.20)."""
    ceiling = await extend_ceiling(conn, hold_id, quote_id)
    if ceiling is None or wanted <= ceiling:
        return wanted
    if ceiling <= expires_at:
        raise B2BError(
            "extend_limit",
            f"the supplier holds this price only until {ceiling.astimezone(UTC).isoformat(timespec='minutes')}; the"
            " hold already runs until then and cannot be extended",
        )
    return ceiling


async def for_final_quote(
    conn: asyncpg.Connection, hold_id: str, quote_id: str, expires_at: datetime, now: datetime
) -> Kept:
    """The kept hold of a final quote made from the hold's quote ``quote_id`` (every new net behind its price)."""
    hours = await agency_hours(conn, now.astimezone(UTC).date())
    holds = await quote_holds(conn, quote_id)
    start = await conn.fetchval(DEPARTURE_START_SQL, hold_id)
    # The first departure starts at 00:00 UTC of its start date (app.b2b.departures.start_of, as the hold and extend).
    departure_start = datetime.combine(start, time.min, tzinfo=UTC) if start is not None else None
    return kept_until(now, expires_at, hours, holds, departure_start)


def _json(value: Any) -> Any:
    return json.loads(value) if isinstance(value, str) else value
