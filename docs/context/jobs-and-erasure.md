# Deferred work (`booking.job`) and tenant erasure

> Detail page of [CONTEXT.md](../../CONTEXT.md): the `booking.job` kinds and the tenant erasure flow.
> Moved from CONTEXT.md on 15/12/2026 (AA-1353), unchanged except that relative links now start from this
> folder; edit it here and keep CONTEXT.md short.

## Deferred work (`booking.job`, O3/O9)

Booking owns its job table `booking.job` (same shape and semantics as CIS `shared.job`, ADR 0003 / 0003a), so
Booking jobs never block the CIS deploy guard. Kinds are `bk_*`. On Dev the worker loop runs inside the
API process as one lifespan background task (never in a request path), one job at a time; overlapping
tasks during a rolling deploy are safe (`SKIP LOCKED`, idempotent handlers).

The table follows the job table DDL template owned by CIS (`AA-CIS-App/shared/jobs/job_table_template.sql`, ADR 0003a
decision 2; caught up by bk-013): Integration Tests render it into a scratch schema and compare `booking.job` with it
through pg_catalog (`tests/integration/test_job_table_template.py`; the only allowed extra is the `bk_inquiry_pull`
singleton index). Runner rules since AA-751 (port of CIS `shared/jobs/queue.py`):

- **Shutdown releases.** The lifespan gives a running job 20 s (`WORKER_STOP_TIMEOUT_S`), then cancels the worker task,
  which puts the job back to `queued` at once (due now, the interrupted attempt not counted, `progress.releases` + 1)
  before the pool closes; the third release fails it. A kind in the worker's `no_release` set is failed at once
  instead (the retention kinds, see below). A job is left to the lease reaper (300 s) only when the process
  dies without a graceful stop.
- **`cancel_requested`** is never claimed; the reaper, a release and a retryable failure end such a job as
  `cancelled` (never back to `queued`). Nothing in Booking sets it yet (no staff cancel endpoint); a running job is not
  interrupted by it.
- **Per-attempt start:** each claim writes `progress.attempt_started_at`; `started_at` keeps the first attempt's time.
- **Backlog checks (AA-751 `app/jobs/metrics.py`; S263 alert diet, AA-1025, `app/jobs/ops_checks.py`).** A second
  lifespan task, next to the worker and only when it runs, reads two values from `booking.job` every 300 s:
  `oldest_queued_age_s` = age of the oldest due queued row without a cancel request (any kind), but **0 while a
  non-overdue job is running** (the worker is serial); `overdue_running` = running rows whose current attempt is older
  than 2 x `EXPECTED_SECONDS[kind]` (`app/jobs/kinds.py`, default 300 s; every handled kind must be listed, a unit test
  checks it). It reads `booking.job` directly (never through the queue), never raises, and is cancelled on shutdown
  before the pool closes. Until S263 these were CloudWatch metrics `AA/Jobs/Booking` with three Infra alarms; now the
  task checks them itself: `jobs_stuck` (> 900 s) and `jobs_overdue` (> 0) publish one e-mail per check per UTC day to
  the platform alerts SNS topic (env `ALERTS_TOPIC_ARN`, task role `sns:Publish`, both from AA-CIS-Infra). The dedupe
  is a ledger row in `booking.job`: kind `bk_ops_alert`, status `succeeded`, idempotency key
  `bk_ops_alert:<check>:<UTC day>` (`queue.record_alert`; a failed publish deletes it, `queue.forget_alert`). No
  worker claims those rows (never queued). The service being down is the Infra alarm `aa-booking-<env>-no-healthy-task`.
  **AA-1171 (bk-063):** both thresholds are pricing policy parameters, section "ops" (Job checks), administrator
  approval: `ops_jobs_stuck_after_s` (seed 900) and `ops_jobs_overdue_factor` (seed "2"), read at every tick
  (`metrics.read_thresholds`; no value in force = the tick is skipped with one warning and no `ops_metrics_sampled`
  line, which the Infra alarm `aa-booking-<env>-worker-silent` counts). `GET /booking/ops/checks`
  (`app/routers/ops_checks.py`) is the check registry the CIS alerts catalogue reads: both checks with the values in
  force and the last alert from the ledger rows; WORKFORCE token of the booking-staff client (any `booking-*` group) or,
  on this route only, of the CIS admin client (`COGNITO_CIS_ADMIN_CLIENT_ID`, group `cis-admin`).
- **Cross-app open-item counts (AA-1389, root ADR 0025 decision 6, contract `workqueue.counts.v1`).**
  `GET /booking/workqueue/v1/counts` (`app/routers/workqueue.py`, `app/workqueue.py`), route class `workqueue`: its own
  verifier, WORKFORCE x {CIS admin client when `COGNITO_CIS_ADMIN_CLIENT_ID` is set, `COGNITO_CRM_STAFF_CLIENT_ID`}
  (the peer clients are never in the staff issuers); the Booking clients, breakglass, academy-web, other pools and the
  self-service scope `aws.cognito.signin.user.admin` are refused (403 `wrong_audience` / `scope_refused`), a query
  string 400 `no_params`, a view-as header 403. The person is resolved read only (`resolve_serve`: the refusal steps of
  `current_staff`, then `booking.staff_users` by `(cognito_iss, cognito_sub)`, no INSERT / sync / `last_seen_at`): no
  Booking role `none`, no row `link_required`, inactive `none`, the admin MFA rule `mfa_required`. Queues = the My work
  tiles (`my_work.tiles_for`) whose keys are in the registry `docs/contracts/rules/workqueue.registry.v1.json` (byte
  copy of the root), counted in one READ ONLY transaction (`statement_timeout` 1500 ms, a savepoint per counter; a
  failed counter answers `available: false`; one 1.8 s deadline for all counters). A queue whose page is not one of the
  person's tabs (`role_tabs.tabs_for`, map `workqueue.QUEUE_TABS`; AA-1390) is neither counted nor sent, so another app
  never links to a page the staff admin hides from them; an unreadable tabs row serves the seed. Switch and limits: the dedicated
  row `booking.settings` key `workqueue` (bk-093; `app/workqueue_settings.py`, admin route `GET|PUT
  /booking/workqueue-settings`, capability `workqueue.approve` = admin only, never a custom role; one action, audited
  in `booking.audit_logs`, clamped 1-120 per person and 10-3000 per peer client a minute; the admin edits it on
  Settings > General). Off when the row cannot be read, and off outside dev / test / local until root ADR 0025 Phase B
  (`PHASE_B_LIVE`). Rate windows in memory per task (429 `rate_limited`), both checked before either is counted. The
  CRM peer client id has a Dev default only in dev / test / local; other environments set it in the task definition.
