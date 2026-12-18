"""How long a price version and a typed date range may be, the gaps between ranges, the next-year copy and the end
reminder steps (AA-1446; the business owner's pricing request of 18/12/2026).

The three numbers are pricing policy parameters (Pricing > Policy, :mod:`app.pricing.policy_params_price_versions`;
tech lead 18/12: settings, never constants in code): ``price_version_max_years`` (a version's travel dates),
``price_range_max_years`` (one price row of a version, one season range of a calendar) and
``price_version_reminder_days`` (the steps before a version ends). :func:`load` reads the values in force on a day;
no value in force = 503 ``policy_unavailable`` (no fallback number in code). Everything else here is pure.

- **Years** are calendar years: a span from ``start`` may run to the day before the same day ``n`` years later
  (:func:`add_years`; 29 February counts as 28 February in a common year). So a two-year version from 1 November 2026
  ends on 31 October 2028 at the latest, a one-year range from 1 May 2027 on 30 April 2028.
- **Ranges of one version never overlap**: the price rows of one channel and currency with overlapping dates and pax
  bands are refused by the matrix rules (:func:`app.catalog.trip_plan_prices.validate`, ``overlapping_prices``).
  A **gap** (:func:`gaps`) is only a warning: travel dates of the version that one series of rows (channel,
  currency, pax band) does not price, between its ranges or at the version's ends.
- **Repeat for next year** (:func:`next_year`) moves every range on by the whole years the version spans
  (:func:`repeat_years`: one for a version of up to a year, two for a two-year version), ready to edit as a new draft
  that follows the source without overlapping it.
- **Reminder steps** (:func:`step_for`): a version ``days_left`` days before its last travel day has reached the
  smallest step that is at least ``days_left``; one reminder per step (:mod:`app.catalog.price_version_expiry`).

Dates in and out are inclusive last days unless a name says half-open (the tables keep half-open ranges, d10).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

import asyncpg

from app.errors import Invalid, Unavailable
from app.pricing import policy_params_price_versions as keys
from app.pricing import policy_values

ONE_DAY = timedelta(days=1)


@dataclass(frozen=True)
class Limits:
    version_years: int
    range_years: int
    steps: tuple[int, ...]  # ascending, distinct

    @property
    def window_days(self) -> int:
        """The reminder window: the earliest step (0 when there is none)."""
        return max(self.steps, default=0)


def limits_of(policy: policy_values.Policy) -> Limits:
    return Limits(
        version_years=policy.integer(keys.VERSION_MAX_YEARS),
        range_years=policy.integer(keys.RANGE_MAX_YEARS),
        steps=tuple(sorted(set(policy.integers(keys.REMINDER_STEPS)))),
    )


async def load(conn: asyncpg.Connection | asyncpg.Pool, day: date) -> Limits:
    """The values in force on ``day``; 503 ``policy_unavailable`` without one."""
    try:
        return limits_of(await policy_values.require(conn, day, *keys.KEYS))
    except policy_values.PolicyUnavailable as exc:
        raise Unavailable("policy_unavailable", str(exc)) from None


async def check(
    conn: asyncpg.Connection, day: date, first: date, last: date, rows: Sequence[Mapping[str, Any]] | None = None
) -> Limits:
    """The limits in force on ``day``: refuse travel dates ``first`` .. ``last`` over the longest version and, with
    ``rows``, a typed row over the longest range (400); 503 without a value in force."""
    limits = await load(conn, day)
    check_version(first, last, limits)
    if rows is not None:
        check_rows(rows, limits)
    return limits


def add_years(day: date, years: int) -> date:
    try:
        return day.replace(year=day.year + years)
    except ValueError:  # 29 February in a common year
        return day.replace(year=day.year + years, day=28)


def _years(n: int) -> str:
    return f"{n} year{'s' if n != 1 else ''}"


def longest_last(first: date, years: int) -> date:
    """The latest last day of a span that starts on ``first`` and lasts at most ``years`` years."""
    return add_years(first, years) - ONE_DAY


def check_version(first: date, last: date, limits: Limits) -> None:
    """Refuse travel dates longer than ``price_version_max_years`` (400 ``version_too_long``)."""
    if last > longest_last(first, limits.version_years):
        raise Invalid(
            "version_too_long",
            f"a price version covers at most {_years(limits.version_years)} of travel dates: end it on "
            f"{longest_last(first, limits.version_years).isoformat()} at the latest and make another version after it",
            max_years=limits.version_years,
        )


def check_range(first: date, last: date, limits: Limits, *, row: int | None = None) -> None:
    """Refuse one typed range longer than ``price_range_max_years`` (400 ``range_too_long``)."""
    if last > longest_last(first, limits.range_years):
        where = f"row {row}: " if row is not None else ""
        raise Invalid(
            "range_too_long",
            f"{where}a date range is at most {_years(limits.range_years)}: end it on "
            f"{longest_last(first, limits.range_years).isoformat()} at the latest and add another range after it",
            max_years=limits.range_years,
            **({"row": row} if row is not None else {}),
        )


def check_rows(items: Sequence[Mapping[str, Any]], limits: Limits) -> None:
    """Every typed row (``valid_from`` / ``valid_to``, inclusive) within the longest range, numbered from 1. A row the
    cost sheet computed (``computed`` and not overridden) was not typed in and is not checked."""
    for n, item in enumerate(items, start=1):
        if item.get("computed") and not item.get("overridden"):
            continue
        check_range(item["valid_from"], item["valid_to"], limits, row=n)


def _series(row: Mapping[str, Any]) -> tuple[str, str, int, int | None]:
    return (str(row["channel"]), str(row["currency"]).strip(), int(row["pax_min"]), row.get("pax_max"))


def gaps(items: Iterable[Mapping[str, Any]], first: date, last: date) -> list[dict[str, Any]]:
    """The travel dates of the version (``first`` .. ``last``, inclusive) that a series of rows (channel, currency,
    pax band) does not price: between two of its ranges or at the version's ends. A warning, never a refusal."""
    by: dict[tuple[str, str, int, int | None], list[tuple[date, date]]] = {}
    for row in items:
        by.setdefault(_series(row), []).append((row["valid_from"], row["valid_to"]))
    out: list[dict[str, Any]] = []
    for (channel, currency, pax_min, pax_max), spans in sorted(by.items(), key=lambda kv: str(kv[0])):
        cursor = first
        for start, end in sorted(spans):
            if start > cursor:
                out.append(_gap(channel, currency, pax_min, pax_max, cursor, start - ONE_DAY))
            cursor = max(cursor, end + ONE_DAY)
        if cursor <= last:
            out.append(_gap(channel, currency, pax_min, pax_max, cursor, last))
    return out


