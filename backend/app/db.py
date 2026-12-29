"""Database access: a lazy asyncpg pool and the readiness probe.

The pool is created on first use, not at startup, so the process (and the ALB health check on
``/booking/health``) stays up while the database is unreachable (root ADR 0004 decision 9).
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

import asyncpg

from app.pg_connection import StableSavepointConnection
from app.settings import Settings

log = logging.getLogger(__name__)

# Every bk-NNN migration this code needs. Readiness fails until ALL of them are registered: checking only the
# newest one would pass with a gap (bk-005 applied, an older file missing) and the API would then fail per call.
REQUIRED_SCHEMA_VERSIONS: tuple[str, ...] = (
    "bk-001",
    "bk-002",
    "bk-003",
    "bk-004",
    "bk-005",
    "bk-006",
    "bk-007",
    "bk-008",
    "bk-009",
    "bk-010",
    "bk-011",
    "bk-012",
    "bk-013",
    "bk-016",  # AA-680 Phase 2: staff_users.cognito_iss / cognito_sub (bk-014 / bk-015 change no shape this code reads)
    "bk-019",  # AA-972: b2b_partners, b2b_quotes + lines, trip_plan_components (bk-017 / bk-018: no shape read here)
    "bk-020",  # AA-973: departures, b2b_holds + lines, quote line departure_id, B2B trip case columns
    "bk-021",  # AA-974: cancellation_policies, b2b_cancellations, b2b_holds extend + policy columns
    "bk-022",  # AA-975: outbox + event triggers, departure_incidents, on-request desk columns
    "bk-023",  # AA-835: entity_media (photo upload), supply_version + outbox supply stream (v_supply_* not read here)
    "bk-024",  # AA-908: customer_identities + customers.source traveller_signin
    # bk-025 (AA-992 data coverage views) is read by CIS only.
    "bk-026",  # AA-682 S1: supplier_bookings, ops_files, ops_transitions, post-sale edges + guard, supply state view
    "bk-027",  # AA-682 S2: trip_case_checks + seeding trigger, v_trip_check_board, notifications_reminder_uq
    "bk-028",  # AA-682 S3: invoices, invoice_items, payment_schedule, payments, money guards, balance views
    # bk-029 (AA-996 country / destination profiles) is not listed by AA-996 (its call, see its notes).
    "bk-030",  # AA-682 S4: supplier_bills, supplier_bill_items, supplier_payouts, settle, v_supplier_bill_balance
    # bk-031 (AA-996 countries data) changes no shape.
    "bk-032",  # AA-996 slice 2: trip_plans.supplier_id (read by every trip plan query), trip_plan_prices
    # bk-033 (AA-996 effective_margin width) changes no shape read here.
    "bk-034",  # AA-993: itinerary source_tour_id index (lifecycle read; first expand file, auto-applied before deploy)
    # bk-035 (AA-1003 ops inquiry view) is read by CIS only; bk-036 (AA-1034 REVOKE) changes no shape read here.
    "bk-037",  # AA-1028 R1 slice 2: b2b_partners.projected_at (bk_tenant_pull, staff partner reads; MIG-4)
    "bk-038",  # AA-1035 R2: staff_users_role_chk allows finance (a booking-finance sign-in writes it; MIG-4)
    "bk-039",  # AA-1029 R4: price chain columns, trip_plan_price_history, v_from_prices (read by every price query)
    # bk-040 (AA-1029 cis_app grant) changes no shape read here.
    "bk-041",  # AA-1037 R4: agency billing tables (expand)
    "bk-042",  # AA-1037 R4: agency billing guards + v_tenant_billing_status (contract; MIG-4)
    "bk-043",  # AA-1030 R4: partner tiers, tier discounts, rate cards (read by every B2B quote); MIG-4
    "bk-044",  # AA-1037 R4 extras: agency invoice reminder log + partner terms clauses (expand)
    "bk-045",  # AA-1074: FX snapshots, departure_costs, supplier_orders, departure bills, profit views; MIG-4
    "bk-046",  # AA-1073: departure minimum / cutoff / decision / at-risk, outbox types, departure_allotments; MIG-4
    "bk-047",  # AA-1075: staff agency bookings, vouchers, cancel override / partial cancel, child prices, tour terms
    "bk-048",  # AA-1073 rest: departure board view, ops sheet, departure fees, price adjustments, early booking
    "bk-050",  # AA-1091: pricing policy parameters (read by every B2B quote and Pricing > Policy); MIG-4
    # bk-051 (AA-1091 S278 margins and cancellation scale) writes rows only; the code reads whatever is in force.
    "bk-052",  # AA-1088 (S278 l18): version locks let the legacy B2B display fix through (app/b2b/legacy_cases.py)
    "bk-053",  # AA-1092: b2b_partners tenant policy covers bk_owner (the B2B API binds the caller's tenant); MIG-4
    "bk-054",  # AA-1091: price list versions (hand prices, maker-checker, version_id on the matrix); MIG-4
    "bk-055",  # AA-1091: season calendars, ranges, holiday events, trip_plans.season_calendar_id (every quote); MIG-4
    "bk-056",  # AA-1096: thresholds as pricing policy parameters (holds, desk, ages, ops, rounding, retention); MIG-4
    "bk-057",  # AA-1093 L3: tenant erasure log + erase guards (bk_tenant_erase, bk_tenant_pull skips erased); MIG-4
    "bk-058",  # AA-1096 S280: reject / withdraw of pending pricing rules, FX rates, cancellation policies; MIG-4
    "bk-059",  # AA-1128 B1: season calendar step batch size and read timeout as pricing policy values; MIG-4
    "bk-060",  # AA-1145: supply model (rate pax types, contract terms, supply restrictions + stop-sale, child %); MIG-4
    "bk-061",  # AA-1111 S2: the administrator MFA switch (staff_admin_mfa_required) as a pricing policy value; MIG-4
    "bk-062",  # AA-1155 T5: custom staff roles (booking.staff_role + capabilities; the booking-custom resolver); MIG-4
    "bk-063",  # AA-1171: the job check thresholds as pricing policy values (app.jobs.metrics reads them); MIG-4
    "bk-064",  # AA-1158: approval rules (pending suppliers, contract writers, owner self-approval flags); MIG-4
    "bk-065",  # AA-1149: tour parts (one supplier booking per component), can-operate check, sale exception; MIG-4
    "bk-066",  # AA-1175: the group-size price bands (price_pax_bands; app.catalog.cost_sheet reads them); MIG-4
    "bk-067",  # AA-1158 part 2: supplier profile, encrypted bank accounts, payout lock after a bank change; MIG-4
    "bk-068",  # AA-1151: add-on offers, their places, v_place_addons and two policy values (app.supply.addons); MIG-4
    "bk-069",  # AA-1153: hotel supplier links, aliases, seasons, child prices, rate-sheet log, link guards; MIG-4
    "bk-071",  # AA-1158 S289: a bank account change is approved by the business owner or the tech lead; MIG-4
    "bk-072",  # AA-1153 part 2: allotment release days default + rate-sheet row cap as pricing policy values; MIG-4
    "bk-073",  # AA-1148: supplier category dmc (1 to 7) and booking.v_supply_suppliers for CIS; MIG-4
    "bk-074",  # AA-1177: contract_expiry_mail_roles, the staff roles mailed before a contract ends; MIG-4
    "bk-075",  # AA-1128 S291: season_sync_checks per plan + season_sync_recheck_days (catalog sync reads); MIG-4
    "bk-077",  # AA-1187: a supplier pack re-import replaces the draft's rate_sheet_imports row (UPDATE); MIG-4
    "bk-078",  # AA-1189: quote lines name their price version; owner self-approval of partner prices; MIG-4
    "bk-079",  # AA-1189 D2: per-agency assortment rules + booking.v_tenant_assortment_v1 for CIS; MIG-4
    "bk-080",  # AA-1356: b2b_fixed_departures_offered (fixed departures for agencies, seeded off); MIG-4
    "bk-081",  # AA-1357: supplier_requests + items + v_supplier_request_lines, line.supplier_status, 4 timings; MIG-4
    "bk-082",  # AA-1360: DMC package rates (service type package, single supplement rate, out of the CIS feed); MIG-4
    "bk-083",  # AA-1359: b2b_final_quotes (applied at once), outbox hold.final_quote (final_status); MIG-4
    "bk-084",  # AA-1361: agency_invoice.source_hold_id (per-booking invoices), agency_deposit_due_business_days; MIG-4
    "bk-085",  # AA-1383: supplier_request_items.trip_plan_id (hand-priced tours ask their DMC), 2nd reminder; MIG-4
    "bk-086",  # AA-1362: supplier_bills.bill_kind + early payout, profile payment terms copied to contracts; MIG-4
    "bk-087",  # AA-1355: DMC commercial rules on contract terms, supplier_requests.terms_basis, 2 defaults; MIG-4
    "bk-088",  # AA-1383: supplier_requests.cancel_reason hold_released / hold_expired / booking_cancelled; MIG-4
    "bk-089",  # AA-1355: b2b_final_quotes.hold_kept_until + terms_basis (hold kept after a price change); MIG-4
    "bk-090",  # AA-1355: policy b2b_voucher_release_days_before (vouchers to the agency, ADR 0024 d13); MIG-4
    "bk-091",  # AA-1322: b2b_desk_hold_ends_soon_hours (the B2B desk inbox's "hold ends soon"); MIG-4
    # bk-092 (AA-1393 B2B desk custom role) changes no shape this code reads.
    "bk-093",  # AA-1389: settings row workqueue (cross-app counts switch), its CHECK, the app's one-row grant; MIG-4
    "bk-094",  # AA-1363: supply blockers view, booking reconfirmation, travel gate guard, two day counts; MIG-4
    "bk-095",  # AA-1365: cancellation_policies.party_tenant_id (agency policy), b2b_amendments; MIG-4
    "bk-096",  # AA-1411: supplier_request_links, answer hold hours + note, answers may change, 3 link values; MIG-4
    "bk-097",  # AA-1405: rule_decisions_window_days, audit_logs auto_rule index + CHECK (AA-1412 window too); MIG-4
    "bk-098",  # AA-1416: supplier_cancel_requests + b2b_cancel_fee_rule (agency cancel passes the DMC fees on); MIG-4
    "bk-099",  # AA-1426: b2b_cancel_adjustments, b2b_cancellations.fee_rule, its invoice line link, waive limit; MIG-4
    "bk-100",  # AA-1430: supplier DMC list fields, hidden + merged_into, two profile option kinds; MIG-4
    "bk-101",  # AA-1432: settings row role_tabs (staff admin tabs per standard role), the app may update it; MIG-4
    "bk-102",  # AA-1446: price version spans and end reminder parameters, season range technical bound; MIG-4
    "bk-103",  # AA-1447: trip_plans.dmc_display, partner_dmc_display (several DMCs per tour); MIG-4
    "bk-104",  # AA-1448: trip_plans.hotel_display, trip_plan_hotel_assignments, partner_hotel_display; MIG-4
    "bk-105",  # AA-1438: tour_dmc_confirm_max (bulk confirm cap of the suggested tour DMCs); MIG-4
    "bk-106",  # AA-1471: settings row rehearsal_set, rehearsal_set_max (the pilot rehearsal set); MIG-4
    "bk-107",  # AA-1466: b2b_quote_lines.operating_supplier_id (the DMC of the sale as quoted); MIG-4
    "bk-108",  # AA-1364: trip_case_closures (case close and settlement), closed-case supplier bill guard; MIG-4
    "bk-109",  # AA-1443: subject erasure opening, scope, guards and the archived money rows; MIG-4
    "bk-110",  # AA-1364: a supplier bill line may name a cancelled booking with a cancellation fee; MIG-4
    "bk-111",  # AA-1479: agency row level security (app.agency_scope), shared stock counting functions; MIG-4
    "bk-112",  # AA-1475: retention windows, dry-run switches, the guards' retention path; MIG-4
    "bk-113",  # AA-1390: the relay switch and limits of the cross-app counts (settings row workqueue); MIG-4
)
REQUIRED_SCHEMA_VERSION = max(REQUIRED_SCHEMA_VERSIONS)

CONNECT_TIMEOUT_S = 5.0
PROBE_TIMEOUT_S = 5.0
# AA-996 perf guard: the timing budget of one statement. A statement at or over it logs ``slow_query`` (pool
# ``command_timeout`` is 5 s, so a list that issues a few such reads is already close to a 503).
SLOW_QUERY_MS = 1000
SLOW_QUERY_SQL_CHARS = 200
_CATALOG_RE = re.compile(r"\bcatalog\.")

QueryLogger = Callable[[Any], None]


def slow_query_logger(record: Any) -> None:
    """asyncpg query logger (``LoggedQuery``): one warning per statement at or over ``SLOW_QUERY_MS``, with its
    duration, whether it reads the CIS catalog, the error class (a read cut by ``command_timeout`` is
    ``TimeoutError``) and the compacted SQL text. Never the arguments: they can hold personal data."""
    duration_ms = int(record.elapsed * 1000)
    if duration_ms < SLOW_QUERY_MS:
        return
    sql = " ".join(str(record.query).split())
    error = type(record.exception).__name__ if record.exception is not None else "-"
    log.warning(
        "slow_query duration_ms=%d budget_ms=%d catalog=%s error=%s sql=%s",
        duration_ms,
        SLOW_QUERY_MS,
        "true" if _CATALOG_RE.search(sql) else "false",
        error,
        sql[:SLOW_QUERY_SQL_CHARS],
    )


@dataclass(frozen=True)
class Readiness:
    ok: bool
    body: dict[str, Any] = field(default_factory=dict)


class Database:
    def __init__(self, settings: Settings, query_loggers: Sequence[QueryLogger] = ()) -> None:
        """``query_loggers``: extra asyncpg query loggers added to every pool connection next to the timing budget
        log (the integration tests record the statements of each request with one)."""
        self._settings = settings
        self._pool: asyncpg.Pool | None = None
        self._lock = asyncio.Lock()
        self._query_loggers = (slow_query_logger, *query_loggers)

    async def _init_connection(self, conn: asyncpg.Connection) -> None:
        for logger in self._query_loggers:
            conn.add_query_logger(logger)

    @property
    def configured(self) -> bool:
        return self._settings.database_url is not None

    async def pool(self) -> asyncpg.Pool:
        if self._pool is not None:
            return self._pool
        async with self._lock:
            if self._pool is None:
                self._pool = await asyncpg.create_pool(
                    dsn=self._settings.database_url,
                    ssl=self._settings.db_ssl,
                    min_size=0,
                    max_size=5,
                    timeout=CONNECT_TIMEOUT_S,
                    command_timeout=PROBE_TIMEOUT_S,
                    init=self._init_connection,
                    # S291 (C4.3, AA-838): savepoints named by depth, not by asyncpg's counter, so pg_stat_statements
                    # (it keys utility statements by text) keeps a handful of SAVEPOINT texts.
                    connection_class=StableSavepointConnection,
                    # AA-824: named pool on the shared RDS (pg_stat_activity, data standards C2.2).
                    server_settings={"application_name": "booking-api"},
                )
        return self._pool

    async def close(self) -> None:
        if self._pool is not None:
            await self._pool.close()
            self._pool = None

    async def readiness(self) -> Readiness:
        """DB answers ``SELECT 1`` and every required ``bk-NNN`` is registered.

        Once the schema read succeeds the body also lists ``registered_keys``: every ``bk-NNN`` registered on this
        database, sorted (AA-993 M4a, root ADR 0017 d7). The Deploy Dev ``schema-gate`` (M4b) reads it from the task
        that is running to decide whether the keys the new code requires are applied; it shipped before the gate so the
        first gate run reads a task that already has the field (``missing_schema_versions`` is the fallback)."""
        if not self.configured:
            return Readiness(False, {"status": "not_ready", "db": "not_configured", "schema_version": None})
        try:
            pool = await self.pool()
            async with pool.acquire() as conn:
                await asyncio.wait_for(conn.fetchval("SELECT 1"), PROBE_TIMEOUT_S)
        except Exception as exc:  # noqa: BLE001 — any failure means "not ready"; never leak the message
            log.warning("readiness: database unreachable (%s)", type(exc).__name__)
            return Readiness(
                False,
                {"status": "not_ready", "db": "error", "error": type(exc).__name__, "schema_version": None},
            )
        try:
            async with pool.acquire() as conn:
                registered = await asyncio.wait_for(
                    conn.fetchval(
                        "SELECT coalesce(array_agg(version ORDER BY version), '{}') FROM booking.v_schema_versions"
                    ),
                    PROBE_TIMEOUT_S,
                )
        except Exception as exc:  # noqa: BLE001
            log.warning("readiness: schema check failed (%s)", type(exc).__name__)
            return Readiness(
                False,
                {"status": "not_ready", "db": "ok", "error": type(exc).__name__, "schema_version": None},
            )
        registered = sorted(registered or [])
        version = max(registered) if registered else None
        missing = [v for v in REQUIRED_SCHEMA_VERSIONS if v not in registered]
        if missing:
            return Readiness(
                False,
                {
                    "status": "not_ready",
                    "db": "ok",
                    "schema_version": version,
                    "required_schema_version": REQUIRED_SCHEMA_VERSION,
                    "missing_schema_versions": missing,
                    "registered_keys": registered,
                },
            )
        return Readiness(True, {"status": "ok", "db": "ok", "schema_version": version, "registered_keys": registered})
