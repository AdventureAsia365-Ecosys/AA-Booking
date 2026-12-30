# Migrations `bk-001` onwards

> Detail page of [CONTEXT.md](../../CONTEXT.md): one section per migration file: what it adds and what it needs.
> Moved from CONTEXT.md on 15/12/2026 (AA-1353), unchanged except that relative links now start from this
> folder; edit it here and keep CONTEXT.md short.

### `bk-001` (first slice, ADR 0004 decision 7)

Schema + role + grants + default privileges; `customers`, `customer_otps`, `customer_sessions`,
`media_files`, `audit_logs`, `inbox_events` (table only); `v_schema_versions` (Booking's rows of
`shared.schema_versions`, for readiness). No enum types yet.

### `bk-002` (AA-681 slice 2, inquiry intake)

`booking.job` (+ singleton index for the recurring pull), `inbox_cursor`, `inbox_events.status`
(`received|processed|parked|failed`), `contract_version`, `source_position`; customer lead columns
(`verified`, `source`, `needs_merge_review`, `merge_candidate_id`, `external_ref`, consent) with
email/phone unique among **verified** live customers only; `trip_cases` (ERD v2 first slice, no
`trip_plan_id`, status `TEXT + CHECK` with ERD's 13 values), `trip_case_legs` (`source_tour_id TEXT`),
`notifications` (staff queue, `recipient_id NULL` until O1).

### `bk-003` (AA-680 staff half + AA-681 slice 3)

`staff_users` (thin profile keyed by `cis_user_id` = JWT `sub`; role `admin|sales|contracting|content_creator`
(`|finance` since bk-038, AA-1035),
`active`), `trip_case_status_transitions` (read-only for the app; pre-sale edges only: `new_inquiry → discovery →
building → proposal_sent`, back-steps `building → discovery`, `proposal_sent → building`, `→ cancelled` from those
four) + a trigger rejecting other edges + `trip_case_status_history` written by trigger (actor/reason from
transaction-local `booking.actor` / `booking.status_note`; append-only for the app), `staff_assignments` (one open
assignment per case and role), `trip_case_versions` (one approved per case; approved = locked by trigger) +
`trip_case_version_itinerary` (free-text items until AA-679), `trip_cases.notes`, `audit_logs.actor_ref`.

### `bk-004` (AA-810, ADR 0005 first cut — needs `bk-003`)

`pricing_rules` (channel `b2c_tailor_made|fixed_departure|b2b`, target/floor margin, peak uplift points,
card fee, `valid_from`; seeded with the ADR 0005 table, to confirm with Ms. Thư), `fx_rates` (units per USD,
selling buffer, `as_of`, `source`; no seed). Both are **append-only** for role `booking` (UPDATE/DELETE
revoked): a change is a new row, the row in force is the newest one dated on or before the pricing day.
`version_item_costs` (net cost lines of a bk-003 version item, supplier currency), locked with the version
once it is approved (bk-006: or sent); they survive a version item save (D2 keeps item ids) and go with an item that is removed
(`ON DELETE CASCADE`). Formula and rounding: `backend/app/pricing/engine.py` docstring and
`docs/implementation-notes/AA-810.md`.

### `bk-005` (Wave 1 staff admin, AA-681/AA-680/AA-810 W1)

Independent of `bk-004` (applies before or after it; per-table grants only, so the append-only pricing tables stay
append-only). Status edges `proposal_sent → confirmed` (only via version approval), `confirmed → cancelled` and
`cancelled → new_inquiry` (cancel and reopen need a reason); `trip_case_status_history.seq`; `trip_cases.pax_adults/pax_children` (+ split check);
`countries` (ISO-2 reference, not content) + `trip_case_countries`; `customers.code` (`CUS-000123`) and the read-only
view `v_customer_summary` (status lead / active / past); version `title`, `valid_until`, `channel`, FX lock columns,
`sent_by` / `approved_by` / `approval_note`, `updated_by`, `deleted_at` (soft-deleted drafts) and a **sent = locked**
trigger on versions and items (a sent version cannot be hard-deleted; role `booking` has no DELETE on versions); `notifications.recipient_ref` + `notification_reads` (per-staff read state);
`staff_users.preferences`; `settings` rows (`deposit_pct` 30, `quote_validity_days` 14; read-only for the app);
`audit_logs.entity_label` / `summary` + a time index.

### `bk-006` (AA-810, needs `bk-004`)

`version_item_cost_lock()` also refuses cost writes on a **sent** version (bk-004 locked approved only), so the
costs behind a sent price cannot change (S236 review finding 7).

### `bk-007` (AA-810 maker-checker, needs `bk-004`)

`policy_approvals`: the second-person approval of a `pricing_rules` or `fx_rates` row (ADR 0005 decision 8, UI spec
Q19), **append-only** for role `booking` (SELECT, INSERT), one approval per row (typed FKs `pricing_rule_id` /
`fx_rate_id`, `ON DELETE CASCADE` for the owner only). A trigger refuses an approval whose `approved_by` is the row's
`created_by`. bk-004's policy tables keep SELECT, INSERT only (no approval column, no UPDATE grant). The three bk-004
seed rules are approved as `seed:bk-004`; every other row that existed at the first apply as `backfill:bk-007`, so
quotes do not change. The code reads only **approved** rows as in force (`app/pricing/repository.py`); staff enter and
approve rows on `/pricing/rules` (`POST /booking/pricing/rules|fx-rates`, `POST …/{id}/approve`).

### `bk-008` (AA-822 wave 2a, needs `bk-001`, `bk-003`, `bk-005` only)

`suppliers` (code `SUP-000123`, a test supplier `TEST-000012`: bk-115; `company_name`, `categories[]` from hotel / transport / guide / entrance / activity /
meal (Q20), website, `internal_notes` (staff only), contact name / title / e-mail / phone, address, region, postal
code, `destination_id` = a CIS `catalog.v_destination` id checked by the API (no FK across schemas), `country_code` →
`countries`, status `active|inactive`; unique on lower(name) + country). `supplier_contracts` (title, supplier
reference, `valid_from` / `valid_to` (NULL = open-ended), supplier `currency`, payment terms, cancellation policy,
notes, status `draft → published → expired`; CHECK: the publisher is not the draft's last writer
`coalesce(updated_by, created_by)`; trigger: a published contract only moves to expired, an expired one never
changes). Role `booking` has no DELETE on either table: suppliers deactivate (refused with 409 while a published
contract is in force or upcoming), contracts expire. Adds country `MN`. Grants per table (never `ON ALL TABLES`).

### `bk-009` (AA-679 Booking half, S237 decision D4 — needs `bk-003` only)

`trip_plans`: the **commercial-only** row of one CIS catalog tour, unique on the catalog key
`(source_system, source_id)` (`source_id` = contract catalog.tour.v1, stable across re-uploads; never `tour_id`).
Columns: `sellable`, `trip_style` (free text, Q16), `default_channel`, a price hint (amount + currency + basis, all or
nothing; never a quote), `commercial_notes` (`conf:commercial`), who / when. No catalog content is copied (O7): the
API joins `catalog.v_tour` live, so a tour that leaves the catalog drops out of every list. Never deleted (role
`booking` has no DELETE / TRUNCATE). The supplier link came with `bk-032`.

### `bk-010` (AA-823 wave 2b, needs `bk-001`, `bk-003`, `bk-004`, `bk-005`, `bk-008`)

Supply **facts** Booking owns (root ADR 0004a decision 1); no customer-facing description, highlights or photo column
anywhere (O7, Q17; a schema test asserts it). `hotels` (code `HTL-000123`, supplier, name, style, stars 1–5,
address, `destination_id` = CIS place soft key checked by the API, country, geo point, check-in/out, amenities, staff
links, internal notes, status `active|inactive`), `hotel_room_types` (name, max occupancy, bed types, notes, status),
`services` (code `SVC-000123`, supplier, `service_type` activity / transfer / guide / entrance / meal, internal title,
pricing `unit` person / group / vehicle / day, CIS place, optional CIS `source_system`/`source_id` reference, max
group size, duration, inclusions, notes, status). Never deleted (role `booking` has no DELETE). `supplier_rates`: net
rate rows of one room type (`room_night`, meal plan) or one service (its unit) under a supplier contract (season,
validity inside the contract's, pax band, net amount in the contract currency); trigger `supplier_rate_guard`: rates
are written under a **draft** contract only, of the same supplier, in its currency, inside its validity, and are fixed
once the contract is published (maker-checker via the contract). Version items gain `hotel_room_type_id` /
`service_id` (at most one); cost lines gain `supplier_rate_id` (provenance of a defaulted net). An item that books
supply and is saved without cost lines takes the rate in force on its first day (trip start + day_from - 1) for the
case pax. Known gap (ADR 0004a d4): CIS still connects as the owner role, so the DB does not hide these rates from CIS.

### `bk-011` (AA-830, data standards X3 — needs `bk-002` only)

`trip_case_legs.source_system` / `source_id`: the catalog tour key of contract catalog.tour.v1 (DM-2.2), nullable, both
or neither, `cis` only (CHECK), indexed, no FK (soft key; the nightly schema dump reports orphans against
`catalog.v_tour`, DM-4.2). `source_tour_id` stays as TripPlanner sent it (either key kind) for compatibility; never join
on it. Filled by intake; legs opened before bk-011 are back-filled by `python -m app.inquiry.leg_keys` (DRY RUN by
default, `--apply` writes only rows still null; a superseded tour_id is not in `catalog.v_tour` and stays unmatched,
listed in the report). `/booking/health/ready` requires `bk-011`.

### `bk-012` (AA-825 retention, needs `bk-002` only)

`inbox_events.redacted_at` (NULL = payload as received) + `COMMENT ON COLUMN … payload` `pii:contact` (DM-6.1) +
`inbox_events_redact_due_idx (received_at, id) WHERE redacted_at IS NULL`; `job_finished_idx (finished_at, id) WHERE
finished_at IS NOT NULL` on `booking.job` (same as CIS `shared.job`, the X6 finished index). No grant change.
`/booking/health/ready` requires `bk-012`.

### `bk-013` (AA-751 X6, job table template catch-up — needs `bk-002` + `bk-012`)

`booking.job` gains the template columns bk-002 left out: `cancel_requested` (default false), `progress` (jsonb,
default `{}`), `cost_usd` (numeric(12,6), default 0), `parent_job_id` (FK onto `booking.job.id`, ON DELETE NO ACTION,
`job_parent_idx`). Indexes converge on the template names: `job_queued_due_idx (run_after, created_at) WHERE queued`
and `job_running_idx (kind, locked_until) WHERE running` replace bk-002's `job_due_idx` / `job_lease_idx`
(CREATE IF NOT EXISTS + DROP IF EXISTS, never RENAME: re-running every migration must converge);
`job_active_pull_uq` stays (Booking-only). Queue autovacuum `scale_factor 0.02, threshold 50`. No grant change. A
future kind that sets `parent_job_id` must accept that `bk_retention_job` never deletes a job while a child row still
points at it (its FK guard picks the self-FK up). The worker's recurring-kind prune (`app/jobs/queue.py prune`, e.g.
`bk_inquiry_pull` history) has no such guard: before any kind sets `parent_job_id` to a recurring job, add
`NOT EXISTS (SELECT 1 FROM booking.job c WHERE c.parent_job_id = booking.job.id)` to prune (`job_parent_idx` serves it),
or one ForeignKeyViolation fails the whole DELETE, escapes `maintenance()` and stops the worker claiming.
`/booking/health/ready` requires `bk-013` (since the AA-751 release-on-shutdown change).

### `bk-014` (AA-852, X1 plan S6 — needs Infra `rl-001` + CIS `243`)

Ownership only, no shape change: schema `booking`, its 32 tables + 2 views (indexes, row types and the
`trip_case_status_history.seq` identity sequence follow), 5 standalone sequences and 12 trigger functions → `bk_owner`;
default privileges for role `booking` restated `FOR ROLE bk_owner` (bk-001's three rows), the `FOR ROLE aa_cis_admin`
rows revoked. Guards: refuses without `bk_owner`/membership/CIS 243 grants; raises if any object in `booking` is still
not owned by `bk_owner` (an object newer than its list), if a SECURITY DEFINER function exists, if the default
privileges are not exactly bk-001's rows, or if any non-owner privilege differs from a snapshot taken at the start.
Runs only as `aa_cis_admin` (first guard): idempotent as the master (the CI re-run), never re-run by DB Migrate after
the transfer (it would run as `bk_owner` and refuse; a forced redo is a `roles/` file). Locks: one up-front `LOCK TABLE`
of the 32 tables + `v_customer_summary` (hot tables first, app inbox order), held until COMMIT, all or none within
`lock_timeout` 5 s. Ownership only: the CIS runtime still reaches `booking.*` through `aa_cis_admin`'s membership in
`bk_owner` until X1 S18/S19 (see "Ownership only; not isolation yet" above).
Applied in the X1 S8 train (`rl-001 → 243 → bk-014 → tp-013`) with `booking.job` idle. Not added to
`REQUIRED_SCHEMA_VERSIONS` here (migration-only PR, MIG-4); readiness keeps working because the view's new owner has
the 243 SELECT grant.

### `bk-016` (AA-680 Phase 2, root ADR 0006 / 0006a — needs `bk-003` only)

`staff_users.cognito_iss` / `cognito_sub`: the linked Cognito WORKFORCE identity, a pair (both NULL or both set, issuer
`https://…`, sub 1–128 chars; same check as CIS `shared.admin_users`), UNIQUE `(cognito_iss, cognito_sub)` (NULL pairs
are distinct, so unlinked rows coexist). `cis_user_id` stays the primary key and every staff FK target; it is now
**the Booking staff key** under its legacy name: CIS `admin_users.id` for bridge-era rows, `'cog:' || sub` for rows
created on a WORKFORCE sign-in, and `staff_users_cognito_key_chk` makes a `cog:` key always carry its own sub.
Bridge-era rows are linked once by AA-CIS-Infra `db/scripts/aa680_link_staff_cognito.py` (DB Migrate run-script, DRY
RUN first) from `shared.admin_users.cognito_iss / cognito_sub`. No grant change (bk-003 grants are table-level). Not
added to `REQUIRED_SCHEMA_VERSIONS` in its own PR (migration-only); the AA-680 code PR adds it after the apply, so
`/booking/health/ready` requires `bk-016` from then on.

### `bk-017` (AA-858 ops overview — needs `bk-003`, `bk-005` and Infra `rl-001` (role `cis_app`))

Two read-only aggregate views for the CIS admin overview (contract `ops.overview.v1`, AA-Ecosys `docs/contracts/`):
`v_ops_funnel_daily (day, metric, source_system, n)`, UTC days, last 400 days, metrics `inquiry_received` /
`inquiry_parked` / `inquiry_failed` (inbox rows of contract `inquiry.submitted`, by `received_at`, parked/failed = current
status), `trip_case_created` (not soft-deleted cases, by `created_at`), `proposal_sent` / `confirmed` / `cancelled` (the
**first** time a not soft-deleted case reached that status in `trip_case_status_history`); `v_ops_case_status (status,
n)`: not soft-deleted cases by current status. Aggregates only (no id, name, e-mail, payload or free text). Owned by
`bk_owner`; role `booking` keeps SELECT only; `cis_app` gets USAGE on schema `booking` + SELECT on the two views. The
CIS runtime still logs in as `aa_cis_admin` until X1 S18 and reads them through its `bk_owner` membership. Metric names
are append-only. Applied after `bk-016` (AA-680). No readiness change (`REQUIRED_SCHEMA_VERSIONS` untouched: the Booking
app does not read the views).

### `bk-019` (AA-972 CRM-B1 — needs `bk-001`, `bk-003`, `bk-005`, `bk-009`, `bk-010`)

`b2b_partners` (agency CIS `tenant_id` unique soft key, `agency_name` `conf:commercial`, status `active|suspended`,
billing currency, `credit_terms_ref`, `m2m_client_id`; SELECT/INSERT/UPDATE, never deleted; since AA-1028 the
projection of every CIS tenant written by `bk_tenant_pull`, bk-037 `projected_at`: on a projected row staff edit only
`billing_currency` / `credit_terms_ref`, the projected fields answer 409 `projected_from_cis`); `b2b_quotes` +
`b2b_quote_lines` (proposal ref/version, currency, FX lock: plain rate, buffer, date, source; rule `valid_from`, margin
and card fee `conf:commercial`, rounding, `total_b2b_price`, `price_hash`, `valid_until`; lines: component, kind,
service date, nights, pax counts by age band, rooms, unit, availability, `b2b_price`, `net_cost_usd` and
`supplier_rate_ids` `conf:commercial`) — **append-only** for role `booking` (SELECT, INSERT); `trip_plan_components`
(a hotel room type or a service on a day of a trip plan; SELECT, INSERT, DELETE for the replace-set PUT); settings row
`b2b_quote_valid_hours` = 48. No personal data. In `REQUIRED_SCHEMA_VERSIONS`.

### `bk-020` (AA-973 CRM-B2 — needs `bk-002`, `bk-003`, `bk-005`, `bk-009`, `bk-019`)

`departures` (trip plan, `start_date` unique per plan, `capacity` 0–1000, status `scheduled|guaranteed|cancelled`,
`auto_confirm`; SELECT/INSERT/UPDATE, never deleted; held / sold are NOT columns); `b2b_holds` (partner, client, quote,
proposal ref / version, `idempotency_key` unique per partner, status `active|confirmed|expired|released` with the
matching timestamp required by CHECK, `expires_at`, `extended_count` 0–1 for AA-974, `trip_case_id` on confirm,
`deposit_ref`; one `active`/`confirmed` set per partner proposal version, unique partial index) + `b2b_hold_lines`
(line ref, `departure_id`, `seats`, `held_as` `available|on_request`, `status` adding `confirmed|declined|cancelled`) —
SELECT/INSERT/UPDATE, no DELETE; `b2b_quote_lines.departure_id`; `trip_cases.channel` (`b2c` default, `b2b`) +
`party_tenant_id`, `customer_id` nullable with CHECK "b2c ⇔ customer and no agency, b2b ⇔ agency and no customer",
`source_system` + `crm`; settings row `b2b_hold_hours` = 48. No personal data. In `REQUIRED_SCHEMA_VERSIONS` (code PR).

### `bk-021` (AA-974 CRM-B2b — needs `bk-003`, `bk-005`, `bk-007`, `bk-009`, `bk-019`, `bk-020`)

`cancellation_policies` (channel `b2b`, `trip_plan_id` NULL = the default, `valid_from`, `title` / `note`
`conf:commercial`, `tiers` JSONB with a CHECK: 1–20 tiers, numbers, `min_days` 0–730 incl. 0, `fee_pct` 0–100; unique
per channel, plan and day, NULLS NOT DISTINCT; SELECT, INSERT only) + `policy_approvals.cancellation_policy_id`
(entity `cancellation_policy`, its own maker-checker trigger `cancellation_policy_maker_checker`; bk-007's function
unchanged); seed default B2B policy `00000000-0000-4000-8000-0000000bc021` approved `seed:bk-021` (proposed, to confirm
with Ms. Thư); `b2b_cancellations` (one per hold / trip case: policy, reason, Idempotency-Key, departure date, days
before, fee %, currency, total, fee, refundable with fee + refundable = total; SELECT, INSERT only); `b2b_holds`
`extended_at`, `extend_reason`, `extend_idempotency_key` (CHECK tied to `extended_count`), `cancellation_policy_id`,
index `(partner_id, proposal_ref, created_at)`, backfill of the seeded policy on holds already confirmed; settings `b2b_hold_extend_hours` = 72, `b2b_rehold_limit_per_day` = 3.
No personal data. In `REQUIRED_SCHEMA_VERSIONS` (code PR).

### `bk-022` (AA-975 CRM-B3 — needs `bk-003`, `bk-005`, `bk-019`, `bk-020`, `bk-021`)

`outbox` (the one Booking outbox: identity `id`, `event_id` unique, `stream` `b2b` (AA-835 adds `supply`),
`event_type` from the contract list, typed ids `partner_id` / `hold_id` / `booking_id` / `line_ref` / `departure_id`,
codes `incident_code` / `decline_code`, `occurred_at`, `feed_seq` (unique, from sequence `outbox_feed_seq`) +
`sequenced_at`; CHECKs tie each type to its ids and codes; no FKs (log); role `booking`: SELECT, INSERT of the
trigger columns only, UPDATE of `feed_seq` / `sequenced_at` only, no DELETE); event triggers on `b2b_holds`,
`b2b_hold_lines`, `b2b_cancellations`, `departures`, `departure_incidents` (+ fan-out function
`outbox_departure_event`); `departure_incidents` (code CHECK, flagged / cleared by + at, one open per departure;
SELECT, INSERT, UPDATE of the clear columns only); `b2b_hold_lines` `answer_due_at`, `answered_at`, `answered_by`,
`decline_code` (declined ⇔ a code; answered only once off `on_request`); `b2b_answer_due()`; settings
`b2b_on_request_answer_business_days` = 1, `b2b_ops_timezone` = Asia/Ho_Chi_Minh; backfill of `answer_due_at` on
older on-request lines. No personal data, no free-text column. In `REQUIRED_SCHEMA_VERSIONS` (code PR): apply bk-022
before the code deploys (readiness fails until then).

### `bk-023` (AA-835 supply content, root ADR 0004a — needs `bk-003`, `bk-010`, `bk-017`, `bk-022`)

`outbox` stream `supply` (columns `entity_type` `hotel|service`, `entity_id`, `supply_version`; event types
`supply.upsert` / `supply.deactivate`; CHECK `outbox_supply_chk`: a supply row names its entity and version and no b2b
id or code, a b2b row has none of the three; index on `feed_seq` for the supply stream); `supply_version` BIGINT on
`hotels` and `services` (1 at insert, +1 per material change of the contract facts, by the BEFORE triggers
`hotels_supply_version` / `services_supply_version`; any write of the column is one bump, never another value; notes,
links, source refs and audit columns are not material); a room type insert / material change bumps its hotel
(`hotel_room_types_supply_bump`); the AFTER trigger `supply_outbox` writes one supply outbox row per insert and per new
version (`supply.deactivate` while inactive, `supply.upsert` while active); `entity_media` (supplier photos: entity
type + id (no FK; the bump trigger refuses a missing entity), bucket `aa-booking-<env>-supply-media-<account>`, key
derived from the row `supply-media/<type>/<entity>/<id>.<ext>` by CHECK, JPEG/PNG/WebP ≤ 10 MB, sha256,
`usage_rights` default false, status `active|removed` (removed is final); a photo insert, rights flip or removal bumps
the entity; role `booking`: SELECT, INSERT, UPDATE of `usage_rights` / `status` / `updated_*`, no DELETE); views
(`security_barrier`, facts only, SELECT to `cis_app`, read-only for `booking`): `v_supply_hotels`,
`v_supply_services` (contract facts + id + version, room types and active photos as JSON), `v_supply_media` (active
photos with bucket / key / sha256 for the CIS copy), `v_supply_outbox` (stamped supply events; CIS pages on
`feed_seq`). Hotels and services that exist before bk-023 enter the stream on their next material change (or a touch
`SET supply_version = supply_version + 1`). In `REQUIRED_SCHEMA_VERSIONS` since the upload / read-back code (AA-835 S4):
apply bk-023 before that code deploys (readiness fails until then).

### `bk-024` (AA-908 traveller identities, root ADR 0006 Phase 4 — needs `bk-002`, `bk-014`)

`customer_identities` (`iss`, `sub` → `customer_id`; PRIMARY KEY `(iss, sub)`: one verified sign-in identity belongs to
one customer, a customer may hold several; `iss` https and ≤ 300 characters, `sub` 1–128 characters; both tagged
`pii:online_id`; FK to `customers` ON DELETE CASCADE; index on `customer_id`; role `booking`: SELECT, INSERT, UPDATE of
`customer_id` only (re-point from an archived customer), never DELETE; nothing for `cis_app`), and
`customers_source_chk` widened with `traveller_signin`. Filled by the inquiry intake from a signed-in hand-off
(`inquiry.submitted` v1.4, `customer.identity`); the intake code and `REQUIRED_SCHEMA_VERSIONS += bk-024` ship in the
AA-908 code PR, deployed after the apply (now in `REQUIRED_SCHEMA_VERSIONS`).

### `bk-025` (AA-992 data coverage — needs `bk-008`, `bk-009`, `bk-017`, `bk-019`–`bk-023` and Infra `rl-001`)

Two read-only views for the CIS admin page `/admin/data-coverage` (contract `ops.data_coverage.v1`, AA-Ecosys
`docs/contracts/ops.overview.v1.md`): `v_ops_data_totals (metric, n)`, counts as of now, metrics `trip_plans`,
`trip_plans_sellable`, `trip_plan_components`, `departures_open` (scheduled / guaranteed, start today or later),
`suppliers_active`, `contracts_published` (published and valid today), `rates_current`, `media_active`,
`media_active_with_rights`, `customers` (not soft-deleted), `b2b_partners_active`, `b2b_holds_active`; and
`v_ops_trip_plan_keys (source_system, source_id, sellable)`, row-level but catalog keys only (no plan id, none of the
`conf:commercial` columns), so CIS counts plans whose tour left the live catalogue. Owned by `bk_owner`; role
`booking` SELECT only; `cis_app` SELECT on both. Metric names and columns are append-only. Not in
`REQUIRED_SCHEMA_VERSIONS` (no Booking code reads them).

### `bk-026` (AA-682 S1 supplier bookings — needs `bk-003`, `bk-005`, `bk-008`, `bk-010`, `bk-022`)

`ops_transitions (entity, from_status, to_status)` + `ops_check_transition()` (TG_ARGV = entity; supplier-booking edges
now, invoice / supplier-bill edges in bk-028 / bk-030; read-only for `booking`); trip case edges `confirmed ↔
supplier_confirming`, `confirmed / supplier_confirming → pre_departure → on_trip → completed`, cancel from
`supplier_confirming` / `pre_departure` (money edges: bk-028) + the fact guard `trip_cases_post_sale_guard`;
`ops_files` (kind, entity, derived key in the ops-docs bucket, type / size / sha256 / name, `active | removed` final;
`booking`: SELECT, INSERT, UPDATE of the removal columns); `supplier_bookings` (above; unique live booking per version
item; `booking`: SELECT, INSERT, UPDATE, never DELETE); view `v_trip_case_supply_state`; settings
`supplier_answer_days` (2), `pre_departure_days` (14), `ops_docs_max_bytes` (10485760). Tags in the file (`net_amount`
conf:commercial; `notes`, `cancel_reason`, `file_name`, `removed_reason` pii:free_text; `s3_key` pii:payment). In
`REQUIRED_SCHEMA_VERSIONS` (code PR): apply bk-026 before the code deploys.

### `bk-027` (AA-682 S2 trip checks — needs `bk-003`, `bk-005`, `bk-026`)

`trip_case_checks` (code `pre_trip_recheck | emergency_contact | insurance | custom`, one standard row of each per case,
title, status `open | done | not_applicable`, due, assignee, done by / at, note, emergency contact name / phone on the
emergency row only, `cleared_at`; FK to the case ON DELETE CASCADE; `booking`: SELECT, INSERT, UPDATE of the working
columns, never DELETE) + guard `trip_case_checks_guard` (edges, fixed code / standard title, no emergency contact on a
B2B case, cleared final); trigger `trip_cases_seed_checks` on `trip_cases` (seed on entering `confirmed`, due dates
follow the start date) + one backfill of the open sold cases; view `v_trip_check_board` (stored counts + derived
`suppliers_confirmed` / `payment_verified`); index `notifications_reminder_uq` (moved forward from the bk-028 plan);
settings `trip_check_reminder_days` (3), `emergency_contact_keep_days` (90). Tags in the file (`emergency_contact_name`
pii:emergency_contact + name, `emergency_contact_phone` pii:emergency_contact + contact, `note`, `title`
pii:free_text). In `REQUIRED_SCHEMA_VERSIONS` (code PR): apply bk-027 before the code deploys.

### `bk-028` (AA-682 S3 invoices and payments — needs `bk-003`, `bk-005`, `bk-026`, `bk-027`)

`invoices` (INV- code, proforma, one live per B2C case, bill-to snapshot at send, `idempotency_key` + `request_sha256`
unique per case, soft delete of a draft; `booking`: SELECT, INSERT, column UPDATEs, never DELETE) + `invoices_guard`
(empty draft of a B2C case on its approved priced version in its currency; fixed facts; total = Σ lines; send needs
the version line and a schedule adding up; money states equal the verified payments; cancel only with net 0) + edges
in `ops_transitions`; `invoice_items` (version total locked, adjustments with a reason; after send append only;
`booking` may DELETE draft rows, the guard refuses the rest); `payment_schedule` (seq 1–10, kind, amount, due; covered
rows frozen after send); the amendment window `invoices.amending` (after send, lines and schedule rows change only
while it is true; `invoices_guard` checks Σ schedule = total immediately whenever a sent invoice is written with it
false: at send, when the window closes, on every settle; no verify / void / cancel while it is true; no deferred
constraint trigger, which the AA-CIS-Infra X1 lint refuses under the owner-role switch); `payments` (PMT-
code, receipt / refund, method, `received_on`, reference, evidence, maker-checker CHECK, void final, Idempotency-Key
unique per invoice; `booking`: SELECT, INSERT, column UPDATEs) + `payments_guard` + `payments_settle`;
`invoice_net_paid` / `invoice_money_state` / `invoice_settle` (locks the invoice first); views
`v_payment_schedule_status` (waterfall, scheduled / due / overdue / paid) and `v_invoice_balance`; the money edges of
`trip_case_status_transitions`; replaced `trip_cases_post_sale_guard` (money statuses equal the invoice, never B2B; B2C
pre_departure only once paid; reopen refused while an invoice / payment is live), `ops_files_guard` (payment
evidence) and `v_trip_check_board` (`payment_verified`); settings above. Tags in the file (`bill_to_name` pii:name,
`bill_to_email` pii:contact, `bill_to_address` pii:address, `reference` pii:payment, notes / terms / reasons
pii:free_text). In `REQUIRED_SCHEMA_VERSIONS` (code PR): apply bk-028 before the code deploys.

### `bk-029` (AA-996 Booking state of CIS countries and destinations — needs `bk-001`, `bk-003`, `bk-005`)

`country_profiles` (one row per ISO country of `countries` once staff change something: `status` active | inactive,
`area`, `internal_notes`, `status_reason`) and `destination_profiles` (one row per CIS place, keyed by
`catalog.v_destination.destination_id`, checked against the view on every write; no FK across schemas). No row =
active. Content stays in CIS: names, coordinates, photos and descriptions are read live, nothing is copied. Role
`booking` never deletes them (soft state only); the status is informational for staff (lists, filters, badges) and
does not yet block a supplier place pick or a proposal item. Current-state rows (history in `audit_logs`): no DM-7.1
row. Not in `REQUIRED_SCHEMA_VERSIONS` (AA-996's call).

### `bk-030` (AA-682 S4 supplier bills and payouts — needs `bk-003`, `bk-008`, `bk-026`, `bk-028`)

`supplier_bills` (BIL- code, received → approved (maker-checker CHECK + guard, ≥ 1 line, lines = amount) → paid
(derived from payouts), cancel with a reason; `idempotency_key` + `request_sha256` unique; `booking`: SELECT, INSERT,
column UPDATEs, never DELETE) + `supplier_bills_guard` + `supplier_bill` edges in `ops_transitions`;
`supplier_bill_items` (PK bill + booking; confirmed bookings of the bill's supplier / case; insert / delete while
received only, never update; a bill with a document takes no B2B line); `supplier_payouts` (SPO- code, approved bill
only, bill currency, recorder ≠ bill creator, never above the amount, void final; Idempotency-Key unique per bill;
`booking`: SELECT, INSERT, UPDATE of evidence and void columns) + `supplier_payouts_guard` + `supplier_payouts_settle`;
`supplier_bill_paid` / `supplier_bill_settle` (locks the bill first); view `v_supplier_bill_balance`; replaced
`ops_files_guard` (bill documents, payout evidence); setting `supplier_bill_due_soon_days`. Tags in the file
(amounts, bill number, payout reference conf:commercial; notes / reasons pii:free_text). bk-029 is AA-996's geo
profiles. In `REQUIRED_SCHEMA_VERSIONS` (code PR): apply bk-030 before the code deploys.

### `bk-031` (AA-996 CIS tour countries in `countries` — needs `bk-005`)

Data only: `countries` gains `KG` Kyrgyzstan, `PK` Pakistan, `TW` Taiwan, `UZ` Uzbekistan (active, CIS
`shared.countries.name` spelling), so every AA tour country of CIS (CIS 279 list) is in Booking's reference list and
Catalog → Countries can keep state for them (`booking_reference` true by itself, no code change). `ON CONFLICT DO
NOTHING`; grants unchanged (`booking` reads only). Not in `REQUIRED_SCHEMA_VERSIONS`: the code works before and after
it (those countries are read-only until it is applied).

### `bk-032` (AA-996 trip plan supplier and price matrix — needs `bk-003`, `bk-008`, `bk-009`)

`trip_plans.supplier_id` (FK `suppliers`, nullable, `conf:commercial`; set or changed only to an active supplier, an
unchanged one may have been deactivated since) and `trip_plan_prices`: the per-person **selling** price list of a
plan (root ADR 0005 d3/d6), one row per channel × season label / validity (`valid_from`..`valid_to`) × pax band
(`pax_min`..`pax_max`, null = and more) × selling currency, with `peak` (the rule's peak uplift), `amount`, and
optionally the net cost per person it was priced from (`net_amount` + `net_currency`, never leaves Booking) with the
`effective_margin` and `priced_on` of the save; a price sent with a net cost is a sales override (`overridden`). Replaced as a set by `PUT /booking/catalog/trip-plans/{source_id}/prices`
(SELECT, INSERT, DELETE; no UPDATE, no trigger), one `trip_plan.prices_replaced` audit row per change (rows before and
after; an override below the floor needs `below_floor_reason`). Overlaps per channel + currency are refused by the
API. Current-state list (history in `audit_logs`): no DM-7.1 row. In `REQUIRED_SCHEMA_VERSIONS` (every trip plan
query reads `supplier_id`): apply it before the code deploys. The from price (cheapest B2C row covering 2 pax, still
valid, USD first) is derived on read; `booking.v_from_prices` (contract `price.from.v1`) is still to come, and the B2B
parity read keeps the bk-009 price hint until then.

### `bk-033` (AA-996 trip plan margin width — needs `bk-032`)

Widens `trip_plan_prices.effective_margin` from NUMERIC(6, 4) to NUMERIC(12, 4), the width the API and its tests were
written for (a high override could overflow the old column). It ships as its own file because bk-032 had already been
copied and applied with the old width: an applied file is never edited. Changes no shape the code reads, so not in
`REQUIRED_SCHEMA_VERSIONS`.

### `bk-034` (AA-993 itinerary source tour index — needs `bk-003`)

An index on `trip_case_version_itinerary (source_tour_id)`, the one lookup of the catalog lifecycle "affected trip
cases" read without one. The first **expand** file of this repo (root ADR 0017): it shipped in the code PR and was
applied on Dev by Migration Apply with no hand step. In `REQUIRED_SCHEMA_VERSIONS`.

### `bk-035` (AA-1003 R2 inquiry inbox key view — needs `bk-001`, `bk-003`, `bk-017` and Infra `rl-001`)

`v_ops_inquiry_inbox (source, idempotency_key, status, received_at, processed_at, has_trip_case)`: one row per
`inbox_events` row of contract `inquiry.submitted` received in the last 30 days, with whether a trip case carries the
same `idempotency_key` (a soft-deleted case counts). Keys, states and timestamps only: no payload, no `error` text, no
customer, no case id. The CIS TP-03 handoff check matched it (until 2026-11-03: TP-03 is retired with the B2B-only
model, root ADR 0019, and CIS reads the view no more; it is dropped with the B2C tables)
with `tripplanner.v_ops_inquiry_keys` (tp-022) to name
each inquiry not received, parked or failed with its age, and each one received with no trip case after 24 h
(contract `ops.overview.v1`, key view; columns append-only). Owned by `bk_owner`; role `booking` SELECT only; `cis_app`
SELECT. A **contract** file (the cross-owner grant is not expand, root ADR 0017): manual DB Migrate apply. Not in
`REQUIRED_SCHEMA_VERSIONS` (no Booking code reads it).

### `bk-036` (AA-1034 R0 B2C freeze — needs `bk-001`, `bk-024`)

Root ADR 0019 d8 (B2B-only model): `REVOKE INSERT` from role `booking` on the four B2C traveller tables
`customers`, `customer_identities`, `customer_otps`, `customer_sessions`. SELECT, UPDATE and DELETE stay (staff read
the frozen rows; retention and erasure redact and delete them). Guard: refuses while INSERT is still granted on a table
that got a row in the last hour (the intake is still on), on the first apply only (keyed on the registry row, so a
full replay that grants INSERT again next to recent test rows still applies). A **contract** file
(privileges of existing tables): migration-only PR, applied by Migration Apply when the job tables are idle. Not in
`REQUIRED_SCHEMA_VERSIONS`. The frozen B2C code keeps its integration tests through the conftest fixture
`b2c_insert_regranted` (INSERT given back for the test only). The tables are dropped later under the destructive-ops
DRY RUN procedure.

### `bk-043` (AA-1030 R4 agency price tiers — needs `bk-009`, `bk-019`)

Root ADR 0019 b15. `partner_tiers` (code, label, sort order; seeded standard / silver / gold), `partner_tier_discounts`
(dated discount of a tier on the b2b price, append-only; seeded 0 / 3 / 6 % from 2026-11-01, approved as
`seed:bk-043`), `partner_rate_cards` (a partner's contract discount for the whole catalogue or one trip plan,
`valid_from` .. `valid_to`, append-only), `partner_price_approvals` (the second-person approvals of both, with a
maker-checker trigger; a table of its own because bk-007 / bk-021 re-add the `policy_approvals` entity CHECK when
replayed), `b2b_partners.tier_code` (default `standard`, FK), and what a quote was priced with
(`b2b_quotes.partner_tier_code` / `tier_discount_pct`, `b2b_quote_lines.agency_discount_pct` / `rate_card_id`). DM-7.1
rows in the root data standards. A **contract** file: migration-only PR, applied on Dev by Infra Migration Apply when the
job tables are idle; the code PR adds it to `REQUIRED_SCHEMA_VERSIONS`.

### `bk-039` (AA-1029 R4 tour price chain — needs `bk-004`, `bk-009`, `bk-032` and the role `tripplanner`)

Root ADR 0005 d3 / d6 / d7 as amended by root ADR 0019 b15. `pricing_rules.rrp_markup_pct` (b2b rows only, CHECK;
0.2500 = the suggested retail price is the agency net price + 25 %; policy data, approved like every rule).
`trip_plans.synced_at` (the bridge job `bk_trip_plan_sync` created or matched the plan from `catalog.v_tour`) and the
reviewed **reference price** kept from the CIS source text (`reference_price_raw`, parsed `reference_amount` /
`reference_currency`, `reference_reviewed_by` / `_at`; reference only, never a selling price). `trip_plan_prices.computed`
(written by the cost sheet job `bk_price_recompute`; a recompute replaces computed rows that are not overridden and
keeps every hand row) and `rrp_amount` (b2b rows). `trip_plan_price_history`: the dated price list (each change closes
the open rows, `effective_to`, and inserts the new set; role `booking` SELECT, INSERT and UPDATE of `effective_to`
only; DM-7.1 row in the root data standards). The contract view `booking.v_from_prices` (price.from.v1, root
`docs/contracts/price.from.v1.md`): per catalog key, the cheapest RRP per person for 2 travellers among the b2b rows
still valid, USD first; never a net, an agency price or a margin; SELECT to `booking` and `tripplanner` (+ USAGE on
schema `booking`, consumer grant in Infra `db/owners.yaml`). A **contract** file (ALTERs, CHECKs, a cross-owner grant):
migration-only PR, applied on Dev by Infra Migration Apply when the job tables are idle; the code PR adds it to
`REQUIRED_SCHEMA_VERSIONS`.

### `bk-040` (AA-1029 portal slice — needs `bk-039` and the role `cis_app`)

`GRANT SELECT ON booking.v_from_prices TO cis_app` (USAGE on schema `booking` held since bk-017): the CIS pool read of
the agency Content studio Marketplace shows the public "from" price (contract `price.from.v1`). The view reads its base
tables with `bk_owner`'s rights, so `cis_app` still reads no price table (guarded in the file). A **contract** file (a
cross-owner grant, Infra `db/owners.yaml` consumer grant + isolation probe cell): migration-only PR, applied on Dev by
Infra Migration Apply when the job tables are idle. No Booking code reads it: not in `REQUIRED_SCHEMA_VERSIONS`.

### `bk-041` (AA-1037 R4 agency billing tables — needs `bk-019`, `bk-020`)

The first expand file with new tables (root ADR 0017): `billing_entity`, `tax_rule`, `billing_terms` (default row
seeded: 30 % deposit, balance 30 days before departure, due 14 / 14 days, warn 1, suspend 30, USD), `invoice_sequence`
(gap-free AAS- / AAT- numbers per year, taken in the issue transaction), `agency_invoice` (party_tenant_id ->
`b2b_partners.tenant_id`, kind saas | settlement, draft | issued | paid | void, snapshots, `e_invoice_no`; one live
invoice per agency, kind, period start and currency), `agency_invoice_line` (composite FK on (invoice, kind): software
fees and tour money never mix, b17; one live line per (hold, role)), `agency_payment` (maker-checker CHECK, document
reference NOT NULL). Seed rows go only into tables the file creates; personal / payment columns carry their DM-6.1 tag.
DM-7.1 rows in the root data standards (S269).

### `bk-042` (AA-1037 R4 agency billing guards + the CIS status view — needs `bk-041`, `bk-017`)

A **contract** file: `REVOKE DELETE` on payments, the number series, tax rules and entities; guard triggers (only a draft
is deleted or edited; issued facts are frozen; draft -> issued -> paid | void; paid only when approved payments cover the
total; e-invoice number once; lines change only on a draft; payments: one final decision, never above the total) and
`agency_payment_settle` (the database marks the invoice paid); `updated_at` triggers; the view
`booking.v_tenant_billing_status` SELECT to `booking` and `cis_app` (Infra `db/owners.yaml` consumer grant). The code
raises readiness to bk-042.

### `bk-044` (AA-1037 R4 extras G4 / G6 — needs `bk-041`)

An **expand** file: `booking.agency_invoice_reminder` (one row per overdue agency invoice and reminder step, PK
`(invoice_id, step_days)`; `sent` with the address (`pii:contact`) and the SES message id, or `skipped`
`no_billing_email`) and `booking.partner_terms_clause` (clauses of AA's terms to agencies as data: code, heading (the title), body,
`free_cancel_days`, `draft` | `approved`, version; approved by a person who is not its last editor, CHECK), one seed row:
`price_error`, DRAFT wording for the business owner to approve. SELECT / INSERT (and UPDATE on clauses) to `booking`.
The code raises readiness to bk-044.

### `bk-045` (AA-1074 finance: FX-normalised costs, departure shared costs, purchase orders, profit — needs `bk-007`, `bk-019`–`bk-021`, `bk-026`, `bk-030`)

A **contract** file (MIG-4: migration-only PR, applied by Infra Migration Apply once every job table is idle, then the
code PR raises readiness to bk-045). `booking.fx_plain_rate(currency, day)` (the approved plain rate in force, no
buffer; 1 for USD). FX snapshots `fx_rate_per_usd` + `fx_as_of` on `supplier_bookings` (taken at confirm, cleared by a
re-request) and `supplier_bills` (taken once, with the approval). New tables `booking.departure_costs` (a cost shared by
a departure: rate band for the sold seats or manual, frozen when its departure-level supplier booking is requested)
and `booking.supplier_orders` (`PO-000123`: draft → sending → sent, → cancelled; snapshot of what the supplier received).
`supplier_bookings.trip_case_id` becomes nullable with `departure_id` (exactly one of the two) and `supplier_order_id`;
`supplier_bills.departure_id` (a bill of one departure's shared costs; a case or a departure, never both). The three
supplier guards are replaced (bk-026 / bk-030 bodies plus the departure, order and FX rules). Views (`conf:commercial`,
staff only, never in `booking.b2b.v1`): `v_cost_variance`, `v_departure_cost_lines`, `v_departure_cost_share`,
`v_case_profit`, `v_departure_profit`, `v_agency_profit_month`. USD rule: each native amount converted per line and
rounded half up to the cent; totals are sums of cents. DM-7.1 rows for the two tables are in the root data standards.
No row of `booking` can be deleted from either table; `cis_app` reads none of it.

### `bk-046` (AA-1073 departures: minimum to operate, sales cutoff, at-risk stamp, agency allotments — needs `bk-019`, `bk-020`, `bk-022`)

A **contract** file (MIG-4: migration-only PR, applied by Infra Migration Apply once every job table is idle, then the
code PR raises readiness to bk-046). `departures` gains `min_to_operate` (0..capacity, 0 = none), `sales_cutoff_days`
(0..90, default 0), `decision_days_before` (0..365, default 21) and `at_risk_at` (only with a minimum). The outbox takes
the event types `departure.at_risk` and `allotment.released` (CHECK `outbox_allotment_chk`: it names its departure);
`departures_outbox` also emits `departure.at_risk` when `at_risk_at` is first stamped on a scheduled departure (trigger
on `status, at_risk_at`). New table `booking.departure_allotments` (departure, partner, `seats` 1..1000
`conf:commercial`, `release_days_before` 0..365, `replaces_id`, created / approved / released / ended by + at,
`end_reason` `replaced|withdrawn|rejected|departure_cancelled`): append-only facts (column UPDATE grants on the
approve / release / end columns only, no DELETE), maker-checker CHECK, one in force and one pending per departure and
agency (partial unique indexes), guard trigger (starts pending on a departure not cancelled, approved / released / ended
once) and the release outbox trigger. DM-7.1 row in the root data standards. `cis_app` reads none of it.

### `bk-047` (AA-1075 booking ops: staff agency bookings, vouchers, cancellation override, partial cancellation, child prices, tour terms — needs `bk-021`, `bk-022`, `bk-026`, `bk-041`, `bk-045`, `bk-046`)

A **contract** file (MIG-4). `trip_cases` gains `entered_via` (`api|staff`, default `api`) and `entered_by`;
`supplier_bookings` gains `service_time`, `pickup_point`, `dropoff_point`, `voucher_note` (`pii:free_text`) and
`supplier_cancel_fee` + currency (cancelled bookings only); `b2b_cancellations` gains `entered_via` / `entered_by` and
the override columns (`fee_override_pct` below `fee_pct`, `waive_reason`, requested / approved by + at; CHECK
approver <> requester; column UPDATE grants; guard trigger: facts fixed, amounts change once to a lower fee in the
approving update; `booking.fee_changed` trigger); `trip_plan_prices` gains child / infant / single supplement amounts
and nets; `trip_plans` gains `child_age_max` / `infant_age_max`; `pricing_rules` gains `child_pct` /
`infant_flat_usd`. New tables `b2b_desk_bookings` (maker-checker CHECKs, guard), `b2b_line_reductions` (append-only,
`booking.line_reduced` trigger) and `trip_plan_billing_terms`. Outbox: event types `booking.created_by_aa`,
`booking.line_reduced`, `booking.fee_changed` (hold / booking / line CHECKs widened); `b2b_holds_outbox` also emits
`booking.created_by_aa` when a staff-entered case's hold is confirmed. `v_cost_variance` / `v_case_profit` replaced
with the same columns (recorded supplier cancel fees, partial cancellations). Settings `b2b_ops_contact` (empty),
`b2b_child_age_max`, `b2b_infant_age_max`. DM-7.1 rows in the root data standards. `cis_app` reads none of it.

### `bk-048` (AA-1073 rest: departure board view, ops sheet, departure fees, price adjustments, early booking — needs `bk-022`, `bk-041`, `bk-044`, `bk-046`, `bk-047`)

A **contract** file (MIG-4). `departures` gains `meeting_point`, `meeting_time`, `ops_note` (`pii:free_text`); new
`departure_staff` (role guide / tour_leader / driver, a staff user XOR a supplier); `departures_outbox` also emits
`departure.updated` on a meeting change (trigger on status, at_risk_at, meeting_point, meeting_time). New
`departure_fees` (maker-checker, decision final, guard; `departure.fee_charged` trigger) and outbox columns `fee_id`,
`amount`, `currency`; `agency_invoice_line` gains `source_fee_id` and the settlement role `departure_fee` (role / source
CHECKs replaced, one live line per fee). New `departure_price_adjustments` (append-only, maker-checker, one in force and
one pending per departure); `pricing_rules` gains `early_days` / `early_discount_pts` (b2b and fixed_departure only,
points at most the target margin); `b2b_quote_lines` gains `price_note` (jsonb object). View `v_departure_occupancy`.
A draft partner terms clause `departure_fees`. DM-7.1 rows in the root data standards. `cis_app` reads none of it.

Waiting for decisions: `trip_case_countries` / `areas` (O7, ISO mapping; the Booking state of CIS countries and
places shipped as `country_profiles` / `destination_profiles`, bk-029) and catalog-backed version item types (AA-679
follow-up). `v_from_prices` shipped with bk-039 (AA-1029). Operations S5 (My Payments) shipped: see "My Payments: customer routes".

### `bk-049` (AA-1092 pre-PII hardening: row level security on `b2b_partners` — needs `bk-019`)

A **contract** file (migration-only PR, no readiness raise: no code needs it). `booking.b2b_partners` gets ENABLE +
FORCE row level security and two permissive policies reading `app.tenant_id` (through NULLIF): `b2b_partners_back_office`
(ALL TO `booking`, `bk_owner`: every row while no tenant is bound — the staff admin, the jobs and the B2B partner lookup
of `app/b2b/access.py`, none of which binds one, so nothing changes for them) and `b2b_partners_tenant` (SELECT TO
`booking`: a transaction that runs `set_config('app.tenant_id', <uuid>, true)` reads that tenant's row only and writes
none). It closes the RLS catalogue guard's rule a finding on the table. Partner isolation on the B2B API stays enforced
in code (the M2M client bound to the partner, `partner_id` on every query); since the AA-1092 residual (bk-053 + the
code PR) every B2B API request also binds the caller's tenant ("Tenant binding" under the B2B API).

### `bk-053` (AA-1092 residual: the tenant policy of `b2b_partners` also covers `bk_owner` — needs `bk-049`)

A **contract** file (migration-only PR; the AA-Booking code PR that binds the caller's tenant in every B2B API request
raises readiness to it, MIG-4). `b2b_partners_tenant` becomes SELECT TO `booking`, `bk_owner`. A view is read with its
owner's row level security: `booking.v_tenant_billing_status` (bk-042, owner `bk_owner`) answered no row under a bound
session, so the B2B credit stop (`app/b2b/holds.py`), `GET /billing-status` and `GET /terms` would have read "no status"
once the handlers bind `app.tenant_id`. With `bk_owner` in the tenant policy the view answers the bound tenant's row
only. Unbound sessions (staff admin, jobs, migrations) are unchanged: they match `b2b_partners_back_office` and see
every row; a bound session still writes nothing.

### `bk-054` (AA-1091 price list versions — needs `bk-032`, `bk-039`, `bk-047`, `bk-050`)

A **contract** file (MIG-4 with bk-055; the code PR raises readiness to bk-054 and bk-055). New
`price_list_versions` (guard trigger: draft-only facts, d2 state moves, approved once, erasure of the label or a
reason alone) and `price_list_version_rows` (written only while the version is a draft; each row keeps its `peak`
flag); `trip_plan_prices.version_id` /
`season_code` and the matrix position cap 200 -> 1000; the data step migrates history and rows in force into versions
(plans with no version only, so a replay writes nothing).

### `bk-055` (AA-1091 season calendars and holiday events — needs `bk-005`, `bk-008`, `bk-009`)

A **contract** file (FK columns and a CHECK on `trip_plans`). New `season_calendars`, `season_ranges`, `holiday_events`
(column grants: role `booking` updates only the decision, reason and removal columns; no DELETE; a reason column on
every proposal, withdrawal, removal request and rejection), `trip_plans.season_calendar_id` and the second-person
request of a change (`pending_season_calendar_id`, `season_calendar_requested_by` / `_at`,
`season_calendar_request_reason`).
No row is seeded: calendars are made by the catalog sync (empty) or by staff.

### `bk-056` (S279 thresholds program, lane L3 — needs `bk-050`)

A **contract** file (config rows into `pricing_policy` and UPDATEs of `settings`; MIG-4, the code PR raises readiness
to bk-056). Version 1 of 19 new pricing policy parameters (holds, B2B desk, traveller ages, departures, operations,
agency invoice reminders, rounding, retention windows), approved by the tech lead S279, each equal to the value in
force before the move (the `settings` row when the code accepted it, else the code default). The moved `settings`
rows say "Moved (bk-056)", the dead B2C rows and `ops_docs_max_bytes` "Retired (bk-056)"; no row is deleted.
`b2b_ops_timezone` and `b2b_ops_contact` stay in `settings`. The trip check seeding trigger function
`trip_case_seed_checks()` (bk-027) is replaced so it reads `pre_departure_days` from the pricing policy (the approved
version in force today, UTC), the same value the lifecycle job reads.

### `bk-057` (AA-1093 L3 tenant erasure — needs `bk-001`, `bk-003`, `bk-014`, `bk-017`, `bk-041` / `bk-042`, `bk-047`)

A **contract** file (new triggers, a replaced guard and column grants on existing tables, a cross-owner grant; MIG-4,
the code PR raises readiness to bk-057). `booking.tenant_erasure_log`: **append-only** (role `booking` SELECT /
INSERT only), one row per report in the contract's `ErasureReportRow` shape (CHECKs: the contract's modes and
statuses, an error code exactly when not `ok`, a hash except on verify, a census on an ok verify); RLS ENABLE + FORCE
with the bk-049 policy pair. The report view `booking.v_tenant_erasure_report_v1` (contract column order), SELECT to
`cis_app` (AA-CIS-Infra `db/owners.yaml` `booking.consumer_grants`, probe cell `consumer.contract_grants.bk-057`).
`booking.tenant_erase_scope(tenant)` (the footprint) and `booking.tenant_erase_tenant()` (the opening: the GUC must
name an ok DRY RUN report, no tenant bound), both SECURITY INVOKER. `audit_logs` gets UPDATE on `before`, `after`,
`entity_label`, `summary` and `trip_case_status_history` UPDATE on `note` for role `booking`, each behind a BEFORE
UPDATE guard that refuses unless an erasure is opened for the row's tenant, then lets through only the redaction;
`agency_payment_guard` (bk-042) gains one branch: inside an opened erasure, on that tenant's payments, `note` -> NULL
and `reject_reason` -> `[redacted]` only. bk-058 is the next free key.

### `bk-060` (AA-1145 supply model — needs `bk-008`, `bk-010`, `bk-050`)

A **contract** file (MIG-4; the code PR raises readiness to bk-060). `supplier_rates` gains `pax_type` (`adult` |
`child` | `infant`, default `adult`; child / infant only on a per-person rate), the age band `age_min` / `age_max`
(0-17, child / infant only) and the two source numbers of a commissionable price, `published_amount` +
`commission_pct` (both or neither; then `net_amount = round(published x (100 - pct) / 100, 2)`, CHECK). New
`supplier_contract_terms` (one row per contract: `cancellation_tiers` in the bk-021 tier shape, deposit % + days after
confirmation, balance days before the service XOR credit days after it, `child_pct`; guard: written while the contract
is a draft only) and `supply_restrictions` (contract + room type XOR service + inclusive dates; `inventory_kind`
`allotment` (units, release days) | `free_sale` (optional max pax per booking) | `on_request` | `stop_sale`; the first
three are contract terms, status `contract`, written under a draft only; a stop-sale is entered `pending` on a
published contract, never deleted, keeps its facts, and its approval, rejection, withdrawal and end follow the
season-range CHECKs (two people)). Version 1 of the pricing policy parameter `child_price_pct_by_service_type`
(100 for every service type = children priced as adults, today's behaviour). DM-7.1 rows for both tables in the root
data standards. `cis_app` reads none of it.

### `bk-061` (AA-1111 S2 administrator MFA switch — needs `bk-050`)

A **contract** file (MIG-4; the code PR raises readiness to bk-061). Version 1 of the pricing policy parameter
`staff_admin_mfa_required` = false (made, submitted and approved by the migration, `seed:bk-061`, in force from
2026-01-01): administrators may still sign in with an e-mail code, today's behaviour. No table, no personal data.

### `bk-064` (AA-1158 part 1, approval rules — needs `bk-041`, `bk-048`, `bk-054`, `bk-055`, `bk-062`)

A **contract** file (MIG-4; the code PR raises readiness to bk-064). `suppliers` gains `pending`, `activated_by`,
`activated_at`, `owner_self_approved`, `writers` (trigger `suppliers_writers`: whoever changed the data while not live) and
`suppliers_activation_guard`; `supplier_contracts` gains `writers` (trigger
`supplier_contracts_writers`, backfilled on drafts) and `owner_self_approved`; `supplier_payouts` gains
`same_approver_payer` (`supplier_payouts_guard` replaced); `supplier_bills`, `price_list_versions`, `season_ranges`,
`holiday_events`, `agency_payment`, `departure_price_adjustments` gain `owner_self_approved` with their maker-checker
CHECKs relaxed only for a flagged approval (same constraint names) and `supplier_bills_guard` replaced; new
`booking.billing_entity_change` (pending -> approved / rejected / withdrawn, decided once, dated now; its reasons
may be set to `[redacted]` alone on erasure, DM-6.7); one generic
trigger function `booking.owner_self_approval_guard()` reads `shared.v_staff_booking_grant` (the migration guard
allows that read only); two pricing policy switches (`seed:bk-064`, on); the partial index
`audit_logs_owner_self_idx`. DM-7.1 row for `billing_entity_change` in the root data standards.

### `bk-065` (AA-1149 tour split and can operate — needs `bk-019`, `bk-027`, `bk-045`, `bk-064`)

A **contract** file (MIG-4; the code PR raises readiness to bk-065). New `b2b_quote_line_parts` (append-only, `booking`
INSERT / SELECT): one row per component of a `tp:` quote line, written by the quote calculation with the quote (day and
date, room type XOR service, supplier, quantity, pax, the room mix of a room part, the net in the rates' currency or a
NULL pair when they differ, the rate ids); the parts of a confirmed hold's quote are the sold snapshot.
`supplier_bookings` gains `quote_part_id` (FK; never with `version_item_id`; never changes) and `quantity` (a fact),
with the partial unique index `supplier_bookings_part_live_uq` (one live booking per part). The old
`supplier_bookings_item_live_uq` stays as it is (the running code's `ON CONFLICT` infers it). `supplier_bookings_guard`
= the bk-045 body plus: a part of the case's own confirmed hold quote, on a line without a departure, never linked to a
hold line, whose hold line is `confirmed` and that no waiver closed (the set the supply view counts; a backstop behind
the app's checks). `v_trip_case_supply_state` (same columns) also counts the parts of confirmed hold lines without a departure
that no waiver closed (behaviour change for a new `tp:` case: `pre_departure` needs every part confirmed or waived).
New `trip_case_part_waivers` (append-only; reason 20..500, `pii:free_text`), `trip_plans.no_hotel_nights`
(`smallint[]`) with `no_hotel_nights_reason` (why the nights were last set, 20..500, `pii:free_text`, NULL until first
set; contracting staff lift rule N1 this way, so every change has a reason), `trip_plan_operable_overrides` (the admin
sale exception: N1 / N3-supplier findings only, reason 20..500, at most 90 days as a backstop, the expiry computed in
SQL from the transaction clock so a 90-day choice passes the CHECK, one unrevoked per tour, revoked once; guard;
`booking` updates the revoke
columns only), `b2b_quote_lines.operable_override_id`, and the trigger `b2b_holds_sale_exception_checks` (a hold
confirmed with a covered line adds one open custom trip check per exception). Version 1 of the pricing policy
parameters `operable_exception_default_days` = 14 and `operable_exception_max_days` = 30 (section operations, approver
admin). DM-7.1 rows for the three tables in the root data standards. `cis_app` reads none of it.

### `bk-066` (AA-1175 group-size price bands — needs `bk-050`)

A **contract** file (config rows into `pricing_policy`; MIG-4, the code PR raises readiness to bk-066). The pricing
policy parameter `price_pax_bands` (unit travellers) with two versions made by `seed:bk-066`, submitted and approved by
another actor: v1, from 2026-01-01, the bands the code used (`[[1,1],[2,2],[3,4],[5,6],[7,10],[11,null]]`); v2, from
2026-11-23, replacing v1 with a frozen diff, the business owner's bands with 3 on its own and an open 11+
(`[[1,1],[2,2],[3,3],[4,4],[5,7],[8,10],[11,null]]`). The running code ignores the key until the code PR reads it.

### `bk-067` (AA-1158 part 2, supplier bank accounts — needs `bk-062`, `bk-064`)

A **contract** file (MIG-4; the code PR raises readiness to bk-067). `suppliers` gains `legal_entity`, `tax_code`,
`role_contacts` (jsonb array, `pii:contact`) and `payment_terms` (jsonb object) with `suppliers_profile_chk` (shapes
only; the API checks the fields). New `booking.supplier_bank_account` (ciphertext + wrapped data key + KMS key id,
`account_last4`, bank name / country / currency in clear; FK to `suppliers` ON DELETE RESTRICT, accounting evidence kept
10 years; pending -> approved (callback note required) / rejected /
withdrawn, approved -> superseded; one pending and one approved per supplier; approver != enterer unless
`owner_self_approved`, checked by `owner_self_approval_guard`; guard `supplier_bank_account_guard`: what was entered
never changes, decisions dated now, free texts redactable alone). New BEFORE INSERT trigger `supplier_payouts_bank_lock`
(no payout while a bank account is pending or within `supplier_bank_payout_lock_hours` of the newest approval; none in
force refuses). New trigger `billing_entity_guard` (the part 1 backstop: `payment_instructions` / `is_default` change
only in the transaction that approved a matching `billing_entity_change`). Version 1 of `supplier_bank_payout_lock_hours`
= 24 and of `supplier_bank_contact_change_days` = 30 (section security, approver admin). The bk-062 approve CHECK
`staff_role_capability_not_approve_chk` is re-added with `supplier_bank.read`. New
`booking.supplier_profile_option` (kind `contact_role` / `terms_basis` / `terms_method`, code fixed, labels EN / VI,
order, active; role `booking` may INSERT and UPDATE the labels, order and active only, never DELETE), seeded with 15
choices. `supplier_bank.write` added to `custom_product_ops_accounting` (the test
re-runs of bk-062, whose post-check counts its 24 seeds, take later rows out around it: `run_062_keeping_later_caps`).
DM-7.1 rows for `supplier_bank_account` and `supplier_profile_option` in the root data standards.

### `bk-068` (AA-1151 add-on offers — needs `bk-008`, `bk-010`, `bk-039`, `bk-050`, `bk-060`, `bk-064`)

A **contract** file (a foreign key to `services`, guard functions, config rows; MIG-4, the code PR raises readiness to
bk-068). `booking.addon_offers` (one per service, draft / published / retired, sale rules and overrides, `writers` by
trigger, maker-checker and owner self-approval CHECKs, the bk-064 owner guard in mutable mode; no DELETE for role
`booking`), `booking.addon_offer_places` (draft only; an insert records its writer), the view `booking.v_place_addons`
(security barrier; SELECT to `booking` and `tripplanner`) and the pricing policy values `addon_days_ahead` (365) and
`contract_expiry_alert_days` (60), made by `seed:bk-068` and approved. Number: lane A of S289 holds bk-067.

### `bk-069` (AA-1153 part 1 hotel contracts through DMCs — needs `bk-008`, `bk-010`, `bk-019`, `bk-026`, `bk-050`, `bk-060`)

A **contract** file (MIG-4, the code PR raises readiness to bk-069): `hotel_supplier_links` (backfilled from
`hotels.supplier_id`; an AFTER INSERT trigger on hotels adds the link), `hotels.external_codes` / `facts_*`,
`hotel_room_type_aliases`, `supplier_contract_seasons` and `hotel_child_policies` (draft-only, guard
`supplier_contract_parts_guard`), `rate_sheet_imports` (append-only), `trip_plan_components.meal_plan`,
`supplier_bookings.hotel_confirmation_ref`; `supplier_rate_guard` and `supply_restriction_guard` replaced (a room type of
a hotel with an active link to the contract's supplier); six pricing policy parameters (section hotels). The new tables'
foreign keys cascade (role booking deletes no hotel, supplier or contract: only an owner clean-up follows them).

### `bk-070` (AA-1152 add-on title — needs `bk-068`)

A **contract** file (it replaces a view a consumer reads; MIG-4). `booking.v_place_addons` keeps the bk-068 body and
appends one column, `title` (AA's name of the service, `booking.services.title`; no supplier identity), for
`supply.place_addons.v1` 1.1; grants restated. Columns are append-only, so `CREATE OR REPLACE VIEW` in bk-068 cannot
replay over it: the test re-runs of bk-068 drop the view first when a later column is there
(`run_068_dropping_later_view`, `LATER_068_VIEW_COLUMNS` in the integration conftest; DB Migrate never re-runs a file).

### `bk-071` (AA-1158 part 2 follow-up, who approves a supplier bank account — needs `bk-064`, `bk-067`)

A **contract** file (a new trigger on an existing table; MIG-4, the code PR raises readiness to bk-071). Trigger
`supplier_bank_account_approver_guard` (BEFORE INSERT OR UPDATE on `supplier_bank_account`): when `approved_by` is set
or changes to someone other than the enterer, it must be an active `staff_users` row whose `cognito_sub` carries
`is_business_owner` or `is_owner` in `shared.v_staff_booking_grant` and whose e-mail is not a Dev-only E2E address;
else check_violation. Binds every role; an unchanged approval keeps passing after a marker moves. Tech lead S289.

### `bk-073` (AA-1148 supplier category `dmc` and the CIS supplier list — needs `bk-008`, `bk-017`)

A **contract** file (a replaced CHECK on `suppliers` and a cross-owner grant; MIG-4). `suppliers_categories_chk` allows
`dmc` (destination management company: the DMC that runs a whole program) next to the six service categories, 1 to 7
of them. The view `booking.v_supply_suppliers` (security barrier; contract `supply.supplier.v1`, root
`docs/contracts/supply.supplier.v1.md`) lists the identity of every supplier (id, code, company name, categories,
country, status, updated_at) and nothing else: no contact, notes, legal / tax / payment detail, bank account or price.
SELECT to `booking` and `cis_app` (AA-CIS-Infra `db/owners.yaml` consumer grant, expected from `bk-073`): the CIS content
workspace links a source tour to the supplier it comes from (`raw_tours.supplier_id`, a soft key, CIS 478). The Booking
code PR that accepts `dmc` in the supplier forms raises readiness to `bk-073`.

### `bk-074` (AA-1177 contract expiry e-mail roles — needs `bk-050`, `bk-068`)

A **contract** file (config rows in existing tables; MIG-4, the code PR raises readiness to bk-074). Pricing policy
parameter `contract_expiry_mail_roles` version 1 = `["admin", "contracting"]` (codes, the built-in staff roles), made by
`seed:bk-074`, submitted and approved by another actor (Jira PR-31: remind the admins before a supplier contract ends).

### `bk-076` (AA-1061 the B2C drop — needs `bk-020`, `bk-025`, `bk-027`, `bk-028`, `bk-030`, `bk-036`; applied on Dev 2026-11-29 after the DRY RUN)

A **destructive** file (`-- migrate: destructive`: DB Migrate takes the RDS snapshot first; Migration Apply never
applies it). It retires the B2C tables as "The B2C part is retired" describes: archives the customer money rows whole
into the owner-only `booking.retired_b2c_record`, rewrites `v_trip_check_board`, `v_ops_data_totals`,
`trip_cases_post_sale_guard` and `ops_files_guard` without B2C, drops the B2C views, tables, sequences and
`trip_cases.customer_id`, and swaps `trip_cases_channel_chk` for "b2b, or b2c created before the drop". It refuses
while a B2C row is younger than 30 days, while an intake job is queued or running, when another object depends on a
dropped one, and, on a database that holds a B2C row, until the DRY RUN pins are pasted into it (nulls = refuse). No
code PR follows: this build reads none of the dropped objects and runs on either side of it (no readiness raise).

### `bk-077` (AA-1187 supplier pack: the import record follows a re-import — needs `bk-069`)

A **contract** file (a privilege on an existing table; MIG-4, the code PR raises readiness to bk-077). Role `booking`
may UPDATE `booking.rate_sheet_imports` (still no DELETE: a row leaves only with its contract): a supplier pack imported
again into the same draft replaces the draft's rates and now its import record too (file, rows, checks, diff, previous
contract), so the publisher reviews what the draft holds. `bk-076` is reserved by another change.

### `bk-078` (AA-1189 D3 + D4: quote lines name their price version, business-owner self-approval of partner prices — needs `bk-019`, `bk-043`, `bk-050`, `bk-054`, `bk-064`)

A **contract** file (MIG-4; the code PR raises readiness to bk-078). `b2b_quote_lines.price_version_id` (FK
`price_list_versions`) and `provisional` (default false) with `b2b_quote_lines_version_chk` (a version only on a
trip_plan line, provisional only with a version and never `available`); `partner_price_approvals.owner_self_approved`
(the bk-043 trigger lets the creator approve only a flagged row, and a flagged row only by its creator; trigger
`partner_price_approvals_owner_self_approval` = `owner_self_approval_guard`, final); the pricing policy switch
`owner_self_approval_partner_prices_allowed` version 1 = true (security, approver group admin). Additive: the running
code inserts the defaults, which every new rule accepts.

### `bk-079` (AA-1189 D2: per-agency assortment — needs `bk-009`, `bk-019`, `bk-043`, `bk-078`)

A **contract** file (MIG-4; the code PR raises readiness to bk-079). `partner_assortment_rules` (append-only; role
`booking` SELECT, INSERT), `partner_price_approvals.partner_assortment_rule_id` (FK, unique) with the entity CHECK
replaced (third branch) and the maker-checker function reading the rule's maker; the contract view
`v_tenant_assortment_v1` (security_barrier, SELECT to `booking` and `cis_app`, mirrored in AA-CIS-Infra `db/owners.yaml`
consumer grants, expected_from bk-079). The running code never names the new objects. DM-7.1 row in the root.

### `bk-081` (AA-1357 supplier requests — needs `bk-022`, `bk-050`, `bk-065`)

A **contract** file (MIG-4; the code PR raises readiness to bk-081). `supplier_requests` (SR- code sequence, guard
trigger: asked facts fixed, answered once, declined final; role `booking` SELECT, INSERT, UPDATE), append-only
`supplier_request_items`, the view `v_supplier_request_lines` (security_barrier), the outbox event
`line.supplier_status` with `supplier_state` / `supplier_due_at` / `quote_id` (CHECKed, column INSERT grants) and the four supplier
request timings seeded approved. DM-7.1 rows in the root.

### `bk-082` (AA-1360: DMC package rates — needs `bk-010`, `bk-023`, `bk-060`)

A **contract** file (MIG-4; the code PR raises readiness to bk-082). `services.service_type` allows `package`: one
DMC's package for one CIS tour (`services_package_chk`: `source_system` cis, `source_id` = the tour key, unit person;
`services_package_tour_uq`: one per supplier and tour). `supplier_rates.pax_type` allows `single_supplement` (a
per-person service rate, no age band; the package's adult rate is the net per person sharing a twin room). The CIS
supply feed leaves package services out: `supply_outbox()` writes no outbox row for one, `v_supply_services` no longer
lists them (same columns, one WHERE; the view keeps its bk-023 grants and its read-only REVOKE). No new table, no
personal data. The running code never writes either value, so nothing changes until the code PR. `bk-081`
(supplier requests) lands first.

### `bk-083` (AA-1359: the final quote from confirmed supplier nets — needs `bk-020`, `bk-081`)

A **contract** file (MIG-4; the code PR raises readiness to bk-083). `b2b_final_quotes` (append-only: role `booking`
SELECT, INSERT; one row per hold and provisional quote; `direction` lower / higher / unchanged CHECKed against the two
totals; `status` applied only: the business owner's decision D4b = C of 04/12/2026, every final price applies at once
and the agency is told), outbox `hold.final_quote` with `final_status` (CHECKs replaced; `quote_id` also on this type).
The legal guard (tech lead, same meeting plan): each row says whether it was made as the hold was placed (`stage`
at_hold) or while the hold was live (after_hold), the total the agency held at (`held_total`), the rise over it
(`increase_pct`), the policy value it was judged with (`free_cancel_above_pct`) and `free_cancel` (the agency may cancel
at no charge: a rise after the hold above the value). Pricing > Policy parameter `final_quote_free_cancel_increase_pct`
seeded at 8 % (version 1, approved). DM-7.1 row in the root. No personal data. S305 (tech lead, same day): no
free-cancel right; the code leaves `free_cancel` / `free_cancel_above_pct` unused and retires the parameter (no
migration: the columns and the seeded row stay as history).

### `bk-085` (AA-1383: supplier requests for tours priced by hand, the second reminder — needs `bk-032`, `bk-081`)

A **contract** file (MIG-4; the code PR raises readiness to bk-085). `supplier_request_items.trip_plan_id` (nullable,
FK `trip_plans`): a tour line priced by hand from a price list version asks its operating DMC
(`trip_plans.supplier_id`) for the whole tour; `supplier_request_items_target_chk` replaced, still exactly one target
(room type, service or tour). Pricing > Policy parameter `supplier_request_second_reminder_hours` seeded at 20 hours
(version 1, approved; the business owner's decision D4a = A + C of 04/12/2026: reply within 24 h, reminders at 12 h and
20 h, then the overdue alert). No new table, no personal data. The running code never names the column or the key, so
nothing changes until the code PR.

### `bk-086` (AA-1362: supplier bill kinds, the early payout, one set of supplier payment terms — needs `bk-030`, `bk-060`, `bk-064`, `bk-067`)

A **contract** file (MIG-4; the code PR raises readiness to bk-086). `supplier_bills.bill_kind` (deposit / balance /
full, default full, `supplier_bills_kind_chk`) and the early payout columns (`early_payout_requested_by` / `_at` /
`_reason`, `early_payout_approved_by` / `_at`, `early_payout_owner_self`; CHECKs: request all or none, approval only
after a request, maker-checker, owner flag = approved by the requester) with `supplier_bills_kind_guard` (kind fixed
once the bill leaves received, from the request on its kind, amount, currency, supplier, case and departure fixed, an
approved early payout fixed, a request only on an open bill), `supplier_bill_items_early_payout_guard` (no line added
or deleted while the bill has an early payout request) and the shared
`owner_self_approval_guard` on the owner flag; role `booking` UPDATE on the new columns. Data: the supplier profile
payment terms (`suppliers.payment_terms`) copied into the draft and published contracts of that supplier that set no
payment term (prepayment -> balance before = due days; deposit_balance -> deposit % due 0 days after confirmation +
balance before = due days; on_arrival -> balance before 0; after_service / monthly_statement -> credit after = due
days; other codes not copied), the bk-060 guard off for the copy inside the transaction only, one audit row per contract
(`actor_ref` migration:bk-086). The profile column stays (read only). No new table; `early_payout_reason` is
`pii:free_text`.

### `bk-087` (AA-1355, root ADR 0024: DMC commercial rules, the rules a supplier request was sent under — needs `bk-050`, `bk-060`, `bk-081`)

A **contract** file (MIG-4; the code PR raises readiness to bk-087). `supplier_contract_terms` gains five nullable DMC
rules (`supplier_contract_terms_rules_chk`): `request_answer_hours` (1-720), `auto_accept_full_confirm`,
`price_hold_hours` (1-720; ADR 0024 decision 12, no AA default), `surcharge_notice_days` (0-365) and
`surcharge_free_cancel_pct` (above 0 to 100); NULL = the AA default of Pricing > Policy; written on a draft, fixed once
published (bk-060 guard). `supplier_requests.terms_basis` (jsonb object, `supplier_requests_terms_basis_chk`): the DMC
rules resolved when the request was sent, fixed by the replaced `supplier_requests_guard()`. Pricing > Policy
parameters `b2b_auto_accept_full_confirm` (true) and `b2b_hold_after_price_change_hours` (48), version 1 approved (tech
lead decisions of 05/12/2026). No new table; the new columns are `conf:commercial`, never shown to an agency.

### `bk-088` (AA-1383: a supplier request ends with its agency hold — needs `bk-081`)

A **contract** file (MIG-4; the code PR raises readiness to bk-088). `supplier_requests_cancel_chk` replaced:
`cancel_reason` may also be `hold_released` (the agency released its hold), `hold_expired` (the hold ran out) or
`booking_cancelled` (the agency cancelled the booking the hold became). Nothing else of the CHECK changes. No new
table, no personal data. The running code writes none of the new reasons, so nothing changes until the code PR.

### `bk-089` (AA-1355: the agency hold kept after a price change — needs `bk-083`)

A **contract** file (MIG-4; the code PR raises readiness to bk-089). `b2b_final_quotes` gains `hold_kept_until`
(timestamptz: the time the agency's hold at the final price runs until, the hold's `expires_at` after the final quote)
and `terms_basis` (jsonb object: the agency hold-after-change hours and the DMC price hold it was set on, each with its
source; staff only), both written once at the INSERT or neither (`b2b_final_quotes_hold_kept_chk`); the table stays
append-only. No new table, no personal data. The running code names neither column, so nothing changes until the code
PR.

### `bk-090` (AA-1355: when the agency gets its traveller vouchers — needs `bk-050`)

A **config** file (MIG-4; the code PR raises readiness to bk-090). It seeds the pricing policy parameter
`b2b_voucher_release_days_before` (7 days before the first service; root ADR 0024 decision 13), version 1 approved,
in Pricing > Policy, section operations, pricing group. No table or column changes, no personal data. The running code
does not read the key (`app.pricing.policy_values` ignores a key the code does not know), so nothing changes until
the code PR.

### `bk-091` (AA-1322: when a live agency hold counts as ending soon on the B2B desk inbox — needs `bk-050`)

A **contract** file (MIG-4; the code PR raises readiness to bk-091). One pricing policy parameter, version 1 made by
the migration and approved by another actor: `b2b_desk_hold_ends_soon_hours` = 24 (hours; Pricing > Policy, section
desk, pricing group): a live agency hold that ends within it is listed on the B2B desk inbox as "Hold ends soon". No
new table, no personal data. The running code does not read the key until the code PR.

### `bk-093` (AA-1389: the switch and limits of the cross-app counts route — needs `bk-005`)

A **contract** file (MIG-4; the code PR raises readiness to bk-093). One `booking.settings` row, key `workqueue`,
value `{"serve_enabled": true, "serve_per_minute": 30, "serve_per_client_per_minute": 300}` (root ADR 0025 decision
6.7: a dedicated settings row, one admin action, never the maker-checker pricing policy). CHECK
`settings_workqueue_shape_chk`: that row is exactly those three keys, a boolean and whole numbers within 1-120 and
10-3000. Role `booking` gains `UPDATE (value, updated_at)` on `booking.settings`, and the trigger
`settings_update_guard` refuses it any row but `workqueue` (every other row stays read-only to the app). No new table,
no personal data. The running code does not read the row until the code PR.

### `bk-094` (AA-1363: the pre-travel hard gates — needs `bk-050`, `bk-065`)

A **contract** file (MIG-4; the code PR raises readiness to bk-094). `booking.supplier_bookings` gains
`reconfirmed_at` / `reconfirmed_by` (staff id), CHECK `supplier_bookings_reconfirmed_chk` (both or neither) and the
trigger `supplier_bookings_reconfirm_guard` (never on insert, only on a booking that stays confirmed and not before its
confirmation, never cleared by hand; a re-request clears it). New view `booking.v_trip_case_supply_blockers` (read-only
to the app). `v_trip_case_supply_state` replaced with the same columns: `confirming` while a `desk_open` or
`tour_no_parts` blocker exists. `trip_cases_post_sale_guard()` replaced: `pre_departure` and `on_trip` need the supply
`booked` / `none` and name up to 10 blockers. Two pricing policy parameters, version 1 approved by another actor:
`supplier_reconfirm_days` (7) and `open_lines_alert_days` (14). No new table, no personal data.

### `bk-095` (AA-1365: changes after confirmation — needs `bk-019`, `bk-020`, `bk-021`)

A **contract** file (MIG-4; the code PR raises readiness to bk-095). `booking.cancellation_policies` gains
`party_tenant_id` (an agency's own policy, agency-wide: CHECK `cancellation_policies_agency_chk`); the scope unique
index becomes `cancellation_policies_scope_v2_uq` (channel, trip plan, agency, day; NULLS NOT DISTINCT), the bk-021
index is dropped. New table `booking.b2b_amendments` (`AM-000123`: hold, case, partner, the old / amendment / final
quote, old and new start date and party, totals `conf:commercial`, status `waiting_suppliers` -> `applied` |
`withdrawn` once, guard trigger `b2b_amendments_guard`, one waiting per hold; the app updates the decision columns
only). No free text, no personal data.

### `bk-097` (AA-1405 and AA-1412: the rule decisions and AA-loss watch tiles — needs `bk-050`, `bk-064`)

A **contract** file (MIG-4; the code PRs raise readiness to bk-097). Two pricing policy parameters, version 1 made by
the migration and approved by another actor, Pricing > Policy section security, administrator group:
`rule_decisions_window_days` = 1 (ICT days the "Decided by rules" tile counts back; a Monday also covers Saturday and
Sunday) and `cancellation_aa_loss_window_days` = 30 (ICT days, today included, of the "Cancellations where AA pays
supplier fees" tile). The partial index `audit_logs_auto_rule_idx` (`after ->> 'auto_rule'`, the bk-064 pattern) and
the CHECK `audit_logs_auto_rule_chk`: only a listed rule decision may carry `after.auto_rule` (today one entry: a system
`b2b_line.accepted` by `system:supplier_confirmation` with rule `supplier_full_confirm`); no money, approval,
staff or housekeeping row can (a row with no `actor_ref` is refused too). No new table, no personal data. The running
code neither writes the marker nor reads the keys until the code PRs.

### `bk-098` (AA-1416: an agency cancel cancels every DMC booking and passes the DMC fees on — needs `bk-021`, `bk-081`)

A **contract** file (MIG-4; the code PR raises readiness to bk-098). New table `booking.supplier_cancel_requests`: one
row per DMC exposure of an agency cancellation (a supplier booking asked for or confirmed, or a confirmed supplier
request without one): `told_via` (`request_mail` = the cancel e-mail of its supplier request, `staff` = the desk tells
the DMC), the contract-tier fee on the cancel day (`fee_basis`, `contract_fee` + currency, `conf:commercial`), the share
charged on to the agency (`passed_on`, the cancellation's currency), and the DMC's confirmation (`status` `asked` ->
`confirmed` with `dmc_fee` + currency, who, when). Role `booking` inserts, reads and updates only the confirmation
columns, never deletes. One pricing policy parameter, version 1 made by the migration and approved by another actor,
Pricing > Policy section payments, finance group: `b2b_cancel_fee_rule` = `max_policy_or_supplier` (the agency fee is
the higher of its tier fee and the DMC fees passed through; `supplier_plus_policy` = the DMC fees plus the tier fee as
AA's own fee). No personal data. The running code reads neither until the code PR.

### `bk-099` (AA-1426: an agency's cancellation charge follows the fee a DMC confirms later — needs `bk-041`, `bk-047`, `bk-098`)

A **contract** file (MIG-4; the code PR raises readiness to bk-099). New append-only table
`booking.b2b_cancel_adjustments`: one row per change of an agency's cancellation charge after the cancel (`reason`
`dmc_confirmed` with its `supplier_cancel_request_id`, or `fee_lowered`), the `fee_rule`, `policy_fee`, `supplier_total`,
`charged_before`, the signed `amount` billed or credited, `waived_amount` (an increase under the waive limit) and
`not_billed_amount` (DMC fees above the booking's total); role `booking` inserts and reads only. `b2b_cancellations`
gains `fee_rule` (nullable: the rule the cancel charged by; the bk-047 guard keeps it fixed). `agency_invoice_line` gains
`source_cancel_adjustment_id` (the adjustment a `cancellation_fee` line bills, one live line each:
`agency_invoice_line_cancel_adjustment_uq`); `agency_invoice_line_hold_uq` is rebuilt to leave those lines out.
`v_case_profit` replaced with the same columns: the revenue of a cancelled case includes its adjustments. One pricing
policy parameter, version 1 made by the migration and approved by another actor, Pricing > Policy section payments,
finance group: `b2b_cancel_adjustment_waive_limit_usd` = 0 (USD; an increase up to it is not billed). No personal data.
The running code reads and writes none of it until the code PR.

### `bk-100` (AA-1430: the real DMC list fields, old DMCs hidden and mapped — needs `bk-008`, `bk-067`, `bk-073`)

A **contract** file (MIG-4; the code PR raises readiness to bk-100). `suppliers` gains `countries_served` (ISO-2
text array, at most 60, gin index for "DMCs serving a country"), `lead_source` + `lead_source_note` (where the contact
came from), `contact_stage` (how far the talks went), `specialties` (at most 20 short labels), `contact_channel2`
(`pii:contact`, a second way to reach the contact) and `document_url` (http(s)), all checked for shape by
`suppliers_list_fields_chk`; the hidden trio `hidden_at` / `hidden_by` / `hidden_reason` (all or none,
`suppliers_hidden_chk`) and `merged_into` (FK to `suppliers`, ON DELETE RESTRICT; only on a hidden supplier, never
itself): an old DMC leaves every picker and keeps its tours, bookings, bills and audit rows, never deleted (tech lead
17/12). `supplier_profile_option` gains the kinds `lead_source` (trade_fair, referral, existing) and `contact_stage`
(to_contact, contacted, in_talks, contracted, not_pursued), 8 seed rows, labels EN / VI editable by an administrator.
`hidden_reason` and `lead_source_note` are `pii:free_text`. Two new tables for the DMC list import (tech lead
18/12): `supplier_import_batches` (one row per apply: the file sha256 and name, the counts, who and when; `undone_by` /
`undone_at` set once by "Undo this batch") and `supplier_import_changes` (one row per supplier change of a batch:
`created` / `updated` / `hidden` / `repointed`, `before` and `after` JSONB, `pii:contact`), role `booking` inserts and
reads, never deletes (DM-7.1 row in the root data standards: kept as long as the suppliers). Two Pricing > Policy
parameters, section hotels, pricing group, version 1 made by the migration and approved by another actor:
`supplier_name_match_pct` = 85 (%, the name similarity of a possible duplicate) and `supplier_free_mail_domains` (27
domains shared by many companies, never an e-mail match key). The CIS supplier list
`v_supply_suppliers` (bk-073, contract `supply.supplier.v1`) appends `hidden` and `merged_into` after its seven columns
(append-only; SELECT to `cis_app` kept), so the CIS picker can leave hidden suppliers out; a test re-run of bk-073 drops
the view first (`run_073_dropping_later_view`, the bk-068 pattern).

### `bk-101` (AA-1432: staff admin tabs per standard role — needs `bk-093`)

A **contract** file (MIG-4; the code PR raises readiness to it). One `booking.settings` row, key `role_tabs`: role
code -> the tab ids (staff admin paths without the leading slash) that role sees, seeded for `sales` (shown as "B2B
desk": B2B desk, agency bookings, trip cases, proposals, departures, trip checks, pricing calculator, trip plans) and
`contracting` ("Product & operations": supply, add-ons, supplier bills, costs & profit, departures, trip checks, every
pricing page, the catalog). Admin sees every tab and is never in the row; a role not in the row follows its
capabilities only. CHECK `settings_role_tabs_shape_chk`: an object whose keys are non-admin built-in role codes and
whose values are arrays of tab-id strings. The bk-093 trigger `settings_update_guard` now lets role `booking` change
the `role_tabs` row as well as `workqueue` (never a key, never another row). No new table, no personal data.

### `bk-103` (AA-1447: several DMCs per tour — needs `bk-003`, `bk-019`, `bk-082`)

A **contract** file (MIG-4; the code PR raises readiness to it). `trip_plans.dmc_display` (`one` | `all`, default
`one`: agencies see the tour's chosen DMC, the one whose package prices it; `all`: every DMC with a ready package for
the tour). `partner_dmc_display`: one agency's override for one tour or every tour (`trip_plan_id` NULL; unique per
agency and tour, NULLS NOT DISTINCT), its own `dmc_display` and, on a one-tour `one` row, the DMC it is shown
(`supplier_id`, NULL = the tour's chosen DMC); current state, every change audited by the code; SELECT, INSERT,
UPDATE, DELETE to `booking`. No personal data.

### `bk-104` (AA-1448: hotels like DMCs — needs `bk-003`, `bk-008`, `bk-019`)

A **contract** file (MIG-4; the code PR raises readiness to it). `trip_plans.hotel_display` (`dmc` | `aa` | `both`,
default `dmc`: agencies see the tour priced with the DMC's hotels; `aa`: with the hotels AA assigned; `both`: the two
as price options). `trip_plan_hotel_assignments`: the independent hotel (and its room type) AA assigns to one night of
a tour (`night_no` = the tour day whose night it is, as `trip_plan_components.day_no`; unique per tour and night);
current state, the code checks the fit and audits every change, the tour sync drops a row whose night left the
itinerary. `partner_hotel_display`: one agency's override for one tour or every tour (`trip_plan_id` NULL; unique per
agency and tour, NULLS NOT DISTINCT). SELECT, INSERT, UPDATE, DELETE to `booking` on both tables. No personal data.

### `bk-105` (AA-1438: bulk confirm cap of the suggested tour DMCs — needs `bk-050`)

A **contract** file (MIG-4; the code PR raises readiness to it). One Pricing > Policy parameter, section prices,
pricing group, version 1 made by the migration and approved by another actor: `tour_dmc_confirm_max` = 500 (trip
plans, 1-2000): the most trip plans one bulk confirm of the DMCs suggested from the CIS tour-supplier link
(`catalog.v_tour_supplier_v1`, CIS 557) changes; an "every pending" confirm stops there and says how many are left.
No new table, no personal data.

### `bk-106` (AA-1471: the pilot rehearsal set — needs `bk-050`, `bk-101`)

A **contract** file (MIG-4; the code PR raises readiness to it). `booking.settings` row `rehearsal_set`
(`{"plan_ids": [...]}`, seeded empty): the trip plans whose prices the Dev-only E2E pricing maker may simulate (root ADR
0006a A10e-13). CHECK `settings_rehearsal_set_shape_chk` (exactly `plan_ids`, at most 100 lower-case UUIDs); the trigger
`settings_update_guard` lets role `booking` change this row too (with `workqueue` and `role_tabs`). One Pricing > Policy
parameter, section prices, pricing group, version 1 made by the migration and approved by another actor:
`rehearsal_set_max` = 50 (1-100). No new table, no personal data.

### `bk-107` (AA-1466: the operating DMC of a quote line — needs `bk-008`, `bk-019`)

A **contract** file (MIG-4; the code PR raises readiness to it). `booking.b2b_quote_lines.operating_supplier_id`
(uuid, NULL, FK `booking.suppliers`, CHECK: a `trip_plan` line only, partial index): the DMC that operates the sale as
quoted, the DMC of the price option the line was priced by, else the tour's operating DMC at the quote. Quote lines
stay append-only, so a later DMC change never moves it. NULL on lines quoted before bk-107 (readers fall back to
`trip_plans.supplier_id`). No new table, no personal data.

### `bk-108` (AA-1364: the closure of a trip case — needs `bk-003`, `bk-030`)

A **contract** file (MIG-4; the code PR raises readiness to it). `booking.trip_case_closures` (new, one row per closed
trip case, primary key `trip_case_id`): the case currency, `received` (the agency's paid invoice lines of the booking,
before tax), `supplier_cost` (the case's paid supplier bills), `shared_cost` (the share of departure costs), `margin`
(CHECK = received - supplier_cost - shared_cost; a loss is stored as it is), `fx_basis` (jsonb object: the rate per USD
of each currency used, its date and source, and every bill and invoice line counted), `closed_by`, `closed_at`. Role
`booking`: SELECT, INSERT only (a closure is final). The trigger `supplier_bills_closed_case_guard` refuses a new bill
on a closed case and a change of the status, amount, currency or trip case of one of its bills (a voided payout would
step a paid bill back), a bill without a trip case included when one of its lines names a booking of the closed case;
notes stay editable. The trigger `supplier_bill_items_closed_case_guard` refuses a new bill line on a booking of a
closed case (it locks the case row first, against a racing close). No personal data; amounts and the FX basis are
`conf:commercial`.

### `bk-109` (AA-1443: traveller (subject) erasure, go-live gate GL-28 — needs `bk-057`)

A **contract** file (MIG-4; the code PR raises readiness to it). Opens a narrow write path for one traveller's
erasure, the way bk-057 does for a tenant: `booking.subject_erase_scope(cases, inbox)` (the cases, their checks,
supplier bookings and versions, the inbox events) and `booking.subject_erase_cases()` (NULL unless the GUC
`booking.subject_erase` names a `subject.erase_dry_run` audit row of actor `system:bk_subject_erase`; then that row's
scope; 42501 for any other value or with a tenant bound). `audit_logs_erase_guard` and
`trip_case_status_history_erase_guard` keep the bk-057 tenant path and gain a subject path (rows of the opened scope
only; audit marker `{"redacted": "subject_erased"}`). `booking.retired_b2c_record` stays owner-only (its redaction is
the runbook's bk_owner run-script). No new table or column.

### `bk-110` (AA-1364: a supplier's cancellation fee can be billed — needs `bk-045`, `bk-047`)

A **contract** file (MIG-4; the code PR raises readiness to it). Replaces `booking.supplier_bill_items_guard()` with one
condition changed: a supplier bill line names a `confirmed` supplier booking, or a `cancelled` one whose
`supplier_cancel_fee` is above 0 (the supplier bills its fee after the cancel). A cancelled booking without a fee, or
with 0, stays refused; every other rule of the guard (bill received and locked, no line update, maker-checker,
supplier, trip case, departure, DM-6.8) is the bk-045 one. No new table or column, no personal data.

### `bk-111` (AA-1479: row level security on every table that carries an agency's rows — needs `bk-049`, `bk-053`, `bk-057`, `bk-110`)

A **contract** file (MIG-4; the code PR sets the scope and raises readiness to it). Closes finding F1 of
[the isolation review](../security/aa-1476-booking-agency-isolation.md). Two session settings decide what a query sees:

| `app.agency_scope` | `app.tenant_id` | Session | Sees |
|---|---|---|---|
| unset / empty | any | AA's back office: staff admin, jobs, migrations, contract views read by other apps | every row, read and write |
| `agency` | an agency | the B2B API (`app/b2b/access.py`) | that agency's rows |
| `agency` | empty / unknown | a broken binding | nothing (AA's shared defaults aside) |

`ENABLE` + `FORCE` on 47 tables with `<table>_back_office` and `<table>_agency` (roles `booking`, `bk_owner`):

- **Read and write its own** (`partner_id` / `party_tenant_id`): `b2b_quotes`, `b2b_holds`, `b2b_cancellations`,
  `b2b_line_reductions`, `b2b_amendments`, `b2b_final_quotes`, `supplier_requests`, `outbox`, `trip_cases`.
- **Read its own**: `b2b_desk_bookings`, `departure_allotments`, `departure_fees`, `partner_rate_cards`,
  `partner_assortment_rules`, `partner_dmc_display`, `partner_hotel_display`; its own and AA's
  defaults (`party_tenant_id` NULL): `billing_terms`, `trip_plan_billing_terms`, `cancellation_policies`.
- **Through the parent, read and write**: `b2b_quote_lines`, `b2b_quote_line_parts`, `b2b_hold_lines`,
  `supplier_request_items`, `supplier_cancel_requests`, `b2b_cancel_adjustments`, `supplier_bookings`,
  `trip_case_versions`, `trip_case_version_itinerary`, `version_item_costs`, `trip_case_checks`,
  `trip_case_status_history`, `trip_case_countries`, `trip_case_legs`. **Read only**:
  `agency_payment`, `trip_case_part_waivers`, `partner_price_approvals`.
- **Read its own, and end a cancelled booking's** (`agency_invoice`, `agency_invoice_line`): the agency's own cancel
  voids the booking's unpaid issued invoice, marks its lines voided, and deletes its draft
  (`booking_invoices.release_cancelled`). Policies `<table>_agency_void` and `agency_invoice_agency_delete` allow only
  that: per-booking invoices (`source_hold_id`) of a booking with a `b2b_cancellations` row, an update that ends in `void`, a delete of a draft.
- **Back office only** (AA's own records): `agency_invoice_reminder`, `supplier_request_links`, `staff_assignments`,
  `ops_files`, `supplier_bills`, `supplier_bill_items`, `supplier_payouts`, `departure_costs`, `trip_case_closures` (AA's
  margin on a case).

`b2b_partners` and `tenant_erasure_log` keep their policies; their back office condition now also needs no scope. The
tables without a policy and why are in the file header. A new agency table without one fails `test_bk111_schema.py`.

**Shared stock.** The free seats of a departure and the rooms left of an allotment depend on every agency's holds. Five
functions (`departure_seat_usage`, `departure_allotment_usage`, `supply_rooms_booked`, `supply_rooms_held`,
`supply_seats_booked`) lift the scope for one query, put it back and answer totals only. They are the only place where an
agency session counts another agency's rows: count shared stock through them, never through a new cross-agency query.

### `bk-112` (AA-1475: retention windows of notifications, trip case text and audit values — needs `bk-050`, `bk-109`)

A **contract** file (MIG-4; the code PR raises readiness to it). It redacts nothing and starts no job. Version 1 of
seven pricing policy parameters, section `retention` (administrator approval): `retention_notification_read_days`
(90), `retention_notification_unread_days` (180), `retention_case_text_days` (365), `retention_audit_redact_days`
(730) and the dry-run switches `retention_notifications_dry_run`, `retention_case_text_dry_run`,
`retention_audit_dry_run` (all on). Six functions hold the rules once, for the guards and the jobs:
`retention_policy_value`, `retention_cutoff`, `retention_case_last_change` (trip end, case, versions, supplier bookings),
`retention_case_settled` (closed or never sold, no draft / issued agency invoice, no received / approved supplier
bill), `retention_audit_in_scope` (a closed list of trip case and trip check edits; never money or an approval) and
`retention_redact_kind` (the GUC `booking.retention_redact` must name a **running** `bk_retention_case_text` or
`bk_retention_audit_redact` job whose dry-run switch is off, with no tenant or agency bound; else 42501).
`audit_logs_erase_guard` and `trip_case_status_history_erase_guard` keep the tenant and subject paths and gain the
retention path: only rows in scope and past the window in force (audit marker `{"redacted": "retention"}`). No new
table, column or table grant.

### `bk-113` (AA-1390: the relay switch and limits of the cross-app counts — needs `bk-093`, `bk-106`)

A **contract** file (MIG-4; the relay code PR raises readiness to it). The `booking.settings` row `workqueue` (bk-093)
may also hold five **optional** keys, seeded under the stored value: `relay_enabled` true, `relay_fresh_s` 60 (10-300),
`relay_stale_max_s` 900 (0-900), `relay_timeout_ms` 2000 (500-3000), `relay_max_parallel` 8 (1-32). CHECK
`settings_workqueue_shape_chk` replaced: the three serve keys stay required with their bk-093 bounds, any other key is
refused, and a missing serve key is now refused too (it gave NULL). The code before the relay
(`GET /booking/today/peers`) saves the three serve keys only and drops the relay keys; the relay code stores all eight and
reads a missing limit as its seed, a missing `relay_enabled` as off. No new table, grant or
trigger change, no personal data.

### `bk-114` (AA-1489: AE and MV in the country list — needs `bk-005`)

A **contract** file (MIG-4) no code waits for: readiness is not raised. `booking.countries` gains AE United Arab Emirates
and MV Maldives, active, under the CIS names, so the DMC list import and every form that names a country can use them.
An existing row keeps its values. No table, grant or trigger change, no personal data.

### `bk-115` (AA-1489: test suppliers get TEST- codes, real ones are numbered from SUP-000001 — needs `bk-008`, `bk-065`, `bk-100`)

A **contract** file (MIG-4) no code waits for: readiness is not raised, but the code that accepts both series must be
deployed first. `booking.is_test_supplier_name(text)` (the name starts with SYNTHETIC or ZZ) is read once, when a
supplier is created without a code: trigger `suppliers_code` gives it the next `TEST-` number
(`supplier_test_code_seq`) or `SUP-` number (`supplier_code_seq`); the column default of bk-008 is gone. For the
application role `code` and `former_code` never change, and a rename does not move a supplier to the other series.

The renumbering, once: a test supplier keeps its digits (`SUP-000019` is `TEST-000019`), the others become `SUP-000001`,
`SUP-000002`, ... in their old order. `suppliers.former_code` (unique, NULL for a supplier created later) is the
old-to-new list. Ids, links, status and `updated_at` stay, so an import batch loaded before can still be undone. The
finding keys `N3:supplier:<code>` of the sale exceptions still in force follow; audit rows, import changes and
snapshots keep the old codes. No new table, no personal data.
