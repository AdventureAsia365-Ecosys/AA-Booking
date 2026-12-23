"""The shared models of the ``booking.b2b.v1`` routers (split out of :mod:`app.routers.b2b`, file size limit):
the strict base, ``Money``, ``Travellers`` and (1.18, AA-1359) the final quote of a hold."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

Currency = Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
PriceHash = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Money(Strict):
    amount: str = Field(pattern=r"^-?\d+(\.\d{1,2})?$")
    currency: Currency


class Labelled(Strict):
    """1.25 (AA-1471): a price that may be simulated (the pilot rehearsal, Dev only; :mod:`app.simulated`)."""

    simulated_label: str | None = Field(default=None, max_length=64)  # "simulated - rehearsal"; null = a real price


class PriceOption(Strict):
    """1.24 (AA-1447): one DMC price the agency is offered for a tour (an opaque ref, never the DMC's identity)."""

    price_option_ref: str = Field(min_length=1, max_length=64)
    default: bool


class Travellers(Strict):
    adult: int = Field(ge=0)
    child: int = Field(ge=0)
    infant: int = Field(ge=0)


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
    # Information for the agency's decision: at_hold = made as the agency placed the hold (the price it holds at);
    # after_hold = made while the hold was live. 1.19 (S305): no free-cancel right; free_cancel and
    # free_cancel_above_pct (1.18) are deprecated and never sent, a cancel follows the booking's policy and fees.
    stage: Literal["at_hold", "after_hold"] | None = None
    held_total: Money | None = None  # the total the agency held at
    increase_pct: str | None = Field(default=None, max_length=16)  # after the hold: the change over held_total, in %
    # 1.20 (AA-1355, ADR 0024 7c / 12, bk-089): the time the agency's hold at this price runs until (the hold's
    # expires_at after the final quote; release stays free). Null for a final quote made before bk-089.
    hold_kept_until: datetime | None = None


class RepickOption(Strict):
    """1.26 (AA-1466): one price option the agency may pick instead, with the line's price at it now (null when it
    cannot be priced now). Never a DMC's identity."""

    price_option_ref: str = Field(max_length=64)
    default: bool
    b2b_price: Money | None = None


class RepickLine(Strict):
    """1.26 (AA-1466): a line priced by a price option AA no longer offers: not priced, not in ``lines``, never switched
    to another option. The agency picks again (``price_options``, the default first) and re-quotes."""

    line_ref: str = Field(max_length=64)
    reason: Literal["price_option_withdrawn"]
    price_options: list[RepickOption] = Field(max_length=50)
