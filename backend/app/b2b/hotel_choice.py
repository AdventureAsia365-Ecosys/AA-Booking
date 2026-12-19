"""Hotel sources an agency is offered for a tour (AA-1448, bk-104): the DMC's hotels, AA's hotels or both.

The assignments and the tour's choice live in :mod:`app.catalog.tour_hotels`; this module answers the agency side.

**What an agency sees** (:func:`resolve`, pure): the tour's ``trip_plans.hotel_display`` unless an agency override
(``booking.partner_hotel_display``: that tour's row, else the agency's every-tour row) says otherwise.

- ``dmc``: the tour as it prices today (no option is listed: nothing changes for the agency);
- ``aa``: one option, the **AA hotels** price: every night with an AA hotel that prices today
  (:func:`app.catalog.tour_hotels.live_refusal`) is priced with that hotel's room type instead of the DMC hotel;
- ``both``: two options, the DMC hotels first (the default), then the AA hotels.

A tour priced by a DMC package (AA-1447 offers its DMCs instead), or with no AA hotel night that prices today, gets
no hotel option and prices as before, whatever the choice. Options reach the agency through
:func:`app.b2b.dmc_choice.offer` like a DMC's: an opaque ``price_option_ref`` (:func:`option_ref`) and ``default``,
**never the hotel or its supplier** (root ADR 0024 d13: agencies never see a DMC, and the hotel supplier of an AA
hotel is one). The quote engine prices the AA option through ``LineAsk.hotel_swaps`` (:func:`swap_nights`), so AA's
margin rules, the agency's discount and the rate choice apply as on any line; a quote of a night the tour no longer
prices with a hotel of its own is refused, never priced without a hotel.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

import asyncpg

from app.b2b.errors import B2BError
from app.catalog import package_rates, tour_hotels

REF_PREFIX = "opt_"
DMC_HOTELS = "dmc_hotels"
AA_HOTELS = "aa_hotels"

OVERRIDES_SQL = """
SELECT trip_plan_id::text AS trip_plan_id, hotel_display FROM booking.partner_hotel_display
WHERE partner_id = $1::uuid AND (trip_plan_id IS NULL OR trip_plan_id = ANY($2::uuid[]))
"""


@dataclass(frozen=True)
class HotelOffer:
    """One hotel source price of a tour: ``swaps`` = ``((night_no, room type id), ...)`` of the AA hotels, () = the
    DMC hotels."""

    ref: str
    default: bool
    swaps: tuple[tuple[int, str], ...]


def option_ref(plan_id: str, source: str) -> str:
    """The opaque, stable reference of one hotel source price of one tour (never a hotel or supplier id)."""
    return REF_PREFIX + hashlib.sha256(f"aa-1448:{plan_id}:{source}".encode()).hexdigest()[:20]


def pick_mode(plan_id: str, tour_mode: str, overrides: Sequence[tuple[str | None, str]]) -> str:
    """The choice in force for one tour: the agency's row for it, else its every-tour row, else the tour's."""
    tour = next((m for p, m in overrides if p == plan_id), None)
    return tour or next((m for p, m in overrides if p is None), None) or tour_mode


def resolve(plan_id: str, mode: str, swaps: tuple[tuple[int, str], ...]) -> list[HotelOffer]:
    """The hotel options of one tour for one choice (the default first); [] = no hotel option."""
    if not swaps or mode not in (tour_hotels.AA, tour_hotels.BOTH):
        return []
    aa = HotelOffer(option_ref(plan_id, AA_HOTELS), mode == tour_hotels.AA, swaps)
    if mode == tour_hotels.AA:
        return [aa]
    return [HotelOffer(option_ref(plan_id, DMC_HOTELS), True, ()), aa]


def swaps_of(rows: Sequence[Mapping[str, Any]], priced_by_package: bool) -> tuple[tuple[int, str], ...]:
    """The nights the AA hotels price today (``NIGHTS_SQL`` rows of one tour)."""
    return tuple(
        (int(r["night_no"]), str(r["room_type_id"]))
        for r in rows
        if tour_hotels.live_refusal(r, priced_by_package) is None
    )


async def offers(
    conn: asyncpg.Connection, partner_id: str, plan_ids: Sequence[str], on: date
) -> dict[str, list[HotelOffer]]:
    """``{plan id: hotel options}`` one agency is offered for the plans that have any (one query when no plan has an
    AA hotel, four at most)."""
    assigned = await tour_hotels.nights(conn, plan_ids)
    if not assigned:
        return {}
    packaged = await package_rates.priced_by_package(conn, list(assigned), on)
    overrides = [
        (r["trip_plan_id"], r["hotel_display"]) for r in await conn.fetch(OVERRIDES_SQL, partner_id, sorted(assigned))
    ]
    out: dict[str, list[HotelOffer]] = {}
    for plan, rows in assigned.items():
        mode = pick_mode(plan, rows[0]["hotel_display"], overrides)
        if found := resolve(plan, mode, swaps_of(rows, plan in packaged)):
            out[plan] = found
    return out


def swap_nights(rows: Sequence[Any], ask: Any) -> list[Any]:
    """The plan's components (``PLAN_COMPONENTS_SQL`` rows) for one tp: quote line: each night of ``ask.hotel_swaps``
    priced by its AA room type instead of the DMC hotel's room types (the night's board kept). B2BError 422
    ``invalid`` when a swapped night has no hotel component any more (never priced without a hotel)."""
    swaps = dict(getattr(ask, "hotel_swaps", ()) or ())
    if not swaps:
        return list(rows)
    out: list[Any] = []
    done: set[int] = set()
    for row in rows:
        night = int(row["day_no"])
        if night not in swaps or not row["room_type_id"]:
            out.append(row)
        elif night not in done:
            done.add(night)
            out.append({**dict(row), "room_type_id": swaps[night]})
    if missing := sorted(set(swaps) - done):
        raise B2BError("invalid", f"line {ask.line_ref}: night {missing[0]} has no hotel of the tour's own any more")
    return out


def note_nights(swaps: Sequence[tuple[int, str]]) -> list[str] | None:
    """The quote line's ``price_note.aa_hotels``: ``["<night>:<room type id>", ...]`` of the nights an AA hotel priced
    (None = none). Stored on the line so an amendment keeps them whatever AA assigns later (never sent to an agency:
    the agency API reads only the board warnings of a price note)."""
    return [f"{night}:{room}" for night, room in sorted(swaps)] or None


def parse_nights(values: Sequence[str] | None) -> tuple[tuple[int, str], ...]:
    """``price_note.aa_hotels`` of the original line (:func:`note_nights`) as ``hotel_swaps`` (the amendment's read)."""
    out = []
    for value in values or ():
        night, _, room_type = value.partition(":")
        out.append((int(night), room_type))
    return tuple(out)
