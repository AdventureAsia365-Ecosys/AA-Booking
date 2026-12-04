"""The Booking B2B API ``/booking/b2b/v1`` for AA-Partner (contract booking.b2b.v1, root ADR 0005a; AA-972).

Machine routes only: an M2M access token of the ``aa-m2m`` pool with the route's scope and the agency's
``X-AA-Tenant-Id`` (``app.b2b.access``). No staff token is accepted here, and no M2M token is accepted on staff routes
(separate verifiers). Errors are the contract's ``Problem`` (``app.b2b.errors``). No personal data crosses this API.

AA-972 serves ``GET /products``, ``POST /quotes``, ``GET /fx-rates`` and ``GET /price-parity``; AA-973
``GET /departures``, ``POST /holds``, ``GET`` / ``DELETE /holds/{hold_id}`` and ``POST /holds/{hold_id}/confirm``
(``app.b2b.departures``, ``app.b2b.holds``); AA-974 the commercial rules: VND quotes, ``POST /holds/{hold_id}/extend``
(once), the 429 re-hold limit on ``POST /holds`` and ``POST /bookings/{booking_id}/cancel`` (+ ``?dry_run=true``,
``app.b2b.cancellation``); AA-975 the event feed ``GET /events`` (``app.b2b.events``, outbox bk-022). AA-1037 R4
extras (contract minor 1.3): the cancellation policy on every quote and hold answer (G1), the booking confirmation
``GET /bookings/{booking_id}/confirmation`` (JSON or a printable HTML file, no traveller names; G2), 409
``credit_hold_overdue`` on ``POST /holds`` while the agency's AA invoices are overdue past its terms (G4) and the
agency's terms ``GET /terms`` (payment terms, credit status, default cancellation policy, approved clauses; G6).
AA-1030 G3 (contract 1.4): the agency's own tariff ``GET /tariff`` lives in ``app.routers.b2b_tariff`` (AA-1188, 1.12).
AA-1037 (contract 1.5, root ADR 0019 d17): the agency's own AA invoices ``GET /invoices``, ``GET /invoices/{number}``
and its billing status ``GET /billing-status`` (``app.b2b.invoices``: scoped by the caller's partner, drafts never
shown, a field allow-list without staff notes, reasons, staff names, bank references or the bill-to snapshot).
AA-1075 (contract 1.7): the service vouchers ``GET /bookings/{booking_id}/vouchers`` (``app.b2b.vouchers``), the
partial cancellation ``POST /bookings/{booking_id}/lines/{line_ref}/reduce`` (``app.b2b.amendments``), the tour's terms
``GET /terms?source_id=`` and the events ``booking.created_by_aa``, ``booking.line_reduced``, ``booking.fee_changed``.
AA-1073 rest (contract 1.8): ``Departure.meeting_point`` / ``meeting_time``, the events ``departure.updated`` (the
meeting point or time changed) and ``departure.fee_charged`` (``Event.fee``: id, amount, currency).
AA-1359 (contract 1.18, bk-083): ``Hold.final_quote``, ``POST /holds/{hold_id}/final-quote/accept`` and ``/decline``
and the event ``hold.final_quote`` (``app.b2b.final_quote``).
AA-1189 D2 (contract 1.13, bk-079): the agency's assortment (``app.b2b.assortment``): ``GET /assortment`` answers its
rules; ``GET /products``, ``GET /tariff``, ``GET /price-parity`` and ``GET /departures`` leave out (or 404) a tour it is
not offered, and ``POST /quotes``, ``POST /holds`` and ``POST /holds/{hold_id}/confirm`` refuse such a ``tp:`` line with
409 ``not_offered``.

The response models mirror the contract with ``extra="forbid"``; the agency-facing price is ``b2b_price`` and nothing
named ``supplier_net`` (or any net, cost or margin) is ever in a response (``tests/unit/test_b2b_api.py``).
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Path, Query, Response
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.auth.m2m import SCOPE_BOOK, SCOPE_HOLD, SCOPE_QUOTE, SCOPE_READ
from app.b2b import (
    amendments,
    assortment,
    cancellation,
    confirmation,
    departures,
    events,
    final_quote,
    holds,
    quotes,
    reads,
    supplier_requests,
    terms,
    vouchers,
)
from app.b2b import invoices as agency_invoices
from app.b2b.access import B2BContext, require_scope
from app.b2b.components import ask_from_request
from app.b2b.errors import PREFIX, B2BError
from app.routers.b2b_includes import LineWarning
from app.routers.supplier_requests import SupplierRequestState, SupplierState

router = APIRouter(prefix=PREFIX, tags=["b2b"])

CanRead = Annotated[B2BContext, Depends(require_scope(SCOPE_READ))]
CanQuote = Annotated[B2BContext, Depends(require_scope(SCOPE_QUOTE))]
CanHold = Annotated[B2BContext, Depends(require_scope(SCOPE_HOLD))]
CanBook = Annotated[B2BContext, Depends(require_scope(SCOPE_BOOK))]
IdempotencyKey = Annotated[str, Header(alias="Idempotency-Key", min_length=8, max_length=200)]
HoldId = Annotated[str, Path(min_length=1, max_length=64)]
PriceHash = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
# proposal_version is an INTEGER column (bk-019 / bk-020): a larger value is a 422 Problem, not a 500 from asyncpg.
PROPOSAL_VERSION_MAX = 2_147_483_647

Currency = Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
Kind = Literal["trip_plan", "hotel_room", "transfer", "guide", "activity", "entrance", "meal"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ── Request models ───────────────────────────────────────────────────────────


class Pax(Strict):
    adult: int = Field(ge=1, le=60)
    child: int = Field(default=0, ge=0, le=60)
    infant: int = Field(default=0, ge=0, le=20)


class Room(Strict):
    room_type_id: str | None = Field(default=None, max_length=64)
    occupancy: Literal["single", "double", "twin", "triple", "family"]
    count: int = Field(default=1, ge=1, le=30)


class QuoteLineRequest(Strict):
    line_ref: str = Field(min_length=1, max_length=64)
    component_id: str = Field(min_length=1, max_length=64)
    departure_id: str | None = Field(default=None, max_length=64)
    service_date: date
    nights: int | None = Field(default=None, ge=1, le=60)
    pax: Pax
    rooms: list[Room] = Field(default_factory=list, max_length=30)
    # 1.10 (AA-1153): the board of every hotel night, the children's ages (app.b2b.components.ask_from_request)
    meal_plan: Literal["RO", "BB", "HB", "FB", "AI"] | None = None
    child_ages: list[Annotated[int, Field(ge=0, le=17)]] | None = Field(default=None, max_length=60)

    @model_validator(mode="after")
    def _ages_match_children(self) -> QuoteLineRequest:
        if self.child_ages is not None and len(self.child_ages) != self.pax.child:
            raise ValueError("child_ages names one age per child (pax.child)")
        return self


class QuoteRequest(Strict):
    proposal_ref: str = Field(min_length=1, max_length=64)
    proposal_version: int = Field(ge=1, le=PROPOSAL_VERSION_MAX)
    currency: Currency
    lines: list[QuoteLineRequest] = Field(min_length=1, max_length=200)
    request_suppliers: bool = False  # 1.15 (AA-1357): the CRM's AA line request asks the suppliers first


class HoldRequest(Strict):
    quote_id: str = Field(min_length=1, max_length=64)
    price_hash: PriceHash
    proposal_ref: str = Field(min_length=1, max_length=64)
    proposal_version: int = Field(ge=1, le=PROPOSAL_VERSION_MAX)


class ExtendRequest(Strict):
    reason: Literal["payment_claimed", "client_recheck"]


class CancelRequest(Strict):
    reason_code: Literal["client_cancelled", "agency_cancelled", "departure_cancelled", "other"]


class ConfirmRequest(Strict):
    price_hash: PriceHash
    deposit_ref: str | None = Field(default=None, min_length=1, max_length=64)


class AcceptFinalRequest(Strict):
    """1.18 (AA-1359): the final quote's hash, as the hold answer's ``final_quote.price_hash`` gave it."""

    price_hash: PriceHash


# ── Response models (contract booking.b2b.v1 components.schemas) ─────────────


class Money(Strict):
    amount: str = Field(pattern=r"^-?\d+(\.\d{1,2})?$")
    currency: Currency


class TourKey(Strict):
    source_system: Literal["cis"]
    source_id: str = Field(min_length=1, max_length=128)


class Component(Strict):
    component_id: str = Field(min_length=1, max_length=64)
    kind: Kind
    day_no: int | None = Field(default=None, ge=0)
    destination_id: str | None = Field(default=None, max_length=64)


class AgeBands(Strict):
    """1.7 (AA-1075, bk-15): the oldest age (in whole years on the departure date) at the child and infant prices."""

    child_age_max: int = Field(ge=2, le=17)
    infant_age_max: int = Field(ge=0, le=4)


class Product(Strict):
    tour: TourKey
    trip_plan_id: str = Field(max_length=64)
    sellable: bool
    has_fixed_departures: bool
    components: list[Component]
    updated_at: datetime
    # AA-986 L5 (root ADR 0015): a delta lists a product whose tour was retired once, withdrawn (no components).
    withdrawn: bool = False
    withdrawn_reason: str | None = Field(default=None, max_length=64)
    # 1.7 (AA-1075): how AA splits travellers by age for this plan (null on a withdrawn row).
    age_bands: AgeBands | None = None


class AssortmentCountry(Strict):
    country_code: str = Field(pattern=r"^[A-Z]{2}$")
    effect: Literal["allow", "deny"]


class AssortmentTour(Strict):
    source_system: Literal["cis"]
    source_id: str = Field(min_length=1, max_length=128)
    effect: Literal["allow", "deny"]


class Assortment(Strict):
    """1.13 (AA-1189 D2). The calling agency's assortment: which AA tours it sees and sells. A tour rule beats a
    country rule, a country rule beats the mode (``all``: every tour not denied; ``allow_list``: only allowed countries
    and tours)."""

    mode: Literal["all", "allow_list"]
    restricted: bool
    countries: list[AssortmentCountry]
    tours: list[AssortmentTour]


class ProductPage(Strict):
    items: list[Product]
    next_cursor: str | None = Field(default=None, max_length=200)


class FxLock(Strict):
    base_currency: Literal["USD"]
    quote_currency: Currency
    rate_per_usd: str = Field(pattern=r"^\d+(\.\d{1,8})?$")
    rate_date: date
    source: str = Field(max_length=64)


class QuoteLine(Strict):
    line_ref: str = Field(max_length=64)
    b2b_price: Money
    unit: Literal["per_person", "per_group", "per_room_night", "per_line"]
    availability: Literal["available", "on_request", "sold_out"]
    departure_id: str | None = Field(default=None, max_length=64)
    price_version_id: str | None = Field(default=None, max_length=64)  # 1.9: the hand price version (AA-1189 D3)
    provisional: bool = False  # 1.9: priced from a provisional version, always on request
    supplier_request: SupplierRequestState | None = None  # 1.15 (AA-1357): null = no supplier asked
    warnings: list[LineWarning] = Field(default_factory=list, max_length=60)  # 1.16 (AA-1369): double_dinner


Pct = Annotated[str, Field(pattern=r"^\d+(\.\d{1,2})?$")]


class PolicyTier(Strict):
    min_days: int = Field(ge=0, le=730)
    fee_pct: Pct


class CancellationPolicy(Strict):
    """1.3 (AA-1037 G1): the fee schedule of a cancel. ``in_force_today`` = what a confirm today would lock;
    ``locked`` = locked on the confirmed booking (its cancel charges by it). Tiers by ``min_days`` descending."""

    policy_id: str = Field(max_length=64)
    basis: Literal["in_force_today", "locked"]
    tiers: list[PolicyTier] = Field(min_length=1, max_length=20)


class Quote(Strict):
    quote_id: str = Field(max_length=64)
    currency: Currency
    fx: FxLock
    valid_until: datetime
    price_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    lines: list[QuoteLine]
    total_b2b_price: Money
    # 1.3 (AA-1037 G1): the policy a confirm today would lock; null when no approved policy is in force.
    cancellation_policy: CancellationPolicy | None = None


class FxRate(Strict):
    currency: Currency
    rate_per_usd: str = Field(pattern=r"^\d+(\.\d{1,8})?$")
    as_of: date
    source: str = Field(max_length=64)


class FxRates(Strict):
    date: date
    base_currency: Literal["USD"]
    rates: list[FxRate]


class DepartureAllotment(Strict):
    seats: int = Field(ge=0)
    used: int = Field(ge=0)
    available: int = Field(ge=0)
    release_date: date


class Departure(Strict):
    departure_id: str = Field(max_length=64)
    tour: TourKey
    start_date: date
    capacity: int = Field(ge=0)
    held: int = Field(ge=0)
    sold: int = Field(ge=0)
    available: int = Field(ge=0)
    status: Literal["scheduled", "guaranteed", "cancelled"]
    auto_confirm: bool
    # 1.6 (AA-1073): the minimum to operate (0 = none), the seats still to sell before it is met (null without a
    # minimum), the last day the departure sells, and the caller's own allotment (null without one). ``available``
    # already counts the caller's own unused allotment and leaves out the other agencies'.
    min_to_operate: int | None = Field(default=None, ge=0)
    seats_to_guarantee: int | None = Field(default=None, ge=0)
    last_sale_date: date | None = None
    allotment: DepartureAllotment | None = None
    # 1.8 (AA-1073 rest, bk-048): where and when the group meets (local time on the start date); a change emits
    # departure.updated. Never a traveller's address; no guide or staff name.
    meeting_point: str | None = Field(default=None, max_length=300)
    meeting_time: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")


class DeparturePage(Strict):
    items: list[Departure]


class HoldLine(Strict):
    line_ref: str = Field(max_length=64)
    line_status: Literal["available", "on_request"]
    # 1.2 (AA-952): the line's price in the held quote (the CRM's AA line net).
    b2b_price: Money | None = None


FinalStatus = Literal["applied", "awaiting_acceptance", "accepted", "declined"]


class FinalQuoteLine(Strict):
    line_ref: str = Field(max_length=64)
    b2b_price: Money


class FinalQuote(Strict):
    """1.18 (AA-1359, PR-33 R3): the hold's quote priced again from its suppliers' confirmed nets (same margin)."""

    status: FinalStatus
    direction: Literal["lower", "higher"]
    provisional_quote_id: str = Field(max_length=64)
    quote_id: str = Field(max_length=64)
    price_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    provisional_total: Money
    total_b2b_price: Money
    lines: list[FinalQuoteLine]
    decided_at: datetime | None = None


class Hold(Strict):
    hold_id: str = Field(max_length=64)
    quote_id: str = Field(max_length=64)
    status: Literal["active", "confirmed", "expired", "released"]
    expires_at: datetime
    extended_count: int = Field(ge=0, le=1)
    lines: list[HoldLine]
    # 1.2 (AA-952): the held quote's hash (presented by the confirm), currency and FX lock.
    price_hash: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    currency: Currency | None = None
    fx: FxLock | None = None
    # 1.3 (AA-1037 G1): locked on a confirmed hold, else the one in force today.
    cancellation_policy: CancellationPolicy | None = None
    # 1.18 (AA-1359): the final quote from the suppliers' confirmed nets; null when the hold was never priced again.
    final_quote: FinalQuote | None = None


class BookingLine(Strict):
    line_ref: str = Field(max_length=64)
    status: Literal["confirmed", "on_request", "declined", "cancelled"]


class Booking(Strict):
    booking_id: str = Field(max_length=64)
    hold_id: str = Field(max_length=64)
    trip_case_code: str = Field(max_length=32)
    lines: list[BookingLine]


class FeeBasis(Strict):
    policy_id: str = Field(max_length=64)
    days_before_departure: int
    fee_pct: str = Field(pattern=r"^\d+(\.\d{1,2})?$")


class CancellationResult(Strict):
    booking_id: str = Field(max_length=64)
    dry_run: bool
    fee: Money
    refundable_b2b_amount: Money
    fee_basis: FeeBasis
    cancelled_at: datetime | None


EventType = Literal[
    "hold.expired",
    "hold.extended",
    "line.confirmed",
    "line.declined",
    "booking.cancelled",
    "departure.guaranteed",
    "departure.cancelled",
    "departure.incident",
    "departure.incident_cleared",
    "departure.time_change",
    "line.supplier_status",  # 1.15 (AA-1357): the supplier state of a quoted line changed
    "hold.final_quote",  # 1.18 (AA-1359): the hold's final quote (quote_id) was made or decided (final_status)
    # 1.6 (AA-1073): the decision date came with the minimum not met; the caller's allotment went back to sale.
    "departure.at_risk",
    "allotment.released",
    # 1.7 (AA-1075): AA staff entered a booking for the caller (import it: booking_id, hold_id); fewer travellers on
    # one line (line_ref); the cancellation fee was lowered (re-read the cancel result or the confirmation).
    "booking.created_by_aa",
    "booking.line_reduced",
    "booking.fee_changed",
    # 1.8 (AA-1073 rest): the meeting point or time changed (re-read GET /departures); AA charged the caller a
    # departure fee (``fee``: id, amount, currency; billed on the next settlement invoice).
    "departure.updated",
    "departure.fee_charged",
]
IncidentCode = Literal["weather", "road", "health", "political", "supplier", "other"]
DeclineCode = Literal["sold_out", "supplier_unavailable", "minimum_not_met", "other"]


class DepartureFeeCharge(Strict):
    """1.8 (AA-1073 rest). A departure fee AA charged the calling agency (minimum shortfall, unreleased allotment)."""

    fee_id: str = Field(max_length=64)
    amount: str = Field(pattern=r"^-?\d+(\.\d{1,2})?$")
    currency: str = Field(pattern=r"^[A-Z]{3}$")


class Event(Strict):
    event_id: str = Field(max_length=64)
    cursor: str = Field(max_length=200)
    type: EventType
    occurred_at: datetime
    hold_id: str | None = Field(default=None, max_length=64)
    booking_id: str | None = Field(default=None, max_length=64)
    line_ref: str | None = Field(default=None, max_length=64)
    departure_id: str | None = Field(default=None, max_length=64)
    incident_code: IncidentCode | None = None
    decline_code: DeclineCode | None = None
    new_start_time: datetime | None = None
    # 1.8 (AA-1073 rest): the fee of departure.fee_charged; null on every other event.
    fee: DepartureFeeCharge | None = None
    supplier_state: SupplierState | None = None
    supplier_due_at: datetime | None = None  # 1.15 (AA-1357): line.supplier_status (state; due time while waiting)
    quote_id: str | None = Field(default=None, max_length=64)  # 1.15: line.supplier_status, the quote of the state
    final_status: FinalStatus | None = None  # 1.18 (AA-1359): hold.final_quote (quote_id = the final quote)


class EventPage(Strict):
    items: list[Event]
    next_cursor: str = Field(max_length=200)


class Travellers(Strict):
    adult: int = Field(ge=0)
    child: int = Field(ge=0)
    infant: int = Field(ge=0)


class ConfirmationRoom(Strict):
    occupancy: Literal["single", "double", "twin", "triple", "family"]
    count: int = Field(ge=1)


class ConfirmationLine(Strict):
    line_ref: str = Field(max_length=64)
    title: str = Field(max_length=500)
    kind: Kind
    service_date: date
    nights: int | None = Field(default=None, ge=1)
    pax: Travellers
    rooms: list[ConfirmationRoom]
    status: Literal["confirmed", "on_request", "declined", "cancelled"]
    supplier_confirmations: list[str]


class BookingConfirmation(Strict):
    """1.3 (AA-1037 G2): the booking confirmation of a "Book with AA" booking. No traveller names, no prices."""

    booking_id: str = Field(max_length=64)
    trip_case_code: str = Field(max_length=32)
    hold_id: str = Field(max_length=64)
    proposal_ref: str = Field(max_length=64)
    proposal_version: int = Field(ge=1)
    status: Literal["confirmed", "cancelled"]
    issuer: str | None = Field(default=None, max_length=300)
    issued_at: datetime
    confirmed_at: datetime | None
    cancelled_at: datetime | None
    start_date: date | None
    end_date: date | None
    travellers: Travellers
    lines: list[ConfirmationLine]
    cancellation_policy: CancellationPolicy | None


class PaymentTerms(Strict):
    deposit_pct: Pct
    balance_days_before_departure: int = Field(ge=0)
    settlement_due_days: int = Field(ge=0)
    # 1.7 (AA-1075): which row the deposit % and balance days come from: the agency's terms for this tour, the tour's
    # terms, the agency's terms or AA's default (asked with ?source_id).
    scope: Literal["agency_tour", "tour", "agency", "default"] | None = None


class ReduceRequest(Strict):
    adult: int = Field(default=0, ge=0, le=60)
    child: int = Field(default=0, ge=0, le=60)
    infant: int = Field(default=0, ge=0, le=20)
    reason_code: Literal["client_cancelled", "agency_cancelled", "other"]


class LineReduction(Strict):
    """1.7 (AA-1075): a partial cancellation: fewer travellers on one line, its fee and refundable part."""

    booking_id: str = Field(max_length=64)
    line_ref: str = Field(max_length=64)
    dry_run: bool
    removed: Travellers
    seats_after: int = Field(ge=1)
    removed_b2b_amount: Money
    fee: Money
    refundable_b2b_amount: Money
    fee_basis: FeeBasis
    reduced_at: datetime | None


class OpsContact(Strict):
    # AA's 24-hour operations desk (a company line); no contact field crosses the API (contract field policy).
    label: str = Field(max_length=200)


class VoucherSupplier(Strict):
    name: str = Field(max_length=200)


class Voucher(Strict):
    voucher_no: str = Field(max_length=32)
    line_ref: str | None = Field(default=None, max_length=64)
    service: str = Field(max_length=500)
    service_date: date | None
    service_time: str | None = Field(default=None, max_length=5)
    pickup_point: str | None = Field(default=None, max_length=200)
    dropoff_point: str | None = Field(default=None, max_length=200)
    supplier: VoucherSupplier
    confirmation_ref: str | None = Field(default=None, max_length=100)
    travellers: Travellers
    note: str | None = Field(default=None, max_length=500)


class BookingVouchers(Strict):
    """1.7 (AA-1075): one service voucher per confirmed supplier booking. No traveller names, no prices."""

    booking_id: str = Field(max_length=64)
    trip_case_code: str = Field(max_length=32)
    proposal_ref: str = Field(max_length=64)
    status: Literal["confirmed", "cancelled"]
    issued_at: datetime
    start_date: date | None
    end_date: date | None
    ops_contact: OpsContact | None
    vouchers: list[Voucher]


class CreditStatus(Strict):
    status: Literal["ok", "warn", "past_due"]
    holds_paused: bool
    overdue_invoices: int = Field(ge=0)
    oldest_overdue_days: int = Field(ge=0)
    overdue_amount: list[Money]
    warn_after_days: int | None = None
    suspend_after_days: int | None = None


class TermsClause(Strict):
    code: str = Field(max_length=40)
    title: str = Field(max_length=120)
    body: str = Field(max_length=4000)
    free_cancel_days: int | None = Field(default=None, ge=0)
    version: int = Field(ge=1)
    approved_at: datetime


class QuoteRules(Strict):
    """1.12 (AA-1188): the pricing policy values in force that shape every quote (staff edit them on Pricing >
    Policy): how long a quote holds its price and AA's default age bands (a tour may have its own:
    ``Product.age_bands``). 1.14 (AA-1356, PR-33 R1: AA tours are private, FIT): ``group_on_request_min_pax`` is
    always null (no party size is quoted on request); kept, nullable, for 1.12 readers."""

    quote_validity_days: int = Field(ge=1)
    group_on_request_min_pax: int | None = Field(ge=1)
    age_bands: AgeBands


class PartnerTerms(Strict):
    """1.3 (AA-1037 G6): the agency's terms with AA as data: payment terms, credit status, the default cancellation
    policy in force and the approved clauses (a draft clause is never shown)."""

    as_of: date
    payment: PaymentTerms | None
    credit: CreditStatus
    cancellation_policy: CancellationPolicy | None
    clauses: list[TermsClause]
    # 1.12 (AA-1188): null when a policy value has no approved version in force (the rest of the terms still answer).
    quote_rules: QuoteRules | None = None


class PriceParity(Strict):
    tour: TourKey
    currency: Currency
    from_price: Money | None
    basis: Literal["per_person_2pax_low_season"]


Amount = Annotated[str, Field(pattern=r"^-?\d+\.\d{2}$")]
InvoiceKind = Literal["saas", "settlement"]
InvoiceStatus = Literal["issued", "paid", "void"]
InvoiceNumber = Annotated[str, Field(pattern=r"^AA[ST]-\d{4}-\d{6}$")]


class AgencyInvoiceSummary(Strict):
    """1.5 (AA-1037). One AA invoice of the calling agency (issued, paid or void; a draft is never shown). Amounts in
    the invoice currency; ``period_end`` is the last day the invoice covers."""

    number: InvoiceNumber
    invoice_kind: InvoiceKind
    status: InvoiceStatus
    period_start: date
    period_end: date
    currency: Currency
    subtotal: Amount
    tax_amount: Amount
    total: Amount
    paid: Amount
    balance: Amount
    issued_on: date
    due_date: date
    overdue_days: int = Field(ge=0)
    e_invoice_no: str | None = Field(default=None, max_length=64)


class AgencyInvoicePage(Strict):
    items: list[AgencyInvoiceSummary]
    total: int = Field(ge=0)
    limit: int = Field(ge=1)
    offset: int = Field(ge=0)


class InvoiceIssuer(Strict):
    """The AA entity that issued the invoice, as snapshotted at issue, with how to pay it."""

    code: str | None = Field(default=None, max_length=32)
    legal_entity: str | None = Field(default=None, max_length=300)
    tax_code: str | None = Field(default=None, max_length=64)
    registered_office: str | None = Field(default=None, max_length=1000)
    country_iso2: str | None = Field(default=None, max_length=2)
    invoice_inbox: str | None = Field(default=None, max_length=254)
    payment_instructions: str | None = Field(default=None, max_length=2000)
    tax_line: str | None = Field(default=None, max_length=120)


class AgencyInvoiceLine(Strict):
    line_no: int = Field(ge=1)
    line_role: Literal["subscription", "extra_seats", "deposit", "balance", "full", "cancellation_fee", "adjustment"]
    description: str = Field(max_length=300)
    quantity: Amount
    unit_price: Amount
    amount: Amount
    hold_id: str | None = Field(default=None, max_length=64)
    booking_id: str | None = Field(default=None, max_length=64)
    voided: bool


class AgencyInvoicePayment(Strict):
    received_on: date
    amount: Amount
    currency: Currency


class AgencyInvoice(AgencyInvoiceSummary):
    """1.5 (AA-1037). The invoice with its lines, the approved payments and the issuer (how to pay)."""

    tax_rate: str = Field(pattern=r"^\d+\.\d{4}$")
    footer_wording: str | None = Field(default=None, max_length=1000)
    issuer: InvoiceIssuer | None
    lines: list[AgencyInvoiceLine]
    payments: list[AgencyInvoicePayment]


class BillingStatus(CreditStatus):
    """1.5 (AA-1037). The agency's credit status (as ``PartnerTerms.credit``) and the last day its software fee is
    paid for."""

    paid_through: date | None = None


# ── Routes ───────────────────────────────────────────────────────────────────


@router.get("/products", response_model=ProductPage)
async def list_products(
    ctx: CanRead,
    updated_since: datetime | None = None,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
) -> dict:
    return await reads.list_products(ctx.pool, cursor=cursor, updated_since=updated_since, partner_id=ctx.partner_id)


@router.get("/assortment", response_model=Assortment)
async def get_assortment(ctx: CanRead) -> dict:
    """1.13 (AA-1189 D2): the calling agency's assortment rules in force (no rule: mode ``all``, not restricted)."""
    async with ctx.pool.acquire() as conn:
        return (await assortment.for_partner(conn, ctx.partner_id)).rules()


