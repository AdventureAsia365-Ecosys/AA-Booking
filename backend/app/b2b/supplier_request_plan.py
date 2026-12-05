"""What one quote asks its suppliers (AA-1357, PR-33 pipeline steps 1 to 3): pure functions, no database.

:mod:`app.b2b.supplier_requests` reads the quote's on-request items (the stored parts of a ``tp:`` line, or the line
itself for a hotel room or a service line) and hands them here:

- :func:`merge_nights` joins the consecutive nights of one hotel room on one line into one stay (same room type,
  rooms, party and currency; the next night starts the day the stay ends), so a supplier reads "3 nights from 12 May"
  and not three one-night asks;
- :func:`by_supplier` makes one group per supplier (one request, one e-mail per supplier and quote);
- :func:`fingerprint` names what a group asks (target, dates, nights, quantity, party, rooms; never the price, the
  line number or the quote), so a requote that changes only the agency's sell price reuses the supplier's open or
  answered request instead of asking again;
- :func:`describe` writes the one-line text the supplier e-mail and the staff page show.

AA-1383 (owner meeting of 04/12/2026, D4a = A + C): a tour priced by hand from a price list version (no parts) asks
its operating DMC for the whole tour: an :class:`Item` with ``trip_plan_id`` and the party split (``party``: adults,
children, infants). **No traveller identity ever reaches a supplier**: an item holds the group size, the party split,
the room set-up, the dates and what is asked, never a name, an e-mail or a phone (:data:`SUPPLIER_FIELDS` is the whole
list; a guard test pins it). What the supplier reads is :func:`describe` of each item (plus the request code and due
time): never the agency's own references (``line_ref`` stays in Booking to map the answer back to the quote line).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

DESCRIPTION_MAX = 500  # technical-constant: the CHECK bound of supplier_request_items.description (bk-081)


@dataclass(frozen=True)
class Item:
    """One thing asked of one supplier, as the quote priced it."""

    supplier_id: str
    line_no: int
    line_ref: str
    part_nos: tuple[int, ...]
    room_type_id: str | None
    service_id: str | None
    service_date: date
    nights: int
    quantity: int
    pax: int
    rooms: tuple[dict[str, Any], ...] | None
    net: Decimal | None
    currency: str | None
    label: str
    trip_plan_id: str | None = None  # AA-1383: a tour priced by hand asks its operating DMC for the whole tour
    party: tuple[int, int, int] | None = None  # AA-1383: adults, children, infants of a tour item

    @property
    def end_date(self) -> date:
        return self.service_date + timedelta(days=self.nights)


# AA-1383 guard: every field an item holds. A new field here is a privacy review (DM-6.8: Booking keeps traveller
# counts only; no name, e-mail or phone reaches a DMC).
SUPPLIER_FIELDS = (
    "supplier_id", "line_no", "line_ref", "part_nos", "room_type_id", "service_id", "service_date", "nights",
    "quantity", "pax", "rooms", "net", "currency", "label", "trip_plan_id", "party",
)  # fmt: skip


def _same_stay(prev: Item, nxt: Item) -> bool:
    return (
        prev.room_type_id is not None
        and nxt.room_type_id == prev.room_type_id
        and nxt.supplier_id == prev.supplier_id
        and nxt.line_no == prev.line_no
        and nxt.rooms == prev.rooms
        and nxt.pax == prev.pax
        and nxt.quantity == prev.quantity
        and nxt.currency == prev.currency
        and nxt.service_date == prev.end_date
    )


def _stay_key(item: Item) -> tuple[Any, ...]:
    """Sorts the nights of one stay next to each other, whatever parts the tour put between them."""
    rooms = json.dumps(list(item.rooms), sort_keys=True) if item.rooms else ""
    return (
        item.line_no,
        item.room_type_id is None,
        item.room_type_id or "",
        item.supplier_id,
        item.pax,
        item.quantity,
        item.currency or "",
        rooms,
        item.service_date,
        item.part_nos,
    )


def _display_key(item: Item) -> tuple[Any, ...]:
    return (item.line_no, item.service_date, item.part_nos)


def merge_nights(items: Iterable[Item]) -> list[Item]:
    """Consecutive nights of one room type on one line become one stay (``part_nos`` and the net add up).

    A tour numbers its parts day by day, so a hotel night sits between that day's transfer, guide or meal parts.
    The nights are grouped by stay first, merged, and the result goes back to line and date order for display.
    """
    out: list[Item] = []
    for item in sorted(items, key=_stay_key):
        if out and _same_stay(out[-1], item):
            prev = out[-1]
            net = None if prev.net is None or item.net is None else prev.net + item.net
            out[-1] = replace(prev, nights=prev.nights + item.nights, part_nos=prev.part_nos + item.part_nos, net=net)
        else:
            out.append(item)
    return sorted(out, key=_display_key)


def by_supplier(items: Iterable[Item]) -> dict[str, list[Item]]:
    """The items of each supplier, in line order (one supplier request each)."""
    groups: dict[str, list[Item]] = {}
    for item in items:
        groups.setdefault(item.supplier_id, []).append(item)
    return groups


def _target(item: Item) -> str:
    if item.room_type_id:
        return f"rt:{item.room_type_id}"
    return f"tp:{item.trip_plan_id}" if item.trip_plan_id else f"sv:{item.service_id}"


def _asked(item: Item) -> list[Any]:
    rooms = sorted(json.dumps(r, sort_keys=True) for r in item.rooms) if item.rooms else []
    asked = [_target(item), item.service_date.isoformat(), item.nights, item.quantity, item.pax, rooms]
    return [*asked, list(item.party)] if item.party is not None else asked


def fingerprint(items: Sequence[Item]) -> str:
    """The sha256 of what the items ask (order-free; price, line number and quote left out)."""
    asked = sorted(json.dumps(_asked(x), separators=(",", ":")) for x in items)
    return hashlib.sha256("\n".join(asked).encode()).hexdigest()


def _rooms_text(rooms: tuple[dict[str, Any], ...] | None) -> str:
    if not rooms:
        return ""
    parts = [f"{int(r.get('count') or 1)} {r.get('occupancy') or 'room'}" for r in rooms]
    return " (" + ", ".join(parts) + ")"


def _party_text(party: tuple[int, int, int]) -> str:
    names = (("adult", "adults"), ("child", "children"), ("infant", "infants"))
    return ", ".join(f"{n} {one if n == 1 else many}" for n, (one, many) in zip(party, names, strict=True) if n)


def describe(item: Item) -> str:
    """One line for the supplier: what, when, how many (no price: the supplier quotes its own net). Never a name, an
    e-mail, a phone or anything the agency typed (AA-1383)."""
    if item.trip_plan_id:
        size = sum(item.party) if item.party else item.pax
        split = f" ({_party_text(item.party)})" if item.party else ""
        text = (
            f"{item.label}: tour starting {item.service_date:%d %b %Y}, {size} traveller{'s' if size != 1 else ''}"
            f"{split}{_rooms_text(item.rooms)}"
        )
    elif item.room_type_id:
        when = f"{item.nights} night{'s' if item.nights != 1 else ''} from {item.service_date:%d %b %Y}"
        text = f"{item.label}: {item.quantity} room{'s' if item.quantity != 1 else ''}{_rooms_text(item.rooms)}, {when}"
    else:
        text = f"{item.label}: {item.service_date:%d %b %Y}, {item.pax} pax"
        if item.quantity > 1:
            text += f", quantity {item.quantity}"
    return text[:DESCRIPTION_MAX]
