"""Agency billing for staff (AA-1037 R4 slice 1, root ADR 0019 d9; ``app.agency_billing``).

Read ``agency_billing.read``, write ``agency_billing.write``, approve / reject a payment ``agency_payment.approve``
(never the recorder: 403 ``maker_checker``), configuration ``billing_config.write``: admin and finance (the finance role
of bk-038). Not in preview sessions; the E2E session stays read-only (global rule in ``app.auth.staff``).

- ``GET /agency-invoices`` (``kind``, ``status`` draft|issued|paid|void|overdue|waiting|all, ``tenant_id``, ``q``;
  AA-1321: the answer's ``counts`` holds the total of every status for the same kind, agency and search) ·
  ``GET /agency-invoices/summary`` · ``GET /agency-invoices/{ref}`` (id or number)
- ``PATCH /agency-invoices/{ref}`` (``staff_note``; ``e_invoice_no`` once on an issued invoice) · ``DELETE`` (a draft)
- ``POST /agency-invoices/{ref}/lines`` (an adjustment on a draft) · ``DELETE /agency-invoices/{ref}/lines/{n}``
- ``POST /agency-invoices/{ref}/issue`` (``due_date`` optional) · ``POST /agency-invoices/{ref}/void`` (``reason``)
- ``POST /agency-invoices/{ref}/payments`` (maker; ``Idempotency-Key``) · ``GET /agency-payments`` (``state``,
  ``invoice``) · ``POST /agency-payments/{id}/approve`` · ``POST /agency-payments/{id}/reject`` (checker)
- ``GET /agency-billing/status`` (the billing status of every agency, ``booking.v_tenant_billing_status``)
- ``POST /agency-billing/runs`` (queue a draft job) · ``GET /agency-billing/runs``
- ``GET|POST /billing-entities``, ``PATCH /billing-entities/{id}`` · ``GET|POST /tax-rules``, ``PATCH /tax-rules/{id}``
- AA-1158: ``POST /billing-entities/{id}/changes`` (new payment details and / or default flag, pending) ·
  ``POST /billing-entity-changes/{id}/decision`` (``approve`` / ``reject`` with ``billing_config.approve``, never the
  requester unless the business owner, flagged; ``withdraw`` by the requester). A create or PATCH that sends
  ``payment_instructions`` or ``is_default`` answers with ``pending_change`` instead of applying them.
- ``GET /billing-terms`` · ``PUT /billing-terms/default`` · ``PUT|DELETE /billing-terms/agencies/{tenant_id}``
- ``GET|PUT|DELETE /tour-terms/{source_id}`` (AA-1075 bk-18): a tour's deposit % and balance days, for every agency
  or one (``tenant_id``); writes ``billing_config.write``
- AA-1037 extras: ``GET /agency-billing/export.csv`` (``what`` invoices|payments, ``from``, ``to``; G5) ·
  ``GET /partner-terms-clauses`` · ``PUT /partner-terms-clauses/{code}`` (``billing_config.write``) ·
  ``POST /partner-terms-clauses/{code}/approve`` (``terms_clause.approve``, never the last editor; G6)
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

import asyncpg
from fastapi import APIRouter, Depends, Header, Path, Query, Response
from pydantic import BaseModel, ConfigDict, Field

from app.agency_billing import (
    booking_terms,
    clauses,
    config,
    currencies,
    drafts,
    entity_changes,
    export,
    invoices,
    payments,
)
from app.auth import self_approval
from app.auth.staff import Staff, get_pool, require
from app.errors import Forbidden

router = APIRouter(prefix="/booking", tags=["agency-billing"])

Pool = Annotated[asyncpg.Pool, Depends(get_pool)]
CanRead = Annotated[Staff, Depends(require("agency_billing.read"))]
CanWrite = Annotated[Staff, Depends(require("agency_billing.write"))]
CanApprove = Annotated[Staff, Depends(require("agency_payment.approve"))]
CanConfigure = Annotated[Staff, Depends(require("billing_config.write"))]
CanApproveClause = Annotated[Staff, Depends(require("terms_clause.approve"))]
ClauseCode = Annotated[str, Path(pattern=r"^[a-z][a-z0-9_]{1,39}$")]
Ref = Annotated[str, Path(min_length=1, max_length=64, description="Invoice UUID or number (AAS-2026-000001)")]
IdempotencyKey = Annotated[
    str | None, Header(alias="Idempotency-Key", max_length=200, description="8-200 characters, one per request")
]
Money = Annotated[Decimal, Field(max_digits=14, decimal_places=2)]
PositiveMoney = Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=2)]
Code = Annotated[str, Field(pattern=r"^[A-Z][A-Z0-9_-]{1,31}$")]
Country = Annotated[str, Field(pattern=r"^[A-Z]{2}$")]
Text = Annotated[str, Field(min_length=1, max_length=2000)]


def _terms_for(staff: Staff, inv: dict[str, Any]) -> dict[str, Any]:
    """AA-1361: a per-booking invoice's ``terms_basis`` names the supplier contracts that set its terms (commercial);
    a reader without ``supply.read`` (a custom role) gets the values with the names left out."""
    if inv.get("terms_basis") and not staff.can("supply.read"):
        return {**inv, "terms_basis": booking_terms.without_suppliers(inv["terms_basis"])}
    return inv


Reason = Annotated[str, Field(min_length=1, max_length=500)]
Kind = Literal["saas", "settlement"]
Period = Annotated[str, Field(pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")]


class AgencyInvoiceChanges(BaseModel):
    model_config = ConfigDict(extra="forbid")

    staff_note: str | None = Field(default=None, max_length=2000)
    e_invoice_no: str | None = Field(default=None, min_length=1, max_length=64)


class AgencyLineIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    description: str = Field(min_length=1, max_length=300)
    quantity: Annotated[Decimal, Field(gt=0, le=9999, max_digits=10, decimal_places=2)] = Decimal(1)
    unit_price: Money


class AgencyIssueIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    due_date: date | None = None


class AgencyReasonIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: Reason


class AgencyPaymentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    amount: PositiveMoney
    method: Literal["bank_transfer", "cash", "card_offline", "other"]
    received_on: date
    reference: str | None = Field(default=None, min_length=1, max_length=100)
    document_ref: str = Field(min_length=1, max_length=300, description="the evidence: statement line, slip, file id")
    note: str | None = Field(default=None, min_length=1, max_length=2000)


class AgencyDraftRunIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Kind
    period: Period | None = None
    tenant_id: UUID | None = None


class BillingEntityIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: Code
    legal_entity: str = Field(min_length=1, max_length=300)
    tax_code: str | None = Field(default=None, min_length=1, max_length=64)
    registered_office: str | None = Field(default=None, min_length=1, max_length=1000)
    country_iso2: Country | None = None
    invoice_inbox: str | None = Field(default=None, max_length=254, pattern=r"^[^@\s]+@[^@\s]+$")
    payment_instructions: Text | None = None
    is_default: bool = False
    # AA-1158: why the payment details / default flag change (they become a pending change a second person approves).
    change_reason: str | None = Field(default=None, min_length=1, max_length=300)


class BillingEntityChanges(BaseModel):
    model_config = ConfigDict(extra="forbid")

    legal_entity: str | None = Field(default=None, min_length=1, max_length=300)
    tax_code: str | None = Field(default=None, min_length=1, max_length=64)
    registered_office: str | None = Field(default=None, min_length=1, max_length=1000)
    country_iso2: Country | None = None
    invoice_inbox: str | None = Field(default=None, max_length=254, pattern=r"^[^@\s]+@[^@\s]+$")
    payment_instructions: Text | None = None
    is_default: bool | None = None
    active: bool | None = None
    change_reason: str | None = Field(default=None, min_length=1, max_length=300)


class EntityChangeIn(BaseModel):
    """AA-1158: ask for new payment details and / or the default flag (pending until a second person approves)."""

    model_config = ConfigDict(extra="forbid")

    set_payment_instructions: bool = False
    payment_instructions: Text | None = None
    make_default: bool = False
    reason: str = Field(min_length=1, max_length=300)


class EntityChangeDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["approve", "reject", "withdraw"]
    reason: str | None = Field(default=None, min_length=1, max_length=300)


class TaxRuleIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: Code
    invoice_kind: Kind | None = None
    recipient_country: Country | None = None
    rate: Annotated[Decimal, Field(ge=0, lt=1, max_digits=6, decimal_places=4)]
    line_wording: str = Field(min_length=1, max_length=120)
    footer_wording: str | None = Field(default=None, min_length=1, max_length=1000)
    effective_from: date
    effective_to: date | None = None


class TaxRuleChanges(BaseModel):
    model_config = ConfigDict(extra="forbid")

    invoice_kind: Kind | None = None
    recipient_country: Country | None = None
    rate: Annotated[Decimal, Field(ge=0, lt=1, max_digits=6, decimal_places=4)] | None = None
    line_wording: str | None = Field(default=None, min_length=1, max_length=120)
    footer_wording: str | None = Field(default=None, min_length=1, max_length=1000)
    effective_from: date | None = None
    effective_to: date | None = None
    active: bool | None = None


class BillingTermsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    deposit_pct: Annotated[Decimal, Field(ge=0, le=1, max_digits=5, decimal_places=4)]
    balance_days_before_departure: int = Field(ge=0, le=365)
    saas_due_days: int = Field(ge=0, le=120)
    settlement_due_days: int = Field(ge=0, le=120)
    warn_after_days: int = Field(ge=0, le=365)
    suspend_after_days: int = Field(ge=1, le=365)
    # AA-1191: left out = keep the stored value (a new row: the default row's while enabled, else USD)
    saas_currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")


class TermsClauseIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=120)
    body: str = Field(min_length=1, max_length=4000)
    free_cancel_days: int | None = Field(default=None, ge=0, le=60)
    position: int | None = Field(default=None, ge=1, le=999)


class TermsClauseApproveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int = Field(ge=1, description="the version the approver read")


# ── Invoices ─────────────────────────────────────────────────────────────────


@router.get("/agency-invoices")
async def list_agency_invoices(
    staff: CanRead,
    pool: Pool,
    kind: Annotated[Kind | None, Query()] = None,
    status: Annotated[Literal["draft", "issued", "paid", "void", "overdue", "waiting", "all"] | None, Query()] = None,
    tenant_id: Annotated[UUID | None, Query()] = None,
    q: Annotated[str | None, Query(max_length=100, description="number, agency or e-invoice number")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict[str, Any]:
    async with pool.acquire() as conn:
        page = await invoices.list_invoices(
            conn,
            kind=kind,
            status=status,
            tenant_id=str(tenant_id) if tenant_id else None,
            q=q,
            limit=limit,
            offset=offset,
        )
        # AA-1321: the number on each status chip (same kind, agency and search; the chosen status is not applied).
        page["counts"] = await invoices.status_counts(
            conn, kind=kind, tenant_id=str(tenant_id) if tenant_id else None, q=q
        )
    page["items"] = [_terms_for(staff, i) for i in page["items"]]
    return page


@router.get("/agency-invoices/summary")
async def agency_invoice_summary(_: CanRead, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return await invoices.summary(conn)


@router.get("/agency-invoices/{ref}")
async def get_agency_invoice(ref: Ref, staff: CanRead, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return _terms_for(staff, await invoices.get(conn, ref))


@router.patch("/agency-invoices/{ref}")
async def patch_agency_invoice(ref: Ref, body: AgencyInvoiceChanges, staff: CanWrite, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return await invoices.patch(conn, ref, body.model_dump(exclude_unset=True), staff.cis_user_id)


@router.delete("/agency-invoices/{ref}", status_code=204)
async def delete_agency_invoice(ref: Ref, staff: CanWrite, pool: Pool) -> Response:
    async with pool.acquire() as conn:
        await invoices.delete_draft(conn, ref, staff.cis_user_id)
    return Response(status_code=204)


@router.post("/agency-invoices/{ref}/lines", status_code=201)
async def add_agency_invoice_line(ref: Ref, body: AgencyLineIn, staff: CanWrite, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return await invoices.add_line(conn, ref, body.model_dump(), staff.cis_user_id)


@router.delete("/agency-invoices/{ref}/lines/{line_no}")
async def remove_agency_invoice_line(
    ref: Ref, line_no: Annotated[int, Path(ge=1, le=500)], staff: CanWrite, pool: Pool
) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return await invoices.remove_line(conn, ref, line_no, staff.cis_user_id)


@router.post("/agency-invoices/{ref}/issue")
async def issue_agency_invoice(
    ref: Ref, staff: CanWrite, pool: Pool, body: AgencyIssueIn | None = None
) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return await invoices.issue(conn, ref, staff.cis_user_id, due_date=body.due_date if body else None)


@router.post("/agency-invoices/{ref}/void")
async def void_agency_invoice(ref: Ref, body: AgencyReasonIn, staff: CanWrite, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return await invoices.void(conn, ref, body.reason, staff.cis_user_id)


# ── Payments ─────────────────────────────────────────────────────────────────


@router.post("/agency-invoices/{ref}/payments", status_code=201)
async def record_agency_payment(
    ref: Ref, body: AgencyPaymentIn, staff: CanWrite, pool: Pool, response: Response, key: IdempotencyKey = None
) -> dict[str, Any]:
    async with pool.acquire() as conn:
        out = await payments.record(conn, ref, body.model_dump(), staff.cis_user_id, key)
    if out["replayed"]:
        response.status_code = 200
    return out


@router.get("/agency-payments")
async def list_agency_payments(
    staff: CanRead,
    pool: Pool,
    state: Annotated[Literal["recorded", "approved", "rejected", "all"] | None, Query()] = None,
    invoice: Annotated[str | None, Query(max_length=64)] = None,
    approvable: Annotated[
        Literal["me"] | None, Query(description="me: only the payments the caller did not record")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict[str, Any]:
    mine = staff.cis_user_id if approvable == "me" else None
    async with pool.acquire() as conn:
        owner = bool(mine) and await self_approval.may_self_approve(conn, staff)
        return await payments.list_payments(
            conn, state=state, invoice=invoice, actionable_by=mine, limit=limit, offset=offset, owner=owner
        )


@router.post("/agency-payments/{payment_id}/approve")
async def approve_agency_payment(payment_id: UUID, staff: CanApprove, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return await payments.approve(conn, str(payment_id), staff)


@router.post("/agency-payments/{payment_id}/reject")
async def reject_agency_payment(
    payment_id: UUID, body: AgencyReasonIn, staff: CanApprove, pool: Pool
) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return await payments.reject(conn, str(payment_id), body.reason, staff)


# ── Status and runs ──────────────────────────────────────────────────────────

STATUS_SQL = """
SELECT s.tenant_id::text AS tenant_id, p.agency_name, p.status AS partner_status, s.status, s.oldest_overdue_days,
       s.overdue_invoices, s.overdue_amount, s.paid_through, s.warn_after_days, s.suspend_after_days
  FROM booking.v_tenant_billing_status s
  JOIN booking.b2b_partners p ON p.tenant_id = s.tenant_id
 ORDER BY CASE s.status WHEN 'past_due' THEN 0 WHEN 'warn' THEN 1 ELSE 2 END, s.oldest_overdue_days DESC,
          p.agency_name