@router.post("/quotes", response_model=Quote, status_code=201)
async def create_quote(body: QuoteRequest, ctx: CanQuote) -> dict:
    # AA-1189 D2: a tp: line outside the agency's assortment is 409 not_offered before anything is priced (the staff
    # desk prices through quotes.quote_in itself: AA's own sale on the agency's behalf is not refused).
    # AA-1356 (PR-33 R1): a line naming a fixed departure is 422 invalid while departures are not offered to agencies.
    async with ctx.pool.acquire() as conn:
        await assortment.require_offered(conn, ctx.partner_id, [(x.line_ref, x.component_id) for x in body.lines])
        named = [(x.line_ref, x.departure_id) for x in body.lines]
        await departures.require_offered(conn, named, datetime.now(UTC).date())
        await supplier_requests.require_timings(conn) if body.request_suppliers else None
    lines = [
        quotes.AskLine(
            ask=ask_from_request(line),
            rooms=[r.model_dump() for r in line.rooms],
            departure_id=line.departure_id,
        )
        for line in body.lines
    ]
    quote = await quotes.create_quote(
        ctx.pool, partner_id=ctx.partner_id, client_id=ctx.caller.client_id, proposal_ref=body.proposal_ref,
        proposal_version=body.proposal_version, currency=body.currency, lines=lines,
    )  # fmt: skip
    return await supplier_requests.attach_to_quote(ctx, body.proposal_ref, quote) if body.request_suppliers else quote


