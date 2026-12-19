"""Staff B2B desk ``/booking/b2b-desk`` (bk-022, AA-975): on-request lines and departure incidents (``app.b2b.desk``).

Read ``b2b_desk.read``, write ``b2b_desk.write`` (admin, sales, contracting). Staff tokens only; the agencies see the
outcome as events on ``GET /booking/b2b/v1/events``.

- ``GET /summary``: open / overdue / due-soon on-request lines and open incidents (page header, dashboard).
- ``GET /inbox`` (AA-1322, ``app.b2b.desk_inbox``): one list of the cases where the next move is AA's while an agency
  waits (quote requested, supplier answered, price changed, agency confirmed, payment received, hold ends soon),
  longest wait first; the draft invoices and payments to approve only for ``agency_billing.read``.
- ``GET /quotes`` and ``GET /holds`` (AA-1394): :mod:`app.routers.b2b_funnel_lists`.
- ``GET /on-request?state=open|answered|all``: lines of confirmed B2B bookings held on request, with the SLA badge.
- ``POST /on-request/{hold_id}/lines/{line_ref}/accept`` (AA-1358: only with the supplier's confirmation, or an
  administrator's ``override_reason``) and ``…/decline`` (``decline_code``).
- ``GET /departures?from&to``: departures with seats, the agencies on them and the open incident.
- ``GET /departures/{id}/incidents``, ``POST /departures/{id}/incidents`` (``incident_code``) = "Flag incident on
  departure"; ``POST /incidents/{id}/clear``.
- ``POST /departure-checks/runs`` (``dry_run``) and ``GET /departure-checks/runs`` (AA-1073): queue now / list the
  runs of ``bk_departure_watch`` (guarantee at the minimum, at risk on the decision date) and ``bk_allotment_release``.
- ``GET /bookings/{ref}/confirmation`` (AA-1037 G2; ``ref`` = the trip case id or code): the booking confirmation of
  a confirmed B2B booking as the printable HTML file the agency gets (``format=json`` for the JSON body).

AA-1075 (bk-047):

- ``GET /agencies``, ``GET /entries``, ``POST /entries`` (``b2b_desk.book``, ``Idempotency-Key``): bookings staff
  enter for an agency (``app.b2b.desk_bookings``); ``POST /entries/{id}/approve`` / ``reject`` (``b2b_desk.approve``,
  never the person who entered it) for a price below the floor. AA-1358: ``POST /entries/ask-suppliers``
  (``b2b_desk.book``) asks the suppliers first; ``supplier_override_reason`` (administrator) books before they
  confirmed.
- ``POST /bookings/{ref}/cancel`` (``b2b_desk.book``, ``?dry_run``, ``Idempotency-Key``), ``GET
  /bookings/{ref}/cancellation``, ``POST /bookings/{ref}/cancellation/override`` (``b2b_desk.book``) and ``…/approve``
  / ``…/reject`` (``b2b_desk.approve``), ``POST /bookings/{ref}/lines/{line_ref}/reduce`` and ``GET
  /bookings/{ref}/reductions`` (``app.b2b.amendments``). AA-1416: the cancellation read lists each DMC asked to cancel.
- ``GET /bookings/{ref}/vouchers`` (HTML by default, ``format=json``; ``app.b2b.vouchers``).
- ``GET /bookings/{ref}/payment-terms`` (AA-1361, decision D4c): the deposit % and due day and the balance date the
  booking's agency invoices follow, which source set each one ("DMC terms: <supplier>" or "AA default") and its
  per-booking invoices (``app.agency_billing.booking_invoices.hold_terms``; ``terms`` null before AA confirmed). The
  invoices only for ``agency_billing.read`` (else ``[]``), the supplier names / contracts only for ``supply.read``.
- ``GET /departures/{id}/manifest`` (``ops.read``; JSON or ``format=html``; ``app.b2b.manifest``).

AA-1073 rest (bk-048):

- ``GET /departure-board`` (``from``, ``to``, ``country``, ``source_id``, ``status``, ``at_risk``, paged) and ``GET
  /departure-board/{id}`` (seats by agency with their cases, ops sheet, fees, price adjustments;
  ``app.b2b.departure_board``), ``b2b_desk.read``.
- Ops sheet (``app.b2b.departure_ops``): ``PATCH /departures/{id}/ops`` (meeting point, time, note) and ``POST
  /departures/{id}/staff`` / ``DELETE /departure-staff/{id}``, ``ops.write``.
- Departure fees (``app.b2b.departure_fees``): ``GET /departure-fees``, ``POST /departures/{id}/fees``
  (``b2b_desk.write``), ``POST /departure-fees/{id}/approve`` / ``…/reject`` (``b2b_desk.approve``, never the maker).
- Price adjustments (``app.b2b.price_adjustments``): ``POST /departures/{id}/price-adjustments`` (``pricing.write``),
  ``POST /price-adjustments/{id}/approve`` (never the maker; ``pricing.approve``, AA-1155 T4.1) and ``…/end``
  (``pricing.write`` for the maker's own pending row, ``pricing.approve`` for any other).
"""

