"""FastAPI entrypoint: ``uvicorn app.main:app``.

Every public path is under ``/booking``: the shared ALB forwards ``/booking/*`` to this service and
the Booking REST API proxies ``/booking/{proxy+}`` (root ADR 0004 decision 5).

Staff routes (everything under ``/booking`` except ``/booking/health*``, ``/booking/ops/*`` and ``/booking/b2b/v1``)
verify a Cognito WORKFORCE access token (clients booking-staff / breakglass) with the multi-issuer verifier
(``app.auth.identity_config``, AA-680 Phase 2), and require an active ``booking.staff_users`` row. The lifespan
prefetches the issuer's JWKS in the background. The one machine route, ``/booking/ops/deploy-gate``, accepts
only the Deploy Dev workflow's GitHub OIDC token (``app.auth.ci``).
The B2B API ``/booking/b2b/v1`` (AA-972, contract booking.b2b.v1) accepts only aa-m2m client-credentials tokens
(``app.auth.m2m``, its own verifier; none when the M2M settings are unset, then every B2B route answers 503) and
answers errors in the contract's Problem shape (``app.b2b.errors``).
The customer routes ``/booking/customer/v1`` (AA-682 S5, My Payments) are gone with the B2C half of Booking (AA-1046,
root ADR 0019): agencies are the only customers.

When ``WORKER_ENABLED`` is on, the lifespan also runs the ``booking.job`` worker loop
(``app.jobs.worker``) as one background task of this process — never from a request path — and, next to it, the
backlog sampler (``app.jobs.metrics``, AA-751) with its in-app checks (``app.jobs.ops_checks``, S263: e-mail on the
alerts topic, no CloudWatch metric).

Observability (AA-871, ``app.observability``): JSON log lines on stdout (stdlib and structlog calls alike), a request id
per request (``X-Request-ID`` in, or generated; echoed on every response and bound to every log line), and Sentry when
``SENTRY_DSN`` is set. :func:`build_app` sets logging and Sentry up once per process; :func:`create_app` only adds the
middleware, so tests that build their own app never touch either.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError

from app import b2c, workqueue_peers
from app.agency_billing import booking_invoices
from app.agency_billing import drafts as agency_drafts
from app.agency_billing import reminders as agency_reminders
from app.auth import identity_config, m2m
from app.auth.ci import GithubDeployVerifier
from app.auth.identity_verifier import MultiIssuerVerifier
from app.b2b import departure_watch, supplier_request_mail, tenant_erase, tenant_pull
from app.b2b import expiry as b2b_expiry
from app.b2b.errors import B2BError, b2b_error_handler, validation_error_handler
from app.catalog import cost_sheet, price_version_expiry, trip_plan_sync
from app.catalog import lifecycle as tour_lifecycle
from app.db import Database
from app.errors import ServiceError, service_error_handler
from app.finance import departure_costs as finance_costs
from app.finance import supplier_orders as finance_orders
from app.jobs import noop_sleep
from app.jobs.metrics import JobMetricsSampler
from app.jobs.worker import Worker
from app.observability import setup as setup_observability
from app.observability.request_id import RequestIdMiddleware, unhandled_error_handler
from app.observability.security_headers import SecurityHeadersMiddleware
from app.ops import files as ops_files
from app.ops import lifecycle as ops_lifecycle
from app.ops import open_lines_alert, tour_sync
from app.outbox import OutboxSequencer
from app.retention import jobs as retention_jobs
from app.routers import (
    addons,
    agency_billing,
    agency_pricing,
    b2b,
    b2b_addons,
    b2b_desk,
    b2b_desk_changes,
    b2b_funnel_lists,
    b2b_partners,
    b2b_tariff,
    catalog,
    docs,
    finance,
    health,
    my_work,
    notifications,
    operability,
    ops,
    ops_checks,
    owner_today,
    package_price,
    price_versions,
    pricing,
    reference,
    rehearsal_set,
    retention,
    role_tabs,
    staff,
    staff_roles,
    staff_view_as,
    supplier_bank,
    supplier_bills,
    supplier_bookings,
    supplier_gate,
    supplier_links,
    supplier_profile_options,
    supplier_requests,
    suppliers,
    supply,
    supply_model,
    today_peers,
    tour_hotels,
    trip_cases,
    trip_checks,
    workqueue,
    workqueue_settings,
)
from app.settings import Settings, load_settings
from app.suppliers import bank_crypto
from app.supply import contract_expiry, media

# On shutdown a job in flight gets this long to finish; after that the worker task is cancelled and releases the
# job back to the queue at once (app.jobs.queue.release, AA-751), before the pool closes. ECS gives the container
# 30 s after SIGTERM (stopTimeout), so 20 s + the release UPDATE fit.
WORKER_STOP_TIMEOUT_S = 20.0


def create_app(
    settings: Settings | None = None,
    db: Database | None = None,
    verifier: MultiIssuerVerifier | None = None,
    deploy_verifier: GithubDeployVerifier | None = None,
    m2m_verifier: MultiIssuerVerifier | None = None,
    media_store: media.MediaStore | None = None,
    ops_reader_verifier: MultiIssuerVerifier | None = None,
    ops_store: ops_files.OpsStore | None = None,
    bank_key: bank_crypto.KeyProvider | None = None,
    workqueue_verifier: MultiIssuerVerifier | None = None,
    workqueue_relay: workqueue_peers.Relay | None = None,
) -> FastAPI:
    settings = settings or load_settings()
    db = db or Database(settings)
    verifier = verifier or identity_config.build_staff_verifier(settings)
    deploy_verifier = deploy_verifier or GithubDeployVerifier.default()
    m2m_verifier = m2m_verifier or m2m.build_m2m_verifier(settings)
    # AA-1171: the CIS admin client, for GET /booking/ops/checks only (None while COGNITO_CIS_ADMIN_CLIENT_ID is unset).
    ops_reader_verifier = ops_reader_verifier or identity_config.build_ops_reader_verifier(settings)
    # AA-1389: WORKFORCE x {cis-admin, crm-staff}, for GET /booking/workqueue/v1/counts only (root ADR 0025).
    workqueue_verifier = workqueue_verifier or identity_config.build_workqueue_verifier(settings)
    # AA-1390: asks the other apps for the signed-in person's counts (GET /booking/today/peers); connects on first use.
    workqueue_relay = workqueue_relay or workqueue_peers.Relay(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        stop = asyncio.Event()
        task: asyncio.Task[None] | None = None
        sampler_task: asyncio.Task[None] | None = None
        # Off when ENVIRONMENT=test (no network in TestClient runs); never delays start-up, never raises.
        prefetch_task = identity_config.start_staff_jwks_prefetch(verifier, settings)
        m2m_prefetch_task = (
            identity_config.start_staff_jwks_prefetch(m2m_verifier, settings) if m2m_verifier is not None else None
        )
        if settings.worker_enabled and db.configured:
            handlers = {
                **retention_jobs.build_handlers(),
                **b2b_expiry.HANDLERS,
                **tour_lifecycle.HANDLERS,
                # AA-1046: the case lifecycle and the reminders move and name B2B cases only (b2c cases are history).
                **ops_lifecycle.build_handlers(),
                # AA-1363 (bk-094): the daily alert of open lines of a trip starting soon.
                **open_lines_alert.HANDLERS,
                # AA-1028 R1 slice 2: booking.b2b_partners, the projection of every CIS tenant (catalog view, CIS 357).
                tenant_pull.KIND: tenant_pull.build_handler(settings.cognito_m2m_crm_client_id),
                # AA-1093 L3: the Booking step of the tenant offboarding erasure (apply behind a kill switch).
                tenant_erase.KIND: tenant_erase.build_handler(
                    apply_enabled=settings.tenant_erase_apply_enabled, environment=settings.environment
                ),
                # AA-1029 R4: every published CIS tour gets a trip plan; the cost sheet prices plans from the rates.
                **trip_plan_sync.HANDLERS,
                **cost_sheet.HANDLERS,
                # AA-1473: Booking's tour sync checks (the root tool tools/tour-sync reads the newest result).
                **tour_sync.HANDLERS,
                # AA-1037 R4: the agency invoice drafts (software fee from the CIS subscription, tour settlement).
                **agency_drafts.HANDLERS,
                # AA-1037 G4: overdue agency invoice reminders (once per invoice per step, bk-044).
                agency_reminders.KIND: agency_reminders.build_handler(settings),
                # AA-1361 (bk-084): per-booking deposit / balance invoices, issued on confirm and before the balance.
                **booking_invoices.HANDLERS,
                # AA-1074 (bk-045): departure shared costs re-priced by sold seats; purchase orders e-mailed.
                **finance_costs.HANDLERS,
                finance_orders.KIND: finance_orders.build_handler(settings),
                # AA-1357 (bk-081): the supplier request e-mail and its reminder run (PR-33 steps 1 to 3).
                **supplier_request_mail.build_handlers(settings),
                # AA-1073 (bk-046): departure guarantee / at risk at the minimum, agency allotment release.
                **departure_watch.HANDLERS,
                # AA-1151 (bk-068): the daily "contract expiring" announcement for every supplier contract;
                # AA-1177 (bk-074): and its e-mail to the staff roles of contract_expiry_mail_roles.
                contract_expiry.KIND: contract_expiry.build_handler(settings),
                # AA-1446 (bk-102): the daily "price version ending" reminders, one per step, and their e-mail.
                price_version_expiry.KIND: price_version_expiry.build_handler(settings),
                # AA-993 G4 proof: the Dev-only test kind, only with JOB_TEST_KINDS (empty otherwise).
                **noop_sleep.build_handlers(settings.job_test_kinds),
            }
            worker = Worker(
                db.pool,
                handlers,
                hooks=(
                    retention_jobs.DailySchedule(),
                    b2b_expiry.ExpirySchedule(),
                    # AA-1357: supplier request reminders and overdue notices, while a request is due.
                    supplier_request_mail.TickSchedule(),
                    tour_lifecycle.PullSchedule(),
                    tenant_pull.TenantPullSchedule(),
                    # AA-1093 L3: the CIS erasure requests (catalog.v_tenant_erasure_v1, feature-detected).
                    tenant_erase.EraseSchedule(),
                    trip_plan_sync.SyncSchedule(),
                    cost_sheet.RecomputeSchedule(),
                    # AA-1473: the tour sync checks, one run per 15-minute slot.
                    tour_sync.CheckSchedule(),
                    # AA-1037 R4: daily, the SaaS draft of this month and the settlement draft of the closed month.
                    agency_drafts.DraftSchedule(),
                    # AA-1037 G4: daily, the overdue agency invoice reminders.
                    agency_reminders.ReminderSchedule(),
                    # AA-1361: daily, the balance invoices whose day came and any booking a confirm run missed.
                    booking_invoices.BookingInvoiceSchedule(),
                    # AA-1074: re-price departure costs when the sold seats (or a rate) move.
                    finance_costs.RecomputeSchedule(),
                    # AA-1073: daily, the departure watch and the allotment release.
                    departure_watch.DepartureDailySchedule(),
                    # AA-1151: daily, the supplier contracts ending within contract_expiry_alert_days.
                    contract_expiry.ExpiryDailySchedule(),
                    # AA-1446: daily, the price versions ending within price_version_reminder_days.
                    price_version_expiry.ExpiryDailySchedule(),
                    # AA-682 S2 (bk-027): daily case lifecycle + operations reminders.
                    ops_lifecycle.OpsDailySchedule(),
                    # AA-1363: daily, the open lines of the trips starting within open_lines_alert_days.
                    open_lines_alert.OpenLinesDailySchedule(),
                    # AA-975 (bk-022): stamp the feed order of committed outbox rows.
                    OutboxSequencer(),
                ),
                no_release=retention_jobs.NOT_RELEASED,
                # AA-1046 (root ADR 0019 d8): the B2C kinds are retired; a leftover queued row is cancelled.
                disabled_kinds=b2c.RETIRED_KINDS,
            )
            task = asyncio.create_task(worker.run_forever(stop), name="booking-job-worker")
            # Independent of the worker task (AA-751): a stuck worker loop must still show in the job checks.
            sampler_task = asyncio.create_task(JobMetricsSampler(db.pool).run_forever(stop), name="booking-job-metrics")
        yield
        stop.set()
        await identity_config.stop_staff_jwks_prefetch(prefetch_task)
        await identity_config.stop_staff_jwks_prefetch(m2m_prefetch_task)
        if sampler_task is not None:
            # Cancelled at once (a sample in flight is simply lost), before the pool closes.
            sampler_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await sampler_task
        if task is not None:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(task, timeout=WORKER_STOP_TIMEOUT_S)
        await workqueue_relay.aclose()
        await app.state.db.close()

    app = FastAPI(
        title="AA-Booking API",
        lifespan=lifespan,
        # AA-876: FastAPI's own docs routes are off; app.routers.docs serves both paths behind a staff-admin gate.
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.settings = settings
    app.state.db = db
    app.state.staff_verifier = verifier
    app.state.deploy_verifier = deploy_verifier
    app.state.m2m_verifier = m2m_verifier
    app.state.ops_reader_verifier = ops_reader_verifier
    app.state.workqueue_verifier = workqueue_verifier
    app.state.workqueue_relay = workqueue_relay
    # AA-835: the supply-media bucket (None without SUPPLY_MEDIA_BUCKET: uploads answer 503). Tests pass a fake.
    app.state.media_store = media_store if media_store is not None else media.store_from_settings(settings)
    # AA-682 S1: the ops-docs bucket (None without OPS_DOCS_BUCKET: uploads / downloads answer 503). Tests pass a fake.
    app.state.ops_store = ops_store if ops_store is not None else ops_files.store_from_settings(settings)
    # AA-1158 part 2: the supplier bank account KMS key (None without SUPPLIER_BANK_KMS_KEY_ID: entry / reveal 503).
    app.state.bank_key = bank_key if bank_key is not None else bank_crypto.provider_from_settings(settings)
    app.add_exception_handler(ServiceError, service_error_handler)
    app.add_exception_handler(B2BError, b2b_error_handler)
    # B2B paths answer validation errors as the contract's Problem; every other path keeps FastAPI's default body.
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    # AA-871: the unhandled 500 keeps the request id (it is answered outside the middleware below).
    app.add_exception_handler(Exception, unhandled_error_handler)
    # AA-1111 (S284, ZAP baseline): nosniff + HSTS on every response, just inside the request id (the unhandled 500
    # gets them from unhandled_error_handler).
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(RequestIdMiddleware)
    app.include_router(health.router)
    app.include_router(docs.router)
    app.include_router(staff_view_as.router)  # AA-1157: the owner's read-only view as a lower role
    app.include_router(staff.router)
    app.include_router(staff_roles.router)  # AA-1155 T6: the role editor (custom staff roles, bk-062)
    app.include_router(ops_checks.router)  # AA-1171: GET /booking/ops/checks, the job check registry for CIS
    app.include_router(trip_cases.router)
    app.include_router(notifications.router)
    app.include_router(reference.router)
    app.include_router(pricing.router)
    app.include_router(agency_pricing.router)  # AA-1030: agency price tiers and rate cards (bk-043)
    app.include_router(tour_hotels.router)  # AA-1448: AA hotels per tour night, hotel source choice
    # AA-1151 (bk-068): add-on offers; before suppliers so /booking/contracts/expiring is not read as a contract id.
    app.include_router(addons.router)
    app.include_router(suppliers.router)
    app.include_router(package_price.router)  # AA-1381: one-tour DMC package price form, Quick add DMC
    app.include_router(supplier_bank.router)  # AA-1158 part 2: supplier bank accounts (bk-067)
    app.include_router(supplier_profile_options.router)  # AA-1158 part 2: supplier profile choices (bk-067)
    app.include_router(catalog.router)
    app.include_router(operability.router)  # AA-1149: can-operate check and sale exception (bk-065)
    app.include_router(price_versions.router)  # AA-1091: price list versions, seasons, holiday events (bk-054/055)
    app.include_router(supply.router)
    app.include_router(supply_model.router)  # AA-1145: contract terms, restrictions, stop-sale (bk-060)
    app.include_router(retention.router)
    app.include_router(ops.router)
    app.include_router(b2b.router)
    app.include_router(b2b_addons.router)  # AA-1152: GET /booking/b2b/v1/add-ons (contract 1.11)
    app.include_router(b2b_tariff.router)  # AA-1030 / AA-1188: GET /booking/b2b/v1/tariff (contract 1.4, 1.12)
    app.include_router(b2b_partners.router)
    app.include_router(supplier_requests.router)  # AA-1357: supplier requests on the B2B desk (bk-081)
    app.include_router(supplier_links.router)  # AA-1411: the DMC's answer link (public, token only; bk-096)
    app.include_router(supplier_gate.router)  # AA-1358: holds waiting for their suppliers (confirm gate)
    app.include_router(b2b_desk.router)
    app.include_router(b2b_desk_changes.router)  # AA-1365: amendments, alternatives after a decline
    app.include_router(b2b_funnel_lists.router)  # AA-1394: GET /booking/b2b-desk/quotes|holds (owner funnel lists)
    app.include_router(supplier_bookings.router)
    app.include_router(trip_checks.router)
    app.include_router(supplier_bills.router)
    app.include_router(agency_billing.router)
    app.include_router(finance.router)  # AA-1074: departure costs, purchase orders, profit (bk-045)
    app.include_router(my_work.router)  # AA-1159: the My work band of the staff dashboard
    app.include_router(owner_today.router)  # AA-1394: the business owner's Today
    app.include_router(workqueue.router)  # AA-1389: GET /booking/workqueue/v1/counts (other apps' staff, counts only)
    app.include_router(workqueue_settings.router)  # AA-1389: its switch and limits (admin, bk-093)
    app.include_router(today_peers.router)  # AA-1390: GET /booking/today/peers (the relay, bk-113)
    app.include_router(rehearsal_set.router)  # AA-1471: the pilot rehearsal set (admin)
    app.include_router(role_tabs.router)  # AA-1432: the staff admin tabs per standard role (admin)
    return app


def build_app() -> FastAPI:
    """The process's app (``uvicorn app.main:app``): settings from the environment, JSON logging and Sentry, then
    :func:`create_app`."""
    settings = load_settings()
    setup_observability(settings)
    return create_app(settings)


app = build_app()