@router.get("/fx-rates", response_model=FxRates)
async def get_fx_rates(ctx: CanRead, on: Annotated[date, Query(alias="date")]) -> dict:
    return await reads.fx_rates(ctx.pool, on)


@router.get("/price-parity", response_model=PriceParity)
async def get_price_parity(
    ctx: CanRead,
    source_system: Literal["cis"],
    source_id: Annotated[str, Query(min_length=1, max_length=128)],
    currency: Annotated[str, Query(pattern=r"^[A-Z]{3}$")],
) -> dict:
    return await reads.price_parity(
        ctx.pool, source_id=source_id, currency=currency, on=datetime.now(UTC).date(), partner_id=ctx.partner_id
    )


def _caller(ctx: B2BContext) -> holds.Caller:
    return holds.Caller(
        partner_id=ctx.partner_id, tenant_id=str(ctx.partner["tenant_id"]), client_id=ctx.caller.client_id
    )


@router.get("/events", response_model=EventPage)
async def list_events(
    ctx: CanRead,
    after: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=events.MAX_LIMIT)] = events.DEFAULT_LIMIT,
) -> dict:
    return await events.list_events(ctx.pool, partner_id=ctx.partner_id, after=after, limit=limit)


@router.get("/departures", response_model=DeparturePage)
async def list_departures(
    ctx: CanRead,
    source_system: Literal["cis"],
    source_id: Annotated[str, Query(min_length=1, max_length=128)],
    start: Annotated[date | None, Query(alias="from")] = None,
    end: Annotated[date | None, Query(alias="to")] = None,
) -> dict:
    return await departures.list_for_tour(
        ctx.pool,
        source_system=source_system,
        source_id=source_id,
        start=start,
        end=end,
        today=datetime.now(UTC).date(),
        partner_id=ctx.partner_id,
    )


