"""The app lifespan starts the job worker (and the backlog metrics sampler) only when enabled, and stops them on
shutdown."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from fastapi.testclient import TestClient

import app.main as main_module
from app.db import Database
from app.settings import Settings


class FakeWorker:
    instances: list[FakeWorker] = []

    def __init__(
        self,
        pool: Any,
        handlers: dict,
        *,
        recurring: tuple = (),
        hooks: tuple = (),
        no_release: frozenset = frozenset(),
        disabled_kinds: frozenset = frozenset(),
    ) -> None:
        self.handlers, self.recurring, self.hooks, self.no_release = handlers, recurring, hooks, no_release
        self.disabled_kinds = disabled_kinds
        self.started = self.stopped = False
        FakeWorker.instances.append(self)

    async def run_forever(self, stop: asyncio.Event) -> None:
        self.started = True
        await stop.wait()
        self.stopped = True


class FakeSampler:
    instances: list[FakeSampler] = []

    def __init__(self, pool: Any) -> None:
        self.pool = pool
        self.started = self.cancelled = False
        FakeSampler.instances.append(self)

    async def run_forever(self, stop: asyncio.Event) -> None:
        self.started = True
        try:
            await asyncio.Event().wait()  # only a cancel ends it: the lifespan must cancel it, not wait for it
        except asyncio.CancelledError:
            self.cancelled = True
            raise


@pytest.fixture(autouse=True)
def fake_worker(monkeypatch: pytest.MonkeyPatch) -> None:
    FakeWorker.instances = []
    FakeSampler.instances = []
    monkeypatch.setattr(main_module, "Worker", FakeWorker)
    monkeypatch.setattr(main_module, "JobMetricsSampler", FakeSampler)


def _app(**kw: Any):
    settings = Settings(database_url=kw.pop("database_url", "postgresql://u@h/db"), **kw)
    return main_module.create_app(settings, Database(settings))


def test_worker_runs_for_the_app_lifetime_when_enabled() -> None:
    with TestClient(_app(worker_enabled=True)) as client:
        assert client.get("/booking/health").status_code == 200
    (worker,) = FakeWorker.instances
    assert worker.started and worker.stopped
    assert set(worker.handlers) == {
        "bk_retention_job",
        "bk_retention_inbox_redact",
        "bk_retention_notifications",  # AA-1475
        "bk_retention_case_text",
        "bk_retention_audit_redact",
        "bk_b2b_hold_expire",
        "bk_tour_lifecycle_pull",
        "bk_case_lifecycle",  # AA-682 S2
        "bk_ops_reminders",
        "bk_open_lines_alert",  # AA-1363: open lines of the trips starting soon
        "bk_tenant_pull",  # AA-1028 R1 slice 2
        "bk_tenant_erase",  # AA-1093 L3: the Booking step of the tenant offboarding erasure
        "bk_trip_plan_sync",  # AA-1029 R4: every published CIS tour gets a trip plan
        "bk_price_recompute",  # AA-1029 R4: the cost sheet
        "bk_tour_sync_check",  # AA-1473: Booking's tour sync checks
        "bk_saas_invoice_draft",  # AA-1037 R4: the agency software fee drafts
        "bk_settlement_draft",  # AA-1037 R4: the agency tour settlement drafts
        "bk_agency_invoice_reminders",  # AA-1037 G4: overdue agency invoice reminders
        "bk_booking_invoices",  # AA-1361: per-booking deposit / balance invoices
        "bk_departure_cost_recompute",  # AA-1074: departure shared costs re-priced by sold seats
        "bk_supplier_order_send",  # AA-1074: purchase orders e-mailed to suppliers
        "bk_departure_watch",  # AA-1073: guarantee at the minimum, at risk on the decision date
        "bk_allotment_release",  # AA-1073: agency allotments back to sale on their release date
        "bk_contract_expiry_watch",  # AA-1151: supplier contracts ending within the warning window
        "bk_price_version_expiry_watch",  # AA-1446
        "bk_supplier_request_mail",  # AA-1357: the supplier request e-mail and its reminders
        "bk_supplier_request_tick",  # AA-1357: reminders and overdue notices while a request is due
    }
    assert list(worker.recurring) == []  # AA-1046: the recurring inquiry pull is retired
    # AA-825 daily retention runs; AA-973 B2B hold expiry when a hold is due; AA-986 L5 the CIS lifecycle outbox pull
    # when the outbox has a new row; AA-682 S2 the daily case lifecycle + operations reminders; AA-975 the stamping of
    # the Booking outbox feed order.
    assert [type(h).__name__ for h in worker.hooks] == [
        "DailySchedule",
        "ExpirySchedule",
        "TickSchedule",  # AA-1357: supplier request reminders, while a request is due
        "PullSchedule",
        "TenantPullSchedule",  # AA-1028 R1 slice 2: the CIS tenant account projection
        "EraseSchedule",  # AA-1093 L3: the CIS tenant erasure requests (feature-detected view)
        "SyncSchedule",  # AA-1029 R4: the catalog bridge, one run per 15-minute slot
        "RecomputeSchedule",  # AA-1029 R4: the cost sheet, one run per watermark of its inputs
        "CheckSchedule",  # AA-1473: the tour sync checks, one run per 15-minute slot
        "DraftSchedule",  # AA-1037 R4: the agency invoice drafts, once a day
        "ReminderSchedule",  # AA-1037 G4: the overdue agency invoice reminders, once a day
        "BookingInvoiceSchedule",  # AA-1361: the per-booking balance invoices and catch-up, once a day
        "RecomputeSchedule",  # AA-1074: departure shared costs, one run per sold-seats watermark
        "DepartureDailySchedule",  # AA-1073: the departure watch and the allotment release, once a day
        "ExpiryDailySchedule",  # AA-1151: the supplier contract expiry announcement, once a day
        "ExpiryDailySchedule",  # AA-1446: the price version end reminders, once a day
        "OpsDailySchedule",
        "OpenLinesDailySchedule",  # AA-1363: the open lines of the trips starting soon, once a day
        "OutboxSequencer",
    ]
    # AA-751: retention runs keep no progress checkpoint, so a shutdown fails them instead of releasing them.
    assert worker.no_release == {kind for kind in worker.handlers if kind.startswith("bk_retention_")}
    # AA-1046: the retired B2C kinds are switched off for good (a leftover queued row is cancelled).
    assert worker.disabled_kinds == {"bk_inquiry_pull", "bk_inquiry_process", "bk_notify_email"}
    # AA-751: the backlog metrics sampler runs for the app lifetime too and is cancelled on shutdown.
    (sampler,) = FakeSampler.instances
    assert sampler.started and sampler.cancelled


@pytest.mark.parametrize("test_kinds", [False, True])
def test_every_handled_kind_has_an_expected_run_time(test_kinds: bool) -> None:
    """app/jobs/kinds.py EXPECTED_SECONDS lists exactly the kinds the worker handles (overdue-running metric); the
    test-only kinds (AA-993 G4 proof) only when JOB_TEST_KINDS is on."""
    from app.jobs.kinds import EXPECTED_SECONDS, TEST_KINDS

    with TestClient(_app(worker_enabled=True, job_test_kinds=test_kinds)):
        pass
    (worker,) = FakeWorker.instances
    expected = set(EXPECTED_SECONDS) if test_kinds else set(EXPECTED_SECONDS) - TEST_KINDS
    assert set(worker.handlers) == expected
    assert ("bk_noop_sleep" in worker.handlers) is test_kinds


@pytest.mark.parametrize("kw", [{"worker_enabled": False}, {"worker_enabled": True, "database_url": None}])
def test_worker_not_started(kw: dict) -> None:
    with TestClient(_app(**kw)) as client:
        client.get("/booking/health")
    assert FakeWorker.instances == []
    assert FakeSampler.instances == []
