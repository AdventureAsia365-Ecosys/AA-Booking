"""Per-kind facts for ``booking.job`` (AA-751): expected run time (plan §5 "Booking"), the deploy-gate exemptions
(plan §3, B3) and the deploy-blocking kinds (AA-993 G5).

A running job counts as **overdue** in the backlog metrics (:mod:`app.jobs.metrics`) once its current attempt has run
longer than the policy parameter ``ops_jobs_overdue_factor`` x its expected seconds. Every kind the worker handles must
be listed here (a unit test
compares this map with the handlers the lifespan registers); an unknown kind falls back to ``DEFAULT_EXPECTED_SECONDS``.

Values are generous upper bounds for a healthy run on Dev, not averages: a pull or a single inquiry is a few queries,
one e-mail is one SES call, a retention run is at most 50 batches of 1,000 rows under a 30 s statement timeout.

``DEPLOY_BLOCKING_KINDS`` (AA-993 G5, design D1.4): the deploy gate is unsafe only while a row of one of these
kinds is RUNNING, or QUEUED and due within ``DEPLOY_BLOCKING_HORIZON_SECONDS``. Queued and running rows of every
other kind are reported but no longer block: the worker releases a running job on shutdown and the new task re-claims
it (G4).

``DEPLOY_GATE_EXEMPT``: kinds the deploy gate leaves out of its ``active`` / ``by_status`` / ``by_kind`` counts
(information only since G5). Before G5 these counts decided the deploy; the reasons below date from then.
``bk_b2b_hold_expire`` (AA-973) is not exempt: it is queued only while a B2B hold is due and finishes in seconds, so it
holds a deploy back for one short run at most (DM-11.4 stays the default). ``bk_tour_lifecycle_pull`` (AA-986 L5) is
not exempt either, for the same reason: queued only while the CIS lifecycle outbox has new rows, done in seconds. Same
exemption idea as CIS ``deploy_gate_exempt``; the two lists stay separate until one registry exists (X1).
``bk_noop_sleep`` (AA-993 G4 proof, test-only) is exempt like the CIS ``noop_sleep``. AA-1046: the B2C kinds
(``bk_inquiry_pull``, ``bk_inquiry_process``, ``bk_notify_email``) have no handler any more and leave
``EXPECTED_SECONDS``; the worker cancels a leftover row (``app.b2c.RETIRED_KINDS``). AA-1134 (S283 docs audit): the
retired recurring pull left ``DEPLOY_GATE_EXEMPT`` too. Its exemption existed because the singleton was always queued;
with no handler and no schedule it is never queued again, and since G5 a queued row of a non-blocking kind is
information only, so a leftover row cannot hold a deploy back.
"""

from __future__ import annotations

DEFAULT_EXPECTED_SECONDS = 300

DEPLOY_GATE_EXEMPT: frozenset[str] = frozenset({"bk_noop_sleep"})

# AA-993 G5 (design D1.4): the only kinds whose RUNNING row makes the deploy gate unsafe. The retention runs keep
# no progress checkpoint (they are failed, not released, on shutdown: app.retention.jobs NOT_RELEASED), so a deploy mid
# run would end a run an approval capped; checkpointing them is a follow-up (design Q3). Every other kind is released on
# shutdown and re-claimed by the new task (G4), so its queued / running rows no longer block.
DEPLOY_BLOCKING_KINDS: frozenset[str] = frozenset(
    {
        "bk_retention_job",
        "bk_retention_inbox_redact",
        "bk_retention_notifications",
        "bk_retention_case_text",
        "bk_retention_audit_redact",
    }
)

# AA-993 G5 review: a QUEUED row of a deploy-blocking kind due within this window blocks too. The preflight runs before
# the image build + push and the old task keeps claiming until its SIGTERM minutes later, so it would claim the row and
# be stopped mid-run (a retention run is then failed, the approved run lost). 15 min covers build + push + roll; the
# retention kinds are enqueued due at once (daily schedule, manual run), MAX_ATTEMPTS 1, so a row due later is rare.
DEPLOY_BLOCKING_HORIZON_SECONDS = 900

# Test-only kinds (AA-993 G4 proof), registered only when JOB_TEST_KINDS is on (app.jobs.noop_sleep).
TEST_KINDS: frozenset[str] = frozenset({"bk_noop_sleep"})