@router.post("/holds", response_model=Hold, status_code=201)
async def create_hold(body: HoldRequest, ctx: CanHold, idempotency_key: IdempotencyKey) -> dict:
    return await holds.create_hold(
        ctx.pool,
        _caller(ctx),
        quote_id=body.quote_id,
        price_hash=body.price_hash,
        proposal_ref=body.proposal_ref,
        proposal_version=body.proposal_version,
        idempotency_key=idempotency_key,
    )


@router.get("/holds/{hold_id}", response_model=Hold)
async def get_hold(hold_id: HoldId, ctx: CanRead) -> dict:
    return await holds.get_hold(ctx.pool, _caller(ctx), hold_id)


@router.delete("/holds/{hold_id}", status_code=204)
async def release_hold(hold_id: HoldId, ctx: CanHold) -> Response:
    await holds.release_hold(ctx.pool, _caller(ctx), hold_id)
    return Response(status_code=204)


@router.post("/holds/{hold_id}/confirm", response_model=Booking, status_code=201)
async def confirm_hold(hold_id: HoldId, body: ConfirmRequest, ctx: CanBook, idempotency_key: IdempotencyKey) -> dict:
    return await holds.confirm_hold(
        ctx.pool,
        _caller(ctx),
        hold_id,
        price_hash=body.price_hash,
        deposit_ref=body.deposit_ref,
        idempotency_key=idempotency_key,
    )


