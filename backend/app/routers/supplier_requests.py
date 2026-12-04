"""Supplier requests on the B2B desk (AA-1357, bk-081): ``/booking/b2b-desk/supplier-requests``.

Read ``b2b_desk.read``, write ``b2b_desk.write`` (staff tokens only; :mod:`app.b2b.supplier_requests`).

- ``GET /supplier-requests?status=open|overdue|answered|all``: the requests, open ones first by due time, with the
  ops time zone (``time_zone``, setting ``b2b_ops_timezone``) the desk shows the due times in (S303 live check).
- ``GET /supplier-requests/{ref}`` (id or ``SR-000123``): one request with its items.
- ``POST /supplier-requests/{ref}/answer``: the supplier's answer (``confirmed`` + reference, ``confirmed_new_net`` +
  reference, amount and currency, ``declined`` + ``decline_code``); pushes ``line.supplier_status`` to the agency.
- ``POST /supplier-requests/{ref}/withdraw`` and ``…/remind``: withdraw an open or confirmed request; send the next
  reminder at the next reminder run.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

import asyncpg
from fastapi import APIRouter, Depends, Path, Query
from pydantic import BaseModel, ConfigDict, Field

from app.auth.staff import Staff, get_pool, require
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


class RequestList(Strict):
    items: list[RequestOut]
    # The IANA zone the desk shows the due times in (``b2b_ops_timezone``; Asia/Ho_Chi_Minh on a bad value).
    time_zone: str


class AnswerIn(Strict):
    outcome: Literal["confirmed", "confirmed_new_net", "declined"]
    supplier_ref: str | None = Field(default=None, max_length=100)
    new_net_amount: Decimal | None = Field(default=None, ge=0, max_digits=16, decimal_places=2)
    new_net_currency: str | None = Field(default=None, pattern=r"^[A-Za-z]{3}$")
    decline_code: Literal["sold_out", "supplier_unavailable", "other"] | None = None


class ActionOut(Strict):
    code: str
    status: Status
    events: int = 0
    # AA-1359: how many holds this answer priced again from the suppliers' confirmed nets (the final quote)
    final_quotes: int = Field(default=0, description="Holds this answer priced again from the confirmed nets")


@router.get("", response_model=RequestList)
async def list_requests(
    _: CanRead,
    pool: Pool,
    status: Literal["open", "overdue", "answered", "all"] = "open",
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
) -> dict[str, Any]:
    async with pool.acquire() as conn:
        items = await sr.list_requests(conn, status=status, limit=limit)
        return {"items": items, "time_zone": await lifecycle.ops_timezone(conn)}


@router.get("/{ref}", response_model=RequestDetail)
async def get_request(ref: Ref, _: CanRead, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return await sr.detail(conn, ref)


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
    )


@router.post("/{ref}/withdraw", response_model=ActionOut)
async def withdraw_request(ref: Ref, staff: CanWrite, pool: Pool) -> dict[str, Any]:
    return await sr.withdraw(pool, staff.cis_user_id, ref)


@router.post("/{ref}/remind", response_model=ActionOut)
async def remind_request(ref: Ref, staff: CanWrite, pool: Pool) -> dict[str, Any]:
    return await sr.remind_now(pool, staff.cis_user_id, ref)
