"""Supplier requests on the B2B desk (AA-1357, bk-081): ``/booking/b2b-desk/supplier-requests``.

Read ``b2b_desk.read``, write ``b2b_desk.write`` (staff tokens only; :mod:`app.b2b.supplier_requests`).

- ``GET /supplier-requests?status=open|overdue|answered|all``: the requests, open ones first by due time, with the
  ops time zone (``time_zone``, setting ``b2b_ops_timezone``) the desk shows the due times in (S303 live check).
- ``GET /supplier-requests/{ref}`` (id or ``SR-000123``): one request with its items.
- ``POST /supplier-requests/{ref}/answer``: the supplier's answer (``confirmed`` + reference, ``confirmed_new_net`` +
  reference, amount and currency, ``declined`` + ``decline_code``; optional ``price_hold_hours`` with a new net and a
  ``note``); pushes ``line.supplier_status`` to the agency. AA-1411: the same path as the DMC's own link
  (:mod:`app.routers.supplier_links`); an answered request may be answered again (the latest answer wins) until a
  confirmed booking holds it (409 ``supplier_answer_locked``), never on a cancelled one (409
  ``supplier_request_closed``). ``answered_by`` = ``supplier:link`` when the DMC answered through the link.
- ``POST /supplier-requests/{ref}/withdraw`` and ``…/remind``: withdraw an open or confirmed request; send the next
  reminder at the next reminder run.

B2B desk UX (phase 1, :mod:`app.b2b.supplier_request_desk`, :mod:`app.b2b.answer_preview`):

- The list rows say what is asked (first item, more items, dates, room nights, party size, supplier price), the list
  carries ``counts`` per state filter, and ``include_test=false`` (default) leaves out synthetic agencies and
  superseded requests.
- ``GET /supplier-requests/{ref}/preview`` (``new_net_amount``, ``new_net_currency``): the price the agency would see
  if the answer were saved (final-quote pricing, nothing written).
- ``POST /supplier-requests/remind``: remind several requests at once, each checked again; a result per request.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

import asyncpg
from fastapi import APIRouter, Depends, Path, Query
from pydantic import BaseModel, ConfigDict, Field

from app.auth.staff import Staff, get_pool, require
from app.b2b import answer_preview
from app.b2b import supplier_request_desk as desk_requests
from app.b2b import supplier_requests as sr
from app.ops import lifecycle

router = APIRouter(prefix="/booking/b2b-desk/supplier-requests", tags=["b2b"])

Pool = Annotated[asyncpg.Pool, Depends(get_pool)]
CanRead = Annotated[Staff, Depends(require("b2b_desk.read"))]
CanWrite = Annotated[Staff, Depends(require("b2b_desk.write"))]
Ref = Annotated[str, Path(min_length=1, max_length=64)]
Status = Literal["open", "confirmed", "confirmed_new_net", "declined", "cancelled"]
SupplierState = Literal["waiting", "confirmed", "price_changed", "declined", "not_requested"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SupplierRequestState(Strict):
    """Contract booking.b2b.v1 1.15 ``SupplierRequestState`` of a quoted line: ``waiting`` (``due_at`` = when the
    supplier must answer), ``confirmed``, ``price_changed`` (confirmed at a new net), ``declined`` or ``not_requested``
    (every request withdrawn)."""

    state: SupplierState
    due_at: datetime | None = None


class RequestOut(Strict):
    id: str
    code: str
    partner_id: str
    agency_name: str | None
    proposal_ref: str
    supplier_id: str
    supplier_name: str
    status: Status
    sent_at: datetime
    due_at: datetime
    answer_hours: int
    next_reminder_at: datetime | None
    reminder_count: int
    last_reminded_at: datetime | None
    overdue_notified_at: datetime | None
    mail_status: Literal["queued", "sent", "failed", "no_email"]
    redirected: bool
    mail_error: str | None
    answered_at: datetime | None
    answered_by: str | None
    supplier_ref: str | None
    new_net_amount: Decimal | None
    new_net_currency: str | None
    decline_code: str | None
    cancelled_at: datetime | None
    cancelled_by: str | None
    cancel_reason: str | None
    created_by: str
    created_at: datetime
    first_quote_id: str
    # AA-1411 (bk-096): what the latest answer carried besides its outcome.
    answer_price_hold_hours: int | None = Field(
        default=None, description="Hours the supplier holds its new net, stated with the answer (its contract had none)"
    )
    answer_note: str | None = Field(default=None, description="The short note given with the latest answer")


class ItemOut(Strict):
    quote_id: str
    line_ref: str
    item_no: int
    service_date: date
    nights: int
    quantity: int
    pax: int
    net_amount: Decimal | None
    net_currency: str | None
    description: str


class RequestDetail(RequestOut):
    items: list[ItemOut]


class RequestRow(RequestOut):
    """A list row: the request and what it asks (the newest quote's items, summarised)."""

    item_count: int = Field(description="Items the request asks")
    first_item: str | None = Field(description="The first item's description (hotel and room, service or tour)")
    start_date: date | None = Field(description="The first service date")
    end_date: date | None = Field(description="Checkout after the last room night; null without a room item")
    nights: int | None = Field(description="Room nights asked; null without a room item")
    party_size: int | None = Field(description="The largest group of an item")
    net_total: Decimal | None = Field(description="The supplier price as priced, when every item has one currency")
    net_currency: str | None
    test_data: bool = Field(description="The agency is a synthetic (test) agency")


class RequestCounts(Strict):
    open: int
    overdue: int
    answered: int
    all: int


class RequestList(Strict):
    items: list[RequestRow]
    # The IANA zone the desk shows the due times in (``b2b_ops_timezone``; Asia/Ho_Chi_Minh on a bad value).
    time_zone: str
    counts: RequestCounts = Field(description="How many rows each state filter lists (same test-data filter)")


class AnswerIn(Strict):
    outcome: Literal["confirmed", "confirmed_new_net", "declined"]
    supplier_ref: str | None = Field(default=None, max_length=100)
    new_net_amount: Decimal | None = Field(default=None, ge=0, max_digits=16, decimal_places=2)
    new_net_currency: str | None = Field(default=None, pattern=r"^[A-Za-z]{3}$")
    decline_code: Literal["sold_out", "supplier_unavailable", "other"] | None = None
    # AA-1411: how long the supplier holds a new net (when its contract states none), and a short note.
    price_hold_hours: int | None = Field(default=None, ge=1, le=720)
    note: str | None = Field(default=None, max_length=500)


class ActionOut(Strict):
    code: str
    status: Status
    events: int = 0
    # AA-1359: how many holds this answer priced again from the suppliers' confirmed nets (the final quote)
    final_quotes: int = Field(default=0, description="Holds this answer priced again from the confirmed nets")
    auto_accepted: int = Field(default=0, description="On-request lines of confirmed bookings this answer accepted")


class PreviewIn(Strict):
    """The answer as staff are typing it: a new net (amount and currency) or none for a confirmation as asked."""

    new_net_amount: Decimal | None = Field(default=None, ge=0, max_digits=16, decimal_places=2)
    new_net_currency: str | None = Field(default=None, pattern=r"^[A-Za-z]{3}$")


class PreviewQuote(Strict):
    hold_id: str | None = Field(description="The live hold priced again; null when the agency has not held yet")
    quote_id: str
    currency: str
    current_total: str
    new_total: str
    change: str
    change_pct: str | None
    direction: Literal["lower", "higher", "unchanged"]
    waits_for_others: bool = Field(description="Another supplier of the quote still has to answer")
    kept: Literal["unpriced_tour"] | None = Field(description="Why the price stays although a new net was given")


class PreviewOut(Strict):
    code: str
    quotes: list[PreviewQuote]


class RemindManyIn(Strict):
    refs: list[Annotated[str, Field(min_length=1, max_length=64)]] = Field(
        min_length=1, max_length=desk_requests.BULK_MAX
    )


class RemindResult(Strict):
    ref: str
    code: str | None
    outcome: Literal["reminded", "skipped"]
    reason: Literal["closed", "reminder_limit", "not_found", "unavailable"] | None
    message: str | None


class RemindManyOut(Strict):
    reminded: int
    skipped: int
    results: list[RemindResult]


@router.get("", response_model=RequestList)
async def list_requests(
    _: CanRead,
    pool: Pool,
    status: Literal["open", "overdue", "answered", "all"] = "open",
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
    include_test: bool = False,
    q: Annotated[
        str | None, Query(max_length=100, description="request code, proposal ref, supplier or agency (contains)")
    ] = None,
) -> dict[str, Any]:
    async with pool.acquire() as conn:
        items = await desk_requests.list_requests(conn, status=status, limit=limit, include_test=include_test, q=q)
        return {
            "items": items,
            "time_zone": await lifecycle.ops_timezone(conn),
            "counts": await desk_requests.counts(conn, include_test=include_test),
        }


@router.post("/remind", response_model=RemindManyOut)
async def remind_many(body: RemindManyIn, staff: CanWrite, pool: Pool) -> dict[str, Any]:
    return await desk_requests.remind_many(pool, staff.cis_user_id, body.refs)


@router.get("/{ref}", response_model=RequestDetail)
async def get_request(ref: Ref, _: CanRead, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return await sr.detail(conn, ref)


@router.get("/{ref}/preview", response_model=PreviewOut)
async def preview_answer(ref: Ref, _: CanRead, pool: Pool, q: Annotated[PreviewIn, Query()]) -> dict[str, Any]:
    """A read: nothing is written (a GET, so the read-only E2E staff user may open the drawer too)."""
    async with pool.acquire() as conn:
        return await answer_preview.preview(conn, ref, new_net=q.new_net_amount, currency=q.new_net_currency)


@router.post("/{ref}/answer", response_model=ActionOut)
async def answer_request(ref: Ref, body: AnswerIn, staff: CanWrite, pool: Pool) -> dict[str, Any]:
    return await sr.answer(
        pool,
        staff.cis_user_id,
        ref,
        outcome=body.outcome,
        supplier_ref=body.supplier_ref,
        new_net=body.new_net_amount,
        currency=body.new_net_currency,
        decline_code=body.decline_code,
        price_hold_hours=body.price_hold_hours,
        note=body.note,
    )


@router.post("/{ref}/withdraw", response_model=ActionOut)
async def withdraw_request(ref: Ref, staff: CanWrite, pool: Pool) -> dict[str, Any]:
    return await sr.withdraw(pool, staff.cis_user_id, ref)


@router.post("/{ref}/remind", response_model=ActionOut)
async def remind_request(ref: Ref, staff: CanWrite, pool: Pool) -> dict[str, Any]:
    return await sr.remind_now(pool, staff.cis_user_id, ref)