@router.post("/holds/{hold_id}/final-quote/accept", response_model=Hold)
async def accept_final_quote(hold_id: HoldId, body: AcceptFinalRequest, ctx: CanHold) -> dict:
    """1.18 (AA-1359): the agency accepts AA's higher final price; the hold then books at it."""
    caller = _caller(ctx)
    accepted = await final_quote.accept(ctx.pool, caller, hold_id, price_hash=body.price_hash)
    return await holds.get_hold(ctx.pool, caller, accepted)


@router.post("/holds/{hold_id}/final-quote/decline", response_model=Hold)
async def decline_final_quote(hold_id: HoldId, ctx: CanHold) -> dict:
    """1.18 (AA-1359): the agency declines AA's higher final price; the hold is released at no charge."""
    caller = _caller(ctx)
    declined = await final_quote.decline(ctx.pool, caller, hold_id)
    return await holds.get_hold(ctx.pool, caller, declined)


@router.post("/holds/{hold_id}/extend", response_model=Hold)
async def extend_hold(hold_id: HoldId, body: ExtendRequest, ctx: CanHold, idempotency_key: IdempotencyKey) -> dict:
    return await holds.extend_hold(ctx.pool, _caller(ctx), hold_id, reason=body.reason, idempotency_key=idempotency_key)


