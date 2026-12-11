"""The DMC's answer link (AA-1411, bk-096): ``/booking/supplier-link/v1``, public, no sign-in.

The staff admin web serves the page (``/supplier-answer/<token>``) and calls these two routes server-side with the
token in the ``X-Supplier-Link`` header (never in a URL the API logs). Everything a page can show or do is in
:mod:`app.b2b.supplier_request_links`; the token is the only key, so the routes need no staff identity.

- ``GET /booking/supplier-link/v1``: the page (``state``: ``open`` / ``answered`` take an answer; ``locked``,
  ``closed``, ``expired``, ``unknown``, ``off``, ``busy`` explain kindly why not).
- ``POST /booking/supplier-link/v1/answer``: confirm, new price or decline, with the ``version`` the page showed;
  returns the page after it (``result`` ``saved``, ``stale`` when a newer answer was already saved, or the code of a
  change the request no longer takes). A bad answer is 422 (the page checks the same first).

Rate limit: ``supplier_request_link_per_minute`` (Pricing > Policy), per API task: a link found this minute has its
own allowance; every other token (new, unknown, malformed) counts in one shared allowance before any database read.
Over it the page state is ``busy`` ("please try again in a minute").
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

import asyncpg
from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, ConfigDict, Field

from app.auth.staff import get_pool
from app.b2b import supplier_request_links as links

router = APIRouter(prefix="/booking/supplier-link/v1", tags=["supplier-link"])

Pool = Annotated[asyncpg.Pool, Depends(get_pool)]
Token = Annotated[str, Header(alias="X-Supplier-Link", min_length=1, max_length=128)]
State = Literal["open", "answered", "locked", "closed", "expired", "unknown", "off", "busy"]
Outcome = Literal["confirmed", "confirmed_new_net", "declined"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LinkItem(Strict):
    description: str = Field(description="What is asked, as in the e-mail (no traveller identity)")
    service_date: date
    nights: int
    quantity: int
    pax: int
    net_amount: str | None = Field(description="The net AA expects for this item, as priced")
    net_currency: str | None


class LinkRequest(Strict):
    code: str
    supplier_name: str
    due_at: datetime | None = None
    time_zone: str | None = None
    items: list[LinkItem] = Field(default_factory=list)
    net_total: str | None = None
    net_currency: str | None = None


class LinkAnswer(Strict):
    outcome: Outcome
    supplier_ref: str | None
    new_net_amount: str | None
    new_net_currency: str | None
    decline_code: str | None
    price_hold_hours: int | None
    note: str | None
    answered_at: datetime | None
    via: Literal["link", "desk"]


class LinkPage(Strict):
    state: State
    language: Literal["en", "vi"]
    request: LinkRequest | None
    answer: LinkAnswer | None
    version: str = Field(description="Send it back with the answer: the answer this page shows (empty: none yet)")
    needs_price_hold: bool = Field(description="A new price needs the hours the supplier holds it (contract: none)")
    can_confirm_as_asked: bool = Field(description="False once a new price was passed on to the client")
    currencies: list[str] = Field(description="The currencies a new price may be given in (the request's first)")
    result: str | None = Field(description="After an answer: saved, stale, or why it was not taken")


class LinkAnswerIn(Strict):
    choice: Literal["confirm", "new_price", "decline"]
    version: str = Field(default="", max_length=64)
    supplier_ref: str | None = Field(default=None, max_length=100)
    new_net_amount: Decimal | None = Field(
        default=None, gt=0, max_digits=16, decimal_places=2,
        description="Above 0: a price of 0 through the link is refused (the DMC declines instead)",
    )  # fmt: skip
    new_net_currency: str | None = Field(default=None, pattern=r"^[A-Za-z]{3}$")
    price_hold_hours: int | None = Field(default=None, ge=1, le=720)
    decline_reason: Literal["sold_out", "supplier_unavailable", "other"] | None = None
    note: str | None = Field(default=None, max_length=500)


@router.get("", response_model=LinkPage)
async def link_page(token: Token, pool: Pool) -> dict[str, Any]:
    return await links.view(pool, token)


@router.post("/answer", response_model=LinkPage)
async def link_answer(body: LinkAnswerIn, token: Token, pool: Pool) -> dict[str, Any]:
    return await links.answer(pool, token, body.model_dump())