from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import UTC, date, datetime, time
from decimal import Decimal
from typing import Annotated, Any, Literal

import asyncpg
from fastapi import APIRouter, Depends, Header, HTTPException, Path, Query
from pydantic import BaseModel, ConfigDict, Field

from app.agency_billing import booking_invoices
from app.auth.staff import Staff, current_staff, get_pool, require
from app.b2b import (
    amendments,
    cancel_adjust,
    confirmation,
    departure_board,
    departure_fees,
    departure_ops,
    departure_watch,
    desk,
    desk_bookings,
    desk_counts,
    desk_inbox,
    dmc_choice,
    manifest,
    price_adjustments,
    quotes,
    supplier_cancels,
    vouchers,
)
from app.b2b.components import ask_from_request
from app.errors import Conflict, NotFound, Unavailable
from app.ops import lifecycle, pretravel
from app.pricing import policy_values
from app.routers.b2b import QuoteLineRequest

router = APIRouter(prefix="/booking/b2b-desk", tags=["b2b"])

Pool = Annotated[asyncpg.Pool, Depends(get_pool)]
CanRead = Annotated[Staff, Depends(require("b2b_desk.read"))]
CanWrite = Annotated[Staff, Depends(require("b2b_desk.write"))]
CanBook = Annotated[Staff, Depends(require("b2b_desk.book"))]
CanApprove = Annotated[Staff, Depends(require("b2b_desk.approve"))]
CanOps = Annotated[Staff, Depends(require("ops.read"))]
CanOpsWrite = Annotated[Staff, Depends(require("ops.write"))]
CanPrice = Annotated[Staff, Depends(require("pricing.write"))]
CanApprovePrice = Annotated[Staff, Depends(require("pricing.approve"))]  # AA-1155 T4.1
BookingRef = Annotated[str, Path(min_length=1, max_length=64, description="trip case id or code")]
IdemKey = Annotated[str, Header(alias="Idempotency-Key", min_length=8, max_length=200)]
LineRef = Annotated[str, Path(min_length=1, max_length=64)]


class DeclineIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decline_code: Literal["sold_out", "supplier_unavailable", "minimum_not_met", "other"]


class IncidentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    incident_code: Literal["weather", "road", "health", "political", "supplier", "other"]


@router.get("/summary")
async def get_summary(_: CanRead, pool: Pool, include_test: bool = False) -> dict[str, Any]:
    """Every tile and tab badge of the desk, each from its list's own query (``include_test``: synthetic agencies and
    superseded supplier requests too; hidden by default)."""
    async with pool.acquire() as conn:
        return await desk_counts.summary(conn, include_test=include_test)


InboxKind = Literal[
    "quote_requested", "supplier_answered", "price_changed", "agency_confirmed", "payment_received", "hold_ends_soon"
]
InboxAction = Literal[
    "chase_supplier",
    "ask_suppliers",
    "ask_again",
    "offer_alternative",
    "follow_up_price",
    "answer_line",
    "answer_on_suppliers_tab",
    "send_supplier_booking",
    "issue_invoice",
    "approve_payment",
    "chase_suppliers_hold",
    "remind_agency",
    "approve_price",
]


class InboxAmount(BaseModel):
    model_config = ConfigDict(extra="forbid")

    currency: str
    value: Decimal
    before: Decimal | None = Field(description="The provisional total of a price change")


class InboxItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str
    kind: InboxKind
    action: InboxAction = Field(description="AA's next move (the page words it)")
    waiting_since: datetime | None = Field(description="Since when the agency has waited")
    due_at: datetime | None = Field(description="The deadline of the next move, when one applies")
    agency_name: str | None
    case_code: str | None
    proposal_ref: str | None = Field(description="The agency's reference before AA confirmed")
    title: str | None = Field(description="The trip, item or service concerned")
    detail: str | None = Field(description="The supplier, or the invoice part (deposit, balance, full)")
    service_date: date | None
    service_date_passed: bool
    hold_id: str | None
    line_ref: str | None
    request_code: str | None
    supplier_booking: str | None
    invoice_id: str | None
    invoice_number: str | None
    amount: InboxAmount | None
    on_gate: bool = Field(description="The Waiting for suppliers tab lists this row's hold")
    hold_ends_soon: bool = Field(description="The hold ends within the policy hours (a merged hold-ends-soon row)")


class InboxOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[InboxItem]
    counts: dict[str, int] = Field(
        description="Rows per kind (every kind, full totals; hold_ends_soon also counts the rows that carry the flag)"
    )
    total: int = Field(description="Distinct rows (items), not distinct cases: one hold can need several moves")
    truncated: bool = Field(description="A source had more rows than it lists")
    unavailable: list[InboxKind] = Field(description="Kinds not listed: no policy value in force")
    billing: bool = Field(description="Draft invoices and payments to approve are listed (agency_billing.read)")
    hold_ends_soon_hours: int | None
    time_zone: str


@router.get("/inbox", response_model=InboxOut)
async def get_inbox(staff: CanRead, pool: Pool, include_test: bool = False) -> dict[str, Any]:
    """The cases where the next move is AA's while an agency waits, longest wait first (``include_test``: synthetic
    agencies too)."""
    async with pool.acquire() as conn:
        return await desk_inbox.inbox(conn, billing=staff.can(desk_inbox.BILLING_PERMISSION), include_test=include_test)