@router.post("/bookings/{booking_id}/cancel", response_model=CancellationResult)
async def cancel_booking(
    booking_id: Annotated[str, Path(min_length=1, max_length=64)],
    body: CancelRequest,
    ctx: CanBook,
    idempotency_key: IdempotencyKey,
    dry_run: bool = False,
) -> dict:
    return await cancellation.cancel_booking(
        ctx.pool,
        partner_id=ctx.partner_id,
        client_id=ctx.caller.client_id,
        booking_id=booking_id,
        reason_code=body.reason_code,
        dry_run=dry_run,
        idempotency_key=idempotency_key,
    )


@router.get(
    "/bookings/{booking_id}/confirmation",
    response_model=BookingConfirmation,
    responses={200: {"content": {"text/html": {"schema": {"type": "string"}}}}},
)
async def get_booking_confirmation(
    booking_id: Annotated[str, Path(min_length=1, max_length=64)],
    ctx: CanRead,
    format: Literal["json", "html"] = "json",
) -> dict | HTMLResponse:
    async with ctx.pool.acquire() as conn:
        doc = await confirmation.load(conn, booking_id, partner_id=ctx.partner_id, now=datetime.now(UTC))
    if doc is None:
        raise B2BError("not_found", "booking not found")
    if format == "html":
        return confirmation.html_response(doc)
    return confirmation.public(doc)


