"""A scripted stand-in for an asyncpg pool/connection: answers by SQL substring, records calls.

Real SQL behaviour is covered by tests/integration (Postgres). These fakes only drive the Python
branches around the SQL.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from contextlib import asynccontextmanager
from datetime import date
from decimal import Decimal
from typing import Any

from app.pricing import pax_bands

Answer = Any | Callable[..., Any]

# AA-1091 (bk-050): the pricing policy in force, as app.pricing.policy_values.IN_FORCE_SQL answers it. Every scripted
# connection answers it by default (lowest priority), so the code paths that read the policy work in every unit test;
# a test that needs other values scripts "FROM booking.pricing_policy" itself. Values: the bk-050 and bk-056 seeds.
POLICY_SEED: dict[str, str] = {
    "tariff_year_start": '"11-01"',
    "tariff_next_publish_by": '"08-31"',
    "quote_validity_days": "14",
    "quote_validity_festive_days": "3",
    "surcharge_causes": '["fx", "tax"]',
    "surcharge_fx_threshold_pct": '"5"',
    "surcharge_notice_days": "20",
    "surcharge_free_cancel_pct": '"8"',
    "recompute_auto_publish_pct": '"3"',
    "diff_highlight_pct": '"10"',
    "provisional_uplift_pct": '"5"',
    "provisional_cis_ref_quotable": "false",
    "fit_full_payment_days": "30",
    "festive_non_refundable_days": "30",
    "gala_dinner_days": '["12-24", "12-31"]',
    "agency_currency_by_country": '{"*": "USD", "VN": "VND"}',
    # S279 L3 (bk-056)
    "b2b_hold_hours": "48",
    "b2b_hold_extend_hours": "72",
    "b2b_hold_max_extensions": "1",
    "b2b_rehold_limit_per_day": "3",
    "b2b_on_request_answer_business_days": "1",
    "b2b_on_request_due_soon_hours": "4",
    "b2b_child_age_max": "11",
    "b2b_infant_age_max": "1",
    "departure_decision_days_default": "21",
    "pre_departure_days": "14",
    "supplier_answer_days": "2",
    "trip_check_reminder_days": "3",
    "supplier_bill_due_soon_days": "3",
    # AA-1128 B1 (bk-059)
    "season_sync_batch_size": "50",
    "season_sync_read_timeout_seconds": "5",
    "season_sync_recheck_days": "7",  # S291 (bk-075)
    "emergency_contact_keep_days": "90",
    "agency_reminder_steps_days": "[1, 7, 14]",
    "rounding_increment_by_currency": '{"AUD": "5", "EUR": "5", "GBP": "5", "SGD": "5", "USD": "5"}',
    "retention_job_succeeded_days": "30",
    "retention_job_failed_days": "90",
    "retention_inbox_redact_days": "90",
    "retention_notification_read_days": "90",
    "retention_notification_unread_days": "180",
    "retention_case_text_days": "365",
    "retention_audit_redact_days": "730",
    "retention_notifications_dry_run": "true",
    "retention_case_text_dry_run": "true",
    "retention_audit_dry_run": "true",
    # AA-1145 (bk-060)
    "child_price_pct_by_service_type": '{"activity": "100", "entrance": "100", "guide": "100", "meal": "100",'
    ' "transfer": "100"}',
    # AA-1111 S2 (bk-061)
    "staff_admin_mfa_required": "false",
    "owner_self_approval_allowed": "true",  # AA-1158 (bk-064)
    "owner_payout_after_approval_allowed": "true",  # AA-1158 (bk-064)
    "owner_self_approval_partner_prices_allowed": "true",  # AA-1189 D4 (bk-078)
    "supplier_bank_payout_lock_hours": "24",  # AA-1158 part 2 (bk-067)
    "supplier_bank_contact_change_days": "30",  # AA-1158 part 2 (bk-067)
    "rule_decisions_window_days": "1",  # AA-1405 (bk-097)
    "cancellation_aa_loss_window_days": "30",  # AA-1412 (bk-097)
    "b2b_cancel_fee_rule": '"max_policy_or_supplier"',  # AA-1416 (bk-098)
    "b2b_cancel_adjustment_waive_limit_usd": '"0"',  # AA-1426 (bk-099)
    # AA-1171 (bk-063)
    "ops_jobs_stuck_after_s": "900",
    "ops_jobs_overdue_factor": '"2"',
    # AA-1149 (bk-065)
    "operable_exception_default_days": "14",
    "operable_exception_max_days": "30",
    # AA-1151 (bk-068)
    "addon_days_ahead": "365",
    "contract_expiry_alert_days": "60",
    "contract_expiry_mail_roles": '["admin", "contracting"]',  # AA-1177 (bk-074)
    # AA-1175 (bk-066): v2, the business owner's bands
    "price_pax_bands": "[[1, 1], [2, 2], [3, 3], [4, 4], [5, 7], [8, 10], [11, null]]",
    # AA-1153 (bk-069)
    "hotel_match_block_pct": "85",
    "hotel_match_block_m": "300",
    "hotel_match_warn_pct": "60",
    "hotel_match_warn_m": "1000",
    "hotel_facts_reconfirm_days": "180",
    "rate_sheet_jump_warn_pct": "60",
    "hotel_default_board": '"BB"',
    "allotment_release_days_default": "7",
    "rate_sheet_max_rows": "2000",
    # AA-1356 (bk-080) seeds the switch off; the scripted default is on, so the unit tests of the (dormant) departure
    # code keep running. A test of the off state scripts it (tests/unit/test_aa1356_fit_only.py).
    "b2b_fixed_departures_offered": "true",
    # AA-1357 (bk-081): the supplier request timings as seeded.
    "supplier_request_answer_hours": "24",
    "supplier_request_first_reminder_hours": "12",
    "supplier_request_reminder_every_hours": "8",
    "supplier_request_max_reminders": "6",
    "supplier_request_second_reminder_hours": "20",  # AA-1383 (bk-085)
    # AA-1361 (bk-084): the agency deposit due days as seeded.
    "agency_deposit_due_business_days": "3",
    # AA-1355 (bk-087): the AA defaults of the DMC commercial rules.
    "b2b_auto_accept_full_confirm": "true",
    "b2b_hold_after_price_change_hours": "48",
    # AA-1355 (bk-090, ADR 0024 decision 13): vouchers to the agency 7 days before the first service.
    "b2b_voucher_release_days_before": "7",
    # AA-1322 (bk-091): the B2B desk inbox's "hold ends soon".
    "b2b_desk_hold_ends_soon_hours": "24",
    # AA-1411 (bk-096): the DMC's answer link.
    "supplier_request_link_answers": "true",
    "supplier_request_link_valid_days": "14",
    "supplier_request_link_per_minute": "20",
    # AA-1363 (bk-094): the pre-travel gates.
    "supplier_reconfirm_days": "7",
    "open_lines_alert_days": "14",
    # AA-1430 (bk-100): the DMC list duplicate settings as seeded.
    "supplier_name_match_pct": "85",
    "supplier_free_mail_domains": '["gmail.com", "hotmail.com", "outlook.com", "yahoo.com"]',
    # AA-1446 (bk-102): price version spans and end reminders as seeded.
    "price_version_max_years": "2",
    "price_range_max_years": "1",
    "price_version_reminder_days": "[7, 30, 60]",
    "price_version_reminder_mail_roles": '["admin", "contracting"]',
    "tour_dmc_confirm_max": "500",  # AA-1438 (bk-105)
    "rehearsal_set_max": "50",  # AA-1471 (bk-106)
}
# AA-1356: the parameters retired by PR-33 R1 (and S305: the final quote's free-cancel threshold, seeded by bk-083).
# Their rows stay in booking.pricing_policy; tests script them to show the code ignores them.
RETIRED_POLICY_ROWS: dict[str, str] = {
    "group_on_request_min_pax": "9",
    "foc_one_per_pax": "15",
    "group_deposit_pct": '"25"',
    "group_deposit_days": "56",
    "final_quote_free_cancel_increase_pct": '"8"',
}
POLICY_FRAGMENT = "FROM booking.pricing_policy p JOIN booking.pricing_policy_events a"
# AA-1054: the pilot fence switch (app.auth.pilot_fence.FENCE_SQL); every scripted connection answers "off" by default
# (lowest priority), so the E2E sessions of the unit tests work; a test of the fence scripts the view itself.
PILOT_FENCE_FRAGMENT = "FROM catalog.v_pilot_fence_v1"
# The seeded rounding increments (bk-056), as app.pricing.service.rounding_increments returns them; for the pure
# engine calls of the unit tests.
SEED_ROUNDING: dict[str, Decimal] = {
    code: Decimal(amount) for code, amount in json.loads(POLICY_SEED["rounding_increment_by_currency"]).items()
}


# AA-1175: the seeded group-size bands (bk-066 v2), as cost_sheet.Pricing.bands holds them; the bands the code used
# before bk-066 (bk-066 v1) for tests that pin the old matrix shape.
SEED_BANDS = pax_bands.as_bands(json.loads(POLICY_SEED["price_pax_bands"]))
OLD_BANDS = pax_bands.as_bands([[1, 1], [2, 2], [3, 4], [5, 6], [7, 10], [11, None]])


def seed_values(*keys: str) -> dict[str, Any]:
    """The seeded policy values of ``keys``, decoded (key -> value)."""
    return {key: json.loads(POLICY_SEED[key]) for key in keys}


def policy_rows(**overrides: str) -> list[dict[str, Any]]:
    """Rows of the policy in force: the seed, with ``overrides`` (key -> JSON text of the value)."""
    values = {**POLICY_SEED, **overrides}
    return [{"param_key": k, "value": v, "version_no": 1, "id": f"policy-{k}"} for k, v in sorted(values.items())]


# AA-1355 (S308): the smallest-band read of app.supply.rates (LOWEST_BAND_SQL) runs only when an ask with a party found
# no rate. It is answered apart from the scripted rate rules (which match "WITH ORDINALITY" / "supplier_rates x" and
# would answer it with rate rows): "no smaller band" by default, or a rule registered with exactly this fragment.
LOWEST_BAND_FRAGMENT = "SELECT a.n, b.lowest FROM"


class ScriptedConn:
    def __init__(self, rules: list[tuple[str, Answer]] | None = None) -> None:
        self.rules = list(rules or []) + [(POLICY_FRAGMENT, lambda *_: policy_rows()), (PILOT_FENCE_FRAGMENT, False)]
        self.calls: list[tuple[str, tuple[Any, ...]]] = []
        # AA-1054: the pilot fence reads (app.auth.pilot_fence.FENCE_SQL) are kept apart, so the tests that count a
        # route's statements in ``calls`` do not see the fence of an E2E session.
        self.fence_calls: list[tuple[str, tuple[Any, ...]]] = []
        self.lowest_calls: list[tuple[str, tuple[Any, ...]]] = []  # AA-1355: kept apart like the fence reads
        self.timeouts: list[tuple[str, float]] = []

    def on(self, fragment: str, answer: Answer) -> ScriptedConn:
        self.rules.insert(0, (fragment, answer))
        return self

    def _answer(self, sql: str, args: tuple[Any, ...]) -> Any:
        flat = " ".join(sql.split())
        if LOWEST_BAND_FRAGMENT in flat:
            self.lowest_calls.append((flat, args))
            scripted = [a for f, a in self.rules if f == LOWEST_BAND_FRAGMENT]
            if scripted:
                return scripted[0](*args) if callable(scripted[0]) else scripted[0]
            return [{"n": i, "lowest": None} for i in range(1, len(args[0]) + 1)]
        (self.fence_calls if PILOT_FENCE_FRAGMENT in flat else self.calls).append((flat, args))
        for fragment, answer in self.rules:
            if fragment in flat:
                value = answer(*args) if callable(answer) else answer
                if isinstance(value, BaseException):
                    raise value
                return value
        return None

    def sql(self, fragment: str) -> list[tuple[Any, ...]]:
        """Args of every recorded call whose SQL contains ``fragment``."""
        return [args for flat, args in self.calls if fragment in flat]

    async def execute(self, sql: str, *args: Any) -> str:
        self._answer(sql, args)
        return "OK"

    async def executemany(self, sql: str, rows: list[tuple[Any, ...]]) -> None:
        for row in rows:
            self._answer(sql, row)

    async def fetchval(self, sql: str, *args: Any, **kw: Any) -> Any:
        self._timeout(sql, kw.get("timeout"))
        return self._answer(sql, args)

    async def fetchrow(self, sql: str, *args: Any, **kw: Any) -> Any:
        self._timeout(sql, kw.get("timeout"))
        return self._answer(sql, args)

    async def fetch(self, sql: str, *args: Any, **kw: Any) -> Any:
        self._timeout(sql, kw.get("timeout"))
        return self._answer(sql, args) or []

    def _timeout(self, sql: str, timeout: float | None) -> None:
        """AA-1128: the per-call ``timeout`` of a read (asyncpg's keyword), recorded with its SQL."""
        if timeout is not None:
            self.timeouts.append((" ".join(sql.split()), timeout))

    @asynccontextmanager
    async def transaction(self, **_: Any):
        yield self

    # Pool interface: the same object hands itself out.
    @asynccontextmanager
    async def acquire(self):
        yield self


# ── AA-986 L5: the served state of catalog keys (app.catalog.liveness) ─────────

PLAN_KEYS_FRAGMENT = "WHERE id = ANY($1::uuid[]) AND source_system = 'cis'"
STATES_FRAGMENT = "FROM unnest($1::text[]) AS k(source_id)"
VIEW_READY_FRAGMENT = "FROM pg_class c JOIN pg_namespace n"


def state_row(
    source_id: str,
    *,
    in_catalog: bool = True,
    tomb_state: str | None = None,
    tomb_reason: str | None = None,
    tomb_changed_at: Any = None,
) -> dict[str, Any]:
    return {
        "source_id": source_id,
        "in_catalog": in_catalog,
        "tomb_state": tomb_state,
        "tomb_reason": tomb_reason,
        "tomb_changed_at": tomb_changed_at,
    }


def served_plan(conn: ScriptedConn, plan_id: str, source_id: str, **state: Any) -> ScriptedConn:
    """Script the B2B served check for one ``tp:`` plan (default: in ``catalog.v_tour``, no tombstone)."""
    conn.on(PLAN_KEYS_FRAGMENT, [{"id": plan_id, "source_id": source_id}])
    conn.on(STATES_FRAGMENT, [state_row(source_id, **state)])
    return conn


# ── AA-1149: the can-operate check of a tp: plan (app.catalog.operability) ─────

OPERABLE_PLANS_FRAGMENT = "op.status AS operator_status"
OPERABLE_COMPONENTS_FRAGMENT = "su.status AS supplier_status"
OPERABLE_EXCEPTIONS_FRAGMENT = "FROM booking.trip_plan_operable_overrides o"
PLAN_DAYS_FRAGMENT = "coalesce(max(c.day_no), 1) AS days"
TOUR_DAYS_FRAGMENT = "source_id, duration_days FROM catalog.v_tour"
SPANS_FRAGMENT = "AS stop FROM booking.supplier_rates x JOIN booking.supplier_contracts k"


def operable_plan(
    conn: ScriptedConn,
    plan_id: str,
    source_id: str,
    *,
    days: int,
    components: list[tuple[int, str | None, str | None, str | None]],
    no_hotel_nights: tuple[int, ...] = (),
    supplier_status: str = "active",
    exception: dict[str, Any] | None = None,
    rated: bool = True,
    operator: tuple[str, str] | None = None,
) -> ScriptedConn:
    """Script the can-operate check of one plan: ``components`` = ``(day, room type id, service id, service type)``,
    every item active, of supplier ``SUP-000001`` (``supplier_status``), rated for ever unless ``rated`` is False."""
    plan_row = {"plan_id": plan_id, "source_id": source_id, "no_hotel_nights": no_hotel_nights}
    operator = {"operator_code": operator[0], "operator_status": operator[1]} if operator else {}
    conn.on(
        OPERABLE_PLANS_FRAGMENT,
        [plan_row | {"no_hotel_nights_reason": None, "operator_code": None, "operator_status": None} | operator],
    )
    conn.on(PLAN_DAYS_FRAGMENT, [{"id": plan_id, "source_id": source_id, "days": 1}])
    conn.on(TOUR_DAYS_FRAGMENT, [{"source_id": source_id, "duration_days": days}])
    conn.on(OPERABLE_EXCEPTIONS_FRAGMENT, [exception] if exception else [])
    rows = [
        {
            "plan_id": plan_id,
            "day_no": day,
            "room_type_id": room,
            "service_id": service,
            "status": "active",
            "hotel_status": "active",
            "code": "HTL-000001" if room else "SVC-000001",
            "room_type": "Deluxe" if room else None,
            "service_type": service_type,
            "destination_id": None,
            "supplier_code": "SUP-000001",
            "supplier_status": supplier_status,
        }
        for day, room, service, service_type in components
    ]
    conn.on(OPERABLE_COMPONENTS_FRAGMENT, rows)
    spans = [
        {
            "room_type_id": room,
            "service_id": service,
            "currency": "USD",
            "start": date(2000, 1, 1),
            "stop": date(9999, 12, 31),
        }
        for _, room, service, _ in components
    ]
    conn.on(SPANS_FRAGMENT, spans if rated else [])
    return conn
