"""The agency's hold after a price change (root ADR 0024 decisions 5, 7c and 12; AA-1355, bk-093).

When a final quote (:mod:`app.b2b.final_quote`, AA-1359) applies the suppliers' confirmed nets to an agency hold, the
agency keeps its hold at the new price for a while, and releasing it stays free (tech lead decisions of 05/12/2026):

- **Agency side**: ``b2b_hold_after_price_change_hours`` (Pricing > Policy, seeded 48 by bk-087, editable by the
  pricing group with the usual maker-checker). Per-agency overrides are a later slice of ADR 0024 (decision 3), so
  the source is the AA default today.
- **DMC side** (decision 12, "AA bears no gap"): the price hold each DMC stated for the new net it confirmed
  (``supplier_contract_terms.price_hold_hours``, frozen on the supplier request as ``terms_basis`` when the request was
  sent). The shortest stated hold of the requests whose new net made the final quote limits the agency's hold. A
  request whose DMC stated none adds no limit (ADR 0024: "asked again before the price is passed on" is a staff step;
  the contract drawer warns ``price_hold_not_stated``) and is counted in the basis.
- **The new expiry** (:func:`kept_until`): at least the agency hours from now (the hold is never cut short by the
  agency rule: a later expiry the agency already had stays), then never later than the DMC's stated hold from now
  (that one may shorten the hold: the DMC's price lapses then), and a hold's growth never passes the first departure
  start (like the hold and its extension). The extension fields are never touched (``b2b_holds_extend_chk``).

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

from app.pricing import policy_values
from app.pricing.policy_params_supplier_requests import HOLD_AFTER_PRICE_CHANGE_HOURS
from app.terms import registry
from app.terms.resolve import basis_value

DMC_KEY = "price_hold_hours"
# Which rule set the new expiry: the agency hours, the hold's own later expiry, the DMC's price hold, or the first
# departure start.
AGENCY, HOLD, DMC, DEPARTURE = "agency", "hold", "dmc", "departure"

REQUESTS_SQL = """
SELECT r.id::text AS id, r.terms_basis FROM booking.supplier_requests r WHERE r.id = ANY($1::uuid[]) ORDER BY r.id
"""
DEPARTURE_START_SQL = """
SELECT min(d.start_date) FROM booking.b2b_hold_lines l JOIN booking.departures d ON d.id = l.departure_id
WHERE l.hold_id = $1::uuid
"""


@dataclass(frozen=True)
class DmcHold:
    """The price hold one supplier request was sent under (``hours`` None: the DMC stated none)."""

    request_id: str
    hours: int | None
    source: str
    contract_id: str | None


def dmc_hold(request_id: str, stored: Mapping[str, Any] | None) -> DmcHold:
    """The DMC price hold of a request's stored ``terms_basis`` (a request sent before bk-087 has none)."""
    value = basis_value(stored, DMC_KEY)
    entry = ((stored or {}).get("rules") or {}).get(DMC_KEY) if stored else None
    source = entry.get("source") if isinstance(entry, Mapping) and value is not None else registry.NOT_STATED
    contract = (stored or {}).get("contract_id") if value is not None else None
    return DmcHold(request_id, int(value) if value is not None else None, source or registry.NOT_STATED, contract)


@dataclass(frozen=True)
class Kept:
    until: datetime
    basis: dict[str, Any]


def kept_until(
    now: datetime,
    expires_at: datetime,
    agency_hours: int,
    holds: Iterable[DmcHold],
    departure_start: datetime | None = None,
) -> Kept:
    """The hold's expiry after a final quote, and the basis it was set on (pure; see the module text)."""
    holds = list(holds)
    stated = [h for h in holds if h.hours is not None]
    shortest = min(stated, key=lambda h: (h.hours, h.request_id)) if stated else None
    floor = now + timedelta(hours=agency_hours)
    until, limited_by = (floor, AGENCY) if floor >= expires_at else (expires_at, HOLD)
    if shortest is not None and now + timedelta(hours=shortest.hours or 0) < until:
        until, limited_by = now + timedelta(hours=shortest.hours or 0), DMC
    if departure_start is not None and until > expires_at and departure_start < until:
        until, limited_by = max(expires_at, departure_start), DEPARTURE
    basis = {
        "agency": {"key": HOLD_AFTER_PRICE_CHANGE_HOURS, "value": agency_hours, "source": registry.DEFAULT,
                   "ref": None},
        "dmc": (
            {"value": shortest.hours, "source": shortest.source, "ref": shortest.contract_id,
             "request_id": shortest.request_id}
            if shortest is not None
            else {"value": None, "source": registry.NOT_STATED, "ref": None, "request_id": None}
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


async def for_final_quote(
    conn: asyncpg.Connection, hold_id: str, expires_at: datetime, request_ids: Iterable[str], now: datetime
) -> Kept:
    """The kept hold of a final quote made from ``request_ids`` (the requests whose new net priced it)."""
    hours = await agency_hours(conn, now.astimezone(UTC).date())
    rows = await conn.fetch(REQUESTS_SQL, sorted(set(request_ids)))
    holds = [dmc_hold(r["id"], _json(r["terms_basis"])) for r in rows]
    start = await conn.fetchval(DEPARTURE_START_SQL, hold_id)
    # The first departure starts at 00:00 UTC of its start date (app.b2b.departures.start_of, as the hold and extend).
    departure_start = datetime.combine(start, time.min, tzinfo=UTC) if start is not None else None
    return kept_until(now, expires_at, hours, holds, departure_start)


def _json(value: Any) -> Any:
    return json.loads(value) if isinstance(value, str) else value