@router.get(
    "/bookings/{booking_id}/vouchers",
    response_model=BookingVouchers,
    responses={200: {"content": {"text/html": {"schema": {"type": "string"}}}}},
)
async def get_booking_vouchers(
    booking_id: Annotated[str, Path(min_length=1, max_length=64)],
    ctx: CanRead,
    format: Literal["json", "html"] = "json",
) -> dict | HTMLResponse:
    """1.7 (AA-1075): the service vouchers of the caller's own booking (no traveller names, no prices)."""
    async with ctx.pool.acquire() as conn:
        doc = await vouchers.load(conn, booking_id, partner_id=ctx.partner_id, now=datetime.now(UTC))
    if doc is None:
        raise B2BError("not_found", "booking not found")
    if format == "html":
        return vouchers.html_response(doc)
    return vouchers.public(doc)


@router.post("/bookings/{booking_id}/lines/{line_ref}/reduce", response_model=LineReduction)
async def reduce_booking_line(
    booking_id: Annotated[str, Path(min_length=1, max_length=64)],
    line_ref: Annotated[str, Path(min_length=1, max_length=64)],
    body: ReduceRequest,
    ctx: CanBook,
    idempotency_key: IdempotencyKey,
    dry_run: bool = False,
) -> dict:
    """1.7 (AA-1075): a partial cancellation (fewer travellers on one per-person line; ``?dry_run=true`` previews)."""
    async with ctx.pool.acquire() as conn, conn.transaction():
        return await amendments.reduce_line(
            conn,
            partner_id=ctx.partner_id,
            booking_id=booking_id,
            line_ref=line_ref,
            adults=body.adult,
            children=body.child,
            infants=body.infant,
            reason_code=body.reason_code,
            dry_run=dry_run,
            idempotency_key=idempotency_key,
            now=datetime.now(UTC),
        )


