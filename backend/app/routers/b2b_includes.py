"""booking.b2b.v1 1.16 (AA-1369) models: what an AA tour price includes (``TariffItem.includes``, built by
``app.b2b.includes``) and the warnings of a quote line (``QuoteLine.warnings``: ``double_dinner``, from the line's
``price_note.board``; a warning, the price is unchanged). Split out of ``app.routers.b2b`` (file-size ratchet), like
``app.routers.b2b_tariff``.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

MealPlan = Literal["RO", "BB", "HB", "FB", "AI"]


class Strict(BaseModel):
    """The same base as ``app.routers.b2b.Strict`` (that module imports this one, so it cannot be imported here)."""

    model_config = ConfigDict(extra="forbid")


class HotelNights(Strict):
    meal_plan: MealPlan
    nights: int = Field(ge=1)


class MealServices(Strict):
    breakfast: int = Field(default=0, ge=0)
    lunch: int = Field(default=0, ge=0)
    dinner: int = Field(default=0, ge=0)
    other: int = Field(default=0, ge=0)


class TourIncludes(Strict):
    """1.16 (AA-1369). What the tour's price includes: the hotel nights per board and the meal services its components
    price (``source`` ``components``; ``none`` for a tour priced without components: only the CIS lines), a one-line
    ``summary`` ("4 nights BB, 2 dinners"; null without nights and meals) and the CIS inclusions and exclusions lines.
    The tour's content in CIS stays the reference for the itinerary."""

    source: Literal["components", "none"]
    summary: str | None = Field(default=None, max_length=300)
    hotel_nights: list[HotelNights] = Field(default_factory=list, max_length=5)
    meal_services: MealServices
    inclusions: list[str] = Field(default_factory=list, max_length=30)
    exclusions: list[str] = Field(default_factory=list, max_length=30)


class LineWarning(Strict):
    """1.16 (AA-1369). ``double_dinner``: a hotel night on HB / FB / AI whose day also holds a priced meal service (or
    another meal line of the quote on that date), so the traveller may get two dinners. A warning only: the price is
    the rates' and stays as quoted."""

    code: Literal["double_dinner"]
    date: date
    meal_plan: MealPlan
