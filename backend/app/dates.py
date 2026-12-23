"""Days after an inclusive end date that may have no end (AA-1471 follow-up).

A price, rate or season without an end date is held as :data:`FOREVER`, the last day Python can represent, so adding a
day to it raises ``OverflowError``. Code that turns such an end into the day after it, or asks whether one range starts
right after another, uses these functions instead of ``+ timedelta(days=1)``.

AA-1477: a "to" date filter (inclusive) asks for rows before the first instant of the day after it; :func:`end_bound`
gives that day, or None for :data:`FOREVER` (no upper bound), so a filter up to 9999-12-31 never overflows."""

from __future__ import annotations

from datetime import date, timedelta

FOREVER = date(9999, 12, 31)  # the end of a range without an end date (= date.max)


def day_after(end: date) -> date:
    """The day after ``end``; :data:`FOREVER` stays :data:`FOREVER` (nothing comes after it)."""
    return end if end >= FOREVER else end + timedelta(days=1)


def follows(end: date, start: date) -> bool:
    """True when a range starting on ``start`` begins right after one ending on ``end`` (inclusive). Never true for a
    range without an end: a saturated :func:`day_after` must not make two ranges look adjacent."""
    return end < start and day_after(end) == start


def end_bound(end: date) -> date | None:
    """The exclusive upper bound of an inclusive "to" date filter ending on ``end``: the day after it, or None when
    ``end`` is :data:`FOREVER` (the filter then has no upper bound; there is no day after it)."""
    return None if end >= FOREVER else end + timedelta(days=1)


def is_open_ended(end: date | None) -> bool:
    """True for the end of a range without an end date (:data:`FOREVER`)."""
    return end is not None and end >= FOREVER
