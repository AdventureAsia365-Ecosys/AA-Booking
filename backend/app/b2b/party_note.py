"""The quote line note of a party smaller than a supplier's own minimum (AA-1355, S308; Jira PR-35 item 1, root ADR
0024 Note S308).

AA sells FIT only and runs a tour for any party, one traveller included: no AA rule ever refuses, surcharges or puts
on request a line for its number of travellers. A supplier may still state its own minimum (an add-on offer's
``min_pax``, rates that start at a band above the party, a price list version whose rows start above it). AA records
that, prices the line anyway from what the supplier gave (never an invented price):

- ``rate_band``: no supplier rate holds the party and the party is below the smallest band; the smallest band's rate
  prices it per unit (:func:`app.supply.rates.rates_in_force_many`, ``min_party``);
- ``price_version``: a hand price list version whose rows all start above the party; its smallest row prices it
  (:func:`app.b2b.hand_price.pick`), the single supplement still added for a traveller alone in a room;
- ``addon_offer``: an add-on offer's minimum party (:func:`app.supply.addon_rules.line_problem` no longer refuses it).

and notes it on the stored line as ``price_note.party`` = ``{"code": "below_supplier_min_party", "min_party": N,
"basis": [...]}`` (the largest minimum met, every basis seen), so AA's desk asks the supplier to confirm the operation
and its final price (the supplier request and the final quote, root ADR 0023 / 0024). Staff only: the note is not in
``price_hash`` and never reaches an agency answer (no supplier term crosses the B2B data filter); the price the agency
sees is the price, and a supplier's different answer reaches it as a final quote.
"""

from __future__ import annotations

import json
from typing import Any

CODE = "below_supplier_min_party"
RATE_BAND = "rate_band"
PRICE_VERSION = "price_version"
ADDON_OFFER = "addon_offer"


def merge(note: dict[str, Any] | None, min_party: int, basis: str) -> dict[str, Any]:
    """``note`` (None = none yet) with one more supplier minimum: the largest minimum, every basis once, in order."""
    if note is None:
        return {"code": CODE, "min_party": int(min_party), "basis": [basis]}
    bases = list(note.get("basis") or [])
    if basis not in bases:
        bases.append(basis)
    return {"code": CODE, "min_party": max(int(note.get("min_party") or 0), int(min_party)), "basis": bases}


def add(note: dict[str, Any] | None, min_party: int | None, basis: str) -> dict[str, Any] | None:
    """:func:`merge` when there is a minimum (``min_party`` None = nothing to note: ``note`` unchanged)."""
    return note if not min_party else merge(note, min_party, basis)


def of_rate(note: dict[str, Any] | None, rate: dict[str, Any] | None) -> dict[str, Any] | None:
    """``note`` plus the ``rate_band`` minimum of a found rate (unchanged when the rate held the party)."""
    if not rate or not rate.get("min_party"):
        return note
    return merge(note, int(rate["min_party"]), RATE_BAND)


def stored(raw: Any) -> dict[str, Any] | None:
    """A stored ``b2b_quote_lines.price_note -> 'party'`` (JSON text from asyncpg, or already parsed) as
    ``{"min_party": N, "basis": [...]}``, or None (no note, or one that does not read)."""
    found = json.loads(raw) if isinstance(raw, str) else raw
    if not isinstance(found, dict) or found.get("code") != CODE or not isinstance(found.get("min_party"), int):
        return None
    return {"min_party": found["min_party"], "basis": [str(b) for b in found.get("basis") or []]}