@router.get("/terms", response_model=PartnerTerms)
async def get_partner_terms(
    ctx: CanRead,
    source_id: Annotated[str | None, Query(min_length=1, max_length=128)] = None,
) -> dict:
    """1.7 (AA-1075): ``?source_id=`` (a CIS tour id) answers the payment terms of that tour."""
    async with ctx.pool.acquire() as conn:
        return await terms.partner_terms(
            conn, tenant_id=str(ctx.partner["tenant_id"]), today=datetime.now(UTC).date(), source_id=source_id
        )


NO_STORE = {"Cache-Control": "no-store"}


@router.get("/invoices", response_model=AgencyInvoicePage)
async def list_agency_invoices(
    ctx: CanRead,
    response: Response,
    kind: InvoiceKind | None = None,
    status: InvoiceStatus | None = None,
    limit: Annotated[int, Query(ge=1, le=agency_invoices.MAX_LIMIT)] = agency_invoices.DEFAULT_LIMIT,
    offset: Annotated[int, Query(ge=0, le=agency_invoices.MAX_OFFSET)] = 0,
) -> dict:
    """1.5 (AA-1037): the calling agency's own AA invoices, newest first (``app.b2b.invoices``)."""
    response.headers.update(NO_STORE)
    async with ctx.pool.acquire() as conn:
        return await agency_invoices.list_for_agency(
            conn, tenant_id=str(ctx.partner["tenant_id"]), kind=kind, status=status, limit=limit, offset=offset
        )


@router.get("/invoices/{number}", response_model=AgencyInvoice)
async def get_agency_invoice(
    # No pattern here: anything that is not one of the agency's invoice numbers is the same 404 invoice_not_found.
    number: Annotated[str, Path(min_length=1, max_length=64)],
    ctx: CanRead,
    response: Response,
) -> dict:
    response.headers.update(NO_STORE)
    async with ctx.pool.acquire() as conn:
        return await agency_invoices.get_for_agency(conn, number, tenant_id=str(ctx.partner["tenant_id"]))


@router.get("/billing-status", response_model=BillingStatus)
async def get_billing_status(ctx: CanRead, response: Response) -> dict:
    """1.5 (AA-1037): the agency's billing status (``booking.v_tenant_billing_status``)."""
    response.headers.update(NO_STORE)
    async with ctx.pool.acquire() as conn:
        return await agency_invoices.billing_status(conn, tenant_id=str(ctx.partner["tenant_id"]))
