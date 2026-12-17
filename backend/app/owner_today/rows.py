"""AA-1394 — the shape of one decision row of the business-owner Today (:mod:`.decide`, :mod:`.prices`,
:mod:`.price_versions`).

``{id, kind, ref, label, href, detail, amount, change, price_change, version, text, since, due_at}``: every field
present, null when it does not apply. ``id`` = ``<kind>:<ref>`` (unique on the page); ``ref`` is what the drawer needs
to open the record (a bill code, a supplier code, a clause code, a price row or price version id). Labels never carry
an account number, a free-text reason or a UUID.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

CENT = Decimal("0.01")
FIELDS = ("detail", "amount", "change", "price_change", "version", "text")


def iso(value: Any) -> str | None:
    return value.isoformat() if value is not None else None


def item(kind: str, ref: str, label: str, href: str, **fields: Any) -> dict[str, Any]:
    """One decision row."""
    out: dict[str, Any] = {"id": f"{kind}:{ref}", "kind": kind, "ref": ref, "label": label, "href": href}
    for name in FIELDS:
        out[name] = fields.get(name)
    out["since"] = iso(fields.get("since"))
    out["due_at"] = iso(fields.get("due_at"))
    return out


def money(value: Any, currency: str, fx_rate_per_usd: Any) -> dict[str, Any]:
    """An amount in its own currency and in USD (``usd`` null when a non-USD amount has no rate)."""
    amount = Decimal(str(value or 0))
    if currency == "USD":
        usd: Decimal | None = amount.quantize(CENT)
    elif fx_rate_per_usd:
        usd = (amount / Decimal(str(fx_rate_per_usd))).quantize(CENT)
    else:
        usd = None
    return {"value": str(amount.quantize(CENT)), "currency": currency, "usd": str(usd) if usd is not None else None}