@router.get("/on-request")
async def get_on_request(
    _: CanRead,
    pool: Pool,
    state: Literal["open", "answered", "all"] = "open",
    limit: Annotated[int, Query(ge=1, le=desk.MAX_PAGE)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    include_test: bool = False,
) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return await desk.list_on_request(conn, state=state, limit=limit, offset=offset, include_test=include_test)


class AcceptIn(BaseModel):
    """AA-1358: an administrator's reason to accept a line without its supplier's confirmation (optional)."""

    model_config = ConfigDict(extra="forbid")

    override_reason: str | None = Field(default=None, max_length=500)


@router.post("/on-request/{hold_id}/lines/{line_ref}/accept")
async def accept_line(
    hold_id: Annotated[uuid.UUID, Path()], line_ref: LineRef, staff: CanWrite, pool: Pool, body: AcceptIn | None = None
) -> dict:
    reason = body.override_reason if body else None
    async with pool.acquire() as conn, conn.transaction():
        return await desk.answer_line(conn, staff, str(hold_id), line_ref, accept=True, override_reason=reason)


@router.post("/on-request/{hold_id}/lines/{line_ref}/decline")
async def decline_line(
    body: DeclineIn, hold_id: Annotated[uuid.UUID, Path()], line_ref: LineRef, staff: CanWrite, pool: Pool
) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        return await desk.answer_line(conn, staff, str(hold_id), line_ref, accept=False, decline_code=body.decline_code)


@router.get("/departures")
async def get_departures(
    _: CanRead,
    pool: Pool,
    start: Annotated[date | None, Query(alias="from")] = None,
    end: Annotated[date | None, Query(alias="to")] = None,
) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return await desk.list_departures(conn, start=start, end=end)


class DepartureChecksIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dry_run: bool = False


@router.post("/departure-checks/runs", status_code=202)
async def post_departure_checks(body: DepartureChecksIn, staff: CanWrite, pool: Pool) -> dict[str, Any]:
    """AA-1073: queue the departure watch (guarantee / at risk) and the allotment release now."""
    async with pool.acquire() as conn, conn.transaction():
        return await departure_watch.enqueue_now(conn, staff, dry_run=body.dry_run)


@router.get("/departure-checks/runs")
async def get_departure_checks(
    _: CanRead, pool: Pool, limit: Annotated[int, Query(ge=1, le=100)] = 20
) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return await departure_watch.recent_runs(conn, limit)


@router.get("/departures/{departure_id}/incidents")
async def get_incidents(departure_id: Annotated[uuid.UUID, Path()], _: CanRead, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return await desk.list_incidents(conn, str(departure_id))


@router.post("/departures/{departure_id}/incidents", status_code=201)
async def flag_incident(
    body: IncidentIn, departure_id: Annotated[uuid.UUID, Path()], staff: CanWrite, pool: Pool
) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        return await desk.flag_incident(conn, staff, str(departure_id), body.incident_code)


@router.post("/incidents/{incident_id}/clear")
async def clear_incident(incident_id: Annotated[uuid.UUID, Path()], staff: CanWrite, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        return await desk.clear_incident(conn, staff, str(incident_id))


@router.get(
    "/bookings/{ref}/confirmation",
    responses={200: {"content": {"text/html": {"schema": {"type": "string"}}}}},
)
async def get_booking_confirmation(
    ref: Annotated[str, Path(min_length=1, max_length=64, description="trip case id or code")],
    _: CanRead,
    pool: Pool,
    format: Literal["json", "html"] = "html",
) -> Any:
    async with pool.acquire() as conn:
        doc = await confirmation.load(conn, ref, partner_id=None, now=datetime.now(UTC))
    if doc is None:
        raise NotFound("booking_not_found", "no confirmed B2B booking with this id or code")
    if format == "html":
        return confirmation.html_response(doc)
    # AA-1369: staff also see each line's double_dinner warnings (by line_ref; never in the agency's answer).
    return {**confirmation.public(doc), "agency_name": doc["_agency_name"], "line_warnings": doc["_line_warnings"]}


# ── AA-1075: staff-entered agency bookings ───────────────────────────────────


class EntryIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    partner_id: uuid.UUID
    agency_ref: str = Field(min_length=1, max_length=64)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    lines: list[QuoteLineRequest] = Field(min_length=1, max_length=50)
    override_total: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    override_reason: str | None = Field(default=None, max_length=500)
    # AA-1358: an administrator's reason to book before every supplier confirmed (20 to 500 characters).
    supplier_override_reason: str | None = Field(default=None, max_length=500)


class AskSuppliersIn(BaseModel):
    """AA-1358: the booking staff are about to enter, to ask its suppliers first (no hold, no booking)."""

    model_config = ConfigDict(extra="forbid")

    partner_id: uuid.UUID
    agency_ref: str = Field(min_length=1, max_length=64)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    lines: list[QuoteLineRequest] = Field(min_length=1, max_length=50)


class ApproveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    supplier_override_reason: str | None = Field(default=None, max_length=500)


async def _ask_lines(pool: asyncpg.Pool, partner_id: uuid.UUID, lines: list[QuoteLineRequest]) -> list[quotes.AskLine]:
    """AA-1447: a desk tp: line of a tour priced by DMC packages is priced like the agency's own quote: by the option
    the line names (``price_option_ref``, one of that agency's options) else the agency's default, so a DMC AA hides
    from the agency never prices a hold, booking or invoice the agency API shows it (a hidden or unknown ref is 422)."""
    async with pool.acquire() as conn:
        picked = await dmc_choice.pick_for_quote(
            conn, str(partner_id), [(x.line_ref, x.component_id, x.price_option_ref) for x in lines],
            datetime.now(UTC).date(),
        )  # fmt: skip
    return [
        quotes.AskLine(
            ask=replace(ask_from_request(line), dmc_supplier_id=picked[line.line_ref].supplier_id)
            if line.line_ref in picked
            else ask_from_request(line),
            rooms=[r.model_dump() for r in line.rooms],
            departure_id=line.departure_id,
        )
        for line in lines
    ]


AGENCIES_SQL = """
SELECT id::text AS partner_id, tenant_id::text AS tenant_id, agency_name, billing_currency::text AS billing_currency,
       tier_code
FROM booking.b2b_partners WHERE status = 'active' ORDER BY agency_name
"""


async def _agency_picker(staff: Annotated[Staff, Depends(current_staff)]) -> Staff:
    """Who picks an agency: staff entering a booking (``b2b_desk.book``), setting a tour's agency terms
    (``billing_config.write``, finance) or an agency's own cancellation fees (``pricing.write``)."""
    if not (staff.can("b2b_desk.book") or staff.can("billing_config.write") or staff.can("pricing.write")):
        raise HTTPException(status_code=403, detail="forbidden")
    return staff


@router.get("/agencies")
async def get_agencies(_: Annotated[Staff, Depends(_agency_picker)], pool: Pool) -> dict[str, Any]:
    """The active agencies a booking can be entered for (the picker of "New agency booking" and of a tour's terms)."""
    async with pool.acquire() as conn:
        return {"items": [dict(r) for r in await conn.fetch(AGENCIES_SQL)]}


@router.get("/entries")
async def get_entries(
    staff: CanRead,
    pool: Pool,
    status: Literal["awaiting_approval", "booked", "rejected", "lapsed"] | None = None,
    limit: Annotated[int, Query(ge=1, le=desk_bookings.MAX_PAGE)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    include_test: bool = False,
) -> dict[str, Any]:
    async with pool.acquire() as conn:
        out = await desk_bookings.list_bookings(
            conn, staff, status=status, limit=limit, offset=offset, include_test=include_test
        )
        # AA-1355 (S307 finding): the ops time zone the desk shows each hold's end in (setting b2b_ops_timezone).
        return {**out, "time_zone": await lifecycle.ops_timezone(conn)}


@router.post("/entries", status_code=201)
async def post_entry(body: EntryIn, staff: CanBook, pool: Pool, key: IdemKey) -> dict[str, Any]:
    return await desk_bookings.enter(
        pool,
        staff,
        partner_id=str(body.partner_id),
        agency_ref=body.agency_ref,
        currency=body.currency,
        lines=await _ask_lines(pool, body.partner_id, body.lines),
        idempotency_key=key,
        override_total=body.override_total,
        override_reason=body.override_reason,
        supplier_override_reason=body.supplier_override_reason,
    )


@router.post("/entries/ask-suppliers")
async def post_entry_ask_suppliers(body: AskSuppliersIn, staff: CanBook, pool: Pool) -> dict[str, Any]:
    """AA-1358: ask the suppliers of a booking before it is entered (``app.b2b.desk_bookings.ask_suppliers``)."""
    return await desk_bookings.ask_suppliers(
        pool,
        staff,
        partner_id=str(body.partner_id),
        agency_ref=body.agency_ref,
        currency=body.currency,
        lines=await _ask_lines(pool, body.partner_id, body.lines),
    )


@router.get("/entries/{entry_id}")
async def get_entry(entry_id: Annotated[uuid.UUID, Path()], staff: CanRead, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return await desk_bookings.get(conn, staff, str(entry_id))


@router.post("/entries/{entry_id}/approve")
async def approve_entry(
    entry_id: Annotated[uuid.UUID, Path()], staff: CanApprove, pool: Pool, body: ApproveIn | None = None
) -> dict[str, Any]:
    reason = body.supplier_override_reason if body else None
    return await desk_bookings.approve(pool, staff, str(entry_id), supplier_override_reason=reason)


@router.post("/entries/{entry_id}/reject")
async def reject_entry(entry_id: Annotated[uuid.UUID, Path()], staff: CanApprove, pool: Pool) -> dict[str, Any]:
    return await desk_bookings.reject(pool, staff, str(entry_id))


# ── AA-1075: cancel, fee override, partial cancel for an agency ──────────────


class StaffCancelIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason_code: Literal["client_cancelled", "agency_cancelled", "departure_cancelled", "other"]
    fee_override_pct: Decimal | None = Field(default=None, ge=0, le=100, max_digits=5, decimal_places=2)
    waive_reason: str | None = Field(default=None, max_length=500)


class OverrideIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fee_override_pct: Decimal = Field(ge=0, le=100, max_digits=5, decimal_places=2)
    waive_reason: str = Field(min_length=1, max_length=500)


class OverrideApproveIn(BaseModel):
    """The lower fee % the approver saw; a different stored value (asked again in between) is refused (409)."""

    model_config = ConfigDict(extra="forbid")

    fee_override_pct: Decimal = Field(ge=0, le=100, max_digits=5, decimal_places=2)


class ReduceIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    adult: int = Field(default=0, ge=0, le=60)
    child: int = Field(default=0, ge=0, le=60)
    infant: int = Field(default=0, ge=0, le=20)
    reason_code: Literal["client_cancelled", "agency_cancelled", "other"]


@router.post("/bookings/{ref}/cancel")
async def cancel_for_agency(
    body: StaffCancelIn, ref: BookingRef, staff: CanBook, pool: Pool, key: IdemKey, dry_run: bool = False
) -> dict[str, Any]:
    return await amendments.staff_cancel(
        pool,
        staff,
        ref,
        reason_code=body.reason_code,
        dry_run=dry_run,
        idempotency_key=key,
        fee_override_pct=body.fee_override_pct,
        waive_reason=body.waive_reason,
    )


@router.get("/bookings/{ref}/cancellation")
async def get_cancellation(ref: BookingRef, staff: CanRead, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn:
        case_id = (await amendments.staff_booking(conn, ref))["trip_case_id"]
        cancels = await supplier_cancels.list_for_case(conn, staff, case_id)  # AA-1416: each DMC asked to cancel
        return {
            "cancellation": await amendments.get_cancellation(conn, staff, ref),
            "supplier_cancels": cancels,
            "aa_side": await cancel_adjust.case_view(conn, staff, case_id),  # AA-1426: charged in all, AA's net
        }


@router.post("/bookings/{ref}/cancellation/override")
async def request_fee_override(body: OverrideIn, ref: BookingRef, staff: CanBook, pool: Pool) -> dict[str, Any]:
    return await amendments.request_override(
        pool, staff, ref, fee_override_pct=body.fee_override_pct, waive_reason=body.waive_reason
    )


@router.post("/bookings/{ref}/cancellation/override/approve")
async def approve_fee_override(
    body: OverrideApproveIn, ref: BookingRef, staff: CanApprove, pool: Pool
) -> dict[str, Any]:
    return await amendments.approve_override(pool, staff, ref, expected_fee_override_pct=body.fee_override_pct)


@router.post("/bookings/{ref}/cancellation/override/reject")
async def reject_fee_override(ref: BookingRef, staff: CanApprove, pool: Pool) -> dict[str, Any]:
    return await amendments.reject_override(pool, staff, ref)


@router.post("/bookings/{ref}/lines/{line_ref}/reduce")
async def reduce_for_agency(
    body: ReduceIn,
    ref: BookingRef,
    line_ref: LineRef,
    staff: CanBook,
    pool: Pool,
    key: IdemKey,
    dry_run: bool = False,
) -> dict[str, Any]:
    return await amendments.staff_reduce(
        pool,
        staff,
        ref,
        line_ref,
        adults=body.adult,
        children=body.child,
        infants=body.infant,
        reason_code=body.reason_code,
        dry_run=dry_run,
        idempotency_key=key,
    )


@router.get("/bookings/{ref}/reductions")
async def get_reductions(ref: BookingRef, _: CanRead, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return {"items": await amendments.list_reductions(conn, ref)}


@router.get("/bookings/{ref}/payment-terms")
async def get_payment_terms(ref: BookingRef, staff: CanRead, pool: Pool) -> dict[str, Any]:
    # b2b_desk.read opens the page; the agency invoices need agency_billing.read, the supplier names supply.read
    async with pool.acquire() as conn:
        booking = await amendments.staff_booking(conn, ref)
        terms = await booking_invoices.hold_terms(
            conn,
            str(booking["hold_id"]),
            with_invoices=staff.can("agency_billing.read"),
            with_suppliers=staff.can("supply.read"),
        )
        return {"terms": terms}


# ── AA-1075: vouchers and the departure manifest ─────────────────────────────


@router.get("/bookings/{ref}/vouchers", responses={200: {"content": {"text/html": {"schema": {"type": "string"}}}}})
async def get_vouchers(
    ref: BookingRef,
    _: CanRead,
    pool: Pool,
    format: Literal["json", "html"] = "html",  # noqa: A002 — the query parameter's name
    preview: bool = False,
) -> Any:
    """Staff preview the vouchers always; the download (``preview`` false) is refused 409 ``voucher_unpaid`` /
    ``voucher_lines_open`` while the booking is unpaid or a line is open, naming the open lines. While it is refused,
    the preview is marked not valid on every voucher and carries no confirmation number."""
    # AA-1355: staff always preview; AA-1363: the download refuses an unpaid booking or an open line (409), and the
    # preview of such a booking cannot be printed and sent in its place.
    async with pool.acquire() as conn:
        try:  # staff always see the vouchers, with the agency's release state (AA-1355, ADR 0024 decision 13)
            doc = await vouchers.load(conn, ref, partner_id=None, now=datetime.now(UTC), staff=True)
        except policy_values.PolicyUnavailable as exc:
            raise Unavailable("policy_unavailable", str(exc)) from None
        if doc is None:
            raise NotFound("booking_not_found", "no confirmed B2B booking with this id or code")
        refused = vouchers.refusal(doc["release"])
        if refused is not None and not preview:
            lines = [b["text"] for b in await pretravel.blockers(conn, doc["booking_id"])]
            raise Conflict(*refused, waiting_for=doc["release"]["waiting_for"], lines=lines[:20])
    if refused is not None:
        doc = vouchers.not_valid(doc)
    if format == "html":
        return vouchers.html_response(doc)
    return {**vouchers.public(doc), "agency_name": doc["_agency_name"]}


@router.get(
    "/departures/{departure_id}/manifest",
    responses={200: {"content": {"text/html": {"schema": {"type": "string"}}}}},
)
async def get_manifest(
    departure_id: Annotated[uuid.UUID, Path()],
    _: CanOps,
    pool: Pool,
    format: Literal["json", "html"] = "json",  # noqa: A002 — the query parameter's name
) -> Any:
    async with pool.acquire() as conn:
        doc = await manifest.load(conn, str(departure_id), now=datetime.now(UTC))
    if doc is None:
        raise NotFound("departure_not_found", f"departure {departure_id} not found")
    if format == "html":
        return manifest.html_response(doc)
    return doc


# ── AA-1073 rest (bk-048): departure board, ops sheet, departure fees, price adjustments ──


@router.get("/departure-board")
async def get_departure_board(
    _: CanRead,
    pool: Pool,
    start: Annotated[date | None, Query(alias="from")] = None,
    end: Annotated[date | None, Query(alias="to")] = None,
    country: Annotated[str | None, Query(max_length=100)] = None,
    source_id: Annotated[str | None, Query(max_length=128)] = None,
    status: Literal["scheduled", "guaranteed", "cancelled"] | None = None,
    at_risk: bool = False,
    limit: Annotated[int, Query(ge=1, le=departure_board.MAX_PAGE)] = 200,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return await departure_board.board(
            conn,
            start=start,
            end=end,
            country=country,
            source_id=source_id,
            status=status,
            at_risk=at_risk,
            limit=limit,
            offset=offset,
        )


@router.get("/departure-board/{departure_id}")
async def get_departure_detail(departure_id: Annotated[uuid.UUID, Path()], staff: CanRead, pool: Pool) -> dict:
    async with pool.acquire() as conn:
        return await departure_board.detail(conn, staff, str(departure_id))


class OpsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    meeting_point: str | None = Field(default=None, max_length=departure_ops.MAX_POINT)
    meeting_time: time | None = None
    ops_note: str | None = Field(default=None, max_length=departure_ops.MAX_NOTE)


@router.patch("/departures/{departure_id}/ops")
async def patch_departure_ops(
    body: OpsIn, departure_id: Annotated[uuid.UUID, Path()], staff: CanOpsWrite, pool: Pool
) -> dict[str, Any]:
    """Only the fields sent change; an empty text or null clears one."""
    async with pool.acquire() as conn, conn.transaction():
        return await departure_ops.update_ops(conn, staff, str(departure_id), body.model_dump(exclude_unset=True))


class StaffIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["guide", "tour_leader", "driver"]
    staff_user_id: str | None = Field(default=None, min_length=1, max_length=128)
    supplier_id: uuid.UUID | None = None


@router.post("/departures/{departure_id}/staff", status_code=201)
async def post_departure_staff(
    body: StaffIn, departure_id: Annotated[uuid.UUID, Path()], staff: CanOpsWrite, pool: Pool
) -> dict[str, Any]:
    data = body.model_dump()
    data["supplier_id"] = str(body.supplier_id) if body.supplier_id else None
    async with pool.acquire() as conn, conn.transaction():
        return await departure_ops.assign(conn, staff, str(departure_id), data)


@router.delete("/departure-staff/{assignment_id}")
async def delete_departure_staff(
    assignment_id: Annotated[uuid.UUID, Path()], staff: CanOpsWrite, pool: Pool
) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        return await departure_ops.unassign(conn, staff, str(assignment_id))


@router.get("/departure-fees")
async def get_departure_fees(
    staff: CanRead,
    pool: Pool,
    departure_id: uuid.UUID | None = None,
    partner_id: uuid.UUID | None = None,
    status: Literal["pending", "approved", "rejected"] | None = None,
    limit: Annotated[int, Query(ge=1, le=departure_fees.MAX_PAGE)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return await departure_fees.list_fees(
            conn,
            staff,
            departure_id=str(departure_id) if departure_id else None,
            partner_id=str(partner_id) if partner_id else None,
            status=status,
            limit=limit,
            offset=offset,
        )


class FeeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    partner_id: uuid.UUID
    reason: Literal["min_shortfall", "allotment_unreleased", "other"]
    seats: int = Field(ge=1, le=departure_fees.MAX_SEATS)
    price_per_seat: Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=2, allow_inf_nan=False)]
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    note: str | None = Field(default=None, max_length=departure_fees.MAX_NOTE)


@router.post("/departures/{departure_id}/fees", status_code=201)
async def post_departure_fee(
    body: FeeIn, departure_id: Annotated[uuid.UUID, Path()], staff: CanWrite, pool: Pool
) -> dict[str, Any]:
    """The maker step: a pending fee; another person with b2b_desk.approve approves or rejects it."""
    data = body.model_dump()
    data["partner_id"] = str(body.partner_id)
    async with pool.acquire() as conn, conn.transaction():
        return await departure_fees.create(conn, staff, str(departure_id), data)


@router.post("/departure-fees/{fee_id}/approve")
async def approve_departure_fee(fee_id: Annotated[uuid.UUID, Path()], staff: CanApprove, pool: Pool) -> dict:
    async with pool.acquire() as conn, conn.transaction():
        return await departure_fees.decide(conn, staff, str(fee_id), approve=True)


@router.post("/departure-fees/{fee_id}/reject")
async def reject_departure_fee(fee_id: Annotated[uuid.UUID, Path()], staff: CanApprove, pool: Pool) -> dict:
    async with pool.acquire() as conn, conn.transaction():
        return await departure_fees.decide(conn, staff, str(fee_id), approve=False)


class PriceAdjustmentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    adjust_pct: (
        Annotated[Decimal, Field(ge=Decimal("-0.5"), le=1, max_digits=5, decimal_places=4, allow_inf_nan=False)] | None
    ) = None
    amount: Annotated[Decimal, Field(max_digits=14, decimal_places=2, allow_inf_nan=False)] | None = None
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    reason: str = Field(min_length=1, max_length=price_adjustments.MAX_REASON)


@router.post("/departures/{departure_id}/price-adjustments", status_code=201)
async def post_price_adjustment(
    body: PriceAdjustmentIn, departure_id: Annotated[uuid.UUID, Path()], staff: CanPrice, pool: Pool
) -> dict[str, Any]:
    """The maker step: a pending adjustment (a fraction or an amount per traveller); another person approves it."""
    async with pool.acquire() as conn, conn.transaction():
        return await price_adjustments.create(conn, staff, str(departure_id), body.model_dump())


@router.post("/price-adjustments/{adjustment_id}/approve")
async def approve_price_adjustment(
    adjustment_id: Annotated[uuid.UUID, Path()], staff: CanApprovePrice, pool: Pool
) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        return await price_adjustments.approve(conn, staff, str(adjustment_id))


@router.post("/price-adjustments/{adjustment_id}/end")
async def end_price_adjustment(
    adjustment_id: Annotated[uuid.UUID, Path()], staff: CanPrice, pool: Pool
) -> dict[str, Any]:
    """A pending adjustment is rejected, one in force withdrawn. The maker ends its own pending one with pricing.write;
    any other end needs pricing.approve (AA-1155 T4.1, checked in ``price_adjustments.end``)."""
    async with pool.acquire() as conn, conn.transaction():
        return await price_adjustments.end(conn, staff, str(adjustment_id))