def _gap(channel: str, currency: str, pax_min: int, pax_max: int | None, start: date, end: date) -> dict[str, Any]:
    return {"channel": channel, "currency": currency, "pax_min": pax_min, "pax_max": pax_max, "from": start, "to": end}


def repeat_years(first: date, end: date) -> int:
    """How many calendar years "Repeat for next year" moves a version whose travel dates are ``first`` .. ``end``
    (half-open): the whole years the window spans, at least one (the smallest ``k`` with ``first`` + ``k`` years on
    or after ``end``). A version of up to one year moves one year, a two-year version two, so the copy starts on or
    after the day the source ends and never overlaps it (the overlap rule would let the later approval re-price the
    source's second year with the first year's amounts)."""
    years = 1
    while add_years(first, years) < end:
        years += 1
    return years


def next_year(items: Iterable[Mapping[str, Any]], years: int = 1) -> list[dict[str, Any]]:
    """Every range moved ``years`` calendar years on as a half-open span (amounts and the rest of the row
    unchanged)."""
    return [
        {
            **row,
            "valid_from": add_years(row["valid_from"], years),
            "valid_to": add_years(row["valid_to"] + ONE_DAY, years) - ONE_DAY,
        }
        for row in items
    ]


def step_for(days_left: int, steps: Sequence[int]) -> int | None:
    """The reminder step a version ``days_left`` days before its last day has reached: the smallest step that is at
    least ``days_left``; None before the earliest step or after the end."""
    if days_left < 0:
        return None
    reached = [s for s in steps if s >= days_left]
    return min(reached) if reached else None
