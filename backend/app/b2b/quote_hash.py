"""The ``price_hash`` of a B2B quote (AA-972, bk-019; split out of :mod:`app.b2b.quotes`, file size limit).

SHA-256 of a canonical JSON (sorted keys, no spaces, decimals as normalised strings) of the currency, the FX lock, the
rule, the rounding rule, every line (what was asked + its price) and the total. Not the quote id, time, validity or
proposal ref, so the same request on the same data gives the same hash, and any price change gives a new one. A part
added later is hashed only when a line has it, so every older line hashes as before: the agency discount (AA-1030),
the departure adjustment and early booking (AA-1073), the board and children's ages (AA-1153) and the price list
version a line was priced from (AA-1189 D3, contract 1.9: ``price_version_id`` and ``provisional``).
"""

from __future__ import annotations

import hashlib
import json
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from app.b2b import components
from app.pricing import engine, repository

if TYPE_CHECKING:
    from app.b2b.quotes import FxLock

HASH_VERSION = "booking.b2b.v1/quote/2"  # /2 (AA-973): lines carry departure_id
ROUNDING = "line_ceil_0.01"


def decimal_text(value: Decimal) -> str:
    return format(value.normalize(), "f") if value != 0 else "0"


def price_hash(
    *,
    currency: str,
    fx: FxLock,
    rule: repository.DatedRule,
    margin: Decimal,
    lines: list[dict[str, Any]],
    total: Decimal,
    rounding: str = ROUNDING,
) -> str:
    """Canonical JSON (sorted keys, no spaces, decimals as normalised strings) → SHA-256 hex."""
    payload = {
        "v": HASH_VERSION,
        "currency": currency,
        "fx": {
            "currency": fx.currency,
            "rate_per_usd": decimal_text(fx.rate_per_usd),
            "buffer_pct": decimal_text(fx.buffer_pct),
            "as_of": fx.as_of.isoformat(),
            "source": fx.source,
        },
        "rule": {
            "channel": rule.rule.channel.value,
            "margin": decimal_text(margin),
            "card_fee_pct": decimal_text(rule.rule.card_fee_pct),
            "valid_from": rule.valid_from.isoformat(),
        },
        "rounding": rounding,
        "lines": [
            {
                "line_ref": line["line_ref"],
                "component_id": line["component_id"],
                "service_date": line["service_date"].isoformat(),
                "nights": line["nights"],
                "pax": [line["pax_adult"], line["pax_child"], line["pax_infant"]],
                "rooms": line["rooms"],
                "unit": line["unit"],
                "availability": line["availability"],
                "departure_id": line["departure_id"],
                "b2b_price": format(line["b2b_price"], "f"),
                **_discount_hash(line),
                **_note_hash(line),
                **components.board_hash(line),
                **_version_hash(line),
            }
            for line in lines
        ],
        "total": format(total, "f"),
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("ascii")).hexdigest()


def _discount_hash(line: dict[str, Any]) -> dict[str, Any]:
    """AA-1030: the agency discount of a line, hashed only when there is one (a 0 % line hashes as before)."""
    discount = line.get("agency_discount_pct") or engine.ZERO
    if discount == engine.ZERO:
        return {}
    return {"agency_discount": decimal_text(discount), "rate_card_id": line.get("rate_card_id")}


def _note_hash(line: dict[str, Any]) -> dict[str, Any]:
    """AA-1073 (bk-17): the departure adjustment and the early-booking discount of a line, hashed only when one applied
    (any other line hashes as before)."""
    note = line.get("price_note") or {}
    priced = {k: note[k] for k in ("adjustment", "early_booking") if k in note}
    return {"price_note": priced} if priced else {}


def _version_hash(line: dict[str, Any]) -> dict[str, Any]:
    """AA-1189 D3 (contract 1.9): the price list version a tour line was priced from and its provisional flag, hashed
    only when the line has a version (a line priced from its components hashes as before)."""
    if not line.get("price_version_id"):
        return {}
    return {"price_version_id": line["price_version_id"], "provisional": bool(line.get("provisional"))}
