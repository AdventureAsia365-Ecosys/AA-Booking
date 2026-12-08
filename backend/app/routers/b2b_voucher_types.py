"""The service voucher models of ``booking.b2b.v1`` (1.7, AA-1075; 1.22, AA-1355): split out of
:mod:`app.routers.b2b` (file size limit). Built by :mod:`app.b2b.vouchers`."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import Field

from app.routers.b2b_types import Strict, Travellers


class OpsContact(Strict):
    # AA's 24-hour operations desk (a company line); no contact field crosses the API (contract field policy).
    label: str = Field(max_length=200)


class VoucherPlace(Strict):
    """1.22 (AA-1355, ADR 0024 decision 13): the place of service a hotel night names (never the DMC)."""

    name: str = Field(max_length=200)
    address: str | None = Field(default=None, max_length=300)


class VoucherRelease(Strict):
    """1.22 (AA-1355, ADR 0024 decision 13): whether the agency gets the vouchers yet, and what they wait for."""

    status: Literal["issued", "waiting"]
    waiting_for: list[Literal["cancelled", "payment", "suppliers", "date"]]
    from_date: date | None = Field(description="The first service day less days_before; null without a service day")
    days_before: int = Field(ge=0, description="Pricing > Policy b2b_voucher_release_days_before")


class Voucher(Strict):
    voucher_no: str = Field(max_length=32)
    line_ref: str | None = Field(default=None, max_length=64)
    service: str = Field(max_length=500)
    service_date: date | None
    service_time: str | None = Field(default=None, max_length=5)
    pickup_point: str | None = Field(default=None, max_length=200)
    dropoff_point: str | None = Field(default=None, max_length=200)
    place: VoucherPlace | None = None
    confirmation_ref: str | None = Field(
        default=None, max_length=100, description="1.22: the venue's confirmation number, else the supplier's ref"
    )
    travellers: Travellers
    note: str | None = Field(default=None, max_length=500)


class BookingVouchers(Strict):
    """1.7 (AA-1075): one service voucher per confirmed supplier booking. No traveller names, no prices. 1.22
    (AA-1355): only once ``release.status`` is ``issued``; the place of service only, never the supplier."""

    booking_id: str = Field(max_length=64)
    trip_case_code: str = Field(max_length=32)
    proposal_ref: str = Field(max_length=64)
    status: Literal["confirmed", "cancelled"]
    issued_at: datetime
    start_date: date | None
    end_date: date | None
    ops_contact: OpsContact | None
    release: VoucherRelease
    vouchers: list[Voucher]