"""


@router.get("/agency-billing/status")
async def agency_billing_status(_: CanRead, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn:
        rows = [dict(r) for r in await conn.fetch(STATUS_SQL)]
    return {"items": rows}


@router.post("/agency-billing/runs", status_code=202)
async def run_agency_drafts(body: AgencyDraftRunIn, staff: CanWrite, pool: Pool) -> dict[str, Any]:
    return await drafts.enqueue_run(
        pool, body.kind, body.period, str(body.tenant_id) if body.tenant_id else None, f"staff:{staff.cis_user_id}"
    )


@router.get("/agency-billing/runs")
async def agency_draft_runs(_: CanRead, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return {"items": await drafts.recent_runs(conn)}


# ── Configuration ────────────────────────────────────────────────────────────


@router.get("/billing-entities")
async def list_billing_entities(_: CanRead, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return {"items": await config.list_entities(conn)}


@router.post("/billing-entities", status_code=201)
async def create_billing_entity(body: BillingEntityIn, staff: CanConfigure, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return await config.create_entity(conn, body.model_dump(), staff.cis_user_id)


@router.patch("/billing-entities/{entity_id}")
async def update_billing_entity(entity_id: UUID, body: BillingEntityChanges, staff: CanConfigure, pool: Pool
                                ) -> dict[str, Any]:  # fmt: skip
    async with pool.acquire() as conn:
        return await config.update_entity(conn, str(entity_id), body.model_dump(exclude_unset=True), staff.cis_user_id)


@router.post("/billing-entities/{entity_id}/changes", status_code=201)
async def request_billing_entity_change(
    entity_id: UUID, body: EntityChangeIn, staff: CanConfigure, pool: Pool
) -> dict[str, Any]:
    async with pool.acquire() as conn, conn.transaction():
        return await entity_changes.request(
            conn,
            staff.cis_user_id,
            str(entity_id),
            set_payment_instructions=body.set_payment_instructions,
            payment_instructions=body.payment_instructions,
            make_default=body.make_default,
            reason=body.reason,
        )


@router.post("/billing-entity-changes/{change_id}/decision")
async def decide_billing_entity_change(
    change_id: UUID, body: EntityChangeDecision, staff: CanRead, pool: Pool
) -> dict[str, Any]:
    """Approve / reject (``billing_config.approve``) or withdraw (the requester, ``billing_config.write``)."""
    if body.action == "withdraw" and not staff.can("billing_config.write"):
        raise Forbidden("forbidden", "withdrawing a billing entity change needs billing_config.write")
    async with pool.acquire() as conn:
        return await entity_changes.decide(conn, staff, str(change_id), body.action, body.reason)


@router.get("/tax-rules")
async def list_tax_rules(_: CanRead, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return {"items": await config.list_tax_rules(conn)}


@router.post("/tax-rules", status_code=201)
async def create_tax_rule(body: TaxRuleIn, staff: CanConfigure, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return await config.create_tax_rule(conn, body.model_dump(), staff.cis_user_id)


@router.patch("/tax-rules/{rule_id}")
async def update_tax_rule(rule_id: UUID, body: TaxRuleChanges, staff: CanConfigure, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return await config.update_tax_rule(conn, str(rule_id), body.model_dump(exclude_unset=True),
                                            staff.cis_user_id)  # fmt: skip


@router.get("/billing-terms")
async def list_billing_terms(_: CanRead, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn:
        # AA-1191: the enabled currencies (CIS Platform › Settings), so the page hides what is not enabled
        return {"items": await config.list_terms(conn), "enabled_currencies": list(await currencies.enabled(conn))}


@router.put("/billing-terms/default")
async def put_default_terms(body: BillingTermsIn, staff: CanConfigure, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return await config.put_terms(conn, None, body.model_dump(), staff.cis_user_id)


@router.put("/billing-terms/agencies/{tenant_id}")
async def put_agency_terms(tenant_id: UUID, body: BillingTermsIn, staff: CanConfigure, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return await config.put_terms(conn, str(tenant_id), body.model_dump(), staff.cis_user_id)


@router.delete("/billing-terms/agencies/{tenant_id}", status_code=204)
async def delete_agency_terms(tenant_id: UUID, staff: CanConfigure, pool: Pool) -> Response:
    async with pool.acquire() as conn:
        await config.delete_terms_override(conn, str(tenant_id), staff.cis_user_id)
    return Response(status_code=204)


# ── AA-1075 (bk-18): per-tour deposit and balance terms ──────────────────────

SourceId = Annotated[str, Path(min_length=1, max_length=128, description="CIS tour id of the trip plan")]


class TourTermsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tenant_id: UUID | None = None  # None = the tour's terms for every agency
    deposit_pct: Decimal = Field(ge=0, le=1, max_digits=5, decimal_places=4)
    balance_days_before_departure: int = Field(ge=0, le=365)


@router.get("/tour-terms/{source_id}")
async def list_tour_terms(source_id: SourceId, _: CanRead, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return {"items": await config.list_plan_terms(conn, source_id)}


@router.put("/tour-terms/{source_id}")
async def put_tour_terms(source_id: SourceId, body: TourTermsIn, staff: CanConfigure, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return await config.put_plan_terms(
            conn,
            source_id,
            str(body.tenant_id) if body.tenant_id else None,
            body.model_dump(include={"deposit_pct", "balance_days_before_departure"}),
            staff.cis_user_id,
        )


@router.delete("/tour-terms/{source_id}", status_code=204)
async def delete_tour_terms(
    source_id: SourceId, staff: CanConfigure, pool: Pool, tenant_id: UUID | None = None
) -> Response:
    async with pool.acquire() as conn:
        await config.delete_plan_terms(conn, source_id, str(tenant_id) if tenant_id else None, staff.cis_user_id)
    return Response(status_code=204)


# ── AA-1037 extras: accountant export (G5) and partner terms clauses (G6) ─────


@router.get(
    "/agency-billing/export.csv",
    response_class=Response,
    responses={200: {"content": {"text/csv": {"schema": {"type": "string"}}}}},
)
async def export_agency_billing(
    staff: CanRead,
    pool: Pool,
    what: Annotated[Literal["invoices", "payments"], Query()],
    start: Annotated[date, Query(alias="from")],
    end: Annotated[date, Query(alias="to")],
) -> Response:
    async with pool.acquire() as conn:
        text, _ = await export.export(conn, what, start, end, staff.cis_user_id)
    return Response(
        content=text.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{export.file_name(what, start, end)}"',
            "Cache-Control": "no-store",
        },
    )


@router.get("/partner-terms-clauses")
async def list_terms_clauses(_: CanRead, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return {"items": await clauses.list_clauses(conn)}


@router.put("/partner-terms-clauses/{code}")
async def put_terms_clause(code: ClauseCode, body: TermsClauseIn, staff: CanConfigure, pool: Pool) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return await clauses.put_clause(conn, code, body.model_dump(), staff.cis_user_id)


@router.post("/partner-terms-clauses/{code}/approve")
async def approve_terms_clause(
    code: ClauseCode, body: TermsClauseApproveIn, staff: CanApproveClause, pool: Pool
) -> dict[str, Any]:
    async with pool.acquire() as conn:
        return await clauses.approve_clause(conn, code, body.version, staff.cis_user_id)