- **The other direction: what waits for this person in the other apps (AA-1390, root ADR 0025 decision 6).**
  `GET /booking/today/peers` (`app/routers/today_peers.py`, `app/workqueue_peers.py`), any signed-in staff member, no
  parameters, `no-store`: `{peers: [{app, state, checked_at, age_s, queues}]}` for `cis` and `partner`. Booking sends the
  person's own verified access token (`request.state.workforce`, set by `current_staff`; never the raw header) to a
  configured origin and a fixed path, with `Authorization`, `Accept` and the constant `User-Agent: aa-booking-relay` only
  (the web ACL blocks a request without a user agent: `NoUserAgent_HEADER`), no redirect, no Sentry trace headers
  (`trace_propagation_targets=[]`). CIS verifies it again and decides what the person may count; Booking never recounts.
  **Zero calls, checked before the cache:** relay off, unreadable, or outside dev / test / local before Phase B
  (`disabled`); a peer without registry keys, the CRM today (`none`); view-as (`view_as`); no verified token, a client
  other than booking-staff, preview, or the self-service scope (`unavailable`). **Answers:** `ok`, `partial` (a queue
  without a number), `none` / `link_required` / `mfa_required` (no counts), all kept `relay_fresh_s`; a timeout, 5xx or
  bad body shows the last counts as `stale` for at most `relay_stale_max_s`, then `unavailable`; 429 is `rate_limited` and
  waits for Retry-After; 401, 403 and `workqueue_disabled` drop the kept counts. Unknown is never 0. Cache per process,
  keyed by the verified person, client, `amr` factors and peer; loads that arrive together share one call. Switch and
  limits: the same settings row (bk-113), `relay_enabled`, `relay_fresh_s` 10-300, `relay_stale_max_s` 0-900,
  `relay_timeout_ms` 500-3000 (one total limit, the wait for a slot included), `relay_max_parallel` 1-32 per peer. In
  `PUT /booking/workqueue-settings` they are optional: one left out keeps its stored value; a missing `relay_enabled` is
  off. Log lines `workqueue_peer_read` / `workqueue_peer_not_asked`: never a token, name, e-mail, count or body.
- **Deploy gate (AA-751 B3/B4; meaning changed by AA-993 G5, design D1.4).** `GET /booking/ops/deploy-gate`
  returns `{active, by_status, by_kind, safe_to_deploy, exempt_kinds, blocking_kinds, blocking_running, blocking_due,
  blocked_by}`.
  `safe_to_deploy` is false only while a row of a kind in `DEPLOY_BLOCKING_KINDS` (`app/jobs/kinds.py`: the retention
  kinds, which keep no checkpoint and are failed instead of released on shutdown) is **running**, or **queued and due
  within 15 min** (`blocking_due`, `DEPLOY_BLOCKING_HORIZON_SECONDS`: the preflight runs before the image build, and the
  old task would claim it before its SIGTERM). Queued / running rows
  of every other kind no longer block (the worker releases a running job on shutdown, the new task re-claims it); they
  stay in `active` / `by_status` / `by_kind` as information, kinds in `DEPLOY_GATE_EXEMPT` (`bk_noop_sleep`,
  test-only; the retired B2C pull left the list in AA-1134) not counted there. Booking does not read CIS rerun waves. The
  `preflight` job of `deploy-dev.yml` (logic in
  `.github/scripts/booking-deploy-preflight.sh`, tested with stub `aws`/`curl` by
  `backend/tests/unit/test_deploy_preflight_script.py`) skips the gate only when the service has no task running,
  pending or desired; a task that is starting (none running, one pending or desired) blocks; otherwise it blocks the
  deploy unless `safe_to_deploy` (the error names `blocked_by`). Every block can be lifted by a `workflow_dispatch` `override_running_jobs` reason;
  an unreachable gate blocks too. Pushes that only touch `backend/tests/**`
  do not deploy.