EXPECTED_SECONDS: dict[str, int] = {
    "bk_retention_job": 900,
    "bk_retention_inbox_redact": 900,
    # AA-1475 (bk-112): the same runner and cap; daily, a DRY RUN counts only.
    "bk_retention_notifications": 900,
    "bk_retention_case_text": 900,
    "bk_retention_audit_redact": 900,
    "bk_b2b_hold_expire": 120,
    "bk_tour_lifecycle_pull": 120,
    # AA-682 S2 (bk-027): daily, batches of 200 cases / reminders; not exempt (a run takes seconds).
    "bk_case_lifecycle": 300,
    "bk_ops_reminders": 120,
    # AA-1363 (bk-094): daily, the open lines of the B2B trips starting soon (at most 500 cases, one notification
    # each, one transaction); not exempt (seconds).
    "bk_open_lines_alert": 120,
    # AA-1028 R1 slice 2: the CIS tenant account projection into booking.b2b_partners, one run per 5-minute slot while
    # catalog.v_tenant_account_v1 is readable (tens of rows, one transaction); not exempt (seconds).
    "bk_tenant_pull": 120,
    # AA-1093 L3: one tenant's DRY RUN or apply (a dozen counted statements, one transaction); not exempt (seconds).
    "bk_tenant_erase": 300,
    # AA-1029 R4: the catalog bridge (one INSERT ... ON CONFLICT of ~1,000 keys per 15-minute slot) and the cost sheet
    # (every plan with components, one transaction each, batched rate reads); not exempt (seconds to a minute).
    "bk_trip_plan_sync": 120,
    # AA-1473: Booking's tour sync checks (a dozen read-only counts over ~1,000 tours, one READ ONLY transaction), one
    # run per 15-minute slot; not exempt (seconds).
    "bk_tour_sync_check": 120,
    "bk_price_recompute": 600,
    # AA-1037 R4: the agency invoice drafts (one transaction per agency, tens of agencies); not exempt (seconds).
    "bk_saas_invoice_draft": 300,
    "bk_settlement_draft": 300,
    # AA-1037 G4: the overdue agency invoice reminders (at most 500 invoices, one SES call each); not exempt (seconds).
    "bk_agency_invoice_reminders": 300,
    # AA-1361 (bk-084): the per-booking deposit / balance invoices (one hold on a confirm, every confirmed booking once
    # a day; one short transaction per booking); not exempt (seconds).
    "bk_booking_invoices": 300,
    # AA-1074 (bk-045): re-price the unfrozen rate-priced departure costs when sold seats move (one transaction per
    # departure, tens of rows), and e-mail one purchase order (one SES call); not exempt (seconds).
    "bk_departure_cost_recompute": 300,
    "bk_supplier_order_send": 120,
    # AA-1073 (bk-046): once a day, the scheduled departures with a minimum (at most 500 per run, a few statements
    # each) and the allotments due for release (one UPDATE of at most 500 rows); not exempt (seconds).
    "bk_departure_watch": 300,
    "bk_allotment_release": 120,
    # AA-1151 (bk-068): once a day, the published supplier contracts ending within the warning window (one query, a
    # notification per contract not yet announced); not exempt (seconds).
    "bk_contract_expiry_watch": 120,
    # AA-1446 (bk-102): once a day, the published price versions ending within the reminder steps (one query, a
    # notification per version and step not yet announced, then its e-mail); not exempt (seconds).
    "bk_price_version_expiry_watch": 120,
    # AA-1357 (bk-081): one supplier request e-mail (one SES call), and the reminder run queued while a request is
    # due (at most 200 reminders and 200 overdue notices, one transaction); not exempt (seconds).
    "bk_supplier_request_mail": 120,
    "bk_supplier_request_tick": 120,
    # AA-993 G4 proof (test-only, JOB_TEST_KINDS): sleeps up to 3600 s.
    "bk_noop_sleep": 3660,
}


def expected_seconds(kind: str) -> int:
    return EXPECTED_SECONDS.get(kind, DEFAULT_EXPECTED_SECONDS)


def overdue_after_seconds(kind: str, factor: float) -> float:
    """Seconds after which the current attempt of a running job of ``kind`` counts as overdue: ``factor`` x its
    expected seconds. AA-1171: ``factor`` is the pricing policy parameter ``ops_jobs_overdue_factor`` (bk-063, default
    2), read by the caller (:mod:`app.jobs.metrics`); no constant here."""
    return float(factor) * expected_seconds(kind)
