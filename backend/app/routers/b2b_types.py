"""The shared models of the ``booking.b2b.v1`` routers (split out of :mod:`app.routers.b2b`, file size limit):
the strict base, ``Money`` and (1.18, AA-1359) the final quote of a hold."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

Currency = Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
PriceHash = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Money(Strict):
    amount: str = Field(pattern=r"^-?\d+(\.\d{1,2})?$")
    currency: Currency


# 1.18 (AA-1359): every final price applies at once (business owner decision D4b = C), so applied is the only status.
FinalStatus = Literal["applied"]


class FinalQuoteLine(Strict):
    line_ref: str = Field(max_length=64)
    b2b_price: Money
    # The line's price before (the provisional quote's); absent for a line the provisional quote did not price.
    provisional_b2b_price: Money | None = None


class FinalQuote(Strict):
    """1.18 (AA-1359, PR-33 R3): the hold's quote priced again from its suppliers' confirmed nets (same margin),
    applied at once whichever way it moved; the agency is told."""

    status: FinalStatus
    direction: Literal["lower", "higher", "unchanged"]
    provisional_quote_id: str = Field(max_length=64)
    quote_id: str = Field(max_length=64)
    price_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    provisional_total: Money
    total_b2b_price: Money
    lines: list[FinalQuoteLine]
    # The legal guard (D4b = C, Pricing > Policy final_quote_free_cancel_increase_pct): at_hold = made as the agency
    # placed the hold (the price it holds at); after_hold = made while the hold was live.
    stage: Literal["at_hold", "after_hold"] | None = None
    held_total: Money | None = None  # the total the agency held at
    increase_pct: str | None = Field(default=None, max_length=16)  # after the hold: the rise over held_total, in %
    # True: AA's price rose after the hold by more than free_cancel_above_pct, so the agency may cancel the booking at
    # no charge (POST /bookings/{id}/cancel then charges no fee). Once given it stays for the hold.
    free_cancel: bool = False
    free_cancel_above_pct: str | None = Field(default=None, max_length=16)