| Kind | What |
|---|---|
| `bk_inquiry_pull` | Recurring singleton (every ~60 s): reads `tripplanner.v_inquiry_outbox`, anti-joins `booking.inbox_events`, inserts new rows `ON CONFLICT DO NOTHING`, queues one process job each. `booking.inbox_cursor.safe_id` is only a scan bound, advanced behind a 600 s window (contract rule 4). |
| `bk_inquiry_process` | Validates v1/v1.1/v1.2/v1.3/v1.4 (v1.3, AA-986 L6: each leg and day says `available` + `reason` + `reason_detail`; legs of stops whose tour AA no longer serves come last with `available: false`, parsed onto `Leg.available` / `reason` / `reason_detail` and kept in the snapshot (`days`, and per leg position under `legs`), not stored on `trip_case_legs` yet — the per-leg column + quote/hold guard are slice L5; until then the intake summary, audit row and staff notification carry `legs_unavailable` (count per reason) and the "new inquiry" e-mail marks each such tour); each leg gets the catalog tour key `(source_system, source_id)` from the v1.2 payload or by resolving `source_tour_id` against `catalog.v_tour` (null when unresolved; AA-830); creates a **lead** customer (`verified = false`, never merged into an existing customer; `needs_merge_review` + `merge_candidate_id` on an email/phone match) — except a **signed-in traveller** (v1.4, AA-908: `customer.identity` + `verified` + email, `Contact.signed_in`), who resolves to one **verified** customer: the identity's customer in `customer_identities` (bk-024), else the verified customer with that email (the identity is attached), else a new `verified = true`, `source = 'traveller_signin'` customer with name + token email only (no phone); an archived customer's identity is re-pointed; unverified `tripplanner_lead` / `manual` customers with the same email and no candidate get `needs_merge_review` + `merge_candidate_id` = that customer, never merged (summary `signed_in` = identity / email / created, `leads_flagged_for_review`, `customer_blocked`; nothing about the identity is logged; the identity must come from `COGNITO_EXTERNAL_ISSUER` over https, else the row is `failed`; one advisory lock per identity serialises concurrent sends; a blocked customer still gets the case and the notification says "Customer is blocked."), the trip case + legs, a staff `notifications` row (+ one `bk_notify_email` job for it, same transaction) and an audit row; marks the inbox row `processed`. `customer: null` or no email/phone → `parked`; invalid → `failed`. |
| `bk_retention_job` | AA-825 TTL (data standards §7, E3): deletes finished jobs past their window — `succeeded` 30 d; `failed` / `cancelled` 90 d (policy parameters `retention_job_succeeded_days` / `retention_job_failed_days`, S279); every batch of both parts archived to S3 first (`s3://aa-cis-bronze-<acc2>/archive/booking/job/yyyy/mm/`, gzipped JSON Lines, one object per part, batch and UTC month; a failed put deletes nothing); `queued` / `running` never. Rows referenced by a FK are never deleted. |
| `bk_retention_inbox_redact` | AA-825 / DM-6.6: 90 d after `received_at`, rebuilds `inbox_events.payload` from an allowlist of the contract's non-PII keys (`customer.name` / `email` / `phone` and `itinerary.custom_days[].note` nulled, any other key dropped, non-object parts nulled, so a failed non-conforming payload keeps no PII either) and replaces a failed row's `error`; sets `redacted_at` (bk-012). Row, `idempotency_key`, `contract_version`, status kept (dedupe unchanged); rows still `received` are skipped and counted. Nothing deleted, nothing archived. AA-969 (root ADR 0019 d16): a row whose trip case belongs to the pilot tenant is left out (`app/pilot.py`, result `pilot_tenants_skipped`). |
| `bk_retention_notifications` | AA-1475 (bk-112): deletes a notification 90 d after its latest read (`notification_reads`; its read rows go with it) or, never read, 180 d after it was made (`retention_notification_read_days` / `_unread_days`). The row of a contract or price version end reminder (`reminder_key` `expiring:<day>` / `ending:<day>:<step>`) stays until that day has passed: it is what stops the reminder and its e-mail from being sent again. |
| `bk_retention_case_text` | AA-1475 (bk-112): redacts the free text of a trip case that is closed (`completed`, `cancelled`) or never sold, 365 d (`retention_case_text_days`) after the later of the trip end and the last change of the case, its versions or its supplier bookings; never with a draft / issued agency invoice or a received / approved supplier bill. `trip_cases.notes` + `inquiry_snapshot`, the status notes, and the supplier bookings' `notes`, `voucher_note`, `cancel_reason` (`app/retention/case_text.py`). Case, versions, invoices, payments, bills and payouts stay. |
| `bk_retention_audit_redact` | AA-1475 (bk-112): after 730 d (`retention_audit_redact_days`) the `before` / `after` of a trip case or trip check edit in `audit_logs` become `{"redacted": "retention"}`, `entity_label` NULL, `summary` `[redacted]`; the row stays. Scope is the closed list of `booking.retention_audit_in_scope`: a row of money or an approval keeps its values. |
| `bk_tour_lifecycle_pull` | AA-986 L5 (root ADR 0015, Q4): queued by a maintenance hook only when `catalog.v_tour_lifecycle_outbox` (CIS 274, feature-detected) has a row `booking.inbox_events` lacks (idempotency key per UTC minute). One transaction per batch of 200: each new event goes into the inbox (source `cis`, contract `catalog.tour`, the producer key; `ON CONFLICT DO NOTHING`) and is applied: `retired` → one staff notification `tour.retired` (shared queue) per open trip case using the key (leg, the case's own key, or an item of a live version) and per trip plan (with its confirmed bookings on future departures, and its active B2B holds, which can no longer be confirmed: the text tells staff to contact the agency, `data.active_hold_list` names them); `restored` → `tour.reinstated` to the same, only when a retirement was notified (read from the audit row `catalog.tour.retired`, as notifications expire); `paused` / `superseded` → nothing. AA-1128: each text names the tour by its title (`catalog.v_tour`, else the newest trip case itinerary line of the key, the key only as a last resort; `data.tour_title`). Nothing is cancelled or changed. `inbox_cursor.safe_id` advances behind a 600 s window (contract rule 4). Not deploy-gate exempt (seconds). |
| `bk_tenant_pull` | AA-1028 R1 slice 2 (root ADR 0019 d1 / d9): queued by a maintenance hook once per 5-minute slot while `catalog.v_tenant_account_v1` (CIS 357, feature-detected) is readable; `not_configured` without `COGNITO_M2M_CRM_CLIENT_ID`. One transaction: every CIS tenant except kind `internal` gets one `booking.b2b_partners` row (name, `active` only while in service with `trade.book`, else `suspended`; `m2m_client_id` = the AA-Partner client; USD on insert); a changed row is updated; a row it projected before whose tenant left CIS is suspended (never deleted); adoption guard: a staff-registered row (`projected_at` NULL) whose tenant CIS does not hold (CRM-seeded agencies, the AA-972 synthetic partner) is left untouched and staff-editable, counted `awaiting_cis`, and adopted once CIS holds the tenant; `projected_at` (bk-037) marks every row it derived from a CIS tenant; one audit row per change (`system:bk_tenant_pull`). Not deploy-gate exempt (seconds). |
| `bk_tenant_erase` | AA-1093 L3 (bk-057, contract tenant.erasure.v1, tech lead decisions D3 / D8): the Booking step of the tenant offboarding erasure, `app/b2b/tenant_erase.py`. Queued by the `EraseSchedule` hook once per 5-minute slot while `catalog.v_tenant_erasure_v1` (CIS 410, feature-detected) is readable: for the newest row of each request `WHERE app = 'booking'` whose step is `active` and past its `not_before`, one job per (request, round, phase) for phase `dry_run`, `apply` (only with an `approved_plan_hash`) or `verify` that has no report yet (idempotency key `bk_tenant_erase:<request>:<round>:<phase>`). The job reads the request again (a moved round or phase is `superseded`, no report) and appends one report (`ok` / `blocked` / `refused` / `failed` with a code). The apply also needs the kill switch `TENANT_ERASE_APPLY_ENABLED` (default off: `refused` / `apply_disabled`). Without the view: the CLI only. See "Tenant erasure". Not deploy-gate exempt (seconds). |
| `bk_trip_plan_sync` | AA-1029 R4 (root ADR 0005 d3 / d7): queued by a maintenance hook once per 15-minute slot while `catalog.v_tour` is readable. One transaction: every catalog key without a plan gets one (`sellable = false`, `synced_at`, `created_by` NULL; `INSERT … ON CONFLICT DO NOTHING`); a staff plan of a key in the catalog gets `synced_at` once; a plan whose tour left the catalog is left alone. With `catalog.v_tour_price_reference_v1` readable (feature-detected), the CIS source price text is kept on the plan with the parsed amount / currency (reference only), a changed text clears the review; with `catalog.v_tour_price_reference_v2` (CIS 402, AA-1091) readable it is read instead, and CIS's confirmed or parsed structured reference replaces the parse (a needs-review value keeps the text only, no amount, AA-1128). One audit row per run that changed something (`system:bk_trip_plan_sync`, `trip_plan.synced`). Then the season calendar step (AA-1091 bk-055, AA-1128 bk-059): up to `season_sync_batch_size` plans without a calendar get their first day's destination calendar, each catalog read cut at `season_sync_read_timeout_seconds`; a plan without a result waits `season_sync_recheck_days` or a CIS lifecycle event of its tour before it is read again (bk-075 `booking.season_sync_checks`, count `deferred`); a skipped or cut step answers `outcome: degraded` with `degraded: ["calendars"]` (the job row stays `succeeded`; its result and a warning log line say degraded). Not deploy-gate exempt (seconds). |
| `bk_price_recompute` | AA-1029 R4 (root ADR 0005 d3, ADR 0019 b15): queued by a maintenance hook whenever the watermark of its inputs moves (approvals, contract / rate / plan edits, component count, the UTC day; key = its hash). For every plan with a component or a computed row, one transaction each: the cost sheet (see "Tour price chain"), hand rows kept, the set stored only when it changed (audit `trip_plan.prices_recomputed`, dated history `cost_sheet`). A plan that fails is counted and the run raises at the end (retried; the others are stored). Payload `{plan_id?}`. Not deploy-gate exempt (seconds to a minute). |
| `bk_case_lifecycle` | AA-682 S2 (bk-027): queued once per UTC day by the `OpsDailySchedule` hook (first pass at or after 01:00 UTC, key `bk_case_lifecycle:<UTC date>`). Moves open sold cases along the travel dates (`pre_departure`, `on_trip`, `completed`; see "Trip checks and the case lifecycle"), one gate notice `trip_case.gate_blocked` per blocked case / target / reasons (`notifications_reminder_uq`), and clears emergency contacts + check notes at trip end + 90 days. Batches of 200 cases, `FOR UPDATE SKIP LOCKED`, a savepoint per move. **DRY RUN first** (DM-7.2): a manual run is a DRY RUN unless `dry_run: false`; the scheduled run stays a DRY RUN until one live run over every case (no `case_ids`) has succeeded. Payload `{trigger, dry_run?, case_ids?}` (ids only, ≤ 50); result = mode, ops date + zone, move counts, moved / blocked case codes (≤ 50), cleared counts. Runs readable at `GET /booking/case-lifecycle/runs`. Not deploy-gate exempt (seconds). AA-969 (root ADR 0019 d16): the clearing never touches a case of the pilot tenant (`party_tenant_id`). |
| `bk_ops_reminders` | AA-682 S2: same daily hook and key pattern. Notifications only, each once (`reminder_key`, `ON CONFLICT DO NOTHING`): `supplier_booking.waiting` (requested more than `supplier_answer_days` ago; to the requester, else the shared queue; again after a re-request) and `trip_check.due` (open check due within `trip_check_reminder_days` or overdue; to the assignee, else the shared queue; again when the due date changes). S3 (bk-028): `payment.due_soon` (a schedule row of a sent invoice due within `payment_due_soon_days`) and `invoice.overdue` (past due, at the steps of `payment_overdue_reminder_days` [1, 7], the highest step reached), each one staff row (the case's sales owner, else the shared queue) + one customer My Trips row (no e-mail); read in the ops time zone. S4 (bk-030): `supplier_bill.due` (a received or approved bill due within `supplier_bill_due_soon_days`, then once more when overdue; shared staff queue). Never writes money. Not deploy-gate exempt. |
| `bk_open_lines_alert` | AA-1363 (bk-094): queued once per UTC day by the `OpenLinesDailySchedule` hook (first pass at or after 01:00 UTC, key `bk_open_lines_alert:<UTC date>`), or by staff (`POST /booking/open-lines-alert/runs` `{dry_run, case_ids}`, ops.write, a DRY RUN by default). B2B trips before travel (confirmed, supplier confirming, pre-departure) starting within `open_lines_alert_days` (14) with a blocker of `v_trip_case_supply_blockers` or, once the reconfirmation window opened, a booking not reconfirmed: one staff notification `trip_case.open_lines` per trip and ops day (`reminder_key` `open_lines:<ops date>`, shared queue) naming the lines (at most 10). Scheduled runs are live (an alert only). Payload ids only (`trigger`, `dry_run`, `case_ids` ≤ 50); result = mode, ops date, window, counts, case codes. Runs readable at `GET /booking/case-lifecycle/runs`. Not deploy-gate exempt (seconds). |
| `bk_saas_invoice_draft` | AA-1037 R4 (root ADR 0019 d9): the software-fee drafts of a month (payload `period` YYYY-MM, optional `tenant_id`): every live subscription (active, past_due) of `catalog.v_tenant_billing_v1` (CIS 377; `skipped` without it) gives `subscription` / `extra_seats` lines on the agency's draft (AA-1116 S284: a per-seat plan's seats above its included seats on the `extra_seats` line, at the plan's extra-seat price, else the seat price; the CIS quote's rule) (one live invoice per agency, kind, period start and currency); a plan without a price gives a zero line (`price_missing`); a re-run replaces the job lines of a draft and leaves an issued invoice alone. Queued daily by `DraftSchedule` for the current month (key per month) and by staff (`POST /booking/agency-billing/runs`). One transaction per agency; a failing agency is counted and the run raises at the end. Not deploy-gate exempt (seconds). |
| `bk_agency_invoice_reminders` | AA-1037 extras G4: once a day (`ReminderSchedule`, key per day; payload `day`), the overdue issued agency invoices with a balance (at most 500): per invoice the highest step reached (`agency_reminder_steps_days` + the credit stop at `suspend_after_days`) not yet in `booking.agency_invoice_reminder` is e-mailed (outside prod to the staff inbox) and recorded, or recorded `skipped` without a billing e-mail. No `SES_FROM_ADDRESS` (or no staff inbox outside prod): `skipped`, nothing written. A failed send is counted, the others are kept and the run raises (retried); a sending pause fails it. Not deploy-gate exempt (seconds). |
| `bk_settlement_draft` | AA-1037 R4, fees only since AA-1361 (bk-084): the tour settlement drafts of a month (default: the closed month): one `cancellation_fee` line per booking cancelled before the period end (the fee less what was billed on any invoice, monthly or per booking; a credit when negative), one `cancellation_fee` line per adjustment of that fee (AA-1426, `b2b_cancel_adjustments`: a DMC confirmed its fee later; `source_cancel_adjustment_id`, neutral text) and one `departure_fee` line per approved departure fee; one live line per (hold, role) and per adjustment, so nothing is billed twice and an unbilled earlier event lands on the next run. A confirmed booking's deposit / balance / full are per-booking invoices (`bk_booking_invoices`). Queued daily by `DraftSchedule` for the previous month, by staff, and for one agency's current month when a cancellation fee is adjusted. Not deploy-gate exempt. |
| `bk_booking_invoices` | AA-1361 (bk-084; Jira PR-33 steps 4, 5, 7, business owner decision D4c of 04/12/2026: the deposit deadline follows the DMC and AA applies it again to the agency): per-booking agency invoices, written and issued by the job (`agency_invoice.source_hold_id`, one line each, AAT- numbers). **Terms** (`app/agency_billing/booking_terms.py`): the supplier contracts whose rates priced the booking (`b2b_quote_lines.supplier_rate_ids` and the tour parts' `b2b_quote_line_parts.supplier_rate_ids` → `supplier_rates` → `supplier_contract_terms`, bk-060) give the highest deposit %, the earliest deposit due day (AA confirmation day in the ops time zone + the fewest `deposit_due_days`) and the earliest balance date (the most `balance_due_days_before`), each recorded with the contract that set it; a value no contract sets is the **AA default** (the agency's deposit % and balance days, agency + tour > tour > agency > default; the deposit due `agency_deposit_due_business_days` business days after the confirmation, pricing policy, finance, seed 3; Mon-Fri in the ops time zone, SQL `booking.b2b_answer_due`); credit terms after the service never give the agency credit. Each invoice keeps what it used in `agency_invoice.terms_basis` (`conf:commercial`, staff only: shown as "DMC terms: <supplier>" or "AA default" on the staff invoice and on the case's Agency booking section, `GET /booking/b2b-desk/bookings/{ref}/payment-terms`; never in booking.b2b.v1). The **deposit** when AA confirms, due on the deposit due day; the **balance** issued `settlement_due_days` before the balance date and due on it; one **full** invoice for a late booking (the balance invoice day is on or before the confirmation, or no departure), due on the later of the deposit due day and the balance date; a 0 % deposit gives one full invoice on the balance invoice day. Every due date lies between the issue day and the day before departure. A voided per-booking invoice comes back as a **draft** for finance (never a second automatic issue). A configuration refusal (no billing entity, no terms, a currency not enabled) rolls the booking back and is counted in `blocked` (tried again next run); another error is counted and the run raises (retried). Queued by the confirm in its transaction (payload `hold_id`, key per hold) and once per UTC day by `BookingInvoiceSchedule` (balances, catch-up). Overdue invoices follow `bk_agency_invoice_reminders` (e-mails, then the credit stop pauses new holds); nothing cancels a booking for an unpaid invoice. When a booking is cancelled, the cancel transaction voids its unpaid issued per-booking invoices and deletes its per-booking drafts (actor `system:agency_billing`, fixed reason; one with an approved or waiting payment stays for finance), so a cancelled booking gets no reminder or credit stop and the monthly `cancellation_fee` line bills the whole fee. Not deploy-gate exempt (seconds). |
| `bk_departure_cost_recompute` | AA-1074 (bk-045): queued by a maintenance hook whenever the watermark (per departure with an unfrozen rate-priced shared cost: sold seats and newest hold / hold line change; the newest rate change) moves; key = its hash. One transaction per departure: each active, unfrozen `rate` cost re-reads the band for the sold seats; a pending booking behind it follows (net, pax, day). Audit `departure_cost.repriced`. Payload `{departure_id?}`. Not deploy-gate exempt (seconds). |
| `bk_departure_watch` | AA-1073 (bk-046): queued once per UTC day by `DepartureDailySchedule` (first pass at or after 01:00 UTC, key `bk_departure_watch:<UTC date>`) and by staff (`POST /booking/b2b-desk/departure-checks/runs`, key per UTC minute; `dry_run` reports only). Scheduled departures with a minimum, not started, at most 500 per run, `FOR UPDATE SKIP LOCKED`: sold >= minimum → `guaranteed` (audit, event); else on or after the decision date and not stamped → `at_risk_at` (event `departure.at_risk`, one staff notification per departure, audit). Not deploy-gate exempt (seconds). |
| `bk_contract_expiry_watch` | AA-1151 (bk-068) + AA-1177 (bk-074): queued once per UTC day by `ExpiryDailySchedule` (first pass at or after 01:00 UTC, key `bk_contract_expiry_watch:<UTC date>`; payload `day`, `dry_run`). One transaction: a staff notification `contract.expiring` (`reminder_key` `expiring:<valid_to>`) for every published supplier contract ending within `contract_expiry_alert_days` not announced for that end date. Then, outside it, the contract expiry e-mail to the active staff of `contract_expiry_mail_roles` (recorded per message on the notification, `data.mail`, never returned by the notifications API; see "Add-on offers"); result `mail`. A failed send is counted, the others kept, the run raises at the end (retried); a sending pause fails it. Not deploy-gate exempt (seconds). |
| `bk_price_version_expiry_watch` | AA-1446 (bk-102): queued once per UTC day by `price_version_expiry.ExpiryDailySchedule` (first pass at or after 01:00 UTC, key `bk_price_version_expiry_watch:<UTC date>`; payload `day`, `dry_run`). One transaction: a staff notification `price_version.ending` (`reminder_key` `ending:<last day>:<step>`) for every published price version whose last travel day is within the earliest step of `price_version_reminder_days`, no later published version following it, at the step it reached that day, once. Then, outside it, one e-mail per announcement to the staff whose role makes price versions (recorded on the notification, `data.mail`); result `mail`. A failed send is counted, the run raises at the end (retried). Not deploy-gate exempt (seconds). |
| `bk_allotment_release` | AA-1073 (bk-046): same daily hook and staff run. Stamps `released_at` on the allotments in force whose release date (`start_date - release_days_before`, UTC day) is today or earlier (at most 500, `SKIP LOCKED`); the trigger emits `allotment.released`; one audit row each. Not deploy-gate exempt (seconds). |
| `bk_supplier_order_send` | AA-1074 (bk-045): one per Send of a purchase order (key per order and press). E-mails the order's snapshot through SES (outside prod to the staff inbox), then marks it `sent` and requests its pending lines; a permanent SES refusal (or no sender / staff inbox) puts the order back to `draft` with `send_error`; throttling retries. At least once (a worker dying after SES accepted re-sends). Not deploy-gate exempt. |
| `bk_noop_sleep` | AA-993 G4 proof, **Dev only**: registered only when `JOB_TEST_KINDS` is truthy (`Settings.job_test_kinds`; AA-CIS-Infra sets it on the Dev task). Sleeps `payload.seconds` (1..3600) in 5 s steps, writes `progress.slept_seconds` each step and resumes from it after a release; a cancel request (`cancel_requested`, SQL only) ends its own row `cancelled`. Port of CIS `noop_sleep`. Deploy-gate exempt; never deploy-blocking. Touches nothing else; the serial worker runs nothing else while it sleeps. |
| `bk_b2b_hold_expire` | AA-973: queued by a worker maintenance hook only while a B2B hold is due (idempotency key per UTC minute, no row otherwise); moves due `active` holds to `expired` in batches of 500 (`FOR UPDATE SKIP LOCKED`, at most 20 batches). Idempotent; reads never wait for it. Not deploy-gate exempt (a run takes seconds). Each status write emits `hold.expired` (bk-022 trigger). |
| `bk_notify_email` | One per new inquiry notification (idempotency key `bk_notify_email:<notification_id>`): reads the notification, trip case, lead customer, legs and (live, soft) the CIS `catalog.v_tour` titles/countries, sends one e-mail to `STAFF_NOTIFY_EMAIL` through SES; result `{outcome: sent, message_id, ...}`. Not configured → `skipped` with the reason; an SES refusal that cannot change (rejected, sender not allowed, paused) fails at once, throttling / network errors retry with backoff. At least once: a worker that dies after SES accepted the message re-sends it. |

**The pilot tenant** (AA-969 part 2, root ADR 0019 d16, `app/pilot.py`): the one real agency allowed on Dev for at
most 8 weeks, read from the CIS contract view `catalog.v_tenant_account_v1` (`is_pilot`, feature-detected). The
clean-up paths that change tenant data on a schedule skip it: `bk_case_lifecycle`'s clearing of trip-check contacts
and notes, `bk_retention_inbox_redact` (an inbox row whose trip case is the pilot tenant's) and the three AA-1475 kinds
(its cases, and notifications and audit rows about anything of it, `booking.tenant_erase_scope`). Fail-closed (logged
`pilot_view_unreadable`) when the view is unreadable: the pilot is unknown, so the clearing is skipped that run and the
retention run stays a DRY RUN (`pilot_unknown`). The other
kinds do not clean up tenant data (job-row retention, hold expiry, projections, reminders, the case moves).

Retention runs (every kind, `app/retention/jobs.py`, DM-7.2): a manual run is a **DRY RUN** unless it says
`dry_run: false` with `max_rows` (the approved count); the worker queues one `trigger: schedule` run per kind per UTC day
(maintenance hook, first pass at or after 19:00 UTC), which stays a DRY RUN until a live run of the same windows
succeeded, then runs live unless the candidates exceed 2x the last live run (floor 1,000): then **held** (nothing
written, a notification to each active admin). Batches of at most 1,000 rows (keyset on `(ts, id)`, `FOR UPDATE SKIP
LOCKED`, 30 s statement timeout), at most 50,000 rows per run, `max_attempts = 1` and **not released on shutdown**
(the run keeps no progress checkpoint, so a second run could exceed the approved `max_rows`; a shutdown fails it at
once, the next run counts afresh), one advisory lock per kind. Every run writes its counts to the job result **and** one `booking.audit_logs` row
(`entity_type = 'retention'`, action `retention.dry_run|live|held|failed`); the last live run is read from the audit log.
**Dry-run switches (AA-1475).** `retention_notifications_dry_run`, `retention_case_text_dry_run` and
`retention_audit_dry_run` (Pricing > Policy, administrator approval, seeded on) keep every run of their kind a DRY RUN,
whatever it asks; a live request answers 409 `retention_dry_run_on`. Switching one off only lets an approved manual live
run through (scheduled runs still wait for it). These kinds take no manual override. The bk-112 guards check the case
text and audit writes again row by row: a running job of the kind (`booking.retention_redact` = its id), the switch off,
the row past the window in force. Booking holds no legal hold: check `crm.legal_hold` before a live run.
The archive needs the task role to hold `s3:PutObject` on `archive/booking/*` (AA-CIS-Infra
`booking_ecs_task_retention_archive`, S251); without it a live run of `bk_retention_job` with any candidates fails
before deleting them. A **manual override** run (`POST /booking/retention/runs` with `older_than`, payload `trigger:
manual_override`, AA-825 S251, like CIS since S239) replaces every part's window by that UTC date so the delete /
archive / redaction path can be proven on Dev before rows age. The gate **fails closed**: it reads the raw process
environment (never `Settings.environment`, whose default is dev) and needs `ENVIRONMENT` dev / test / local **and**
`RETENTION_OVERRIDE_ENABLED=true`, which only the Dev task definition sets (AA-CIS-Infra `booking.tf`); unset or empty
refuses. Cutoff at least 7 days old, DRY RUN unless `dry_run: false` with `1 <= max_rows <= 1,000` (refused, not
capped; 422 from the API, a failed job otherwise); the status says `override.enabled` for this deployment. It is never "the last live run" (scheduled runs stay DRY RUN, the 2x rule ignores it); the
status shows it in its own `override` bucket and the audit summary starts with `override older_than <date>`.

## Tour sync checks (`bk_tour_sync_check`, AA-1473; root check register `docs/ops/check-register.json`)

After tours change in CIS, what Booking derives from them must follow (trip plans, plan days, hotel assignments,
reference prices, the lifecycle events read). Booking runs these checks itself: one read-only SELECT per file in
`backend/app/ops/tour_sync_checks/` (header format of the root `tools/tour-sync/README.md`: `id`, `compares`,
`needs_empty_queue`, `repair`, optional `datasets` and `gate`), run by the job `bk_tour_sync_check`
(`app/ops/tour_sync.py`). Until AA-1473 the root tool held the same queries and the agent ran them by hand in this
container; that duplicate is gone, and the root `tools/tour-sync/check.py` only reads the newest result of this kind
from `booking.job` (its check `booking_scheduled_job.sql`).

- **Schedule.** The maintenance hook `CheckSchedule` queues one run per 15-minute slot (key `bk_tour_sync_check:slot:<n>`,
  the slot of `bk_trip_plan_sync`) while `catalog.v_tour` is readable. Not deploy-blocking, not exempt (seconds).
- **A run** reads every check in one READ ONLY transaction under a 60 s statement timeout; a check passes at 0 (its
  `count` column, summed over its rows). A query error raises, so the runner retries (3 attempts); a count above 0 is
  a finding: the job succeeds with `result.result = FAIL`.
- **Soft-key orphans (DM-4.2).** `app/ops/soft_keys.py` renders one `soft_key_<name>.sql` per key of the contract
  register `docs/contracts/rules/soft-keys.v1.json` whose consumer is `booking` (byte copy of the root file; the root
  `check_contracts.py` M1 keeps it identical). An orphan is a keyed row matched by neither `catalog.v_tour` nor
  `catalog.v_tour_retired` (a retired tour is a known tombstone, not an orphan). Today: trip plans and trip case legs.
  These checks say `gate: no`: reported with their count (`result` `INFO`), never a `FAIL` of the tour sync check,
  until the register flips them once the Dev count is 0. Regenerate after a register change:
  `python -m app.ops.soft_keys --write` (from `backend/`); a unit test fails on drift or a hand edit.
- **Prices after a Replace (AA-1493).** `booking_provisional_price_before_replace` (`gate: no`) counts the plans of tours
  whose CIS version was replaced and whose provisional price (`price_hint_*`, no valid b2b row) was set earlier and is not
  the reference price now. The time of the price is its newest audit row, else the plan's creation.
- **Result** (`booking.job.result`): `result` `PASS` / `FAIL`, `failed` (gated checks above 0), `checked`, and per check
  `id`, `count`, `result` (`PASS` / `FAIL` / `INFO`), `gate`, `datasets`. Counts only, never a row value.
- **Tests.** Unit `tests/unit/test_aa1473_tour_sync_job.py`; on PostgreSQL every shipped check runs as role `booking`
  (`tests/integration/test_aa1473_tour_sync_job.py`, stand-ins for the CIS views the base stub lacks).

## Tenant erasure (AA-1093 L3, bk-057; root plan `docs/audits/2026-11-13-S279-session/aa1093-plan.md` Part 2)

When an agency leaves, the CIS `tenant_erasure_saga` (orchestrator, root ADR 0019 d1; contract `tenant.erasure.v1`,
root `docs/contracts/tenant.erasure.v1.openapi.yaml`) asks every app to erase its data after the exit window. Booking
reads its request rows from `catalog.v_tenant_erasure_v1` (`WHERE app = 'booking'`) and answers through
`booking.v_tenant_erasure_report_v1`: a DRY RUN (`dry_run`), after the tech lead approved the combined fingerprint an
apply (`apply`), then a census (`verify`). **Booking anonymises, it does not delete (D3)**: one transaction per tenant,
as role `booking`. The agency's footprint is `booking.tenant_erase_scope(tenant)` (bk-057): its B2B cases and their
checks, supplier bookings and versions, its partner row and the partner's quotes, holds, desk bookings, cancellations
and departure fees, its agency invoices and their payments.

| Table (action) | What changes |
|---|---|
| `trip_cases` (redact) | `notes`, `inquiry_snapshot` of the agency's B2B cases -> NULL |
| `trip_case_status_history` (redact) | the status notes of those cases (a cancel reason) -> NULL |
| `supplier_bookings` (redact) | `notes`, `voucher_note` -> NULL; a `cancel_reason` -> `[redacted]` (the bk-026 CHECK keeps one on a cancelled row) |
| `trip_case_checks` (redact) | emergency contact name / phone and note -> NULL, `cleared_at` stamped; a custom check's `title` -> `[redacted]` |
| `b2b_cancellations` (redact) | `waive_reason` -> `[redacted]` (the one move the bk-047 guard allows) |
| `agency_invoice` (redact) | `staff_note` -> NULL, `void_reason` -> `[redacted]` |
| `agency_payment` (redact) | `note` -> NULL, `reject_reason` -> `[redacted]` (bk-057 branch of the payment guard) |
| `notifications` (redact) | about any row of the footprint: `title` -> `[redacted]` (titles name the agency or a check), `message` -> NULL, `data` -> its `reminder_key` only |
| `b2b_partners` (anonymise) | `agency_name` -> `Erased agency <first 8 characters of the tenant id>`, status `suspended` |
| `audit_logs` (redact) | of any row of the footprint: `before` / `after` -> `{"redacted":"tenant_erased"}`, `entity_label` -> NULL, `summary` -> `[redacted]` (a staff summary carries a cancel reason or a check title) |

**Kept** (action `keep`, counted, never written; accounting exception, DM-7.1): quotes, holds, desk bookings,
cancellations, departure fees, agency invoices with their number, amounts and bill-to snapshot, invoice reminders,
agency payments with their amounts, references and decision. **Manual step after verify** (no grant for role
`booking`, DM-7.1 and the root DSAR runbook section 3): `b2b_desk_bookings.override_reason` and
`departure_fees.note` of the agency are set to `[redacted]` by a reviewed bk_owner DB Migrate run-script. Not covered
(stay as they are): trip case version and itinerary text (locked once approved or sent, bk-005; B2B versions hold
tour titles), operations file names. Each apply writes one `audit_logs` row `tenant.erased` (entity `tenant`, plan
hash, round, rows); an apply report `ok` makes `bk_tenant_pull` skip the agency (`erased_skipped`), so the CIS name is
never written back while CIS still holds the tenant (CIS erases last).

**Opening (bk-057).** The append-only tables (`audit_logs`, `trip_case_status_history`) and the payment free text take
these writes only inside an opened erasure: the transaction sets `booking.tenant_erase` to the report id of this
round's ok DRY RUN; `booking.tenant_erase_tenant()` refuses any other value or a bound tenant, and each guard refuses a
row outside that tenant's footprint. Role `booking` holds column grants only (`before`, `after`, `entity_label`,
`summary`; `note`).

**Plan hash (contract).** One table entry per (table, action): rows it would change and their digest, md5 hex of the
sorted `'<id>|<updated_at in UTC ISO 8601, or empty>'` lines joined by a newline; kept tables as `keep` entries (no
digest). `plan_hash` = sha256 hex of `'tenant.erasure.v1|<tenant>|<round>'` followed by the sorted
`'<table>|<action>|<rows>|<digest>'` lines, joined by newlines. An apply recomputes it in its transaction (advisory lock
per tenant) and appends a `refused` / `plan_changed` report, writing nothing, when it differs from the approved hash;
each statement must touch exactly its planned rows (else the transaction rolls back: `failed` / `internal_error`).
**Verify**: every redact entry plans 0 rows and the census of the `pii:` columns (DM-6.1 comments) of the plan's tables
finds no row of the tenant still holding a value (`census_not_zero` otherwise); a `pii:` column that is neither cleared
nor listed as kept by rule (`CENSUS_KEPT`) fails it (`census_incomplete`).

**Guards (D8), fail closed**, from the request (`is_pilot` / `is_synthetic` copied at T0): the pilot is refused in
every mode; outside `ENVIRONMENT=prod` only a synthetic tenant is applied; the apply needs the kill switch, an approved
hash, an approval that has not expired (`approval_expires_at`) and an ok DRY RUN of the round with that hash; a step
before its `not_before` is `not_due`; `catalog.v_tenant_account_v1` saying the tenant is the pilot also refuses.

CLI (ECS Exec on `aa-booking-dev-api`, role `booking`; guards from `catalog.v_tenant_account_v1`, an unknown tenant is
treated as the pilot except for a DRY RUN): `python -m app.b2b.tenant_erase --tenant <uuid>` (DRY RUN),
`... --mode apply --expect-plan <plan_hash>`, `... --mode verify`. The CLI request id is a UUIDv5 of the tenant.

**Per-partner restore drill** (AA-1117, root go-live gate GL-11, `app/b2b/partner_restore_drill.py`): proves one
agency's rows can be taken out and put back. In one repeatable-read transaction that is always rolled back, it reads
every `booking` table that holds the agency's rows: the erasure's tables (the `tenant_erase.CENSUS` and `KEPT`
predicates) plus `EXTRA` (the tables without personal data the erasure does not list: invoice lines, rate cards,
allotments, case legs and versions, supplier requests and bills, the b2b outbox, ...). A table with a partner key
column (`PARTNER_KEYS`) left out on purpose is in `EXCLUDED` with its reason (today only `tenant_erasure_log`); the
drill reads the catalog and does not pass while such a table is in neither list (`unlisted_tables`, also an
integration test). Each table is read as sorted `to_jsonb` lines (format `booking-partner-backup/1`: gzip JSONL per
table, a manifest with rows, sha256 and the excluded tables, `SHA256SUMS`), loaded into a `pg_temp` copy of the live
table (`LIKE`, `jsonb_populate_recordset`) and compared by rows and digests. It writes nothing that stays and its
report holds table names, counts, digests and exclusion reasons only. CLI (ECS Exec on
`aa-booking-dev-api`, role `booking`, orchestrator only): `python -m app.b2b.partner_restore_drill --tenant <uuid>
[--out /tmp/partner-drill]`; exit 0 passed, 3 ran but did not pass, 1 or 2 refused. Runbook: root
`docs/ops/runbooks/tenant-restore-drill.md` section "Booking".

## Traveller (subject) erasure (AA-1443, go-live gate GL-28; bk-109)

One traveller's data-subject erasure (root `docs/legal/dsar-erasure-runbook.md` section 3, root runbook
`docs/ops/runbooks/customer-data-erase.md`): `python -m app.retention.subject_erase` in the API container (ECS Exec on
`aa-booking-dev-api`, role `booking`), by trip case (`--trip-case`, repeatable) and by customer (`--inbox-event`: the
hand-off rows; Booking keeps no customer record since bk-045). The cases also take every case of those inbox events,
and the inbox events every `inbox_event_id` of the cases; an id Booking does not hold is `unknown_subject`.

**Redact only, never delete.** Trip case `notes` / `inquiry_snapshot`, status notes, supplier booking notes and cancel
reason, check contact and notes (and a custom title), the inbox payload (rebuilt by the retention allowlist,
`redacted_at` set), the notifications and audit rows of the scope (`booking.subject_erase_scope`, audit marker
`{"redacted": "subject_erased"}`). **Manual** (action `manual`, the number of b2c cases): the archived customer
invoices, items and payments of those cases in the owner-only `booking.retired_b2c_record` (role `booking` cannot read
it; the root runbook's reviewed bk_owner run-script sets their personal keys to `[erased]`). **Kept** and counted: trip case
versions (locked, bk-005), the cases' agency holds, and the agency invoices issued or paid for them.

**Flow.** DRY RUN (default: rows and digest per table, a plan hash, nothing changed) -> `--mode apply --expect-plan
<hash>` (one transaction: the DRY RUN audit row with that hash opens the guards through the GUC
`booking.subject_erase`; the plan is recomputed and must hash the same, else `plan_changed`; each statement must touch
exactly its planned rows; the report has rows before and after per table) -> `--mode verify` (no row left to redact,
else `census_not_zero`). An apply needs the deployment's erasure apply switch `TENANT_ERASE_APPLY_ENABLED` (the
Terraform kill switch of the tenant erasure, default off; `apply_disabled`) in every environment. Outside
`ENVIRONMENT=prod` an apply touches only cases of agencies CIS marks synthetic: a case of the pilot agency or of an
agency `catalog.v_tenant_account_v1` does not hold refuses (`pilot_refused`), an agency not marked synthetic, a b2c
case or a subject with no agency case refuses (`not_synthetic`; Booking has no synthetic marker for a b2c traveller). One `booking.audit_logs` row per run (actor
`system:bk_subject_erase`, entity type `subject_erasure`, entity id = run id; `subject.erase_dry_run`,
`subject.erased`, `subject.erase_verified`, `subject.erase_refused`), ids, codes, counts and hashes only. Booking holds
no legal hold (the CRM's `crm.legal_hold` is checked by the runbook before the apply).
