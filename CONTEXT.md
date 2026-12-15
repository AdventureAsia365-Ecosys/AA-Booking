---
id: ARCH-06-booking
title: "AA-Booking — Repo Context"
description: Stack, boundaries, ownership, domain terms and working rules of AA-Booking (booking API, booking job worker and staff admin); read it before designing or changing code in this repo.
type: explanation
status: active
owner: nghiep
audience: [engineer, agent]
applies_to: [aa-booking-api, aa-booking-admin]
last_reviewed: 2026-11-01
review_every_days: 90
related: [ARCH-01, ARCH-05, ARCH-08, docs/adr/README.md]
---

# AA-Booking — Repo Context

AA-Booking (AAA) is the booking back office of the Adventure Asia ecosystem: trip cases, proposals,
suppliers and the B2B partner API for the partner agencies, and agency billing. (Its B2C half, customers, TripPlanner
inquiries, customer invoices and payments, is retired since AA-1046: see "The B2C part is retired".) It is built in-house from scratch (no vendor code was delivered). Today the repo holds
the **bootstrap health slice** (FastAPI service with liveness/readiness, the 5-check CI, the Dev deploy
workflow, migration `bk-001`) and **slice 2 "inquiry intake"** (AA-681: migration `bk-002`, the
`booking.job` worker, TripPlanner `inquiry.submitted` → lead customer + trip case + staff notification) and
**slice 3 "staff workflow"** (AA-680 staff half + AA-681: migration `bk-003`, staff authentication with the CIS
staff JWT, staff profiles, trip case list/detail/edit/status/assignment endpoints, proposal versions) and the
**Wave 1 staff admin backend** (migration `bk-005`: case create, dashboard summary, activity, version send /
approve / delete, cross-case version list, customers, notifications, staff directory, settings, audit log read).

> Read this file before designing or changing anything here (AA-Ecosys steering, "CONTEXT.md
> first"). Change it in the same PR when a boundary, owner or the stack changes.

Design sources, in order:

1. Root ADR 0004 — AA-Booking stack, repo layout, runtime and bootstrap
   (`AA-Ecosys/docs/adr/0004-aa-booking-stack-and-bootstrap.md`). This repo's
   [`docs/adr/0001-implements-root-0004.md`](docs/adr/0001-implements-root-0004.md) records how it
   is implemented here.
2. Root ADR 0001 — ecosystem target architecture (placement on acc2, contracts, one IaC repo).
3. Root ADR 0002 — only CIS writes content; Booking reads published views only.
4. `AA-Ecosys/docs/database/schema-ownership.md` — who owns which schema and version key.
5. ERD v2 — `AA-Ecosys/docs/AAA/erd-v2/` (target data model; built in slices, see below).
6. Root ADR 0017 — migrations ship in the app PR: an expand file is applied on Dev with no hand step, a contract file
   waits for a manual DB Migrate apply (see "Database rules").
7. Root ADR 0018 — lean AWS account model: Dev stays on acc2 (`aa-nonprod`); prod will be its own account `aa-prod`
   with its own Booking service, schema and roles, built at go-live.
8. Root ADR 0009 decision 13 — Booking makes no AI call; when it needs one it goes through CIS jobs or the shared AI
   gateway core (see "AI boundary").

## Role in the ecosystem

Architecture diagram (AWS icons): `AA-Ecosys/docs/architecture/diagrams/booking.svg`, drawn from `booking.py` in the
same folder; the catalog page `AA-Ecosys/docs/architecture/diagrams/README.md` holds every view and is shown in the CIS
admin at `/admin/docs?path=docs/architecture/diagrams/README.md`.

- **Owns** schema `booking.*` on the shared acc2 RDS (`aa-cis-dev-db`, PostgreSQL 15), migration key
  `bk-NNN`, and the **customer identity** (OTP) of the ecosystem (ADR 0001 decision 6).
- **Consumes** through owner grants on views: TripPlanner `tripplanner.v_inquiry_outbox`
  (`inquiry.submitted` v1 / v1.1 / v1.2 / v1.3 / v1.4, contract in `AA-Ecosys/docs/contracts/`, grant = TripPlanner `tp-009`) —
  pattern outbox → pull job → `booking.inbox_events`. CIS catalog read model (contract `catalog.tour.v1`, CIS
  migration 225 grant to role `booking`), **read live** at request time (no copy, no outbox consumer):
  `catalog.v_destination` (supplier place picker and check, AA-822; Catalog → Destinations / Countries, AA-996, with
  `v_destination_photo` feature-detected; AA-997: with `catalog.v_destination_redirect` (CIS 257) and
  `v_destination.geo_status`, a place CIS hides from customers or merged stays listed for staff, flagged
  `hidden_from_customers` + reason, and the picker never offers a merged place) and `catalog.v_tour` / `v_tour_day` /
  `v_tour_photo` (trip plan endpoints, AA-679, S237 decision D4). **Tour liveness** (AA-986 L5, root ADR 0015
  decision 5, contract `catalog.tour.v1.3`, CIS migration 274): `catalog.v_tour_retired` (tombstone: `retired` /
  `paused` + reason; a `restored` row of a key served again is no tombstone), read live next to `v_tour` (`app/catalog/liveness.py`), and `catalog.v_tour_lifecycle_outbox`,
  pulled by `bk_tour_lifecycle_pull` into `booking.inbox_events` (source `cis`, contract `catalog.tour`) for staff
  notifications. Both are feature-detected: without CIS 274 Booking degrades to `v_tour` alone. **Supply content
  read-back** (AA-835 S4, root ADR 0004a decision 4, CIS migration 278): `catalog.v_supply_content`, read live
  (`app/supply/content.py`): the hotel / service detail shows what CIS published (status, text, photo URLs, the CIS
  `edit_url` path for "Edit in CIS") and proposal items carry only **published** description and highlights. **AI mark**
  (AA-1040, EU AI Act Art. 50; CIS 358): the published text is drafted by the CIS writer `supply_content_writer`, so
  `content.ai` and `supply.ai` = `{ai_generated, generator, model: null, generated_at, human_edited}` from the view's
  `ai_generated` / `ai_generated_at` / `ai_human_edited` (detected on their own, `MARK_VIEW`: before 358 `ai` is null);
  the staff UI shows the kit `AiNotice` badge and `data-ai-*` attributes on that text (`ui/booking/aiMark.ts`: badge
  unless CIS says a person wrote it from scratch) in the hotel / service CIS panel, the service form and the
  proposal builder and preview. **Proposal
  item read-back** (AA-1013, `app/trip_cases/cis_readback.py`): every items response gives each item made from a
  CIS tour `cis` (tour title and `v_tour.updated_at`; for a tour copied day by day, the CIS day it stands for, today's
  day title and `changed`; B2B confirm items, TripPlanner legs, items titled with the tour and a lone one-day item of a
  multi-day CIS tour are never compared), read live (one `v_tour` read, one `v_tour_day` read by `tour_id = ANY`), fail soft
  (`cis` null). Stored titles never change by themselves: the builder offers "Refresh from CIS" on a draft (a normal
  items save by staff), a sent or approved version keeps what the customer saw. Also
  feature-detected: until CIS 278 is applied (or when the read fails with any database error, such as a column type
  CIS changed) `content` is null and the staff UI hides the panel; a CIS migration never fails a Booking request.
  **Agency billing read** (AA-1037, CIS 377, contract tenant.entitlements.v1 1.3): `catalog.v_tenant_billing_v1` (one row
  per tenant and subscription: plan price, unit, seats, status, and the bill-to fields CIS holds), read by
  `bk_saas_invoice_draft` and by an invoice issue (bill-to snapshot); feature-detected (`app/agency_billing/cis.py`).
  AA-1116 (option B, CIS 438, contract 1.9): the appended terms (billing currency, VND list, seat minimum, agreed price
  per billed unit / currency / end, billing interval, trial end, pilot, `bill_free`) are detected on their own; the
  draft follows the CIS quote rules (`services/tenant_account/quote.py`): the agency's CIS currency (USD or VND list),
  max(seats, seats_min, 1) seats, the agreed price while in force, a free pilot at 0, a yearly subscription a 0 line
  "annual: invoice by hand", and no draft in a new CIS currency when the month is already issued in the old one
  (`currency_moved_issued`; finance voids and reissues). Contract 1.10 (CIS 444): the quote's founding / combo
  discount of each row (`discount_pct`, `discount_kind`, detected on their own) is drafted as one negative `adjustment`
  line per discounted subscription (the only adjustment with a product, so a re-run replaces it and keeps finance's
  adjustments), rounded on the running total so the draft equals the CIS quote.
  **Launch pricing** (AA-1370, CIS 520, contract 1.13): while the CIS setting `cis.billing.plan_fees_mode` is
  `reference_only` (the default) `bill_free` is true for every non-internal agency and the appended `bill_free_reason`
  (`pilot` | `launch`, detected on its own) says why. A free row drafts a 0.00 line "<plan>: launch, free (list <price>)"
  ("pilot, free" for a pilot, and for any free row before CIS 520), so the list price stays visible; the run counts add
  `launch_free` (lines) and `free_tenants` (agencies whose every row is free). A zero-total invoice never makes an
  agency overdue (`v_tenant_billing_status` counts only a balance > 0), so CIS never suspends for it. Switching the
  setting back to `charge` makes the next run draft at list price again.
  **Currency rule: USD only** (AA-1191, tech lead S295; CIS 498, contract 1.12): which currencies the platform shows
  and accepts is the CIS setting `cis.billing.enabled_currencies` (CIS Platform › Settings › Enabled currencies,
  default USD only, USD always enabled), read through `catalog.v_billing_currencies_v1` (one row, feature-detected:
  USD only without it; `app/agency_billing/currencies.py`). An agency whose CIS billing currency is not enabled is
  drafted in USD from the USD list (`currency_not_enabled` in the run counts; an agreed price in that currency does not
  apply; the period's draft in the old currency loses its job lines like any currency move); `PUT /booking/billing-terms/*`
  refuses a SaaS currency that is not enabled (422 `currency_not_enabled`, a stored value sent back is accepted; a body
  without `saas_currency` keeps the stored value, which is what the staff page sends, so a save never converts); `GET
  /booking/billing-terms` serves `enabled_currencies` and the Settings page hides the SaaS currency field while only
  USD is enabled. No column or row is dropped or converted. Supplier cost currencies (rate sheets, FX), the B2B quote
  currency and the pricing policy `agency_currency_by_country` are outside this rule.
  `catalog.v_tour_place_name` (CIS 298, AA-996: list destinations; the names and positions of `v_tour_place` without
  its per-place card / destination / segment lookups) is read too; the list never reads `v_tour_place`.
  **Parse-backed views** (`v_tour_day`, `v_tour_place`, `v_tour_place_name`; their day text parses every live
  itinerary, `DISTINCT ON (tour_id, …)` behind a security barrier) are read **by `tour_id` only** (`= $1` or
  `= ANY($1::uuid[])`), once per page, never per row and never by `source_id` (#130: ~1.5 s a read, list 503).
  Enforced by the AA-996 perf guard (`tests/catalog_perf.py`: a static scan of `app/`, and the integration stub with
  the live plan shape, whose `EXPLAIN` is checked for every such statement any integration test runs). `v_tour_place`
  cost ~10 ms a tour on Dev even keyed by `tour_id` (380 ms for 25, 994 ms for 100, S255); the bounds kept as the
  safety net: destinations in chunks of 25 tours (each under the 1 s extra timeout), all chunks of a page inside a 2 s
  budget, with a 5-minute per-process cache by `tour_id`; a chunk that fails or does not fit leaves only its rows
  `null` (`degraded`). Later: CIS golden records.
- **Trusts** the Cognito WORKFORCE staff pool (root ADR 0006 / 0006a, AA-680 Phase 2): Booking verifies WORKFORCE
  access tokens of the `booking-staff` and `breakglass` clients and takes the Booking role from the `booking-*` groups
  (granted in CIS → Platform → Staff). The CIS bridge token (ADR 0004 O1) is no longer accepted: AA-911 (S271) turned
  the bridge issuer off and CIS no longer mints it. Booking keeps only a thin staff profile
  (`booking.staff_users`) and never reads the CIS staff directory itself: for a `booking-custom` holder and the owner
  markers it reads the key-only CIS contract view `shared.v_staff_booking_grant` (CIS 462, contract `staff.roles.v1`,
  AA-1155; see "Custom staff roles").
- **Publishes** to CIS (AA-858, contract `ops.overview.v1`, root ADR 0008 §5): two aggregate views in its own schema,
  `booking.v_ops_funnel_daily` (per UTC day, metric, source system) and `booking.v_ops_case_status` (cases per current
  status), `bk-017`, SELECT to the CIS runtime role `cis_app` (plus USAGE on schema `booking`); the CIS admin overview
  reads them. **Supply facts** (AA-835, root ADR 0004a, contracts `supply.hotel.v1` / `supply.service.v1`, `bk-023`):
  the `supply` stream of `booking.outbox` read through `booking.v_supply_outbox`, and the facts-only views
  `v_supply_hotels` / `v_supply_services` / `v_supply_media`, SELECT to `cis_app`; CIS drafts the customer content from
  them. **Data coverage** (AA-992, contract `ops.data_coverage.v1`, `bk-025`): `booking.v_ops_data_totals` (metric, n:
  trip plans / sellable, plan components, open departures, active suppliers, published contracts, current rates, media
  with rights, customers, B2B partners / holds; aggregates only) and `booking.v_ops_trip_plan_keys` (catalog key +
  sellable of each plan; no plan id, no `conf:commercial` column), SELECT to `cis_app`; the CIS admin page
  `/admin/data-coverage` reads them. **Inquiry handoff** (AA-1003, `bk-035`): `booking.v_ops_inquiry_inbox` (source,
  hand-off key, status, received / processed time, has a trip case; no payload or customer), SELECT to `cis_app`; no CIS
  reader since 2026-11-03 (CIS retired TP-03 with the B2B-only model, root ADR 0019; the view goes with the B2C drop).
  **Public from price** (AA-1029, bk-039, contract `price.from.v1`): `booking.v_from_prices` (per catalog key, the
  cheapest suggested retail price per person for 2 travellers among the b2b rows still valid; no net, agency price or
  margin), SELECT to role `tripplanner` (+ USAGE on schema `booking`) for the TripPlanner tour page, and to `cis_app`
  (bk-040) for the agency Content studio Marketplace (CIS `GET /v1/tours/pool` attaches it to each pool row).
  **Place add-ons** (AA-1151, bk-068, contract `supply.place_addons.v1`): `booking.v_place_addons` (per published
  add-on offer, CIS place and day with an in-force price: the `sv:` component id, sale rules, inventory kind; no net,
  price or supplier), SELECT to `tripplanner` for the day cards of the next slice; agencies quote the component
  through `booking.b2b.v1`.
  **Agency billing status** (AA-1037, bk-042, root ADR 0019 d9): `booking.v_tenant_billing_status` (per agency: status
  ok | warn | past_due from the oldest overdue issued invoice against its warn / suspend days, oldest overdue days,
  overdue invoices and amount per currency, paid-through day of the software fee, the warn / suspend days), SELECT to
  `cis_app`: the CIS hourly `tenant_billing_tick` moves the account (CIS stays the only writer of account state).
  CIS Tenant 360 links to the staff page `/agency-billing?tab=invoices&tenant=<CIS tenant uuid>`: the Invoices tab sends
  `tenant_id` to `GET /booking/agency-invoices` and shows a removable chip with the agency's name; a value that is not
  a UUID is ignored (the unfiltered list).
  **Tenant erasure report** (AA-1093 L3, bk-057, contract tenant.erasure.v1 `ErasureReportRow`):
  `booking.v_tenant_erasure_report_v1` (one row per report of the append-only `booking.tenant_erasure_log`: report id,
  request, tenant, app, round, mode, status, error code, plan hash, tables / blockers / census as jsonb, job id,
  reported_at; ids, codes, counts and hashes only), SELECT to `cis_app`: the CIS `tenant_erasure_saga` keeps the newest
  report of each (app, round, mode) (see "Tenant erasure").
  No other `booking.*` object is granted to CIS (isolation probe: `cis_app` →
  `booking.customers` 42501).
- **Serves** partner agencies through AA-Partner (AA-972, root ADR 0005a / 0006b, contract `booking.b2b.v1`): the B2B
  API `/booking/b2b/v1` takes only client-credentials tokens of the Cognito M2M pool `aa-m2m-<env>` plus the agency's
  `X-AA-Tenant-Id`, checked against `booking.b2b_partners` (see "B2B API" below). The agency-facing price is
  `b2b_price`; the supplier net never leaves Booking. Fixed departures, holds and their confirmation into a **B2B
  trip case** (no customer, the agency as `party_tenant_id`) are AA-973 (bk-020); VND quotes, cancellation fees, the
  one-time hold extension and the re-hold limit are AA-974 (bk-021); the event feed `GET /booking/b2b/v1/events`
  over the shared outbox `booking.outbox`, the on-request desk and the departure incident flag (staff admin "B2B
  desk") are AA-975 (bk-022).
- **Never** writes another app's schema, never reads CIS pipeline tables (`acp_*`,
  `*_aa_internal`), never writes content (ADR 0002).

## Run it locally

The shortest path that works without AWS access. The [README](README.md#local-development) has the full commands, and
[`frontend/README.md`](frontend/README.md) the staff admin's.

| Part | Command | Needs |
|---|---|---|
| Python setup | `cd backend && python3.12 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt` | Python 3.12 |
| Lint | `.venv/bin/ruff check . && .venv/bin/ruff format --check .` (in `backend/`) | |
| Unit tests | `.venv/bin/pytest tests/unit` (in `backend/`) | nothing else: no database, no AWS |
| API | `ENVIRONMENT=local .venv/bin/uvicorn app.main:app --port 8000`, then `curl -s localhost:8000/booking/health` | nothing for liveness; `/booking/health/ready` and every data route need a database |
| Integration tests | `.venv/bin/python -m tests.integration.bootstrap_roles <superuser-dsn> <admin-dsn>`, then `.venv/bin/pytest tests/integration` with the admin DSN set as in the README | a throwaway PostgreSQL 15 database whose name ends in `_test` or `_ci` (the setup drops the `booking`, `tripplanner` and `catalog` schemas in it) |
| Staff admin | `cd frontend && npm ci && npm run dev` (port 3001, the Cognito dev callback and the container port); `npm run lint`, `npm run typecheck` | Node; it calls the Dev Booking API unless its server environment points elsewhere |
| Pre-push checks | `scripts/install-hooks.sh` once per clone; each push then runs `scripts/pre-push.sh` | |

- Never point a local run at the Dev database. Run frontend installs in a worktree, not in the main checkout of the
  workspace.

## Stack (same as AA-CIS-App)

| Part | Choice |
|---|---|
| Language | Python 3.12 |
| API | FastAPI, Pydantic v2, uvicorn (keep-alive 105 s > ALB idle 100 s) |
| DB access | asyncpg with plain SQL, no ORM in request paths; `ssl="require"` |
| Lint / tests | ruff, pytest + pytest-asyncio, migration guard, integration tests on Postgres 15 |
| Code-health ratchets | AA-1097, `.github/scripts/code_health.py` (limits + exemptions with reasons in `.github/code-health.json`): a new function over complexity 10 (Python: ruff C901 in **Lint**; TypeScript: ESLint `complexity` in **Frontend Build**) or a new source file over 800 lines (tests included; vendored kit core, fixtures exempt) fails; today's offenders sit in `.github/code-health-baseline.json`, may not get worse, and the baseline only shrinks: after an improvement run `python3 .github/scripts/code_health.py update` and commit it. `scripts/pre-push.sh` runs it too |
| Runtime | ECS Fargate service `aa-booking-dev-api` on `aa-cis-dev-cluster` (acc2, us-west-1) |
| Frontend | Staff admin in `frontend/` (AA-683): Next.js 16 App Router, React 19, TypeScript, Tailwind v4 on the UI kit core tokens (`frontend/ui/core`, root ADR 0016), react-query, TanStack Table. On ECS as its own service `aa-booking-dev-admin` (AA-911, `deploy-admin-dev.yml`, see Staff admin frontend; the Vercel project was retired in S272). Customer surface (O8) not started |

## Layout

```text
backend/
  app/main.py              FastAPI app factory; every path is under /booking
  app/routers/health.py    GET /booking/health, GET /booking/health/ready
  app/routers/docs.py      GET /booking/openapi.json, GET /booking/docs (staff.admin outside test/local, AA-876)
  app/routers/staff.py     GET /booking/staff/me, admin GET/PATCH /booking/staff (PATCH `reason`: audit row only, AA-996)
  app/routers/staff_roles.py  the role editor (AA-1155 T6): GET/POST /booking/staff-roles, PATCH /booking/staff-roles/{code}
  app/routers/trip_cases.py  staff trip case + version endpoints (/booking/trip-cases*, /booking/versions)
  app/routers/notifications.py  /booking/notifications* (staff feed, per-staff read state)
  app/routers/reference.py  /booking/settings, /booking/countries, /booking/audit-logs (admin; `q` text search, AA-996)
  app/auth/                identity_verifier.py (byte copy of AA-CIS-App api/core/identity_verifier.py, the multi-issuer
                           verifier; never edited here), identity_config.py (accepted issuers + clients, JWKS prefetch,
                           AA-680), profile / Cognito identity link / permissions (staff.py), admin ops (admin.py),
                           deploy workflow GitHub OIDC verifier (ci.py, AA-751) over the single-issuer cache (tokens.py)
  app/auth/m2m.py          aa-m2m client-credentials tokens for the B2B API (AA-972): IssuerConfig over the vendored
                           verifier (scope claim as groups), 401 / 403 split, scope constants
  app/b2b/                 booking.b2b.v1 (AA-972): access.py (scope + partner check), errors.py (contract Problem),
                           components.py (component ids, net cost of a line from rates in force), quotes.py (price,
                           price_hash, append-only store), reads.py (products, FX rates, price parity), partners.py and
                           plan_components.py (staff admin); AA-973: departures.py (capacity, held / sold counted under a
                           departure row lock, line availability, staff departure edits), holds.py (place / read /
                           release / confirm → B2B trip case + approved version), expiry.py (bk_b2b_hold_expire job + hook);
                           AA-974: holds.py also extend once + re-hold limit, cancellation.py (fee policies: tiers,
                           in force, staff admin; cancel / dry run → b2b_cancellations); AA-1030: agency_pricing.py
                           (partner tiers, tier discounts, contract rate cards: the discount a quote line gets,
                           maker-checker staff admin, partner tier assignment); AA-1073 (bk-046): departures.py also
                           the minimum / sales cutoff / decision date, the allotment seat count and the recurring
                           generator, allotments.py (agency seat allotments: propose, approve maker-checker, end,
                           bk_allotment_release), departure_watch.py (bk_departure_watch: guarantee at the minimum,
                           at risk on the decision date; DepartureDailySchedule; staff "Run checks now"); AA-1073
                           rest (bk-048): departure_board.py (the board over v_departure_occupancy + drill-down),
                           departure_ops.py (meeting point / time / note, departure_staff), departure_fees.py (fees
                           charged to agencies, maker-checker), price_adjustments.py (per-departure price changes,
                           maker-checker; applied by quotes.py with the early-booking discount)
  app/routers/b2b.py       /booking/b2b/v1/products, /quotes, /fx-rates, /price-parity (M2M only, AA-972); /departures,
                           /holds, /holds/{id} (GET, DELETE), /holds/{id}/confirm (AA-973); /holds/{id}/extend,
                           /bookings/{id}/cancel (AA-974); /bookings/{id}/confirmation, /terms (AA-1037, minor 1.3)
                           /tariff (AA-1030, 1.4; twin share + availability 1.12, AA-1188); /invoices, /invoices/{number}, /billing-status (AA-1037, 1.5)
                           /assortment (AA-1189 D2, 1.13: the agency's assortment rules; see "Agency assortment")
  app/routers/b2b_partners.py  /booking/b2b-partners (GET, POST, PATCH /{id}; b2b.admin = admin)
  app/routers/ops.py       GET /booking/ops/deploy-gate (machine route: Deploy Dev workflow OIDC token only, AA-751)
  app/ops/                 AA-682 operations after the sale (bk-026): supplier_bookings.py (generate / add / edit /
                           request / confirm / decline / cancel / re-request, supply state, case auto-advance, case-cancel
                           cascade, B2B line tie-in), files.py (ops-docs bucket: base64 upload, attachment download);
                           S2 (bk-027): trip_checks.py (list / case / custom / patch, derived checks, B2C-only emergency
                           contact), lifecycle.py (bk_case_lifecycle + bk_ops_reminders, OpsDailySchedule hook);
                           money.py (Decimal amounts, request hash, card refusal; the S3 customer invoices are retired,
                           AA-1046), track.py (case auto-advance over the supply track);
                           S4 (bk-030): supplier_bills.py (enter / edit / approve / cancel bills, payouts and their
                           void, billable bookings, KPIs), case_costs.py (case cost vs billed);
                           AA-1362 (bk-086): payout_gate.py (a payout waits for the matching agency payment),
                           early_payout.py (ask / approve / withdraw, maker-checker), supplier_schedule.py (supplier
                           deposit and balance due days from the contract terms)
  app/agency_billing/      AA-1037 R4 (bk-041 / bk-042): config.py (billing entity, tax rules, payment terms), invoices.py
                           (list, detail, draft lines, issue with the gap-free AAS- / AAT- number + snapshots, void,
                           e-invoice no), payments.py (record = maker, approve / reject = checker), drafts.py
                           (bk_saas_invoice_draft, bk_settlement_draft, DraftSchedule), cis.py (catalog.v_tenant_billing_v1);
                           AA-1037 extras (bk-044): reminders.py (bk_agency_invoice_reminders + ReminderSchedule, G4),
                           export.py (accountant CSV, G5), clauses.py (partner terms clauses, G6);
                           AA-1361 (bk-084): booking_invoices.py (bk_booking_invoices + BookingInvoiceSchedule:
                           per-booking deposit / balance / full invoices, PR-33 steps 4, 5, 7), booking_terms.py (the
                           strictest supplier contract payment terms of a booking, decision D4c)
  app/routers/agency_billing.py  /booking/agency-invoices*, /booking/agency-payments*, /booking/agency-billing/status|runs,
                           /booking/billing-entities*, /booking/tax-rules*, /booking/billing-terms* (agency_billing.read /
                           .write, agency_payment.approve, billing_config.write = admin, finance);
                           /booking/agency-billing/export.csv, /booking/partner-terms-clauses* (terms_clause.approve = admin)
  app/routers/supplier_bookings.py  /booking/trip-cases/{ref}/supplier-bookings (GET, POST, …/generate),
                           /booking/supplier-bookings (list, summary, GET/PATCH /{id}, …/request|confirm|decline|cancel|
                           rerequest), /booking/ops-files (POST, /{id}/download, /{id}/remove) — ops.read / ops.write
  app/routers/trip_checks.py  /booking/trip-checks (GET, PATCH /{id}), /booking/trip-cases/{ref}/checks (GET, POST),
                           /booking/case-lifecycle/runs (GET) — ops.read / ops.write (AA-682 S2)
  app/trip_cases/          trip case service (list, summary, detail, activity, edit, status, assign), versions (items
                           upsert by id, approve, soft delete, cross-case list), sql.py fragments
  app/b2c.py               the retired B2C half (AA-1046): the 410 guards on b2c cases, the retired job kinds
  app/notifications/       staff feed + notify helpers (service.py, rows)
  app/mailer.py            SES v2 send helper (boto3 sesv2 send_email, From + configuration set from settings, AA-811)
  app/paging.py            keyset cursors (next_before) + ILIKE escaping; app/reference.py settings/countries
  app/audit.py, errors.py  audit_logs writes; service errors → HTTP 404/409/422
  app/db.py                lazy asyncpg pool + readiness probe (every REQUIRED_SCHEMA_VERSIONS row)
  app/observability/       AA-871: JSON logs (log_config.py), X-Request-ID middleware (request_id.py), PII / secret
                           redaction (scrub.py), Sentry init + before_send (sentry.py); set up once by main.build_app()
  app/settings.py          environment → Settings
  app/jobs/                booking.job queue (claim/lease/reap/backoff/release) + Worker loop (O3, maintenance hooks,
                           release on shutdown, AA-751); kinds.py (EXPECTED_SECONDS per kind, DEPLOY_GATE_EXEMPT,
                           DEPLOY_BLOCKING_KINDS, TEST_KINDS); noop_sleep.py (Dev-only test kind bk_noop_sleep, only
                           with JOB_TEST_KINDS, AA-993 G4 proof) +
                           metrics.py (backlog sampler, AA-751) + ops_checks.py (S263 in-app job checks -> alerts
                           SNS topic, once per check per UTC day; ledger kind bk_ops_alert)
  app/retention/           AA-825 retention kinds bk_retention_job / bk_retention_inbox_redact: policy (windows),
                           redact (inbox payload PII), archive (S3 JSONL.gz), runner (batched count/delete/redact),
                           jobs (modes, handlers, daily schedule hook, admin status)
  app/routers/retention.py /booking/retention (status), POST /booking/retention/runs (DRY RUN default),
                           GET /booking/retention/runs/{job_id} — retention.admin (admin only)
  app/inquiry/             leg catalog tour key resolve / back-fill (leg_keys.py, `python -m app.inquiry.leg_keys`) of
                           the kept b2c cases; the intake and its contract parser are retired (AA-1046)
  app/pricing/             ADR 0005 pricing: pure Decimal engine (engine.py) + rule/FX reads (repository.py, approved
                           rows only) + rules/FX admin with maker-checker (policy.py, bk-007); AA-1091 (bk-050, root
                           ADR 0005b d15): the pricing policy parameters: policy_params.py (keys, types, units,
                           allowed ranges, approver group: never a value), policy_values.py (THE reader every pricing,
                           quote, deposit, cancellation and validity path uses: approved value in force on a day, no
                           fallback), policy_admin.py (Pricing > Policy: versions, draft / pending / published /
                           rejected / withdrawn, maker-checker by approver group); CI guard
                           tests/unit/test_aa1091_policy_guard.py (no policy literal in the pricing modules);
                           policy_guides.py (AA-1096 l23: the operator's guide of every parameter, EN + VI, shown
                           on the page; guard tests/unit/test_aa1096_policy_guides.py)
  app/routers/catalog.py   GET /booking/catalog/destinations (place picker, any active staff, AA-822);
                           GET /booking/catalog/trip-plans (+ /facets, /{source_id}), PUT …/{source_id}/commercial,
                           POST …/{source_id}/trip-cases (AA-679, bk-009); GET|PUT …/{source_id}/components (AA-972);
                           GET|POST …/{source_id}/departures, PATCH /booking/catalog/departures/{id} (AA-973);
                           POST …/{source_id}/departures:generate, GET|POST /booking/catalog/departures/{id}/allotments,
                           POST /booking/catalog/allotments/{id}/approve|end (AA-1073; b2b_desk.read / .write, approve b2b_desk.approve; end b2b_desk.write for the maker's own pending row, else b2b_desk.approve)
                           GET /booking/catalog/geo/destinations[/{id}], GET /booking/catalog/geo/countries[/{iso}]
                           (catalog.read), PATCH of both (catalog.admin) (AA-996, bk-029)
                           GET /booking/catalog/price-readiness?status=&country=&q=&format=json|csv (pricing.read,
                           AA-1029)
  app/catalog/geo.py       AA-996: Catalog → Countries / Destinations: CIS places (v_destination, v_destination_photo
                           when served) and countries from CIS ISO codes (catalog.v_country; places by
                           v_destination.country_iso2, tours by v_tour.country = v_country.name), joined to the Booking
                           state of bk-029 (country_profiles / destination_profiles: status active | inactive, reason,
                           area, internal notes; soft, audited, no row = active). A country outside booking.countries
                           is listed read-only (booking_reference false; PATCH 409; bk-031 added the AA tour countries
                           KG / PK / TW / UZ, so only a non-AA cross-border country is left there). Images = distinct CIS photo paths
                           of its places + its tour photos not tied to a place with a country (v_destination_photo,
                           v_tour_photo; fail soft); cover_photo_path = first photo of its best-covered place, else
                           tour; the detail adds photo_items (first 24, cover first). Paths only: the UI builds URLs
                           with cisPhotoUrl() (ui/booking/CisPhoto.tsx, neutral tile when missing or broken)
  app/catalog/destinations.py  reads of catalog.v_destination (fail closed on writes, soft on reads; re-exported by
                           app/catalog/__init__.py)
  app/catalog/trip_plans.py  catalog.v_tour LEFT JOIN booking.trip_plans (live), commercial upsert, items from v_tour_day;
                           list_orphaned (AA-986 L5: plans whose tour left v_tour, not paused; reason + attached);
                           AA-996: supplier on the commercial row (kept when left out), list sellable first, page rows
                           + destinations (v_tour_day places), first-photo cover fallback, from_price (LATERAL per row)
  app/catalog/trip_plan_prices.py  AA-996 (bk-032): the per-person price matrix of a plan; rows by hand or priced
                           from a net cost with app.pricing.service (quote-preview's rule / FX / rounding); PUT
                           replaces the set (audited), no overlaps per channel + currency; AA-1029: computed rows,
                           the b2b RRP, store() shared with the cost sheet, from price = b2b RRP for 2 pax
  app/catalog/trip_plan_sync.py  AA-1029: bk_trip_plan_sync (catalog.v_tour keys -> a plan per tour, the CIS reference
                           price text when catalog.v_tour_price_reference_v1 is readable; AA-1091: the structured
                           reference of catalog.v_tour_price_reference_v2 when readable) + SyncSchedule
  app/catalog/cost_sheet.py  AA-1029: bk_price_recompute (components x rates in force -> computed matrix rows per
                           window x pax band, priced by the rules in force, hand rows kept) + RecomputeSchedule;
                           AA-1175: the bands = the pricing policy price_pax_bands in force on the recompute day
                           (app/pricing/pax_bands.py); its job SQL in cost_sheet_sql.py
  app/catalog/package_rates.py  AA-1360 (bk-082): DMC package rates (a package service per DMC and tour, the package
                           or the components price a tour, never both: effective(); link_ready); package_sheet.py:
                           the cost sheet of a package tour; app/b2b/package_quote.py: the quote entry point
                           (price_lines) and a package line's nets and sell price; app/supply/rate_sheet_package.py:
                           the rate sheet's Package sheet; AA-1379: app/supply/rate_sheet_grid.py the Package grid
                           sheet (one tour per row, split into package rates), package_grid_export.py the per-DMC
                           download, package_grid.py a grid re-import replacing its draft; AA-1380:
                           package_rates.publish_contract (the publish activates and links the new packages);
                           AA-1381: app/supply/package_price.py the one-tour package price form (a grid row into the
                           DMC's open package draft), app/suppliers/quick_add.py Quick add DMC,
                           app/routers/package_price.py their routes
  app/catalog/price_history.py  AA-1029 (bk-039): dated price history (close open rows, insert the new set; as_of)
  app/catalog/price_versions.py  AA-1091 (bk-054): price list versions (draft / submit with frozen diff + impact /
                           approve / reject / withdraw + preview, maker-checker; workbook import drafts)
  app/catalog/version_matrix.py  AA-1091: the overlap rule (winning dates, superseded, uncovered) and the hand rows of the
                           effective matrix cut by version and season
  app/catalog/version_diff.py  AA-1091: the frozen diff of a version; AA-1189 D3: its b2b rows' margin against the
                           tour's component cost (cost_sheet.compute), flagged under the b2b rule's floor; the impact
  app/catalog/price_version_batch.py  AA-1400: the review sheet (which pending versions are clean, why not), the batch
                           approve (each version its own approval + audit row) and the submit of one import file
  app/b2b/hand_price.py    AA-1189 D3: a tour without components is quoted from its published b2b version rows
                           (price_version_id, provisional; 409 price_not_published); quote_hash.py / quote_store.py:
                           the quote's price hash and stored lines (split out of quotes.py)
  app/pricing/seasons.py   AA-1091 (bk-055): the one season function (calendar ranges, festive from holiday events,
                           stop-sale overlay); seasons_admin.py: calendars, ranges, holiday events (maker-checker), the
                           default calendar of a plan; season_approvals.py (AA-1190): the waiting changes a viewer may
                           approve (My work tiles, the pages' approvable=me views)
  app/routers/price_versions.py  /booking/catalog/trip-plans/{source_id}/price-versions, /booking/catalog/price-versions*,
                           …/season-calendar; /booking/pricing/season-calendars*, /season-ranges/*, /holiday-events*
  app/catalog/price_readiness.py  AA-1029: catalog-wide price readiness (one status per plan: priced, hand_priced, or the
                           cost sheet's reason: missing_rates / missing_fx / no_rule / no_components /
                           inactive_component; components without a published rate in the next 365 days by code, never
                           a net; summary per status and country; staff CSV) + the rate-sheet dry-run impact
  app/supply/rate_sheet.py AA-1029: supplier rate-sheet Excel import (openpyxl, read-only) into a draft contract
                           (the dry run adds `impact`: the plans that use the sheet's items, priced once it is published)
  app/supply/workbook_lists.py  AA-1382: the dropdowns (Excel list validation over a Lists sheet) and the "Advanced
                           file. Pilot FIT: use the Package grid" Read me line of the item-by-item templates;
                           template_lists.py: which code column of the rate sheet, the supplier pack and the tour price
                           workbook gets which list, and the lists from the database
  app/suppliers/pack_import.py  AA-1187: the supplier pack (one workbook per supplier -> the supplier pending, its
                           hotels, room types, services, a draft contract with rates and terms; Check then Import);
                           pack_sheet.py reads the workbook, pack_template.py builds the blank one, pack_activation.py
                           activates the pack's hotels and services with the supplier
  app/catalog/liveness.py  AA-986 L5: served state of a catalog key (served | retired | paused | not_in_catalog) from
                           v_tour + v_tour_retired, feature detection of the CIS 274 views, strict / soft reads
  app/catalog/lifecycle.py AA-986 L5: bk_tour_lifecycle_pull (outbox → inbox → staff notifications) + PullSchedule
  app/b2b/tenant_pull.py   AA-1028: bk_tenant_pull (catalog.v_tenant_account_v1 → booking.b2b_partners) + TenantPullSchedule
  app/b2b/served.py        AA-986 L5: 409 tour_not_served for a tp: line of a tour that is not served
  app/b2b/confirmation.py  AA-1037 G2: the booking confirmation (JSON / printable HTML; no traveller names, no prices)
  app/b2b/terms.py         AA-1037 G6: GET /booking/b2b/v1/terms (payment terms, credit status, policy, approved clauses)
  app/b2b/invoices.py      AA-1037 (1.5): the agency's own AA invoices + billing status (partner-scoped, field allow-list)
  app/b2b/supplier_requests.py  AA-1357 (bk-081): supplier requests before the agency quotes (create / reuse / supersede
                           per quote, answers, per-line state, line.supplier_status); supplier_request_plan.py (merge
                           hotel nights, one group per supplier, fingerprint); supplier_request_mail.py (bk_supplier_request_mail,
                           bk_supplier_request_tick + TickSchedule: e-mail, reminders, overdue notice, AA-1383 withdrawn
                           notice); supplier_request_hold_end.py (AA-1383, bk-088: a released / expired / cancelled
                           hold withdraws the requests only it needed); supplier_request_links.py (AA-1411, bk-096:
                           the DMC's answer link: hashed token per e-mail, the public page's states, answers through
                           the desk's answer_locked as supplier:link; rate windows in app/rate_window.py)
  app/routers/supplier_links.py  AA-1411: /booking/supplier-link/v1 (public, token in X-Supplier-Link: the page, the
                           answer); the page is frontend/app/supplier-answer/[token]/ (proxy.ts PUBLIC_PATHS)
  app/routers/supplier_requests.py  AA-1357: /booking/b2b-desk/supplier-requests (list, detail, answer, withdraw, remind;
                           desk UX: preview, bulk remind); app/b2b/supplier_request_desk.py the desk list (what each
                           request asks), counts per state filter, remind_many; app/b2b/answer_preview.py the answer's
                           price preview (final-quote pricing, nothing written); app/b2b/auto_accept.py a line whose
                           suppliers all said yes is accepted by the system; app/b2b/desk_filters.py test data off the
                           desk; app/b2b/desk_counts.py the desk header's numbers from each list's own query;
                           app/b2b/desk_inbox.py (AA-1322) GET /booking/b2b-desk/inbox, what agencies wait on from AA
  app/terms/               AA-1355 (root ADR 0024): registry.py (the contractable rules: owner, override column, AA
                           default key, range, schedule line), resolve.py (one pure merge: contract > AA default > not
                           stated; the stored basis), dmc.py (DMC commercial rules: GET / PUT
                           /booking/contracts/{id}/commercial-rules, the supplier's contract in force, back-to-back
                           warnings); the CRM and CIS never resolve terms
  app/b2b/confirm_gate.py  AA-1358: the supplier gate of the AA confirmation (basis + state per held line, 409
                           supplier_not_confirmed, the refusal audit, the administrator override); gate_desk.py the
                           staff side (holds waiting for suppliers, ask a hold's suppliers, the desk booking's supplier step)
  app/routers/supplier_gate.py  AA-1358: /booking/b2b-desk/supplier-gate (list, ask)
  app/routers/pricing.py   POST /booking/pricing/quote-preview (pricing.read); GET/POST /booking/pricing/rules,
                           /booking/pricing/fx-rates and /booking/pricing/cancellation-policies (AA-974), POST
                           …/{id}/approve|reject|withdraw (reads pricing.read, writes and withdraw pricing.write, approve and reject
                           pricing.approve, AA-1155); AA-1091: GET/POST
                           /booking/pricing/policy, POST …/policy/{id}/submit|withdraw|approve|reject (pricing_policy.*)
  app/routers/agency_pricing.py  AA-1030: /booking/pricing/partner-tiers (GET, POST, PATCH /{code}),
                           /partner-tier-discounts and /partner-rate-cards (GET, POST, POST /{id}/approve),
                           /partner-terms (GET, PATCH /{partner_id}: the partner's tier); pricing.read / pricing.write, the approvals
                           pricing.approve (AA-1155); AA-1189 D2: /partner-assortment (GET, POST, POST /{id}/approve) and
                           /partner-assortment/{partner_id}/preview (app/b2b/assortment.py)
  app/pricing/service.py   rule + FX in force + engine, shared by quote-preview and POST …/versions/{n}/price
  app/routers/suppliers.py /booking/suppliers* (list, summary, detail, create, edit, deactivate/activate, contracts)
                           and /booking/contracts/{id} (edit a draft, publish, expire) — supply.read / supply.write
  app/suppliers/           supplier + contract service (bk-008): place check, maker-checker publish, audit rows
  app/routers/supply.py    /booking/hotels*, /booking/room-types/{id}, /booking/services*, /booking/contracts/{id}/rates,
                           /booking/rates/{id}, /booking/supply/options, /booking/supply/rate-in-force (bk-010, AA-823);
                           GET|POST /booking/{hotels|services}/{ref}/media, PATCH /booking/media/{id} (AA-835, bk-023)
  app/supply/              hotels + room types + services (records.py, one implementation for both kinds) and supplier
                           net rates + the default net of a version item (rates.py); AA-835 S4: supplier photos
                           (media.py: base64 upload, type and size read from the bytes, S3 put to SUPPLY_MEDIA_BUCKET,
                           presigned previews, usage_rights / removal; the hotel list's photo count + first photo,
                           one grouped read per page, AA-994 S6d) and the CIS content read-back (content.py)
  app/contracts/           byte copies of AA-Ecosys docs/contracts/*.json (SHA-256 pinned by a test)
  tests/unit/              unit tests + migration guard (tests/migration_guard.py)
  tests/integration/       real Postgres: applies migrations/, checks role privileges, /ready, booking.job vs template
  tests/job_template/      byte copies of AA-CIS-App shared/jobs/job_table_template.sql + job_table_shape.py (AA-751;
                           never edited here, drift-checked by CI "Vendored CIS copies")
  scripts/                 check_vendored_copies.py (that drift check, also for app/auth/identity_verifier.py; stdlib,
                           GitHub contents API); export_openapi.py (writes docs/api/openapi.json, AA-899)
  Dockerfile               python:3.12-slim, port 8000, non-root, stdlib healthcheck
migrations/NNN_*.sql       schema booking, key bk-NNN (byte-copied to AA-CIS-Infra)
docs/adr/                  repo ADRs (0001 implements root ADR 0004)
docs/ui-spec.md            staff admin UI spec (AA-683; routes, waves, API per route)
docs/api/                  openapi.json (generated API reference, AA-899; never edited by hand) + README (how the
                           breaking-change check works, the api-breaking escape hatch)
docs/implementation-notes/ per-issue decisions (AA-678.md, AA-679.md, AA-680.md, AA-681-slice2.md, AA-681-slice3.md, AA-681-w1.md,
                           AA-683.md, AA-751.md, AA-751-release.md, AA-751-metrics.md, AA-751-B3-B4.md, AA-810.md,
                           AA-811.md, AA-822.md, AA-823.md, AA-825.md, AA-871.md, AA-891.md, AA-972.md, AA-973.md,
                           AA-974.md, AA-835.md, AA-682.md, AA-993.md)
.github/workflows/         ci.yml (5 required checks + non-required Frontend Build, Vendored CIS copies and Migration
                           preflight, AA-993 M4b: expand / contract class, number = main max + 1, no edit of a copied
                           file, AA-1024 l22: no added line naming a migration by an old number after a renumber,
                           .github/scripts/migration_refs.py), deploy-dev.yml (its Schema gate job waits until /booking/health/ready lists every
                           bk- key the commit needs), migration-sync-wake.yml (after a push to main touching
                           migrations/, rings the AA-CIS-Infra Migration Sync doorbell),
                           post-deploy-verify.yml (AA-993: called by deploy-dev.yml, also dispatchable with expected_sha),
                           release-please.yml (AA-891: release PR + tag, App token of aa-ecosys-ci-bot),
                           docs-lint.yml (AA-888: front-matter, ADR index, single-line AWS CLI, offline links; weekly
                           freshness report), api-contract.yml (AA-899: oasdiff breaking-change check of
                           docs/api/openapi.json against the base branch)
.github/scripts/           booking-deploy-preflight.sh (the Deploy Dev job guard, AA-751 B4), openapi_breaking.sh (AA-899,
                           byte copy of the AA-CIS-App script), post_deploy_verify.sh (AA-993, same file as AA-Partner)
.github/verify/            booking.rows (AA-993: the HTTP rows of the post-deploy verify; a PR that adds an endpoint worth
                           guarding adds a row)
.github/oasdiff/           severity-levels.txt (AA-899: oasdiff checks raised to error)
tools/docs/                docs lint tools vendored from AA-Ecosys tools/docs (AA-888; README says how to keep them identical)
docs/templates/            frontmatter.schema.json, copy of the AA-Ecosys schema the front-matter check uses
frontend/                  staff admin (AA-683), see "Staff admin frontend" below
```

## Runtime and request path

```text
client → API Gateway REST "aa-booking-dev" (ANY /booking/{proxy+})
       → existing VPC link → NLB → ALB HTTP listener, rule path /booking/*
       → target group :8000 (health check /booking/health) → this container
```

All resources (ECR `aa-booking-dev-api`, log group `/ecs/aa-booking-dev`, task/exec roles, secret
`booking/dev/database-url`, service, target group, listener rule, REST API, OIDC deploy role
`aa-booking-dev-app-deploy`) are defined in **AA-CIS-Infra** `accounts/aa365/booking.tf`. This repo
owns code only ("App owns code, Infra owns resources"). The service starts with `desired_count = 0`;
scaling to 1 is an approved, billable step.

Process environment (set by the task definition): `DATABASE_URL` (from the secret), `ENVIRONMENT`,
`GIT_SHA` and `APP_VERSION` (both baked into the image; `APP_VERSION` = the release version from
`.release-please-manifest.json`, AA-891), `DB_SSL` (only `test`/`local` may set `disable`), `WORKER_ENABLED`
(optional; default on when `ENVIRONMENT=dev` and `DATABASE_URL` is set), `CIS_JWKS_URL` and
`STAFF_JWT_ISSUER` (optional; the CIS bridge, default the Dev CIS, `https://api-cis.lumiguides.it.com[/auth/.well-known/jwks.json]`).
`B2C_INTAKE_ENABLED` is retired with the B2C half (AA-1046); a value left in the task definition is ignored.
Cognito (AA-680, all optional and **not set on Dev**, defaults are code constants in `app/auth/identity_config.py`):
`COGNITO_WORKFORCE_ISSUER`, `COGNITO_BOOKING_STAFF_CLIENT_ID`, `COGNITO_BREAKGLASS_CLIENT_ID` (same names as CIS).
E-mail (AA-811, all optional): `STAFF_NOTIFY_EMAIL` (staff inbox for the Dev copies of the agency invoice reminders;
empty = no e-mail outside prod),
`SES_FROM_ADDRESS` (must equal the Infra `ses_from_address`, the only From the task role may use; empty = no e-mail),
`SES_CONFIGURATION_SET` (Infra `aa-email-<env>-transactional`), `SES_REGION` (default `us-west-1`), `STAFF_ADMIN_URL`
(links in staff e-mail; default `https://booking.lumiguides.it.com`).
B2B API (AA-972, both set by AA-CIS-Infra `booking.tf` from the M2M pool and the AA-Partner client; empty = every
`/booking/b2b/v1` route answers 503): `COGNITO_M2M_ISSUER`, `COGNITO_M2M_CRM_CLIENT_ID`.
Supplier photos (AA-835 S4, set by AA-CIS-Infra `booking_media.tf` / `booking.tf`): `SUPPLY_MEDIA_BUCKET` (the
`aa-booking-<env>-supply-media-<account>` bucket, checked against the bk-023 naming rule at start-up; empty = uploads
answer 503 `media_storage_unavailable`) and `SUPPLY_MEDIA_REGION` (default `us-west-1`).
Operations documents (AA-682 S1, set by AA-CIS-Infra `booking_ops_docs.tf` with the ops-docs bucket (SSE-S3; every
object verb denied to any principal but the Booking task role) and the task-role grant `s3:PutObject` /
`s3:GetObject` on `ops-docs/*`): `OPS_DOCS_BUCKET` (the
`aa-booking-<env>-ops-docs-<account>` bucket, checked against the bk-026 naming rule at start-up; empty = uploads and
downloads answer 503 `ops_storage_unavailable`, everything else works) and `OPS_DOCS_REGION` (default `us-west-1`).
Signed-in travellers: `COGNITO_EXTERNAL_ISSUER`, `COGNITO_TRIPPLANNER_CLIENT_ID`, `COGNITO_BOOKING_CUSTOMER_CLIENT_ID`
are retired with the intake and the customer routes (AA-1046); old values are ignored.
Error tracking (AA-871, optional): `SENTRY_DSN` (Sentry off when empty; never logged) and `SENTRY_REQUIRED` (`true` =
start-up fails without a DSN, the missing-DSN guard; off until Infra wires the DSN secret).

## Releases (AA-891)

One version for the whole repo (API image and staff admin), kept by release-please in manifest mode
(`release-please-config.json`, `.release-please-manifest.json`; `CHANGELOG.md`; tags `vX.Y.Z`; pre-1.0 a `feat` or a
breaking change bumps the minor, a `fix` the patch). `.github/workflows/release-please.yml` keeps one release PR open on
`main`, opened with a token of the GitHub App `aa-ecosys-ci-bot` (environment `ci-bot`) so the required checks run on
it; merging it tags the release. The version also lives in `backend/pyproject.toml` (an `extra-files` entry, bumped by the
same PR). A release commit deploys nothing (Deploy Dev ignores those files, Deploy Admin Dev watches `frontend/**` only);
the next backend deploy, or a Deploy Dev dispatch on `main`, bakes the new version, which `GET /booking/health` returns
as `version` next to `git_sha`. Details: `docs/implementation-notes/AA-891.md`.

**API reference (AA-899).** `docs/api/openapi.json` is the OpenAPI document of the code, exported by
`backend/scripts/export_openapi.py` (no database, no secret; deterministic, no `servers`, `info.version` =
`unreleased`). The required Unit Tests check fails when it is stale; the "API contract" workflow diffs it against the
base branch with oasdiff and fails a PR that breaks a **public** path (`/booking/b2b/v1/*`, `/booking/health*`,
`/booking/ops/*`) unless the PR carries the label `api-breaking` or a `type!:` title. Staff routes (only this repo's
staff admin calls them) are reported as warnings. Each release gets the document as an asset
(`aa-booking-openapi-vX.Y.Z.json`, stamped with the version). How-to: [`docs/api/README.md`](docs/api/README.md).

## Logs, request ids and errors (AA-871)

- Every stdout line is **one JSON object** (structlog; the existing stdlib `logging` calls render the same way):
  `timestamp`, `level`, `logger`, `event`, `service`, `environment`, `git_sha`, and the bound context: `request_id` on
  every line written while serving a request, `job_id` + `job_kind` on every line written while a job runs. One
  `request_completed` line per request (method, path, route template, status, `duration_ms`; no query string) replaces
  uvicorn's access log. Values are redacted before rendering (`app/observability/scrub.py`: e-mails, `+` phone numbers,
  Bearer tokens, JWTs, key-like query values, Postgres `Key (email)=(…)` details, and whole values under keys such as
  `email`, `phone`, `name`, `token`, `authorization`). Log ids, never personal data (DM-6.4).
- **Slow statements** (AA-996): every pool connection carries a query logger; a statement at or over 1 s
  (`app.db.SLOW_QUERY_MS`, the pool `command_timeout` is 5 s) logs `slow_query duration_ms=… budget_ms=… catalog=…
  error=… sql=…` (compacted SQL text, never the arguments). A read cut by the timeout logs `error=TimeoutError`.
- **Stable savepoint names** (S291, AA-838, C4.3 review): every pool (`app.db.Database`, the Dev E2E fixtures) uses
  `app.pg_connection.StableSavepointConnection`, which names a nested `conn.transaction()` savepoint by its depth
  (`bk_sp_1`, `bk_sp_2`) instead of asyncpg's process-wide counter, so `pg_stat_statements` keeps a handful of
  SAVEPOINT texts on the shared RDS. Same class as AA-Partner (`crm_sp_<n>`) and CIS (`cis_sp_<n>`).
- **Request id:** a well-formed `X-Request-ID` (`[A-Za-z0-9._:-]{1,128}`) is kept, anything else is replaced by a new
  `uuid4().hex`; it is echoed as `X-Request-ID` on every response (the unhandled 500 too) and set as the Sentry tag
  `request_id`. API Gateway passes its `context.requestId` in that header once Infra maps it on the proxy integrations.
- **Sentry** (only with `SENTRY_DSN`): CIS AA-870 settings (`send_default_pii=False`, no bodies or cookies, header
  allowlist, 10 % traces / profiles) plus no frame locals, no `user`, and the scrubber over every text field;
  `release` = `GIT_SHA`. A job that ends `failed` is captured with tags `job_kind` / `job_id`.

## E-mail (AA-811)

Booking sends transactional e-mail through **Amazon SES** on acc2 (identity `lumiguides.it.com`, Infra
`accounts/aa365/ses.tf`; the task role may send only as `ses_from_address`, IAM `ses:FromAddress`). The staff "new
inquiry" e-mail (`bk_notify_email`) is retired with the B2C intake (AA-1046). **Agency invoice reminders** (AA-1037 G4,
`bk_agency_invoice_reminders`, daily, `app/agency_billing/reminders.py`): an overdue issued agency invoice gets one
e-mail per step it reaches (pricing policy parameter `agency_reminder_steps_days`, seed 1 / 7 / 14 days overdue, plus the credit-stop
step at the agency's `suspend_after_days`; only the highest step reached), to the bill-to billing e-mail of the
invoice, recorded once per (invoice, step) in `booking.agency_invoice_reminder` (bk-044). Outside `prod` every
reminder goes to `STAFF_NOTIFY_EMAIL` instead (the agency address named in the body). The per-booking deposit and
balance invoices (AA-1361, `bk_booking_invoices`) are reminded the same way; an unpaid invoice never cancels a booking
(PR-33 decision D4c): the credit stop only pauses new holds. **Contract expiry e-mail**
(AA-1177, Jira PR-31, `app/supply/contract_expiry_mail.py`): the job `bk_contract_expiry_watch` e-mails each supplier
contract it announced to the active staff of the roles in the pricing policy value `contract_expiry_mail_roles` (bk-074,
seeded admin + contracting; a custom role counts as its `based_on` built-in role while not archived and holding
`supply.read`), one message per person, on every environment (staff are internal; outside `prod` the
subject starts with the environment); see "Add-on offers" below. Bounce/complaint suppression in Booking
tables is not built yet (the SES configuration set's account suppression list applies).

## The B2C part is retired (AA-1046; AA-1034 R0 and AA-1037 before it; root ADR 0019 d8)

Adventure Asia sells to partner agencies only. The B2C code is gone (AA-1046 part 1): the customers (`/booking/customers`,
traveller sign-in), the customer invoices and payments (`/booking/invoices`, `/booking/payments`,
`/booking/billing/summary`, `/booking/trip-cases/{ref}/billing`), My Payments (`/booking/customer/v1`, contract
`booking.customer.v1`, retired with the TripPlanner My Payments section), Send to the customer
(`…/versions/{n}/send`), the TripPlanner inquiry intake (`bk_inquiry_pull` / `bk_inquiry_process`) and its staff
e-mail (`bk_notify_email`), the customer payment reminders, customer payment evidence files, and the settings
`B2C_INTAKE_ENABLED`, `COGNITO_EXTERNAL_ISSUER`, `COGNITO_TRIPPLANNER_CLIENT_ID`, `COGNITO_BOOKING_CUSTOMER_CLIENT_ID`
(an old value in the task definition is ignored). B2B cases come only from the B2B confirm path
(`POST /booking/b2b/v1/holds/{id}/confirm`).

- **The tables are gone**: the B2C drop file `bk-076` (`migrations/076_aa1037_retire_b2c.sql`; planned as bk-045, which
  went to the finance file first, AA-1061) (`-- migrate: destructive`, DRY RUN + tech-lead approval, root
  `docs/audits/2026-11-05-S270-aa1037-b2c-drop-dryrun/`) was applied on Dev on 2026-11-29 (DB Migrate run
  46219265876). It dropped the customer and customer money tables, archived the money rows whole into the owner-only
  `booking.retired_b2c_record` (10 years, DM-7.1 accounting exception), dropped `trip_cases.customer_id`, and lets a
  new trip case in only as b2b. The customer master, its identities, OTPs, sessions and `media_files` were dropped
  without an archive (DM-7.1 rows "retired").
- **b2c trip cases are kept history, read-only**: every staff write on a `channel = 'b2c'` case answers 410
  `{"detail": "b2b_only", ...}` before any write (`app.b2c.refuse_b2c_case_write` and its siblings read only the
  case's channel; each route lists the 410 in `docs/api/openapi.json`): `PATCH /trip-cases/{ref}`, `POST .../status`,
  `.../assign`, the proposal versions (`POST .../versions`, `PATCH` / `DELETE .../versions/{n}`, `PUT .../items`,
  `POST .../price`, `.../approve`), a new version from a trip plan, supplier bookings (`generate`, create, `PATCH`,
  `request`, `confirm`, `decline`, `cancel`, `rerequest`), trip checks and operations files (customer payment
  evidence, or a b2c case's supplier booking). A staff-made case (`POST /booking/trip-cases`, a new case from a trip
  plan) was always a B2C case: 410 too (`app.b2c.refuse_new_case`).
- **Reads stay**: the trip case list, detail, versions, checks and supplier bills of the kept b2c cases (no customer
  columns any more: a b2c case names no traveller; the staff admin labels it "Traveller (B2C history)").
- **Stays open**: supplier bills and payouts (AA's own payables, even for a past B2C trip); the B2B API and desk;
  catalog, supply, pricing, agency billing.
- **Jobs**: the retired kinds (`app.b2c.RETIRED_KINDS`) have no handler; the worker cancels a leftover queued row.
  `bk_case_lifecycle` moves only B2B cases and `bk_ops_reminders` names only B2B cases (each result says
  `"b2c": "frozen"`). Retention keeps running on every row: the DM-7 clearing of trip-check emergency contacts,
  `bk_retention_inbox_redact` on the kept inquiry inbox rows (DM-6.6), and the DM-6.7 traveller erasure, a reviewed DB
  Migrate `run-script` (root `docs/legal/dsar-erasure-runbook.md`).
- **DB backstop**: the drop file swaps `trip_cases_channel_chk` for "b2b, or b2c created before the drop" (the kept rows stay
  valid and redactable). A strict `CHECK (channel = 'b2b')` would refuse every UPDATE of a kept b2c row, the erasure
  redaction included (even `NOT VALID`), so it is not added while b2c rows exist.
- **Staff admin**: `lib/config.ts` `B2C_INTAKE_OPEN` is `false` for good; `ui/booking/b2cFrozen.ts` takes the
  B2C-only permissions out of the staff profile and, inside a b2c case, the case, version and operations writes; a b2c
  case shows a "Read-only" pill. The Customers pages, the customer invoice and payment pages, the case Billing tab and
  money badge, Send to customer and `/cases/new` are gone; `/billing` is the supplier bills. Source guards:
  `ui/booking/b2cOff.test.mjs`, `ui/booking/b2cFrozen.test.mjs`.

## Staff authentication and permissions (AA-680; root ADR 0006 / 0006a, ADR 0004 O1)

- Every `/booking/*` route except `/booking/health*`, `/booking/ops/*` and `/booking/b2b/v1/*` (M2M, see "B2B API")
  needs `Authorization: Bearer <token>`,
  checked by the multi-issuer verifier (`app/auth/identity_verifier.py`, a byte copy of the CIS module: RS256 only, the
  issuer picked by the unverified `iss`, one JWKS cache per issuer, unknown `kid` refetch at most every 60 s, last good
  keys kept on a failed fetch; no key set ever loaded = 503 `auth_unavailable`, any bad token = 401 `invalid_token`).
  The lifespan prefetches both JWKS in the background (`identity_jwks_prefetched` per issuer; off when
  `ENVIRONMENT=test`). Accepted (`app/auth/identity_config.py`):
  - **WORKFORCE** (issuer `DEV_WORKFORCE_ISSUER` in `backend/app/auth/identity_config.py` on Dev) x clients
    **booking-staff** and **breakglass**: access tokens only (`token_use = access`), the client in `client_id` (no
    `aud` check), roles from `cognito:groups`. `cis-admin` is not accepted (no CIS screen calls Booking yet).
  - **BRIDGE** (retired, AA-911 S271): `BRIDGE_ENABLED = False`, production accepts WORKFORCE only and a bridge
    token is 401. The bridge profile (`iss` = `STAFF_JWT_ISSUER`, `aud` = `booking`, role in `cis_role`) and its
    provisioning code stay only for the test issuer of `tests/staff_tokens.py` (`include_bridge=True`) until the
    endpoint tests move to WORKFORCE tokens; then they are deleted.
- **WORKFORCE identity (bk-016).** The Booking role is the first `booking-*` group in the order `booking-admin` →
  `admin`, `booking-sales` → `sales`, `booking-contracting` → `contracting`, `booking-content_creator` →
  `content_creator`, `booking-finance` → `finance` (AA-1035 R2, root ADR 0019 d3 / d9; bk-038 lets the row hold it),
  re-read on **every** request (a change is written and audited `staff.role_synced`); no
  `booking-*` group = 403 `no_booking_role`, nothing written. `cis_role` = the highest `cis-*` group (informational;
  the R2 CIS groups included, `cis-reviewer` read as `content`). **Finance** issues invoices and records payments
  (`billing.read`, `billing.write`; verifying a payment stays `admin`, design D6) and sees nothing else; it comes only
  from the group, which the CIS Staff page grants through `shared.staff_app_grant` role `finance` (CIS 363), never
  from the bridge (`ROLE_FROM_CIS` has no finance entry; CIS mints no bridge token for its R2 roles).
  The row is found by `(cognito_iss, cognito_sub)` only and never rebound. No row → one is created, active, keyed
  `'cog:' || sub` (`email` from the token, `name` = the e-mail local part; audited `staff.provisioned`). Bridge-era rows
  keep their CIS key: AA-CIS-Infra `db/scripts/aa680_link_staff_cognito.py` links them once from `shared.admin_users`.
  A `cog:` key already bound to another issuer = 403 `identity_conflict`. `active = false` = 403 `staff_inactive`:
  `active` stays a Booking admin switch (suspend); the **role** of a linked row is refused by `PATCH
  /booking/staff/{id}` with 409 `managed_in_directory` (it is managed in CIS → Platform → Staff). `GET /booking/staff*`
  shows `managed_in_directory`.
- **Administrator MFA (AA-1111 S2, root ADR 0006c, bk-061; `app/auth/admin_mfa.py`).** A WORKFORCE `booking-admin`
  session (not the Preview client, not a Dev-only E2E identity) must show an authenticator code: the verified access
  token's Cognito `amr` claim holds `otp` (password + TOTP gives `["pwd", "otp", "mfa"]`, an e-mail code
  `["email_otp"]`). While the pricing policy parameter `staff_admin_mfa_required` (Pricing > Policy, section "Staff
  sign-in", boolean, approved by the administrator group, seeded false) is true, a session without it is refused 403
  `mfa_required` before the staff row is read; false, it is served and logged `staff_admin_mfa_check
  outcome=would_refuse` (`satisfied` when the code was used; one line per identity and outcome per 10 minutes). The
  switch is read at most every 30 s per process; no approved version in force reads false (logged). Other roles are
  never checked. Enrolment and the switch-on order: AA-CIS-Infra `docs/runbooks/staff-admin-mfa.md`.
- **BRIDGE provisioning** (unchanged): first valid token → `booking.staff_users` row keyed by `sub`: CIS `admin` →
  active Booking `admin`; `reviewer` → `sales`, `content` → `content_creator`, **inactive** (403 `staff_inactive`)
  until a Booking admin activates them. Later bridge tokens only refresh email/name/cis_role/last_seen_at, also on a
  linked row. A bridge `sub` starting with `cog:` is 401.
- **Custom staff roles (AA-1155 T5-T7, root spec `.kiro/specs/AA-1155-custom-staff-roles`, root ADR 0006a A14 /
  A10g; `app/auth/custom_roles.py`, `app/auth/role_editor.py`).** Built-in roles stay in code; `booking.staff_role` /
  `booking.staff_role_capability` (bk-062) hold custom roles only. A token with the group `booking-custom` and no
  built-in `booking-*` group (a built-in group always wins, so an administrator never reads the tables) holds the custom
  role its CIS Staff page grant names: the view row of its `sub` (`booking_role_code` a `custom_*` code), the role
  (not archived) and its capabilities, narrowed to the ones the code knows and never the approve class (`*.approve`,
  `*.approve_<x>`, `supplier.activate`, `contract.publish`, `stop_sale.approve`, `payout.write`, `payment.verify`,
  `billing_config.write`, `staff.admin`, `supplier_bank.read`). Each read is reused at most 60 s per process (`CACHE_S`, the spec's
  revocation bound, a technical constant). The staff row's `role` is synced to the code (audited); `Staff.can` answers
  from the role's capabilities; `/booking/staff/me` adds `role_label`. No grant, a built-in code, an unknown or archived
  role: 403 `no_booking_role`; the view or the tables unreadable: 403 `custom_role_unavailable` (custom holders only).
  The Staff list, profile and picker name a custom role by its label, read fail soft (the admin's `/staff` opens with
  the role table unreadable). **Role editor** (Admin -> Roles, `/roles`): `GET /booking/staff-roles` for `staff.admin`
  or an owner (the CIS `is_owner` marker, read from the view uncached; unreadable = not an owner); `POST` clones a
  built-in role (its capabilities without the approve class, or a given set) and `PATCH` relabels, sets the
  capabilities or archives / restores, owner only (403 `owner_only`), 400 on an approve-class or unknown capability,
  each change audited before and after (`staff_role.created` / `staff_role.updated`). **A10g** (Dev only, exactly
  `cis-custom` + `booking-custom`): the custom-role maker creates and deactivates its own SYNTHETIC supplier; every
  approve-class write it sends (a route gate in the approve class, or supplier / hotel / service activate, contract
  publish, stop-sale review) is answered 403 `forbidden` from its capabilities before any record is read.
  **Seeded custom roles**: `custom_product_ops_accounting` "Product, ops & accounting" (bk-062, based on contracting)
  and `custom_b2b_desk` "B2B desk" (bk-092, AA-1393, based on sales): exactly Sales minus `bill.read`, so the content
  staff member works the B2B desk, trip cases, customers and supplier requests and never sees supplier bills, payouts
  or supplier bank accounts. The CIS preset "Content + B2B desk" (CIS 532) grants it.
  **Supplier bank account list**: even the masked list (bank, last 4, call-back note) needs `supply.read` and one of
  `bill.read` / `supplier_bank.read|write|approve` (`app.suppliers.bank_accounts.LIST_NEEDS_ANY`, AA-1393); every
  built-in supply reader holds `bill.read`, so only such custom roles (and Preview sessions) are refused, and the
  supplier page hides the Bills and Bank accounts tabs from them (`frontend/lib/supplierTabs.ts`). The same rule
  (`bank_accounts.hidden_audit_families`) leaves the `supplier_bank_account.*` audit rows (bank, last 4, status, who
  approved or viewed) out of the supplier's recent activity (`GET /suppliers/{ref}`, before the 20-row limit) and out
  of the admin audit log (`GET /audit-logs`) for such a reader.
  **Money rows of the staff notification feed** (AA-1393): every staff member reads the shared queue, so a row whose
  type family carries money shows (feed, bell count, mark-read) only with the capability in
  `app.notifications.service.FAMILY_CAPABILITY`: `supplier_bill.*` / `supplier_payout.*` / `payout.*` need
  `bill.read`, `supplier_bank.*` `supplier_bank.read`, `agency_billing.*` / `agency_payment.*` / `agency_invoice.*` /
  `billing_entity.*` / `billing_terms.*` `agency_billing.read`, `invoice.*` / `payment.*` `billing.read`, and the
  supplier cost / net rate families `supplier_cost.*` / `departure_cost.*` / `case_cost.*` / `supplier_net.*` (none
  written yet) `bill.read`. A family that matches `MONEY_FAMILY` (bill, payout, bank, payment, invoice, refund, cost,
  margin, profit, `net` as a whole word of the family, ...) but is not in the map shows to nobody (default deny); a
  unit test keeps every type the code writes mapped.
- **Dev-only E2E owner (AA-1176, root ADR 0006a A10h; `app/auth/e2e_owner.check_session`).** The WORKFORCE
  address `e2e-owner@e2e-mail.lumiguides.it.com` with exactly `cis-admin` + `booking-admin` is the agent's
  administrator "like the tech lead": a plain `admin` session, NOT read-only and not an E2E writer (no allow-list, no
  synthetic-record rule). Refused before any DB access outside `ENVIRONMENT` exactly `dev` (403 `e2e_not_allowed_here`,
  reads too) and with any other group set or a look-alike address (403 `e2e_scope`). Exempt from the administrator MFA
  switch (its code is readable only by the MFA admin role). Its owner marker comes from CIS like any owner's (sign in to
  CIS first: the view lists linked rows only), so it may start a view-as; it never self-approves; its first-sign-in
  staff row and audit row say "E2E owner (agent, Dev only)". Synthetic records only is an operating rule (ADR).
- **Pilot fence (AA-1054, root ADR 0006a; `app/auth/pilot_fence.py`).** One switch for CIS and Booking: the CIS platform
  setting `cis.platform.pilot_e2e_fence` (CIS 495, Platform › Settings, maker-checker, audited by the CIS registry).
  Booking holds no copy and no grant on the CIS settings tables: it reads the value in force through the read-only
  contract view `catalog.v_pilot_fence_v1` (CIS 496, SELECT to `booking` only; cached 30 s per process). A WORKFORCE
  token whose address is of the E2E mailbox domain (every Dev-only E2E identity, any local part) is refused right
  before its first database read: 403 `e2e_pilot_fence` while the switch is on, 403 `e2e_pilot_fence_unknown` when
  the view cannot be read (fail closed). Real staff never read it. Turned on on the pilot day (root runbook
  `docs/ops/runbooks/pilot-agency-onboarding.md`, "Pilot day").
- **Role mailboxes of system e-mail (AA-1384, business owner decision D16; `app/mail_roles.py`).** One value for CIS and
  Booking, the CIS platform setting `cis.platform.mail_role_mailboxes` (CIS 529, Platform › Settings, maker-checker),
  read through the contract view `catalog.v_mail_role_mailboxes_v1` (CIS 530, SELECT to `booking` only) once per mail
  job run. Every Booking e-mail keeps the From `SES_FROM_ADDRESS` and gets Reply-To its role's mailbox: supplier
  (`info@`) for the booking request, its reminders and withdrawn notice and the purchase order; agency (`sales@`) for the
  overdue invoice reminders; technical (`admin@`) for the contract expiry staff e-mail. The roles of `copy_roles` also
  get a blind copy, in prod only (outside prod the message already goes to `STAFF_NOTIFY_EMAIL`). View unreadable or no
  row: the mail goes out as before, without Reply-To or copy (logged `mail_roles_unreadable`).
- **View as a lower role (AA-1157, root ADR 0019 d5 as amended; `app/auth/view_as.py`, `app/routers/staff_view_as.py`).**
  An owner (the CIS `is_owner` marker, read uncached; the business-owner marker alone does not qualify) starts
  `POST /booking/view-as` (`{role, minutes 5-60, reason?}`) on a built-in role or an active custom role whose read
  permissions (every permission a GET route checks, walked from `app.routes`, plus every `*.read`) are a subset of the
  owner's (403 `view_as_not_downward`; unknown or archived 404). Under a per-staff advisory lock the owner's other open
  views end (`superseded`), then one `staff.view_as_started` row goes to `booking.audit_logs` (entity `staff_view_as`,
  id = the new session id) with the viewer's role, the target role, its label, its FULL capability list, the start,
  the expiry and the reason; no new table. The session id is opaque (uuid4, not signed: Booking has no signing secret;
  it is checked on every request against its start / end rows and bound to the viewer, and can only narrow rights).
  The staff BFF keeps it in the httpOnly cookie `bk_view_as` and sends it as `x-booking-view-as`. `current_staff`
  refuses every non-GET/HEAD/OPTIONS request carrying it with 403 `view_as_read_only` before any database access; a
  read runs as the target role (permissions target ∩ viewer, no E2E grant, `view_as` set, `/booking/staff/me` adds
  `view_as` and `read_only`), and the owner markers (`custom_roles.is_owner`, `is_business_owner`, `markers`) read
  False during it (`custom_roles.VIEWING`). A dead session (ended, expired, start row erased, owner lost, role archived
  or no longer downward) gets one `staff.view_as_ended` row and answers 409 `view_as_ended`; another viewer's 403
  `view_as_not_own`. Back = `POST /booking/view-as/{session_id}/end` (as the owner, without the header); sign-out =
  `POST /booking/view-as/end-all` (every sign-out, also after the view cookie expired); `GET /booking/view-as` outside a
  view ends the caller's views past their expiry (the banner's check at 0 minutes); a view past its expiry always ends
  as `expired`. The session id never reaches the page (`ViewAs.public()` leaves it out). The staff BFF refuses every
  write of a view itself (never forwarded) with one structured log line `booking_view_as_write_refused`; the API's own
  refusal logs the same event name. Under `/booking/view-as`, not `/booking/staff/...` (`GET /booking/staff/{id}`).
- Permissions are a matrix in code (`app/auth/staff.py`, provisional until the PRD matrix is confirmed).
  **Lean staff roles step 1 (AA-1150, S286)**: `finance` also reads trip cases, prices, supply, operations, supplier
  bills and the catalog (`trip_case.read`, `pricing.read`, `supply.read`, `ops.read`, `bill.read`, `catalog.read`; it
  writes none of them and `payout.write` stays admin). Three approval capabilities are split out of the write rights
  so a maker role can exist without them: `supplier.activate` (`POST /suppliers/{ref}/activate`; since AA-1158 every
  new supplier starts `pending` and its creator never activates it, see "Approval rules"), `contract.publish`
  (a contract's `status=published`) and `stop_sale.approve` (approve / reject a pending stop-sale, approve the end of
  one, and the same decisions on a season calendar's stop-sale range); all three = admin, contracting (the built-in
  `contracting` is shown as "Product & operations"), none in the preview cap. **Approve split (AA-1155 T4.1, root spec
  R4.3)**: the approvals the remaining write rights carried are split the same way, each checked in the service before
  anything is read (403 `forbidden`): `pricing.approve` (approve / reject a pricing rule, FX rate or cancellation
  policy, approve an agency tier discount or rate card, approve a departure price adjustment, reject another person's
  pending one or withdraw one in force; making a row and withdrawing one's own pending row stay `pricing.write`),
  `b2b_desk.approve` the same for an agency allotment (proposing one and withdrawing one's own pending one stay
  `b2b_desk.write`, so sales proposes and no longer decides), and `supplier.activate` also activates a hotel or a
  service (deactivating stays `supply.write`; a hotel or service created by a role without it starts `inactive`, a
  holder's starts `active`). Each = admin, contracting; a custom role never holds one (root spec D4). The rest of the matrix:
  read trip cases = admin, sales, contracting, finance; customers read = admin, sales, contracting; write / assign / versions / customers write = admin,
  sales; staff directory (pickers) = admin, sales, contracting; pricing (margins, net costs, FX: `pricing.read`) =
  admin, sales, contracting, finance; new pricing rule / FX rows (`pricing.write`) and their approval (`pricing.approve`) = admin, contracting
  (maker-checker: the creator of a row cannot approve it, 403 `own_row`); suppliers and supplier contracts read
  (`supply.read`) = admin, sales, contracting, finance, write (`supply.write`) = admin, contracting (contract publish
  also needs `contract.publish`, and maker-checker: no writer of the draft (AA-1158 `writers`), 403 `maker_checker`; hotels, room types, services, supplier rates and supplier
  photos (AA-835) use the same pair, and writing a rate makes you the contract's maker); catalog reads (`catalog.read`) = every role,
  content_creator and finance included (without the price hint, channel and commercial notes, which need `pricing.read`); the
  trip plan commercial row (`trip_plan.write`) = admin, contracting; "Use for trip case" = `trip_case.write` +
  `version.write` (admin, sales); block / archive customers, staff admin, audit log read, retention runs and status
  (`retention.admin`, AA-825), B2B partners (`b2b.admin`, AA-972) = admin; a trip plan's bookable components (AA-972)
  are read with `supply.read` and replaced with `trip_plan.write`; its fixed departures (AA-973) the same pair; its
  price matrix and supplier (AA-996, bk-032) are read with `pricing.read` and written with `trip_plan.write`; B2B
  cancellation-fee policies (AA-974) are pricing data: `pricing.read` / `pricing.write` / `pricing.approve`, maker-checker like rules;
  agency price tiers, tier discounts and partner rate cards (AA-1030) the same capabilities and maker-checker, and moving a
  partner to another tier is `pricing.write` (audited, no second person: it changes no rate).
  **Pricing policy parameters (AA-1091, bk-050, root ADR 0005b d6 / d15)**: every business policy value (quote
  validity, surcharge rules, auto-publish and highlight thresholds, provisional uplift,
  deposits, gala days, agency currency) is a versioned row of `booking.pricing_policy`, changed on Pricing > Policy,
  never a constant in code (tech lead rule S278). Every parameter also ships its operator's guide
  (`app/pricing/policy_guides.py`, AA-1096 l23, the platform-wide shape `{"en"|"vi": {what, raise, lower, when,
  example}}`): a new parameter without a complete EN + VI guide fails `tests/unit/test_aa1096_policy_guides.py`. Read `pricing_policy.read` = admin, sales, contracting, finance (in
  the preview cap); propose `pricing_policy.write` = admin, contracting, finance; approve or reject the price
  parameters `pricing_policy.approve` = admin, contracting (the product / pricing lead), the FX, tax, surcharge and
  payment parameters `pricing_policy.approve_finance` = admin, finance; never the version's maker (403 `own_row` + a
  table CHECK). A change takes effect on its day (today or later, never backwards) and applies to new quotes,
  versions and tariffs only. The B2B quote reads `quote_validity_days` (`valid_until`); the other parameters are
  stored for the price-version, season-calendar and tariff slices.
  **AA tours are FIT (AA-1356, S302, Jira PR-33 rule R1)**: no group price and no condition on the party size. The
  parameters `group_on_request_min_pax` (a `tp:` line of 9+ travellers was forced `on_request`), `foc_one_per_pax`,
  `group_deposit_pct` and `group_deposit_days` are retired (`policy_params.RETIRED`): their rows stay in
  `booking.pricing_policy` as history, the code neither lists nor reads them, and a quote's availability comes from
  data only (departure seats, stop-sales, supply, a provisional price). `b2b_fixed_departures_offered` (bk-080,
  section departures, seeded **off**) decides whether agencies are offered fixed departures: off = `GET /products`
  answers `has_fixed_departures` false, `GET /departures` lists none, the tariff marks no row `departure_adjusted` and
  an agency `POST /quotes` line naming a `departure_id` is 422 `invalid`; the departure code stays dormant for staff
  (departure pages, the staff desk, which is AA's own sale like the assortment exception, existing holds).
  **Any party, one traveller included (AA-1355, S308, Jira PR-35 item 1; root ADR 0024 Note S308)**: no AA rule
  refuses, surcharges or puts on request a line for its number of travellers. A supplier's own minimum is recorded and
  priced from, never enforced: (a) a party below every pax band of a unit's rates takes the smallest band's rate
  (`app.supply.rates.rates_in_force_many`: one more query only when an ask found no rate; the rate carries
  `min_party`; a gap between bands or a party above the largest band is still "no rate"), so the quote, the tariff's
  1-traveller row, the package and the departure cost read the same price; (b) a hand price version whose rows all
  start above the party prices it from its smallest band (`hand_price.pick`), the single supplement added for a
  traveller alone in a room; (c) an add-on offer's `min_pax` is never a 422 (`addon_rules.below_min`). Each puts
  `price_note.party` = `{code below_supplier_min_party, min_party, basis[]}` on the stored quote line
  (`app.b2b.party_note`): staff only (the B2B desk pill "Below the supplier's minimum"), not hashed, never in an
  agency answer; the supplier request and the final quote carry the supplier's real answer. A new desk or supplier
  booking decline never takes `minimum_not_met` (`desk.NEW_DECLINE_CODES`; the code stays readable on older lines).
  **Per-person price for N travellers (private tour) (AA-1175, bk-066; relabelled from "Group size bands" by
  AA-1356)**: `price_pax_bands` (type `pax_bands`, section prices, approver pricing) holds
  the bands of the computed price matrix as `[[smallest, largest | null], ...]`: from 1, no gap or overlap, only the
  last band open, each value 1..60, at most 8 bands (`app/pricing/pax_bands.py`, `MAX_BANDS` bounded by the 200-row
  matrix). The cost sheet, the readiness probe and through them the agency tariff (its rows are the matrix rows) read
  it for the recompute day; the price setup workbook's README names the bands in force; hand prices keep any Pax min /
  Pax max. The B2B quote prices the real party from components and never reads the bands, so it can be lower than
  the tariff row of the party's band. Approval is the same
  two-person flow as every pricing parameter (no business-owner self-approval: the table CHECK `actor <> maker`).
  **S279 thresholds (AA-1096, bk-056)**: every Booking threshold and policy value is a parameter too, grouped by
  `section` on the page: holds (`b2b_hold_hours`, `b2b_hold_extend_hours`, `b2b_hold_max_extensions`,
  `b2b_rehold_limit_per_day`), the on-request desk SLA, traveller ages, `departure_decision_days_default`, the ops
  lifecycle and reminder days, `agency_reminder_steps_days`, `agency_deposit_due_business_days` (AA-1361, bk-084: the
  per-booking deposit invoice's due day after the confirmation when no supplier contract of the booking sets one), `rounding_increment_by_currency` (the engine takes the
  increments as an argument) and the retention windows. Readers use `app.pricing.policy_values` (value in force on the
  UTC day, no fallback in code: a missing value is 503 / a failed job). The retention windows and
  `emergency_contact_keep_days` are approved by `pricing_policy.approve_admin` = admin (a DM-7.5 decision). The
  `booking.settings` rows of these values are no longer read (marked "Moved (bk-056)"); the dead B2C rows and
  `ops_docs_max_bytes` are "Retired (bk-056)" (the document cap is the code bound tied to the BFF body cap);
  `b2b_ops_timezone` and `b2b_ops_contact` stay settings. A parameter no code reads yet has `pending` text, shown as a
  "Not enforced yet" badge. The page's second tab edits the B2B cancellation fee schedules. CI guard
  `tests/unit/test_aa1096_settings_lint.py`: no new policy-named numeric constant or env number in `app/b2b`, `ops`,
  `retention`, `pricing`, `agency_billing` without `# technical-constant: <why>`.
  **Price list versions and seasons (AA-1091, bk-054 / bk-055, root ADR 0005b d6)**: hand prices are versions, never an
  overwrite (`PUT …/prices` answers 409 `price_versions`). Read with `pricing.read`; draft, save, submit and withdraw
  one's own draft or pending version `price_version.write` = admin, contracting (the customer-service maker);
  approve, reject, or withdraw a published version `price_version.approve` = admin, contracting (the product / pricing
  lead), never the version's maker (403 `maker_checker` + table CHECKs). Season calendars, ranges and holiday events:
  propose `season.write`, approve / reject / approve a removal `season.approve` (both admin, contracting), never one's
  own change; the calendar of a trip plan is set with `trip_plan.write`.
  Operations (AA-682 S1, bk-026): supplier bookings and their documents `ops.read` / `ops.write` = admin, sales,
  contracting (`ops.read` also finance since AA-1150; `ops.read` is in the preview cap); confirming or declining a booking of an on-request B2B line also
  needs `b2b_desk.write`; net amounts in the responses need `pricing.read`. Trip checks and the lifecycle runs (AA-682
  S2, bk-027) use the same `ops.read` / `ops.write`; the customer name in the check list also needs `customer.read`.
  Billing (AA-682 S3, bk-028): invoices and payments `billing.read` / `billing.write` = admin, sales (contracting sees
  no customer money; the case detail hides its `money` badge without `billing.read`); verifying a payment
  `payment.verify` = admin and never the person who recorded it (403 `maker_checker`); voiding a verified payment needs
  `payment.verify` too. None of the three is in the preview cap (critic note 8: bill-to snapshots, payment refs).
  Supplier bills (AA-682 S4, bk-030): `bill.read` = admin, sales, contracting, finance; `bill.write` / `bill.approve` = admin,
  contracting (never approving a bill they entered or whose amounts / lines they last changed, `facts_edited_by`: 403
  `maker_checker`); `payout.write` = admin (never on a bill they entered or last changed). The case cost vs billed panel also needs `pricing.read`. None of them is in the preview cap.
  Supplier bank accounts (AA-1158 part 2, bk-067): `supplier_bank.write` = admin, contracting, finance (entry, pending);
  `supplier_bank.read` = admin, finance (the full details of a pending or approved row, audited; approve class, so never
  a custom role); `supplier_bank.approve` = admin, and of the admins only the business owner (CIS `is_business_owner`)
  or the tech lead as the fallback approver (the platform owner marker `is_owner`), tech lead decision S289 (others: 403
  `bank_approver_not_allowed`, no Approve action, `approve_blocked` = `bank_approver_not_allowed`; they may still
  reject); never the enterer, except the business owner flagged (the row's `actions.approve` is false for the enterer
  otherwise). None is in the preview cap. A 422 on the entry or decision
  body names the fields and error types only, never a submitted value (`app.errors.redact_validation`).
  Agency billing (AA-1037, bk-041 / bk-042): `agency_billing.read` / `agency_billing.write` / `agency_payment.approve` /
  `billing_config.write` = admin, finance; approving or rejecting a payment is never its recorder's (403 `maker_checker`,
  CHECK in the database). None of them is in the preview cap. `terms_clause.approve` = admin (AA-1037 G6, bk-044): a
  partner terms clause reaches agencies once approved, never by its last editor (403 `maker_checker`, CHECK).
  Agency booking operations (AA-1075, bk-047): entering a booking for an agency, cancelling or reducing one for it
  and asking for a lower cancellation fee `b2b_desk.book` = admin, sales; a price below the floor margin and a lower
  cancellation fee are approved with `b2b_desk.approve` = admin, contracting, never by the person who asked (403
  `maker_checker` + CHECKs). The departure manifest is `ops.read`; a tour's deposit terms are read with
  `agency_billing.read` and written with `billing_config.write`; a supplier's cancellation fee needs `ops.write` +
  `pricing.read`; the age bands of a plan `trip_plan.write`. None of the writes is in the preview cap.
  Catalog geo state (AA-996, bk-029): the Booking status, reason, area and notes of a CIS country or place
  `catalog.admin` = admin only (UI spec §3 "A edit status"); reading Countries / Destinations is `catalog.read`.
  Notifications,
  settings, countries, the catalog place picker (`/booking/catalog/destinations`), own preferences and own staff
  detail = any active staff.
- Every staff write adds one `booking.audit_logs` row (`actor_ref` = the staff key: CIS user id or `cog:<sub>`).
- **API docs are gated (AA-876, CIS AA-577 pattern).** FastAPI's own docs routes are off; `app/routers/docs.py`
  serves `GET /booking/openapi.json` and `GET /booking/docs` (not in the schema). With `ENVIRONMENT` `test` / `local`
  they are open; anywhere else (Dev included) they need a staff Bearer with `staff.admin`, and every refusal (no token,
  bad token, auth unavailable, no role, inactive, not admin) is the same **403** `docs_forbidden`. The check goes
  through `current_staff`, so it may provision or sync the caller's `staff_users` row. The Swagger page fetches the
  schema without a Bearer, so on Dev the docs are for `curl` with a token. Local runs: `ENVIRONMENT=local`.
- The staff login BFF (`frontend/app/api/auth/login/route.ts`, CIS bridge) passes a CIS 429 (CIS login throttle or
  the API Gateway login throttle, AA-876) on as a 429 "Too many sign-in attempts…" with `Retry-After`, not a 502.
- **One machine caller: the Deploy Dev workflow, by GitHub OIDC** (AA-751 B3, `app/auth/ci.py`). `GET
  /booking/ops/deploy-gate` takes no staff JWT and no `staff_users` row. It accepts only a GitHub Actions OIDC token:
  RS256 against GitHub's JWKS (`https://token.actions.githubusercontent.com/.well-known/jwks`, same cache code as the
  staff JWKS), `iss` = `https://token.actions.githubusercontent.com`, `aud` = `aa-booking-deploy-gate`, `exp`/`iat`
  required, `repository` = `AdventureAsia365-Ecosys/AA-Booking` and its immutable `repository_id` = `1418188499` /
  `repository_owner_id` = `276539096` (names are reusable after a rename or transfer; a repo transfer or recreate
  means changing these constants), `ref` = `refs/heads/main`, `environment` = `dev`,
  `event_name` in `push`/`workflow_dispatch`, `job_workflow_ref` =
  `AdventureAsia365-Ecosys/AA-Booking/.github/workflows/deploy-dev.yml@refs/heads/main`. Any other token is 401;
  GitHub's JWKS unreachable (no cached keys) is 503. All values are code constants: no secret, no variable.

## Approval rules for a three-person team (AA-1158 part 1, bk-064; tech lead S285 Q4 / Q5 / Q9)

With three staff, strict maker != checker blocked the business owner's own work. The rules (root ADR 0006a A14 for the
marker; `docs/adr/0002-three-person-approval-rules.md`; implementation notes `docs/implementation-notes/AA-1158.md`):

- **Suppliers (R5)**: every new supplier starts `pending`, whoever creates it; a second person with
  `supplier.activate` activates it (`activated_by`, `activated_at`), never one of its makers: its creator or anyone who
  changed its data while it was not live, pending or inactive (`suppliers.writers`, kept by trigger
  `suppliers_writers`; 403 `maker_checker`; DB `suppliers_maker_checker_chk`, and `suppliers_activation_guard` takes
  the activator from `updated_by` when a statement names none). Deactivating a pending supplier rejects it (`supplier.rejected`; its creator: `withdrawn`).
  The detail answers `actions.activate` (`allowed`, `self_approval`, `blockers`); `GET /suppliers?approvable=me`.
- **Contracts (R4)**: `supplier_contracts.writers` lists every staff key that wrote the draft (kept by a trigger: the
  creator, then each `updated_by` while a draft, a rate write included); none of them publishes it
  (`supplier_contracts_maker_checker_chk`). Each draft answers `actions.publish`. AA-1380: the publish is also the one
  approval of the draft's new DMC packages (see "DMC package rate").
- **Bills and payouts (R3 / Q4)**: the bill's creator and facts editor never approve it nor pay it; its approver never
  records its payout, except the business owner, whose payout is flagged `same_approver_payer` (DB
  `supplier_payouts_guard`). The tech lead is the fallback payer; `payout.write` stays admin only.
- **Business-owner self-approval (Q5)**: the identity whose CIS record carries `is_business_owner`
  (`shared.v_staff_booking_grant`, read uncached by `custom_roles.is_business_owner`, fail closed) may approve her own
  supplier activation, contract publish, price version, season range (kind `season`) and holiday event, calendar
  default and plan calendar, supplier bill, agency payment, departure price adjustment and billing entity change, and
  (AA-1189 D4, bk-078) an agency tier discount or contract rate card. The
  row's `owner_self_approved` is decided server-side (`app/auth/self_approval.py`), never from a request field, and
  `booking.owner_self_approval_guard()` checks the marker again in the DB for any flagged row. Never self-approved:
  Pricing > Policy changes, stop-sales and their lifting, every removal (`end`), rejections and withdrawals. Preview,
  Dev-only E2E and the E2E test user never self-approve. Switches (Pricing > Policy, section security, approved by
  the administrator group): `owner_self_approval_allowed`, `owner_payout_after_approval_allowed` (both on) and the
  Dev-phase `owner_self_approval_partner_prices_allowed` (on; partner prices need it AND the first; turn it off at prod
  or at the first paying tenant, S295 pricing decision D4). The page
  flag: `GET /staff/me/self-approval` (display only).
- **Billing entity**: a new `payment_instructions` or making an entity the default is a `booking.billing_entity_change`
  (`pending`; `POST /billing-entities/{id}/changes`, or a create / PATCH that sends those fields), decided by a second
  person with `billing_config.approve` (admin, finance; `POST /billing-entity-changes/{id}/decision`, `approve` /
  `reject` / `withdraw` by the requester). The approval applies it in the same transaction; invoices keep the old
  details until then. The default issuer moves only by approving another entity as the default.
- **Sellable needs an approved price (Q9)**: `sellable` false -> true (commercial save, workbench `make_sellable`,
  workbook import) needs a matrix row still valid today, computed by the cost sheet or from a published price version
  (409 / skipped `no_approved_price`). The workbook import recomputes the tours going sellable first (within its 50
  plan budget); the dry run accepts a tour its own recompute prices only within that budget.
- **Oversight**: every self-approval writes `owner_self_approved: true` in its audit row (a payout also
  `same_approver_payer`); `GET /audit-logs?owner_self_approved=true` and the audit log tab list them, and the My work
  tile `owner_self_approvals` (this calendar month) shows them to every `audit.read` holder, not only to the marker
  holder. Residual risk: a CIS owner can move the marker (CIS Staff page); the tile and the filter make that visible.
- **Decided by rules** (AA-1405, bk-097; `app/rule_decisions.py`; tech lead S311: the system decides, people see the
  exceptions): a decision the system makes alone writes `after.auto_rule = <rule code>` in its own audit row, in the
  decision's transaction. The closed list `rule_decisions.RULES` (today one rule, `supplier_full_confirm`: the B2B
  line accepted on its suppliers' full confirmation) equals the CHECK `audit_logs_auto_rule_chk`, so no money, approval,
  staff or housekeeping row can ever carry the marker. The watch tile `rule_decisions` (`audit.read`; "Decided by rules
  since <date> (N)", hidden on Today when 0, never in the badge, never late, no bell) counts them since the window
  start with the audit list's own WHERE (`audit.count_logs`, the reader's hidden families applied):
  `GET /audit-logs?auto_decided=true&from=<day>&ops_days=true` (`ops_days`: from / to are ICT days; the answer adds
  `by_rule`; `auto_rule=<code>` narrows to one rule, 422 for an unknown one). Window = Pricing > Policy
  `rule_decisions_window_days` (security section, administrator group, seeded 1; a Monday reaches back to Saturday).
  Booking-only: not in the cross-app registry (`workqueue.LOCAL_ONLY`). A rule decision is reversed in the record's
  own drawer (root ADR 0025 decision 3), never from the tile or the audit page.
- **Supplier bank accounts (part 2, bk-067; `app/suppliers/bank_accounts.py`, `bank_crypto.py`)**: entered pending
  (`supplier_bank.write` = admin, contracting, finance and the content + operations role), approved by a second person
  with `supplier_bank.approve` (admin) after a call-back on a number AA already knew (`callback_note` required, 10-500
  characters). **Who approves** (tech lead S289, bk-071): only the business owner, the tech lead (`is_owner`) as the
  fallback (`bank_accounts.approver_kind`, read server-side, uncached, fail closed; never a Preview, view-as or Dev-only
  E2E session, the A10h E2E owner included); anyone else 403 `bank_approver_not_allowed`, and the database refuses the
  same (`supplier_bank_account_approver_guard`); the audit row records `approved_as` (`business_owner` / `tech_lead`).
  Never the person who entered it (403 `maker_checker` + CHECK), except the business owner, flagged; reject
  (not the enterer) or withdraw (the enterer); a newer approval supersedes the old account. The details (holder, number /
  IBAN, SWIFT / BIC, bank code, address) are AES-256-GCM ciphertext under a per-row data key that KMS wraps
  (`SUPPLIER_BANK_KMS_KEY_ID`, AA-CIS-Infra `booking_supplier_bank.tf`; context `{purpose: supplier_bank_account,
  supplier_id}`; associated data supplier id + row id); only the Booking task role can unwrap it. A supplier reader
  who also holds `bill.read` or a `supplier_bank.*` capability sees the masked list (`•••• 1234`; AA-1393: `supply.read`
  alone gets 403); `supplier_bank.read` (admin, finance) opens the details one at a time, audited
  (`supplier_bank_account.revealed`, the last 4 only), only of a pending or approved row (409 `bank_account_closed`). No key configured: entry and reveal answer 503
  `bank_crypto_unavailable`. **Payout lock**: no payout to the supplier while a change is pending (409
  `bank_account_pending`) or within `supplier_bank_payout_lock_hours` (Pricing > Policy, security, admin; 24) of the
  newest approval (409 `bank_payout_locked` with `until`); the database refuses the same (`supplier_payouts_bank_lock`);
  a supplier with no account on file is not locked; the bill detail carries `payout_lock` and takes `pay` away.
  Routes: `GET|POST /suppliers/{ref}/bank-accounts`, `POST /supplier-bank-accounts/{id}/decision` (`approve` / `reject`
  / `withdraw` + `note`), `POST /supplier-bank-accounts/{id}/reveal`. The supplier page has a Bank accounts tab.
  **Contact changes before a call-back** (review S289): the supplier's contacts (`contact_name`, `contact_email`,
  `contact_phone`, `role_contacts`) are edited without approval on a live supplier, so the approval is refused (409
  `contacts_recently_changed`, `until`) when the person who entered the account or the approver changed them within
  `supplier_bank_contact_change_days` (Pricing > Policy, security, admin; 30), read from the `supplier.updated` audit
  rows; the list answer carries `contact_changes` (`days`, the newest changes: when, who, which fields, never the values)
  and `approve_blocked` per pending row, shown on the Bank accounts tab.
- **Supplier profile (part 2)**: `legal_entity`, `tax_code`, `role_contacts` (up to 12 `{role, name, email, phone}`)
  and `payment_terms` (`{basis, deposit_percent, due_days, method, note}`; **read only since AA-1362, bk-086**: the
  contract terms are the one source of truth, bk-086 copied these into the contracts that set none, and a new or
  changed value is refused with 422 `payment_terms_on_contract`, the stored value sent back or a clear passes; the
  profile shows them as "Former payment terms"), edited on the supplier form
  (`app/suppliers/profile.py`); data of the supplier, so an edit while it is not live makes the editor a writer. The
  contact roles, payment bases and methods are data an administrator edits (review S289;
  `booking.supplier_profile_option`, `app/suppliers/profile_options.py`): `GET /supplier-profile-options`
  (`supply.read`), `POST /supplier-profile-options` and `PATCH /supplier-profile-options/{kind}/{code}` (labels EN / VI,
  order, `active`; `staff.admin`, audited `supplier_profile_option.*`); a code never changes and a row is never deleted.
  The API accepts an active code or the one the supplier already holds; only `deposit_balance` keeps a rule in code
  (the deposit percentage). The supplier list has a "Profile choices" drawer for administrators.
- **DB backstops (part 2)**: `billing_entity_guard` (bk-067) refuses a direct change of `payment_instructions` /
  `is_default` outside the approving transaction. Still API-only: refusing a supplier INSERT other than `pending` with a
  creator (about 30 integration fixtures insert as role `booking` on the `active` default; a fixture pass is a
  follow-up), and owner self-approval of the B2B cancellation-fee override (strict two-person, fail closed). Partner
  tier discounts / rate cards: see "Agency price tiers" (AA-1189 D4, bk-078).

## B2B API (AA-972; root ADR 0005a, ADR 0006b decision 7; contract `booking.b2b.v1`)

- **Caller**: AA-Partner's API server, client credentials of the Cognito M2M pool `aa-m2m-<env>` (resource server
  `booking.b2b`, scopes `read`, `quote`, `hold`, `book`). `app/auth/m2m.py` builds a second verifier from the same
  vendored module (the `scope` claim read as groups). No staff token is accepted on `/booking/b2b/v1`, no M2M token
  on staff routes. Refusals use the contract's Problem body `{error, message}`: bad / missing token 401
  `unauthorized`; a validly signed token of another client, a missing scope or a client that is not the partner's
  `m2m_client_id` 403 `forbidden`; no active `b2b_partners` row for `X-AA-Tenant-Id` 403 `unknown_partner`; not
  configured, JWKS never loaded or pricing data missing 503 `unavailable`; bad input 422 `invalid`.
- **Tenant binding (AA-1092, bk-049 + bk-053)**: every connection a B2B request takes comes from
  `app.b2b.access.TenantBoundPool`, which sets `app.tenant_id` (session level, while the connection is held; cleared
  before it returns to the pool, the connection terminated if that fails) to the agency's tenant: the partner lookup
  binds `X-AA-Tenant-Id`, the handlers the tenant of the partner the token was proven to act for. Under the
  `b2b_partners` policies such a connection reads only its own registry row (also through the `bk_owner` view
  `v_tenant_billing_status`) and writes none, so a partner query that forgets its `partner_id` filter still cannot
  see another agency's row. Staff routes and jobs use the plain pool and bind nothing.
- **Routes (AA-972)**: `GET /products` (sellable trip plans still in `catalog.v_tour`, with their bookable components
  `rt:<room type>`, `sv:<service>`, and `tp:<plan>` for the whole plan), `POST /quotes`, `GET /fx-rates` (approved
  rates in force on a date, plain), `GET /price-parity` (the public "from" price per person: since AA-1029 the
  suggested retail price of the matrix, `booking.v_from_prices`, else the bk-009 per-person price hint; warn-only;
  `null` without either or a rate). **AA-973**: `GET /departures`, `POST /holds`,
  `GET` / `DELETE /holds/{id}`, `POST /holds/{id}/confirm` (below). **AA-974**: VND quotes, `POST /holds/{id}/extend`,
  the re-hold limit on `POST /holds`, `POST /bookings/{id}/cancel` (+ `?dry_run=true`) (below). **AA-975**:
  `GET /events` (below). **AA-1030 G3 (contract 1.4)**: `GET /tariff` (scope `read`; `?currency=`, `?source_id=`,
  `?format=csv`): the calling agency's own tariff (see "Agency price tiers").
- **Agency invoices (AA-1037, contract 1.5; root ADR 0019 d17, the data of the CRM "Bookings with AA" page)**
  (`app.b2b.invoices` over `app.agency_billing.invoices`, scope `read`): `GET /invoices` (`?kind=saas|settlement`,
  `?status=issued|paid|void`, `?limit` 1-100, `?offset`; newest first, no lines), `GET /invoices/{number}` (lines with
  `hold_id` / `booking_id`, the approved payments as date + amount, the issuer snapshot with the payment instructions)
  and `GET /billing-status` (the caller's `v_tenant_billing_status` row as `/terms` `credit` + `paid_through`). Every
  read is filtered in SQL by the `tenant_id` of the partner `app.b2b.access` resolved (never by a caller field); a
  draft is never listed or answered; a draft, another agency's number or anything that is not an `AAS-` / `AAT-` number
  is the same 404 `invoice_not_found`. Field allow-list: the functions copy contract fields key by key and the response
  models forbid extras, so the staff note, the void reason, every `*_by`, the payment bank `reference` / `document_ref`
  / note, the amount waiting for approval and the `bill_to` snapshot (the agency's billing contact, personal data the
  contract never carries) stay in Booking. `period_end` is the last day covered (the stored one is exclusive). Answers
  are `Cache-Control: no-store`. Consumer: the AA-Partner CRM page (not built in this repo).
- **Departures and seats (AA-973)**: a departure is a start date of a trip plan with a seat `capacity`, a status
  (`scheduled` ↔ `guaranteed`, `cancelled` final) and `auto_confirm`; staff keep them under
  `/booking/catalog/trip-plans/{source_id}/departures` (capacity never below held + sold, audited, edits touch the
  plan's `updated_at`). **Held and sold are counted, never stored**: held = seats of `active` holds not past
  `expires_at`, sold = seats of `confirmed` holds whose line is not declined / cancelled; seats = adults + children.
  Holds lock the departure rows (`FOR UPDATE`, id order) before counting, so two holds on the last seat run one after
  the other and exactly one wins. Line availability (quotes and holds): no departure = `on_request` (AA-1153
  part 2: a room line covered on every night by its DMC's allotment / free sale = `available`, re-checked at the hold
  under a lock; per DMC and date only the terms of its newest published contract count, so a re-imported contract
  replaces the terms it copies instead of doubling them); a departure with
  room that auto-confirms = `available`, that does not = `on_request`; full, cancelled or started = `sold_out`. A
  quote leaves out the seats of the live `active` hold of its own `(partner, proposal_ref, proposal_version)` (AA-950:
  the set a new quote of that version replaces, released by the caller before `POST /holds`; the hold still counts
  every hold under the lock), so a client is never told the seats they hold are sold out. A
  `departure_id` only belongs to the `tp:` line of its own plan on its `start_date` (else 422 `invalid`). Products
  report `has_fixed_departures` (AA-1356: false while `b2b_fixed_departures_offered` is off; an agency quote line
  naming a departure is then 422 `invalid`).
- **Departure board, ops sheet, fees, price adjustments (AA-1073 rest, bk-048, contract minor 1.8)**: the staff page
  `/departures` (b2b_desk.read) reads `booking.v_departure_occupancy` (held, sold, allotted, unused allotment, free,
  occupancy %, minimum, at risk, open incident, agencies; counted at read time like `departures.py`) through `GET
  /booking/b2b-desk/departure-board` (month window, country / trip plan / status / at-risk filters, paged; the filter
  options come from every plan of the window) and `…/{id}` (seats by agency with their cases, ops sheet, fees, price
  adjustments). **Ops sheet**: `departures.meeting_point` / `meeting_time` (sent to the agencies: event
  `departure.updated`, `Departure.meeting_point` / `meeting_time` in `GET /departures`) and `ops_note` (staff only);
  `departure_staff` (guide / tour leader / driver: a staff member or a supplier; never sent, no names stored); writes
  `ops.write`. **Departure fees** (`departure_fees`): proposed with `b2b_desk.write`, approved or rejected by another
  person with `b2b_desk.approve` (403 `maker_checker`, CHECK); approval emits `departure.fee_charged` (`Event.fee`: id,
  amount, currency) and `bk_settlement_draft` bills it once as a `departure_fee` line (`agency_invoice_line.source_fee_id`);
  the agency invoice API shows that line as `adjustment` until the CRM reads the new role. The draft terms clause
  `departure_fees` reaches `GET /terms` once the business owner approves it. **Price adjustments**
  (`departure_price_adjustments`, `pricing.write` maker and a different checker with `pricing.approve`, who also ends one; the maker withdraws its own pending one): one in force per departure, a
  fraction or an amount per traveller; the quote engine applies it to `tp:` lines on that departure after the agency
  discount, and a b2b rule with `early_days` / `early_discount_pts` takes the points off the margin when the quote day
  is on or before `start - early_days`; the line's `price_note` records what applied (and `below_floor`: still sold).
- **Minimum, cutoff, decision date, allotments (AA-1073, bk-046, contract minor 1.6)**: a departure has
  `min_to_operate` (0 = no minimum: status by hand), `sales_cutoff_days` (sales close on `start_date - cutoff`, that day
  included; a line then is `sold_out`, "sales closed on …"; 0 = the start day, the old rule) and
  `decision_days_before` (policy parameter `departure_decision_days_default`, 21, when staff set none). The daily
  job `bk_departure_watch` moves a scheduled departure with sold >= minimum >= 1
  to `guaranteed` (event `departure.guaranteed`), and on the decision date stamps a scheduled one still short of it at
  risk (`at_risk_at`, event `departure.at_risk` to the agencies on it, one staff notification `departure.at_risk`);
  staff decide on the trip plan's Departures tab (run anyway = guaranteed, or cancel). Sold seats only, never held.
  **Allotments** (`booking.departure_allotments`, `app/b2b/allotments.py`): seats of one departure kept for one agency
  until `start_date - release_days_before`; proposed by one staff member (`b2b_desk.write`), approved or ended by
  another (`b2b_desk.approve`, AA-1155; 403 `maker_checker`; the maker may withdraw its own pending one), refused when the general free seats would go below zero (409 `allotment_exceeds_free`); a change is
  a new row replacing the one in force on approval; pending → rejected, in force → withdrawn, a cancelled departure
  ends them. **Seat count** (counted under the departure lock, never stored): an agency's unused allotment (seats minus
  its own held + sold) is kept from every other agency, so an agency can take `capacity - held - sold - unused
  allotments of the others` (its own holds draw on its allotment first); a capacity edit is refused below held + sold +
  unused allotments. `bk_allotment_release` stamps `released_at` on the release date (event `allotment.released` to that
  agency). `GET /departures` 1.6 adds `min_to_operate`, `seats_to_guarantee` (null without a minimum), `last_sale_date`
  and the caller's own `allotment` (`seats`, `used`, `available`, `release_date`); `available` is the caller's.
  The recurring generator `POST …/{source_id}/departures:generate` (`trip_plan.write`): weekly (ISO weekdays) or
  monthly (a day; a month without it is skipped), at most 400 days and 400 dates, `dry_run` preview, dates the plan
  already has are skipped (`ON CONFLICT DO NOTHING`), one audit row per run.
- **Holds (AA-973)**: `POST /holds` (scope `hold`, `Idempotency-Key` required) holds the lines of one quote for one
  proposal version: one `active` or `confirmed` set per `(partner, proposal_ref, proposal_version)` (the same quote
  again returns that hold; another quote is 422 `invalid` until it is released); the same key for another request is
  422; a hash that is not the quote's, or a quote past `valid_until`, is 409 `price_changed` (no re-pricing within
  validity); a line that does not fit is 422 `sold_out` and nothing is held. Length = pricing policy parameter `b2b_hold_hours` (48),
  capped by the earliest departure start. An `active` hold past `expires_at` reads `expired` at once; the job
  `bk_b2b_hold_expire` writes the status. `DELETE` releases (released / expired: no-op; confirmed: 422). A release, the
  expiry job and a booking cancel withdraw the supplier requests only that hold needed (AA-1383, bk-088; see "Supplier
  requests"). Error codes
  follow the contract: `sold_out` 422, `hold_expired` 410. **Contract 1.2 (AA-952)**: every `Hold` answer (place,
  read, extend) also carries the quote it holds: `price_hash` (what the confirm presents), `currency`, `fx` (the
  quote's lock, as `POST /quotes` answered it) and each line's `b2b_price`; the CRM writes the agency's AA lines from
  them after its client accepts and confirms with that hash after the deposit. Additive and optional in the response
  model; never a net cost or a supplier rate.
- **Confirm (AA-973, memo seam 1)**: `POST /holds/{id}/confirm` (scope `book`) is the only B2B path that creates a
  commercial record: one transaction opens a **B2B trip case** (`channel = 'b2b'`, `customer_id` NULL,
  `party_tenant_id` = the agency, `source_system = 'crm'`, `source_id` = the proposal ref, status `confirmed` inserted
  directly, `idempotency_key = b2b_hold:<hold id>`), **one approved version** (V1, channel `b2b`, the quote's total,
  currency and FX lock) with one item and one cost row per line (net from the quote; AA-1013: the item title is what
  was sold, the CIS tour title of a trip plan line from `catalog.v_tour`, "hotel · room type" or the service title,
  falling back to the kind; the version title is the first trip plan line's tour; the agency proposal ref / version
  and each line ref go to the version / item notes), sets the hold `confirmed`, then
  the lines confirmed on evidence (AA-1358: held from AA's contracted space, or every supplier of the line confirmed;
  their `line.confirmed` events name the booking); the other `on_request` lines go to the B2B desk with their answer
  deadline (AA-975, below). **Supplier gate** (AA-1358, section below): while a supplier line is open the confirm is
  409 `supplier_not_confirmed` with the open `lines`. Expired / released → 410
  `hold_expired`; wrong hash → 409; a departure cancelled since the hold → 422 `sold_out`; a replay returns the same
  booking. `booking_id` = the trip case id. Staff trip-case reads LEFT JOIN customers, so B2B cases show with no
  customer (`channel`, `party_tenant_id` and, AA-1128, `party_agency_name` from `booking.b2b_partners` in the case body; list filter `source=crm`). A B2B case is owned by the
  partner API: staff status moves, send, approve and edits of pax / dates / currency are 409
  `b2b_case_managed_by_partner_api` (notes, trip style, countries stay editable; the agency cancels through `POST
  /bookings/{id}/cancel`, AA-974). Confirm locks the departures and judges expiry on the clock read after the locks,
  so a confirm that waited past `expires_at` is 410 and never sells seats a newer hold took.
- **Extend once (AA-974, Fix A8)**: `POST /holds/{id}/extend` (scope `hold`, `Idempotency-Key`, reason
  `payment_claimed | client_recheck`) moves an active hold's expiry by policy parameter `b2b_hold_extend_hours` (72), capped by
  the earliest departure start, at most `b2b_hold_max_extensions` times (1; the table CHECK allows 0 or 1) (`extended_count` 1, `extended_at`, `extend_reason`). A retry with the
  same key returns the hold; any other extend is 409 `extend_limit`, as is one that cannot move the expiry (the hold
  already runs to the departure start). Expired / released → 410 `hold_expired`; confirmed → 422. It locks the hold,
  then its departures, and judges expiry on the clock read after the locks (same race rule as confirm).
- **Re-hold limit (AA-974, Fix A3)**: at most policy parameter `b2b_rehold_limit_per_day` (3) re-holds per UTC day, the next
  `POST /holds` is 429 `rehold_limit` with `retry_after_s` to 00:00 UTC, counted two ways. **Per proposal ref**
  (design §3.4): every hold after the ref's first one is a re-hold, any version; serialised per (partner, ref) by a
  transaction advisory lock. **Per departure** (lane brief; review round): a hold of a departure after a hold of it the
  partner placed the same day and let go (released / expired) is a re-hold, whatever the ref, so a fresh proposal ref
  per hold does not get around the limit; counted under the departure locks. Holds still active or confirmed do not
  count. Idempotent answers (same key, same version) never count. Per-departure counting awaits Nghiệp's confirmation
  (implementation notes AA-974).
- **Cancel with fee (AA-974, ADR 0005a d4, C12)**: `POST /bookings/{booking_id}/cancel` (scope `book`,
  `Idempotency-Key`, `reason_code`; `booking_id` = the trip case id) charges the fee of the booking's
  **cancellation policy**: a schedule of tiers `{min_days, fee_pct}` per trip plan or the B2B default
  (`booking.cancellation_policies`, append-only, in force once a second person approved it, staff
  `/booking/pricing/cancellation-policies`; AA-1365: an agency's own policy wins over both; AA-1416: the DMC fees are
  passed on to the agency by `b2b_cancel_fee_rule`, see "Changes after AA confirmed"). The policy in force on the
  confirm day is locked on the hold
  (`b2b_holds.cancellation_policy_id`; bk-021 backfills the seeded default on holds confirmed before it; a hold
  without one resolves it among the rows approved by its `confirmed_at`, so a later or backdated row never re-prices
  it). Days before departure = trip case start − UTC day of the cancel; the tier
  with the largest `min_days` ≤ max(days, 0); fee = quoted total × % half-up to the currency unit; refundable = total
  − fee; a booking on a departure AA cancelled (staff status `cancelled`) costs no fee. `?dry_run=true` returns the
  same numbers and writes nothing. The cancel writes one `b2b_cancellations` row, sets the hold lines `cancelled` (the
  seats go back on sale at once), moves the B2B trip case `confirmed → cancelled` (status note names the client,
  reason and fee) and audits; a repeat returns the stored result. The hold
  itself stays `confirmed` (the contract's Hold status has no `cancelled`). Seeded default (proposed for Ms. Thư):
  60+ days 0 %, 30–59 25 %, 15–29 50 %, 7–14 75 %, 0–6 100 %.
- **Event feed (AA-975, bk-022, contract minor 1.1)**: `GET /events?after=<cursor>&limit=` (scope `read`; default
  200, max 500) returns the calling agency's events oldest first: `hold.expired`, `hold.extended`, `line.confirmed`,
  `line.declined` (+ `decline_code`), `booking.cancelled`, `departure.guaranteed`, `departure.cancelled`,
  `departure.incident` / `departure.incident_cleared` (+ `incident_code`); 1.6 (AA-1073): `departure.at_risk` (fan-out
  like `departure.guaranteed`) and `allotment.released` (the one agency whose allotment went back to sale); 1.8 (AA-1073
  rest): `departure.updated` (fan-out; the meeting point or time changed) and `departure.fee_charged` (the one agency,
  with `fee`: id, amount, currency). Ids and codes only (no payload, no free
  text: an event can never carry traveller data). Every event is a row of the **shared outbox** `booking.outbox`
  written by a trigger in the transaction of the change (holds, hold lines, cancellations, departures, incidents), so
  every path emits (requests, the expiry job, lazy expiry, the desk, AA-682 later; memo seam 8). Departure events fan
  out: one row per agency with a live hold or a confirmed, not declined / cancelled line on that departure. **Order**:
  readers page on `feed_seq`, which `app/outbox.py` stamps on **committed** rows in id order under one advisory lock
  (the feed stamps before it reads; the worker hook `OutboxSequencer` stamps on every maintenance pass), so a row that
  commits late is never skipped. Cursor `bk1.<feed_seq>` (opaque); `next_cursor` = the last item's, or `after` when
  nothing is new; a malformed cursor or one ahead of the feed is 422 `invalid`. At least once: a replay from an older
  cursor returns the same events (same `event_id`, order) again, each once; consumers dedupe on `event_id`.
  `departure.time_change` is in the contract but has no producer (departures carry no start time yet). No outbox
  retention window yet (no PII; a DM-7.5 decision when volume needs one).
- **B2B desk (AA-975, staff `/booking/b2b-desk`, permissions `b2b_desk.read` / `b2b_desk.write`: admin, sales,
  contracting)**: **on request** = lines of confirmed B2B bookings held `on_request` (no departure, or a departure
  without `auto_confirm`; AA-1153 part 2: a room line not covered by its DMC's allotment / free sale). A room or
  service line names the supplier whose rate priced it (`component.supplier`, the DMC of the quote line's first rate),
  not the hotel's first DMC. At confirm each gets `answer_due_at` = `booking.b2b_answer_due(now(), n, tz)` with settings
  policy parameter `b2b_on_request_answer_business_days` (1; due soon `b2b_on_request_due_soon_hours`, 4) and setting `b2b_ops_timezone` (Asia/Ho_Chi_Minh): Mon–Fri, a weekend start
  counts from Monday 00:00, no public holidays; one staff notification `b2b.on_request` per booking. Staff accept
  (`confirmed`) or decline with a code (`sold_out | supplier_unavailable | other`; `minimum_not_met` only on lines
  declined before AA-1355, S308; the seats go back
  on sale); SLA badge `overdue` / `due_soon` (≤ 4 h) / `on_time`; the same answer again is a no-op, another answer 409
  `line_answered`; audited. Pre-confirm holds are not on the desk (no deposit yet), so the hold length stays
  `b2b_hold_hours`. **Incidents** (design Fix B3): "Flag incident on departure" with a contract code (`weather | road |
  health | political | supplier | other`, no free text), at most one open per departure (409 `incident_open`), a
  cancelled departure takes none (409), clear ends it; each emits `departure.incident(_cleared)` to the agencies on
  it; audited. `GET /summary` (open, overdue, due soon, open incidents), `GET /departures` (from 14 days ago to 90
  ahead: seats, agencies, open incident, CIS title). Staff page `/b2b-desk` (Operations → B2B desk).
  AA-682 (design D13, one action both ways): a line that a live supplier booking covers is answered by that booking
  (its confirm accepts the line, its decline declines it, through `desk.answer_line` in the same transaction); the desk
  answers such a line 409 `answer_from_suppliers_tab` and lists the booking code (`supplier_booking`).
  **Inbox** (AA-1322, UI/UX audit of 01/12/2026, `app.b2b.desk_inbox`, `GET /booking/b2b-desk/inbox`, `b2b_desk.read`;
  the desk's first tab, notes `docs/implementation-notes/AA-1322.md`): one list of the cases where the next move is
  AA's while an agency waits, longest wait first (`waiting_since`), each with agency, case code (or the agency's
  proposal ref before AA confirmed), what is concerned, an `action` code and a deadline (`due_at`). Kinds:
  `quote_requested` (an open supplier request: chase it; a live hold whose suppliers were never asked),
  `supplier_answered` (a live hold with a declined supplier line or a lapsed DMC price hold), `price_changed` (a live
  hold whose applied final quote rose), `agency_confirmed` (an open on-request line, a pending supplier booking of a
  confirmed booking, a per-booking agency invoice left as a draft), `payment_received` (an agency payment recorded on a
  settlement invoice, waiting for approval) and `hold_ends_soon` (a live hold ending within
  `b2b_desk_hold_ends_soon_hours`, Pricing > Policy section desk, 24, bk-091; no value in force = the kind is listed in
  `unavailable`, the rest still answers). The three reused lists (`supplier_request_desk`, `gate_desk.list_holds`,
  `desk.list_on_request`) keep a row and its tab in step; each source reads at most 100 rows (`counts` are full
  totals, `truncated` says more exist, the gate's page of live holds included); invoices and payments only for
  `agency_billing.read` (amount, currency, dates; never a payment reference; payments on one booking's settlement
  invoice only, every payment to approve stays on Agency billing > Payments); the test-data switch as on every desk
  list, and the row's link keeps it. A desk booking below the floor waiting for a second person is a
  `quote_requested` / `approve_price` row (link `/agency-bookings?entry=awaiting_approval`; no floor amount read). A
  hold row says `on_gate` (the Waiting for suppliers tab lists it; the link carries `hold=<id>` and the tab narrows to
  it; a hold on no tab has no link and the drawer says so); a hold ending soon that already has a row of another kind
  is that one row with `hold_ends_soon: true` (`total` = distinct rows, not cases). No Undo after Accept: the answer
  is published in the same transaction (the confirm is the guard). Every on-request line carries
  `service_date_passed` (`desk.ops_today`: today in the ops time zone, read from the database): the On request tab
  and the inbox say "Service date passed" and the Accept confirm warns. "Agency bookings" (the desk's former tab) is
  its own page `/agency-bookings` (B2B nav; `/b2b-desk?tab=agency-bookings` redirects there).
- **Contract minor 1.3 (AA-1037 R4 extras, additive; root research note 2026-11-05 Asian Trails benchmark G1 / G2 / G4 /
  G6)**:
  - **G1 policy on answers**: every `Quote` and `Hold` answer carries `cancellation_policy` `{policy_id, basis, tiers}`:
    `in_force_today` = the policy a confirm today would lock (the plan of the first `tp:` line, else the B2B default),
    `locked` = the policy locked on a confirmed hold. Not part of the price hash; null without an approved policy.
  - **G2 booking confirmation**: `GET /bookings/{booking_id}/confirmation` (scope `read`, the agency's own bookings;
    `format=json` | `html`) and staff `GET /booking/b2b-desk/bookings/{ref}/confirmation` (`b2b_desk.read`, case id or
    code, HTML by default): reference, agency proposal ref / version, status (`confirmed` | `cancelled`), dates, the
    most travellers of a line by age band, each line (title, kind, date, nights, pax, rooms, status, supplier
    confirmation refs of the confirmed supplier bookings covering it) and the locked policy. No traveller names, no
    prices. HTML = one self-contained file (inline CSS, no script, every value escaped, CSP `default-src 'none'`),
    downloaded as an attachment; Booking has no PDF renderer, so the page prints to PDF from the browser. Staff:
    "Confirmation" on a B2B trip case.
  - **Trip length (AA-1088, S278 audit M13)**: a `tp:` line covers the tour's days = the larger of the CIS catalog
    `duration_days` (`catalog.v_tour`) and the plan's highest component `day_no` (`app/b2b/plan_span.py`; a catalog
    read error falls back to the components). The confirm stores the case end from it (was: the highest priced day,
    so a 6-day tour priced on day 1 stored end = start) and the tour item's `day_to`; the confirmation and the
    vouchers show the later of the stored end and that span, so a case stored before AA-1088 prints the whole tour.
    A B2B case has no TripPlanner legs: its `trip_title` (case detail, case list, proposals list) is its first
    version's title, the tour sold (`trip_cases/sql.py` `B2B_HEADLINE`), never "Custom trip".
    Older cases (confirmed before AA-1013 / AA-1088) are fixed once by `python -m app.b2b.legacy_cases` (DRY RUN:
    counts, the changes and a `plan_hash`; ECS Exec on the API task, role `booking`), then `--apply --expect-plan
    <plan_hash>`, which recomputes the plan and writes nothing (exit 3) unless it is still the reviewed one: the same
    code writes the tour title over the exact placeholder titles, the later end date and the longer item spans, one
    audit row per case (`trip_case.legacy_display_fixed`, with the plan hash). bk-052 lets exactly that write through the version locks while the
    transaction sets `booking.legacy_display_fix = 'aa1088'`.
  - **G4 credit stop**: `POST /holds` is 409 `credit_hold_overdue` while the agency's `booking.v_tenant_billing_status`
    is `past_due` (oldest overdue agency invoice past `suspend_after_days`); replays, confirms, extends and cancels of
    existing holds still work; the stop lifts once the overdue invoices are paid (payment approved).
  - **G6 terms**: `GET /terms` (scope `read`): the agency's payment terms (deposit %, balance days, settlement due
    days), credit status (`holds_paused`), the default cancellation policy in force and the **approved** partner terms
    clauses (bk-044 `partner_terms_clause`, e.g. `price_error` with its free-cancel window). Drafts never reach it.

## Tour price chain (AA-1029; root ADR 0005 d3 / d6 / d7, ADR 0019 b15)

Loading supplier rates makes prices flow with no hand step after the plan's components are set:

1. **Bridge**: `bk_trip_plan_sync` gives every `catalog.v_tour` key a trip plan (not sellable: selling stays a staff
   decision) and keeps the CIS source price text as a reviewed **reference** (never a price).
2. **Rates**: a supplier rate sheet (`GET /booking/rate-sheets/template`, `POST /booking/suppliers/{ref}/rate-sheets`
   with the .xlsx as base64, `?dry_run=true` to check) becomes a draft contract with its rates (`create_contract` /
   `create_rate`, so the same checks and audit); a second person publishes it (maker-checker). Items are matched to
   the supplier's existing hotels (code + room type name) and services (code); every problem is reported by sheet, row
   and column and nothing is written while one is left. A new supplier with its hotels and services comes in one
   **supplier pack** (see "Supplier pack" below), which ends in the same draft contract.
3. **Cost sheet** (`app/catalog/cost_sheet.py`): net per person per start-date window x pax band (AA-1175, bk-066: the
   bands of the pricing policy parameter `price_pax_bands` in force on the recompute day, seeded 1, 2, 3, 4, 5–7, 8–10,
   11+; until bk-066 the code constant 1, 2, 3–4, 5–6, 7–10, 11+; each band priced for its smallest party; computed
   rows move to new bands only at the next recompute, which an approved policy change queues through the watermark;
   no bands in force = no computed row, reason `no_rule`) from the plan's components (rooms: doubles + a single when odd; services per
   unit) and the rates in force (the B2B quote's choice), windows cut at rate validity edges shifted by the day offset,
   anchored on the rate validity (never on today: the same inputs the next day write nothing; windows already over are
   left out) and merged when equal; priced by the engine per channel with a rule in force (`b2b`, `fixed_departure`;
   USD); `peak` when a rate's season says "peak". Computed rows replace the computed rows; hand rows and overrides are
   kept; a computed row that overlaps a hand row is left out (or starts after one already over); at most 200 rows
   (latest windows dropped first). The job covers every plan with a component, a computed row or a b2b row, so hand
   priced plans get their RRP too.
4. **RRP**: every b2b row carries `rrp_amount` = round up(amount x (1 + `rrp_markup_pct` of the b2b rule in force)),
   the suggested retail price (ADR 0019 b15: net + 25 %). Agency tier discounts: see "Agency price tiers" below.
5. **From price**: `booking.v_from_prices` (price.from.v1) and every staff / parity read: the cheapest RRP for 2
   travellers still valid, USD first.
6. **History**: every matrix change (staff or cost sheet) closes the open rows of `trip_plan_price_history` and inserts
   the new set (`GET …/prices/history?at=`).

Staff: the commercial drawer shows the from price, the reference (Mark reviewed) and "Recompute from rates"
(`POST …/prices/recompute`); cost sheet rows carry a badge; the b2b rule takes the RRP markup; suppliers have
"Import rate sheet".

**Item-by-item templates are Advanced (AA-1382).** The rate sheet (now with a `Read me` first), the supplier pack and the
tour price workbook carry a dropdown on every code column (type, unit, payment basis / method, meal plan, channel, pax
type, currency, country, yes / no, departure status, inventory kind; `app/supply/template_lists.py`), backed by a
visible `Lists` sheet the importers skip silently; codes-only columns use Excel's stop style, columns that also take
another spelling (a country or board name, comma separated categories) the warning style. Each Read me opens with
"Advanced file. Pilot FIT: use the Package grid"; the three drawers (Import workbook, Import supplier pack, Import rate
sheet) show an "Advanced" note pointing to the DMC package prices of Price setup.

**Price readiness** (`app/catalog/price_readiness.py`, `GET /booking/catalog/price-readiness`, `pricing.read`; since
AA-1260 no page of its own: `/pricing/readiness` redirects to Price setup, which shows the same statuses, the
can-operate check and this report's CSV): one status per trip plan so staff see which tours price and what
the others still need. `priced` = computed rows still valid; else `hand_priced` = hand or overridden rows still valid
(an expired hand row counts for nothing); else the cost sheet's own reason in its order (`cost_sheet.blocking_reason`:
`no_components`, `inactive_component`, `no_rule`), then its `no_rates` split into `missing_rates` (a component without
a published rate on any day from today to +365, listed by HTL- / SVC- code, room type and supplier code) and
`missing_fx` (every rate of a component in a currency without an approved FX rate today). A plan with no reason and no
computed row yet is decided by `cost_sheet.compute` itself (no write, at most 50 a read): rows = `priced` +
`pending_recompute`, none = `missing_rates` with a note. One plan query (counts and `v_from_prices` joined; the CIS
catalog join fails soft), then components and rate spans (`cost_sheet.SPANS_SQL`) in batches: no N+1. The summary
counts every plan per status and per country; filters `status`, `country`, `q`; `?format=csv` is the staff file
(`price_readiness.CSV_COLUMNS`, formula-safe, never a net or margin; the from price is the public RRP). The rate-sheet
dry run (`?dry_run=true`) adds `impact`: the plans whose components use the sheet's room types or services, for each
whether every component would have a rate once the draft is published, its status after, and `would_move_to_priced`
(the import drawer lists them under the Check result). Read only; the publish path is unchanged. AA-1149: each row
also carries `operable` (the can-operate check: `ready` | `warnings` | `blocked` | `exception`, the first findings,
the exception's end; filter `operable`, `summary.by_operable`, CSV column `operable`), a separate field from the price
status: the sellable gate reads price readiness only. Price setup shows it as "Can operate" (AA-1260: the workbench
rows carry `operable` too, `price_readiness.attach_operable`, with the filter `operable` and `summary.by_operable`), with the administrator's
"Allow sale…" drawer (its toast follows the returned status: a tour with a missing rate or an inactive item stays
blocked); the components drawer of Price setup shows the check and the "No hotel needed" box per night
(`PUT …/no-hotel-nights`, `trip_plan.write`, with a reason of 20..500 characters stored on the plan as
`no_hotel_nights_reason` and in the audit row). **Decision (AA-1149 review):** contracting staff (`trip_plan.write`),
not only the administrator, may lift rule N1 this way, with no expiry, unlike the sale exception; the required reason
and the audit row are the control. Moving the route to `operable_exception.approve` is the tech lead's call. `trip_plans.supplier_id` is shown as "Operations contact" and is never
used for pricing (each hotel and service has its own supplier; a DMC package's supplier is the DMC whose contract
prices it, AA-1360).

**Price setup workbench (AA-1091)** — everything the customer-service team needs to make tours sellable, on one
staff page (Pricing → Price setup, `/pricing/workbench`; admin, sales, contracting read, admin and contracting edit).
No migration: it reads and writes the existing bk-009 / bk-019 / bk-020 / bk-032 / bk-039 tables through the single
forms' services.

- **Workbench** (`app/catalog/price_workbench.py`, `GET /booking/catalog/price-workbench`, `pricing.read`): the price
  readiness rows (the same statuses and reasons, never a second classifier) plus per plan its upcoming departures,
  its b2b rows still valid, the CIS reference and the price hint; eight checks (components, rates, fx, rule, price,
  sellable, departures; departures are optional for tailor-made tours; AA-1369 `inclusions`: the CIS inclusions and
  exclusions against the hotel nights, their board and the meal services that price the plan, both ways, with plain
  reasons, a warning that never decides the step, `app.b2b.includes.coverage`), the **next step** (`add_components`,
  `fix_inactive`, `load_rates`, `approve_fx`, `approve_rule`, `recompute`, `make_sellable`, `done`; hand prices alone
  are never `done`: an agency quote prices the components), counts per step and per missing check, filters `status`,
  `country`, `q`, `missing`, `next_step`. **Bulk actions** (`POST …/price-workbench/actions`, `trip_plan.write`, at most
  200 plans, 50 for `recompute`, one transaction, one audit row per changed plan; a plan that does not qualify is
  `skipped` with its reason): `make_sellable` (only with components and in the catalog), `make_not_sellable`,
  `apply_provisional`, `clear_provisional`, `recompute`.
- **Provisional price** (item 4): `apply_provisional` copies the reviewed CIS reference (`reference_amount` /
  `_currency`) into the **price hint** (`price_hint_*`, per person) of a plan with no b2b row still valid and no hint
  typed by staff, and marks the reference reviewed. The hint is a display price only: the public price parity read
  (`app.b2b.reads.price_parity`, the RRP agencies must not undercut) falls back to it while no b2b row exists; quotes,
  holds, the agency tariff and `booking.v_from_prices` (TripPlanner "From $X") never read it. The workbench flags it
  "Provisional: no supplier price yet". `clear_provisional` clears only a hint equal to the reference.
- **Structured reference** (`app/catalog/trip_plan_sync.py`, `STRUCTURED_VIEW`): when the CIS contract view
  `catalog.v_tour_price_reference_v2` (CIS 402: one row per live tour, `price_raw` plus `reference_amount` /
  `_currency` / `_basis` / `_status`; feature-detected) is readable, the sync reads it instead of v1. A value with
  status `confirmed` or `parsed` is taken as it is (basis `per_person` or `from` = the per-person reference;
  `per_group` = no per-person amount, the text only); `needs_review` is not trusted and neither is the parse of the
  same `price_raw` (AA-1128: its first number was often a traveller count): the plan keeps the text, no amount. An amount or currency change alone clears the review. The run reports `references_source`
  (`structured` | `text`) and `references_structured`. Without v2 the sync parses the v1 text as before.
- **Components suggested from the CIS itinerary** (`app/catalog/component_suggest.py`,
  `GET …/trip-plans/{source_id}/component-suggestions`, `supply.read`): rules only, no LLM. Reads `catalog.v_tour` by
  key, `catalog.v_tour_day` **by `tour_id` only** (perf guard) and `catalog.v_tour_day_route` by `tour_id`
  (feature-detected: the night's place and CIS destination; without it the day's last place), and Booking's active
  hotels / room types / services of the tour's country (the item's, else its supplier's) or of its overnight
  destinations, plus services made from the tour in CIS. A hotel per night and a service per type the day's text names
  (transfer, guide, entrance, activity; a meal for lunch or dinner, never breakfast), each with an explained score
  (named in the text, name words, the night's CIS destination, the place in its name or address, the country; for a
  service: made from this tour, title words, a day's destination, the country), the best as `suggestion`, up to 3
  `alternatives`, the double / twin room type by default with every room type to change to; a need a component of
  that day already meets is `covered`, one with no candidate `unmatched` (AA-1259: the drawer resolves it in place,
  "Choose existing" over `GET /booking/supply/options` kept to room types or services, or "Create hotel" / "Create
  service" in a sheet that calls `POST /booking/hotels` + `…/room-types` or `POST /booking/services` with the same
  rules as the full forms, offered only to a holder of `supply.write` + `supplier.activate` since a maker's record
  starts inactive and could not join the tour; a record created inactive anyway is linked as waiting, never added;
  only a new supplier opens its own page, in a new tab). Nothing is applied: staff accept, change or reject each suggestion in the staff drawer, which saves the
  whole set with `PUT …/components`.
- **Bulk workbook** (`app/catalog/price_import.py`, `GET /booking/catalog/price-import/template` (`pricing.read`,
  empty with `blank=true`, else prefilled with the workbench's filtered plans, at most 300) and
  `POST /booking/catalog/price-import` (`trip_plan.write`, the .xlsx as base64 JSON like rate sheets, `?dry_run=true`
  checks only)): sheets `Tours` (Sellable), `Components` (a listed tour gets exactly these: Hotel code + Room type, or
  Service code, per day; AA-1187: `Meal plan` = a hotel night's board, code or name; an empty cell or an older file
  without the column keeps the board the same night has (tour, day, room type), a new night gets the default BB; the
  export prefills it, and the Price setup drawer's Save carries each night's board too), `Prices` (a listed tour gets exactly these hand prices per channel, season, dates and pax
  band, with child / infant / single supplement; rows priced from a cost (computed, or typed with a net cost on the
  single form: their net cost, margin and override are not in the file, so the export leaves them out) are kept unless
  a hand row overlaps them, and the dry run counts those it replaces: `computed_rows_replaced`, `net_rows_replaced`),
  `Departures` (new dates only; an existing date is skipped). AA-1187 step 3, the **tour pack** (the same workbook,
  "one file per country", `app/catalog/price_import_pack.py`): commercial columns on `Tours` (Supplier code = the
  ground handler, Default channel, Trip style, Child / Infant age max, No-hotel nights + No-hotel reason; empty =
  unchanged, a value equal to the plan's = no change), a `Room boards` sheet (Tour key, Day, Hotel code, Room type,
  Meal plan: the board of a hotel night the tour has or gets on Components, without listing the whole tour) and a
  `Departure meeting` sheet (Tour key, Start date, Meeting point, Meeting time of a departure the tour has or gets on
  Departures; a change needs `ops.write` and tells the agencies on it, an unchanged row needs nothing). Written by the
  single forms' code: `age_bands.write_age_bands` (shared with `PUT …/age-bands`), `sell_exceptions.set_no_hotel_nights`,
  the supplier / channel / style of the commercial row (the form's `check_commercial`, one `trip_plan.updated` audit
  row "via price_setup_workbook"), `plan_components.replace_components`, `departure_ops.update_ops`. The export
  prefills the commercial columns and the future meetings (Room boards stays empty: Components carries every board);
  the dry run adds `facts_changed` / `boards_changed` / `meetings_changed` per tour and in the totals, and per tour
  each change before and after (`facts`, `meetings`). The prefilled export carries a hidden `Export base` sheet (the
  tour pack values at export): a cell left as exported keeps a newer form value (`kept_since_export`, never reverted,
  no agency told), an edited cell the form also changed since is `changed_since_export`; a file without the sheet
  compares with the database alone. A Room boards change on a tour whose set holds an inactive room type or service is
  `inactive_component` at Check (the set is written again whole). An E2E session
  may not send a Departure meeting row (as Departures, 403 `e2e_read_only`). The season calendar stays on the tour's
  Versions tab (a request a second person approves). Every problem by sheet, row and column, nothing written
  while one is left; the dry run lists per tour what changes and its readiness status after. The import writes through
  `plan_components.replace_components`, a draft price version per tour (since AA-1091, below),
  `departures.create_departure` and `price_workbench.set_sellable`, adds one `trip_plan.bulk_imported` audit row and
  recomputes the cost sheet of up to 50 touched plans in the same transaction. Idempotent: the same file again writes
  nothing. Maker-checker: since AA-1091 (bk-054) the Prices sheet becomes a **draft price version** per tour
  (`price_versions.import_draft`, audit `price_version.imported`), never live prices; components, departures and the
  sellable switch have no maker-checker on their single forms either (supplier contracts and pricing rules do). The staff BFF allows the 2 MB upload on `catalog/price-import`.
  Formula-safe export: a prefilled text cell (CIS title or country, room type name, season) that starts like a formula
  (`tariff.FORMULA_START`) is written as a text cell with Excel's quote prefix, the value unchanged (the round trip
  still matches room types and seasons).
- **Staff UI**: `/pricing/workbench` (KPIs, a step rail over the table that filters it by next step (AA-1260), the
  checks per tour with its components without a rate, "Can operate" with the administrator's "Allow sale", next step
  links, the readiness CSV, row selection for the bulk actions,
  the import drawer with Check then Import, the hotels & services drawer, AA-1379 the "DMC package prices" drawer for
  `supply.write` holders: pick a DMC, download its package grid, Check, Import as draft) and the trip plan's "Hotels & services" tab
  (the same drawer). AA-1258: the tour drawer is in the URL (`?tour=<tour key>&tab=components|versions`, kept across a
  reload and the list page), both tabs share one width and title, and its can-operate check shows nights without a
  hotel that follow each other as one line ("Nights 1 to 14 have no hotel", no rule codes) with the "No hotel needed"
  boxes behind a toggle; Close with unsaved changes asks through the kit confirm. The page is the first Booking page with the kit language switch: English by default,
  Vietnamese on the page's own switch (cookie `bk_lang`, `ui/local/lang.ts`; its text in
  `app/(staff)/pricing/workbench/_parts/messages.ts`); other pages stay English until they get their messages, so no
  page mixes the two.

**Price list versions (AA-1091, bk-054, root ADR 0005b d1 / d2 / d9 / d10)** — `app/catalog/price_versions.py`
(service), `app/catalog/version_matrix.py` (the overlap rule, pure), `app/routers/price_versions.py`.

- A version = the hand prices of one plan for one travel window `[travel_from, travel_to)` (inclusive last day in the
  API), with a label, a tariff year (from the policy `tariff_year_start`), an optional sale window, its rows (the
  `trip_plan_prices` row shape, half-open dates inside the window), the maker's reason (<= 300) and its source
  (`staff`, `import` with the file's SHA-256; `cost_sheet` and `provisional` are for steps 5 and 8). States: `draft`
  (maker edits: `POST …/trip-plans/{source_id}/price-versions` copies the prices in force, `PUT
  /booking/catalog/price-versions/{id}` saves window + rows, priced like the old matrix form with the calendar's peak
  on a row's first day) → `pending` (`…/submit`: the **diff** per row against the matrix in force, highlighted above
  the policy `diff_highlight_pct`, below-floor flagged, rows that stop; the **impact**: open quotes with a `tp:` line
  in the window, departures in the window, b2b rows changed; both frozen with `diff_sha256`; at most one pending per
  plan and overlapping window, 409 `pending_exists`) → `published` (`…/approve` by a second person with the SHA-256
  of the diff seen, 409 `diff_changed`) → `superseded`; `rejected` (`…/reject`, reason) and `withdrawn` (`…/withdraw`:
  the maker for a draft or pending one, a second person for a published one, reason; `GET …/withdraw-preview` shows
  which version prices each date after it and which dates become unquotable). A DB guard keeps facts fixed once out
  of draft and moves states only along d2; role `booking` has no DELETE. Every step is audited (`price_version.*`).
- **Overlap rule**: among published versions covering a date (and selling on the quote day), non-provisional wins,
  then the latest approval, then the highest number. `superseded` = versions that beat it (without an end to their
  sale window) cover its whole window; recomputed on every publish and withdrawal (`refresh_states`), so withdrawing
  the newest restores an older version for the dates nothing else covers.
- **The effective matrix** `booking.trip_plan_prices` (what the tariff, the RRP, `v_from_prices`, readiness and the
  workbench read) is rebuilt by `cost_sheet.recompute_plan` on every publish / withdrawal and on every recompute run:
  the hand rows of the winning versions cut to the dates they win and where the plan's calendar changes season
  (`version_id`, `season_code`, `peak`), then the cost sheet's computed rows around them (`version_id` NULL; step 5
  turns them into `cost_sheet` versions with the auto-publish rule). A plan with no published version keeps unversioned
  hand rows written before the code (transition only). A version row keeps its own `peak` flag and, when migrated
  from a computed row a person overrode, its `computed` flag.
- bk-054 migrated each plan's price history into withdrawn past versions and the rows in force into its latest
  version, published (the matrix unchanged; `test_aa1091_price_versions` proves every price column, the from price and
  a B2B quote line before and after the migration and the first rebuild).
- Makers and checkers come back from the API as people (`{id, name}` from the staff directory, `app/auth/people.py`;
  a `migration:` / `system:` / `seed:` marker has no name and the admin shows a label for it).
- **Review sheet and batch approve** (AA-1400, root ADR 0005b d9 Note; `app/catalog/price_version_batch.py`): fewer
  clicks, never fewer people. `GET /booking/catalog/price-versions/review-sheet` (`price_version.approve`, registered
  before the version id route) lists every pending version, oldest first, with its frozen diff and impact, its
  `diff_sha256`, a summary (rows, lowest / highest change) and `eligible` + `reasons`. A version is clean only when none
  of these holds: `not_pending`, `own_version` (the caller made it; the business owner included, even with
  `owner_self_approval_allowed` on), `provisional`, `no_diff` (missing, migrated, no row), `first_price` (an `added`
  row, d8), `rows_removed`, `highlighted` (frozen, or above today's `diff_highlight_pct`), `below_floor` (frozen, or
  under today's channel floor), `floor_unknown` (a b2b row of a tour with components without `component_margin`; any
  other row without a net / `effective_margin`; a channel without a floor rule), `window_passed` (last travel day
  before today). Only existing Policy values (`diff_highlight_pct`, Pricing > Rules `floor_margin`); no new setting.
  `POST …/approve-batch` (`price_version.approve`; body `{"items": [{"id", "diff_sha256"}]}`, at least one, no
  duplicate, at most `BATCH_MAX` = 50 items: an API input bound like `DraftBody.items`, not a business cap; the sheet
  sends a larger selection as several requests of 10, one after another) makes one `batch_id` and `batch_size` (the
  items asked) and runs each item in its own transaction through `price_versions.approve(..., batch=, recheck=)`: the
  strict maker-checker (403 `maker_checker` for the caller's own, never a self-approval), 409 `not_pending`, 409
  `diff_changed`, then the sheet's rules again on the locked row (409 `not_eligible` with `reasons`); the approval,
  the matrix rebuild and one `price_version.approved` audit row (with `batch_id`, `batch_size`) per version, so a row
  is either fully approved or untouched, and a database error on one row is that row's `500 internal_error`. One result
  per item; a batch can partly succeed. Maker side: `GET …/{id}/import-file-drafts` and `POST …/{id}/submit-import-file`
  (`price_version.write`, body `{reason}`): the caller's open drafts of the same workbook file (`source = import`, the
  same `source_sha256`), each submitted in its own transaction (`pending_exists` and the others per draft); a draft
  not from an import is 409 `not_an_import_draft`, another person's 403 `not_the_maker`. Staff UI: "Review sheet" on
  the pending list of Price setup (`ReviewSheet.tsx`: eligible rows ticked, the others greyed with the reason and an
  Open link, each row's full diff inline, one confirmed "Approve N versions", the result of each row), "Submit all
  drafts of this import file" on the maker's import draft (`ImportFileSubmit.tsx`).
- **Hand price versions as the agency price** (AA-1189 D3, S295 pricing decision D3 option A, contract 1.9;
  `app/b2b/hand_price.py`): a tour **without components** and with a published version is quoted from the b2b rows of
  the effective matrix that its versions wrote (dates inclusive, the party's band, the quote currency first, then USD):
  adults x amount + children x child amount (else the rule's child %) + travellers in single rooms x the single
  supplement (the rooms asked; else one when the party is odd) + infants x infant amount (else the rule's infant price),
  then the agency discount, a departure adjustment and the line rounding (no peak uplift, no early booking). The line
  stores and answers `price_version_id` and `provisional` (both hashed only when set; a provisional line is never
  `available`), keeps `net_cost_usd` = the row's net or 0, and is not checked by the operability gate (no component;
  AA confirms it by hand). No row for a line's date or party: 409 `price_not_published` with `line_refs`. `GET /tariff`
  lists such a tour from the same rows (`price_version_id`, `provisional`). A tour **with** components keeps its live
  price from the components; its version's diff gives each b2b row `component_margin` (the cost sheet's net per person
  on the row's first day, `app/catalog/version_diff.py`) and sets `below_floor` under the b2b rule's floor margin
  (warn only); `component_basis` says which case the tour is. Not built: tariff versions, ETag (step 7).
- The workbook import writes its Prices sheet as a **draft** version per tour (idempotent: rows equal to the prices
  in force, or a file already imported, write nothing; rows priced from a net cost stay in the draft unless a file row
  covers them); the maker submits it from the tour's Versions tab.
- Staff UI: Price setup → a tour → **Versions** tab (`VersionsDrawer.tsx`; `?tour=<tour key>&tab=versions` opens it
  from the trip plan's commercial drawer, which shows the matrix read-only; the older `?versions=<tour key>` still works): prices in force, the tour's season calendar,
  versions with their state, the draft editor (the price matrix editor; the season label is for people, the calendar
  decides peak), the diff and impact for the checker, approve / reject / withdraw dialogs.

**Season calendars and holiday events (AA-1091, bk-055, root ADR 0005b d4)** — `app/pricing/seasons.py` (THE season
function), `app/pricing/seasons_admin.py`, pages Pricing → **Seasons** and Pricing → **Holiday events**.

- A calendar belongs to a destination (the sell-side seasons a plan uses: `trip_plans.season_calendar_id`, defaulted
  by `bk_trip_plan_sync` to the calendar of its first day's destination, `catalog.v_tour_place.destination_id`, a batch
  of `season_sync_batch_size` plans per run picked from `booking.trip_plans` alone, the catalog read one plan at a time
  and each read cut at `season_sync_read_timeout_seconds` (pricing policy, bk-059, AA-1128), the empty calendar made
  when missing; every plan picked is counted (assigned / no tour / no destination / timed out / not tried), a skipped
  or cut step makes the run `outcome: degraded`, and the Seasons page shows the last run (`sync`) and the plans still
  without a calendar; a plan with no tour or no first-day destination gets a `booking.season_sync_checks` row and is
  not read again before `season_sync_recheck_days` (pricing policy, bk-075, seeded 7) or a CIS lifecycle event of its
  tour received after the check (`booking.inbox_events`), counted `deferred` meanwhile (S291); staff ask for another one on the Versions tab with a
  reason, `PUT …/trip-plans/{source_id}/season-calendar`, and it applies once a second person with `season.approve`
  approves it, `POST …/season-calendar/approve|reject|withdraw`: the calendar moves the plan's peak uplift, festive
  quote validity and stop-sale) or to a supplier
  contract (stored; the cost sheet reads contract seasons in a later step). Ranges: `low` / `high` / `peak` /
  `festive` with fixed dates (never overlapping inside a calendar, 409 `range_overlaps` at proposal and approval) or a
  festive range that names a holiday event (country + code, days before / after) and takes its dates from each
  year's approved event row, lying over the fixed ranges on its days; stop-sale ranges are an overlay (availability
  only). A date no range covers takes `default_season`. Every range, event, removal and default change is proposed and
  approved by a second person; nothing is deleted. A reason (<= 300) is required on every proposal (`note` of a range,
  `reason` of an event, `default_request_reason`), withdrawal (`withdraw_reason`), removal request (`end_reason`) and
  rejection (`reject_reason`; a rejected removal or default change keeps its reason in the audit row). No holiday
  date is in code.
- `Calendar.season_on(day)` is used by the cost sheet (windows cut where the season changes, peak = `peak` or
  `festive`), the B2B quote and the tariff (a `tp:` line's service date: the rule's peak uplift, `price_note.season`;
  a stop-sale date makes an available line `on_request`; a festive date shortens the quote to
  `quote_validity_festive_days`) and the price version matrix.
- **Until a plan's calendar is configured** (`Calendar.configured`: an approved season range that resolves to dates,
  or a default season other than `low`) no price moves: quotes and the tariff price every date low (their old
  `peak = false`), the cost sheet keeps the old rule (a computed row is peak when a 2-traveller rate's season label
  says "peak"; `season_code` `peak` / `low`), and a hand row keeps the peak flag it was written with. The first
  approved range of the plan's calendar switches the plan to the calendar.

**DMC package rate (AA-1360, bk-082; PR-33 pipeline step 0)** — a ground handler (DMC) prices a whole tour as one
package, with no day-by-day hotels and services (`app.catalog.package_rates`):

- **Model.** A package is a service of the DMC (`service_type` `package`, one per DMC and tour: `source_id` = the tour
  key, priced per person). Its rates are ordinary supplier rates in the DMC's contract (seasons, validity, the
  maker-checker publish, the rate-in-force rule): `adult` = the net per person **sharing a twin room**,
  `single_supplement` = the extra per traveller in a single room, `child` / `infant` (with age bands) as on any
  per-person service. The tour holds it as one component on day 1; a tour has at most one package (a ready package
  of a new DMC replaces the link, audited `trip_plan.package_set`). Package services never reach CIS (bk-082: no
  supply outbox row, not in `v_supply_services`).
- **Entry.** The rate sheet's `Package` sheet (`Tour key` + the service-sheet columns; `Pax type` accepts "single
  supplement"): the dry run lists `packages` (the tour and its catalog title, new service or not, its status, the DMC
  whose package it will replace); the import creates the package service, titled "Package: <tour title>" (the tour key
  without a catalog title; the key added when the DMC already has that title; existing packages keep theirs, S303)
  (`active` only for a holder of `supplier.activate`, else `inactive`, audited
  `service.created`; an existing package keeps its status, so an import never reactivates one) and its rates in the
  **draft** (`app.supply.rate_sheet_package`). **A draft never changes how a live tour prices**: the import never
  links the package. `package_rates.link_ready` links it (and replaces another DMC's link) only when it is ready
  (active and with a published adult rate in today..+365), checked when a second person publishes the contract
  (`suppliers.service._move`) and when an approver activates the package service (`records.set_status`). The template
  and the contract export carry the sheet. **Package grid (AA-1379)**: Price setup › DMC package prices downloads one
  workbook per DMC (`GET /booking/suppliers/{ref}/package-grid`, `supply.read`; `app.supply.package_grid_export`): a
  `Contract` sheet with a currency dropdown (USD, the currencies with an approved FX rate, the DMC's earlier contract
  currencies), a `Package grid` sheet prefilled with one row per tour of the DMC (its commercial plans, the tours of its
  package services and the plans using one of its services, still in the catalog; tour key, SKU and name read only, the
  price source today), one net per person column per group size of the pricing policy `price_pax_bands` in force, the
  single supplement and the child net with its ages, and a `Tour list` of every live tour. Imported through the same
  `POST …/rate-sheets` (`app.supply.rate_sheet_grid`): each priced row becomes one adult rate per group-size cell (the
  band read from the header), a single supplement and a child rate; an unpriced row is skipped; every problem names the
  grid row and column; the same tour twice for overlapping dates is refused (`tour_twice`). A grid whose Title + Valid
  from match a package-only draft of the DMC replaces that draft (rates, seasons, terms and its import record; audited
  `supplier_contract.rates_replaced`; a draft holding other prices: `draft_not_package_only`), so a re-import never
  duplicates. The dry run's `packages` add `activates_on_publish` and `replaces_components`. **One-step approval
  (AA-1380)**: the publish runs `package_rates.publish_contract` in its transaction: each package of the contract still
  waiting for its first approval (inactive, no `service.activated` / `service.deactivated` audit row: an approver's
  deactivation is never undone) becomes active (`service.activated` with `with_contract`, `owner_self_approved` on a
  business-owner self-approval, else that flag rides on the package's link row: one row per package), the ready ones
  are linked and their tours recomputed at once (at most 50; the nightly job does the rest). Activating needs
  `supplier.activate`; a publisher without it leaves them `waiting`. The PATCH answer carries `packages` (`activated`,
  `linked`, `waiting`, `recomputed`) and the contract review lists the packages (`activates_on_publish`). **One-tour
  form (AA-1381)**: Price setup › a tour › "Package price" (`supply.write`; `GET` / `POST
  /booking/suppliers/{ref}/package-price[?dry_run=true]`, `app.supply.package_price`): pick the DMC (active, or pending
  after Quick add), type the net per person per group size in force, the single supplement and the child net with its
  ages (the package grid's row, read by `rate_sheet_grid.read_record`, so the same rules and codes; 422
  `package_price_invalid` with each problem's form `field`). The save writes into the DMC's **open package draft** (its
  newest draft holding only package rates; created as `Package prices <year>` when missing, its currency fixed:
  `currency_mismatch`) and replaces only that tour's package rates there (`delete_rate` / `create_rate`, one audit row
  each), so one draft per DMC collects its tours for the one approval; the GET prefills from that draft, else from the
  newest published contract pricing the package today (`periods` = date ranges there; the form edits the first). A
  package grid re-imported with the open draft's Title + Valid from still replaces the whole draft. **Quick add DMC**
  (Suppliers and Price setup, `supply.write`; `POST /booking/suppliers/quick-add`, choices from `GET
  …/quick-add/options`): company name, country, contact e-mail, currency, payment terms (an active `terms_basis` the
  contract mapping knows) create the supplier **pending** (category `dmc`, `create_supplier`) and its open package draft
  (valid from today, the currency) with the terms on the draft (`contract_terms.from_profile` + `put_terms`: contract
  terms are the only supplier payment terms since bk-086); the form may price a pending DMC (its package starts
  inactive and goes live with the supplier's activation, like a supplier pack record). AA-1382: the `Tour key` of the
  Package sheet (and the grid) also takes the tour's CIS SKU (unique SKU only; `catalog.v_tour`, fail soft). The component editor and the price workbook's Components sheet never list,
  replace or remove the package; the generic service editor refuses to change a package's type, unit, tour key or
  title (422 `package_managed_by_rate_sheet`; status and notes stay editable); the B2B products feed lists a package
  tour as `tp:` only. A single supplement rate is refused on any service that is not a package, on create, on PATCH
  and in the rate sheet (422 `single_supplement_package`).
- **Precedence: never counted together.** `package_rates.effective`: the package alone prices a tour whose only
  component it is; with other components too, the package prices the tour while it has a published adult rate in
  today..+365 (the readiness horizon), else the other components do, and the unused set counts nowhere. The cost
  sheet, the readiness report, the can-operate check (a package-only tour skips N1) and the quote decide through that
  one function. A quote date the package has no rate for is refused (422); there is no fallback to components.
- **Cost sheet** (`app.catalog.package_sheet`): windows from the package's rate validity (every pax type) and the
  season calendar; adult net per band; the single supplement as the row's single net; the DMC's child / infant nets
  (else the rule's child % and infant flat, as every computed row). Reasons as the component cost sheet.
- **Quote** (`app.b2b.package_quote.price_lines`, the entry point of `POST /quotes`, the staff desk and the tariff):
  adults x adult net + travellers in a single room (the rooms asked, else one when the party is odd) x single
  supplement + children x child net + infants x infant net; a child / infant without a DMC rate takes the rule's
  `child_pct` / `infant_flat_usd`, never the rule on top of a DMC rate. No adult rate, or singles without a
  supplement, = 422. The line is **one part** routed to the DMC (the package service, the rate's supplier) and one
  supply ask, so supplier requests (AA-1357) and the availability engine see one item.
- **Workbench KPI.** "Need hotels and services" shows the rail's `add_components` count (was the missing-check count,
  which also held not-served and hand-priced plans: the 890 vs 889 gap).

## Agency price tiers (AA-1030, bk-043; root ADR 0019 b15)

Every B2B partner has a **tier** (`b2b_partners.tier_code`, default `standard`; seeded standard / silver / gold). A
tier's **discount** is a dated, append-only row (`partner_tier_discounts`), in force once a second person approved it
(`partner_price_approvals`): the newest approved row dated on or before the day; none = 0 %. Starting values 0 / 3 /
6 % (ADR 0019 b15, policy data, changed by a new row + approval in Booking admin, Pricing → Agency tiers). An optional
**contract rate card** (`partner_rate_cards`) gives one partner its own discount for the whole catalogue or one trip
plan, `valid_from` .. `valid_to`, approved the same way; while in force it overrides the tier (a plan card beats a
catalogue card; a 0 % card still overrides). Cards are append-only, so a card is **ended** by an **end card**
(`discount_pct` NULL, same partner and scope, approved the same way): from its `valid_from` that scope has no contract
rate (a plan line falls back to the catalogue card, then the tier); on one day an end card beats a discount card.

A B2B quote line's `b2b_price` = round up(the b2b rule's price x (1 - discount)) (`app.b2b.agency_pricing`,
`app.b2b.quotes`); the quote stores the tier and its discount, each line its discount and card. A line with a discount
adds it to the `price_hash`; a 0 % line hashes as before. The **RRP and the public "from" price** (`price.from.v1`,
`/price-parity`) stay the same for every agency: the RRP is the public price, the discount is the agency's margin.
**Floor (warn, never block)**: a discount can take AA's margin under the b2b rule's floor; nothing is capped, the
Agency tiers page shows the margin left per tier under the rule in force and flags it.

**Business-owner self-approval** (AA-1189 D4, S295 pricing decision D4, bk-078): the business owner may approve a
discount row or rate card she entered, while `owner_self_approval_allowed` and `owner_self_approval_partner_prices_allowed`
are both on (Pricing > Policy, security; `app.auth.self_approval` kind `partner_price`). The approval row is flagged
`partner_price_approvals.owner_self_approved` (the bk-043 trigger lets the creator approve only a flagged row; the
bk-064 `owner_self_approval_guard` checks the CIS marker), the audit row carries `owner_self_approved: true` and the
summary says "self-approved by the business owner", so the audit log tab Business-owner self-approvals and the My work
tile list it for the monthly review. Rows answer `self_approval` (the caller's Approve would be one: "Approve (self)"
and a note in the dialog) and `owner_self_approved` ("Self-approved" pill). Anyone else's own row: 403 `own_row`.

**Agency tariff (AA-1030 G3)** (`app.b2b.tariff`): one partner's own price per tour, season and pax band, the grid
of the price matrix (every `b2b` row of a sellable, served plan still valid today; one row per window x band, the USD
row first), each window from today at the earliest and **cut wherever a supplier rate of a component starts or ends**
(`cost_sheet.rate_cuts`, the cost sheet's own cuts: hand and overridden rows keep the window staff gave them and a
computed row is only cut as of its last recompute), neighbouring pieces with the same price joined back, so every
departure date of a tariff row prices the same; priced by the **quote engine itself**: the plan's `tp:` line for the
band's smallest party (all adults, **sharing twin rooms**) on the row's first day (`priced_for_date` = `valid_from`),
through `components.price_lines` and `quotes.price_line` with the partner's `quotes.PriceBasis` (b2b rule, FX, agency
terms in force today). `price_per_person` = the line / party, rounded up like a line. **Twin share** (contract 1.12,
AA-1188, S295 decision D5): an even party is the quote's default mix (all doubles), so `price` = what `POST /quotes`
answers for that party and day; an odd party is asked with `(party + 1) / 2` doubles and half of one double room
night is taken off per hotel night (`tariff.twin_share`, each room part's net over its rooms), so 3 travellers never
cost more per person than 2. A quote of an odd party (default mix: doubles plus one single) charges `party` x
`price_per_person` plus one `single_supplement_per_person`. A hotel night whose rates are in two currencies cannot be
halved: that odd band is unpriced (staff see the reason). Each row also carries `availability` (`on_request` only
for a provisional hand price, else `available`; since AA-1356, contract 1.14, the band's size never makes a row on
request), the season of its first day from the plan's season calendar once configured (else the matrix label;
rows never join across a season) and `departure_adjusted` (an upcoming departure inside the row's dates has an
approved price adjustment in force, only while fixed departures are offered). The tariff also answers
`group_on_request_min_pax` (always null since 1.14), `early_booking_days` (the
b2b rule's, null without an early-booking discount), `tours_priced` and `catalog_tours` (`catalog.v_tour`, null for a
one-tour read: the CRM's "Priced tours N of M"); the CSV adds `availability` and `departure_adjusted` last. Not the matrix `amount`
(rounded to 5 USD, peak uplift; quotes never read it). The row's public RRP is shown as it is on an even band and on
a hand or overridden row (staff enter the twin share); on an odd band of a computed row (priced by the cost sheet in
the default mix, one traveller alone) it is put on the twin share basis too (`tariff.twin_rrp`: the matrix RRP x
`price_per_person` / (`price_per_person` + one supplement / party), rounded up to the policy increment, never above
the matrix RRP; null when the supplement is unknown). Rows a quote cannot
price (no components, no rate in force, no FX rate for a cost currency) are left out of the agency's tariff and listed
with the reason for staff. The asked currency must price today (S270): a quote currency without an approved FX rate in
force is refused before any row is read as **422 `invalid`** (`tariff.check_currency`, the message lists the
currencies that do price, USD always), the caller's choice and not an outage; `POST /quotes` keeps its 503
`unavailable` for the same gap, and a supplier cost currency without a rate stays AA's data problem (rows unpriced in
the tariff, 503 on a quote). Staff `GET /booking/pricing/partner-tariffs/{partner_id}` (`pricing.read`; JSON with
`partner`, `unpriced`, each row's `rate_card_id`; `?format=csv`) and the agency `GET /booking/b2b/v1/tariff`; both CSVs
are the same file (`tariff.CSV_COLUMNS`, formula-injection safe). Staff page: Pricing → Agency tiers → Agencies →
"View tariff" (`/pricing/agency-tiers/tariff?partner=<id>`: currency, Download CSV, Print; the print stylesheet in
`app/globals.css` hides the shell).

**What the price includes (AA-1369, contract 1.16; the business owner's answer of 2026-12-02: an AA tour price includes
its hotels and meals and is a reference for the buyer)** (`app.b2b.includes`): every tariff row carries `includes`:
`summary` ("4 nights BB, 2 dinners"), `hotel_nights` per board (a room component on day n is night n, on its
`trip_plan_components.meal_plan`, else the policy's default board the quote asks), `meal_services` by kind (a `meal`
service's kind from its title) and the CIS `inclusions` / `exclusions` lines read live from `catalog.v_tour` (split
at line breaks, bullet characters and semicolons, never at a spaced hyphen such as "Hanoi - Halong Bay"; bounded;
never copied, O7). `source` `components`, or `none` for a hand-priced tour (CIS lines only). The
CSV adds `includes`, `cis_inclusions`, `cis_exclusions` as its last columns. The **basis** (`includes.Basis`: nights
with a board, meals) is the one seam: a DMC package rate can feed it later without changing the block or the check. The
price workbench's `inclusions` check (`includes.coverage`) compares the same basis with the CIS text both ways:
`inclusion_not_priced` (CIS mentions a hotel, breakfast, lunch, dinner or meals nothing priced covers),
`priced_not_included`, `excluded_but_priced`; the page words them in English or Vietnamese. Mention words match
whole words case-insensitively ("half board" and "half-board" alike); a meal count ("3B", "2L", "1D") only in capitals
with no space, never a decimal or a bottle size ("0.5L", "1L water").

## Agency assortment (AA-1189 D2, bk-079; S295 pricing decision D2, root ADR 0019 b15 amended S299)

Which AA tours one agency sees and sells, owned here with the agency's other commercial terms (`app.b2b.assortment`).
**Default every tour.** Rules (`booking.partner_assortment_rules`, append-only): scope `mode` (`all`, the default; or
`allow_list`: only allowed countries and tours), `country` (ISO-2 of the tour's catalog country, `catalog.v_tour.country`
resolved through `catalog.v_country`) or `trip_plan` (one tour), effect `allow` / `deny` / `inherit` (`inherit` removes
the rule of that scope). **Order: a tour rule beats a country rule, a country rule beats the mode.** A rule is in force
once approved through the partner price maker-checker (`partner_price_approvals` entity `partner_assortment_rule`; a
second person, or the business owner on her own row while the D4 switches are on, flagged); per partner and scope key
the approved row created last wins; approving a pending row older than an approved row of its scope is 409
`superseded`. Every create and approval is audited (`partner_assortment_rule.created` / `.approved`).

**Enforced on every agency surface** (booking.b2b.v1 1.13): `GET /products` leaves a tour out (on a delta it is listed
`withdrawn: true`, `withdrawn_reason: not_offered`), `GET /tariff` (agency and staff) leaves its rows out and `catalog_tours`
counts the offered catalog tours, `GET /price-parity` is 404 and `GET /departures` empty for it, and `POST /quotes`,
`POST /holds` and `POST /holds/{id}/confirm` refuse its `tp:` line with **409 `not_offered`** (`tour`, `reason`:
`tour_denied` | `country_denied` | `not_in_allow_list` | `country_unknown`), before anything is priced. `GET /assortment`
answers the rules (the CRM filters its platform catalogue cache with them). Hotel rooms and services (`rt:`, `sv:`) stay
quotable. The staff desk (`desk_bookings`, AA's own sale on the agency's behalf) is not refused: the entry answer and
its audit row carry `off_assortment` (each line and reason) and the desk form warns before booking. **Country**:
`catalog.v_tour` exposes the country as a `catalog.v_country` name only, so it is matched by name; a tour whose country
does not resolve is logged (`assortment_country_unresolved`), counted in the preview (`unresolved_country_tours`) and,
while any country is denied, not offered (`country_unknown`) unless its own tour rule allows it. **CIS** reads the same rows through the
contract view `booking.v_tenant_assortment_v1` (contract booking.assortment.v1, SELECT to `cis_app`) and filters the
Content studio with the same order. Staff page: Pricing → Agency tiers → Agencies → "Assortment"
(`/pricing/agency-tiers/commercial?partner=<id>`, the **Commercial** panel: tier, rate cards, rules with Approve, and the
preview of what the agency sees: offered N of M catalog tours, the tours left out and why, its tariff rows). An id
that matches no B2B partner (`?partner=` or `?tenant=`) opens the not-found state, with no panel and no write button,
and every staff read of one agency (`partner-rate-cards?partner_id=`, `partner-assortment?partner_id=`, the preview,
the tariff) answers 404 `partner_not_found` for it, never an empty list (S300 audit).

## Trip checks and the case lifecycle (AA-682 S2, bk-027; S252 design §3.2, §4, §9)

- A **trip check** (`booking.trip_case_checks`) is one thing to do before departure. Entering `confirmed` (the B2C
  version approval, or the B2B confirm that inserts the case at `confirmed`) seeds three **standard** checks through
  the DB trigger `trip_cases_seed_checks`: `pre_trip_recheck`, `emergency_contact`, `insurance`, due `start_date -
  pre_departure_days` (their due date follows the start date while open); staff add **custom** checks (title). Life
  `open → done | not_applicable → open` (done ⇔ `done_at`; done ↔ not applicable goes through open in one call).
  **Derived** checks (`v_trip_check_board`, never stored): `suppliers_confirmed` (supply `booked` / `none`) and
  `payment_verified` (B2C: the invoice is paid by verified payments, bk-028; NULL on B2B).
- **Emergency contact = B2C only** (DM-6.8): on a B2B case the row stays `not_applicable` without contact fields (DB
  guard; the API answers 422 `contact_not_allowed_b2b`). A B2C contact check is done only with name + phone. Contact
  fields and notes are cleared at trip end + policy parameter `emergency_contact_keep_days` (90) by `bk_case_lifecycle` (`cleared_at`,
  final). Audit rows of a check name the changed fields, never the values.
- **Case lifecycle after the sale** (job `bk_case_lifecycle`, daily): `→ pre_departure` at `start_date -
  pre_departure_days` when supply is `booked` / `none` and (B2C) the case is `paid` (its invoice paid by verified
  payments, bk-028; otherwise reported blocked `not_paid`), `→ on_trip` on the start date, `→ completed` the day after the end date;
  moves chain in one run, each a system UPDATE re-checked by the bk-026 guard. A due but blocked gate raises one staff
  notification `trip_case.gate_blocked` per case, target and reasons. Open checks never block a move. "Today" is the
  date in the ops time zone (`b2b_ops_timezone`, Asia/Ho_Chi_Minh) and the job's transactions run in that zone, so
  the guard's `current_date` agrees. First runs are a DRY RUN (see Jobs).
- **Pre-travel hard gates** (AA-1363, bk-094; PR-33 steps 8 and 9; `app.ops.pretravel`, `app.ops.travel_gates`):
  `booking.v_trip_case_supply_blockers` lists what keeps a sold trip from being ready (`desk_open`: an agency line still
  on request; `tour_no_parts`: a confirmed tour line with no components and no confirmed booking of its itinerary item;
  `booking_waiting`; `item_not_booked`; `part_not_booked`). The supply state is `confirming` while a `desk_open` or
  `tour_no_parts` row exists, so `pre_departure` waits for them; `on_trip` re-checks the supply (the guard refuses a
  case whose supply reopened after pre_departure) **and** needs every confirmed supplier booking of the travel window
  (service date from the start to the end date, or none) confirmed or reconfirmed on or after `start_date -
  supplier_reconfirm_days` (Pricing > Policy, seeded 7, ops time zone; reason `not_reconfirmed`). The database guard
  names up to 10 blockers in its refusal; the job result and the gate notice name the blocking lines and the bookings
  to reconfirm. Staff record a reconfirmation on the Suppliers tab ("Ready to travel" card, `POST
  /booking/supplier-bookings/{id}/reconfirm`, ops.write, audited `supplier_booking.reconfirmed`; a re-request clears it,
  bk-094 trigger); `GET /booking/trip-cases/{ref}/readiness` feeds the card. A part-less tour line (sold before the
  split, or a hand-priced tour with no operating DMC) is booked whole by hand on its itinerary item (`POST
  /trip-cases/{ref}/supplier-bookings` with that `version_item_id`; "Book the whole tour" on the Tour components list).
  The daily job `bk_open_lines_alert` tells staff (`trip_case.open_lines`, once per trip and ops day) about the open
  lines of B2B trips starting within `open_lines_alert_days` (seeded 14).
- Writes on a cancelled / completed case are 409 `case_closed`; an inactive assignee is 422 `staff_not_assignable`.
- `GET /booking/trip-checks` also returns `counts` (open / overdue / done / not applicable / all under the same owner,
  check, case and search filters; overdue = open and due before today, as the board) and, per row, the trip's
  `checks` (total / done / not applicable) and `sales_name` (AA-996: the page's status tabs, progress and drawer
  context).
- **Overdue = open, due before today, of a B2B trip that has not departed** (`trip_checks.UPCOMING` inside `OVERDUE`;
  AA-1318 left the departed trips out, AA-1323 the kept read-only b2c cases, whose check writes answer 410): the
  Overdue badge and tab, the My work / Today tiles and their items. The case board `v_trip_check_board.checks_overdue`
  keeps counting every open check past its date.
- **Readiness board** (AA-1323, S300 UI audit): `GET /booking/trip-checks/readiness` (`ops.read`; `state`
  attention / ready / all, `q` part of the case code, paged) answers one row per upcoming B2B trip on the check board
  (`v_trip_check_board` + `UPCOMING`), soonest departure first: its checks counted (`total`, `open`, `done`,
  `not_applicable`, `overdue`), `next_due_date`, `supply_state` / `suppliers_confirmed`, the agency and sales names, and
  `ready` (no open check and the suppliers confirmed); `counts` = the three tabs under `q`. No window of days: every
  upcoming trip is listed (paged), so no threshold.

## Supplier bookings and the supply track (AA-682 S1, bk-026; S252 design §3.1, §4, §5)

- A **supplier booking** (`booking.supplier_bookings`, code `SB-000123`) books one supplier for one room type /
  service item of the case's **approved version**, or an extra item. `POST …/supplier-bookings/generate` makes one
  `pending` booking per supply item that has no live booking (supplier = the hotel's / service's; date = case start +
  item day − 1; room nights on the convention the item was sold on: B2C = the pricing rule
  `supply_rates.quantity('room_night')` = max(day_to − day_from, 1) (check-out day = `day_to`), B2B = day_to −
  day_from + 1 (`holds._open_case` writes day_to = day_from + nights − 1); pax = case pax; net = the sum of the item's cost rows, 409
  `mixed_cost_currencies` when their currencies differ); idempotent, and concurrent generates are serialised by the case
  row lock and the unique index. Life: `pending → requested → confirmed | declined`, `→ cancelled` (reason), `confirmed
  → requested` (a change, reason; the old ref stays in the audit row). Edges in `booking.ops_transitions`, facts in
  CHECKs and `supplier_bookings_guard` (confirm needs the supplier's ref; decline a desk code; facts fixed once confirmed;
  notes always editable). **Live = pending / requested / confirmed**: one live booking per version item; a `declined`
  one is replaced with another supplier (B2C).
- **Supply state** (`booking.v_trip_case_supply_state`, in the case detail as `supply`): `none` (nothing to book),
  `confirming`, `booked` = the **"Confirmed & Booked"** badge (design D1; never a status).
- **A sold tour, one booking per component** (AA-1149 T15, bk-065; `app/b2b/quote_parts.py`,
  `app/ops/component_bookings.py`): the quote calculation stores every component of a `tp:` line as priced in
  `booking.b2b_quote_line_parts` (day and date, room type or service, supplier, quantity = rooms of the night or the rate
  unit's quantity, pax, the room mix as asked, the net in the rates' currency or none when they differ, the rate ids). The
  hold confirms one fixed quote, so those parts are the **sold snapshot**: Generate also makes one pending booking per
  part (`quote_part_id`; one live booking per part, index `supplier_bookings_part_live_uq`; description e.g. "Hotel ·
  Deluxe · Double ×2 + Single ×1, 1 night"), and a later edit of the tour changes nothing sold. Parts count only when
  the hold line is `confirmed` (an on-request tour line once the desk accepted it: a declined line never leaves
  component bookings) and the line has no departure (a departure's costs are booked per departure). Component bookings
  are never linked to the hold line (the desk answers an on-request tour line); the Suppliers tab labels them "from the
  tour, day N" (S291; "extra item" is only a booking added by hand). Skip reasons on the tab: `booked`,
  `waived`, `line_not_confirmed`, `b2b_line_closed`, `supplier_not_active`, `item_not_active` (the part's room type,
  hotel or service was deactivated since the sale: booked by description, with the same supplier or another); a case
  sold before bk-065 lists its tour lines as `sold_before_split` (add by hand). **A tour sold at a hand price**
  (AA-1362, S306 rehearsal; `app/ops/hand_tour_bookings.py`: a `tp:` line with a price version and no part) is booked
  whole: Generate makes one pending booking with the plan's operating DMC (`trip_plans.supplier_id`) on the hold line's
  item of the approved version (`version_item_id`, so one live booking per tour by `supplier_bookings_item_live_uq`;
  never linked to the hold line), the tour's start date, the line's current pax, quantity 1, and the DMC's confirmed
  net from its supplier request (the new net of a request that asked only this tour, else the item's net when
  confirmed as asked; otherwise no net and a note for staff); skip reasons `booked`, `b2b_line_closed`,
  `line_not_confirmed`, `no_operating_dmc` (add by hand), `supplier_not_active`. **Fewer travellers after the sale**
  (an agency partial cancellation, `b2b_line_reductions`): the generated booking takes the line's current pax (sold
  adults and children minus those removed, the `CURRENT_PAX_SQL` rule of `app/b2b/amendments.py`), never more than the
  part, and its notes say how many were removed; quantity (rooms, vehicles) and net stay as sold for staff to check
  with the supplier and edit (the reduction notice reaches only bookings live at the time). The database guard also
  refuses a booking of a part whose hold line is not `confirmed` or that a waiver closed. `request()` refuses a booking
  whose supplier is no longer active (409 `supplier_inactive`, any booking: deactivated after Generate or while it
  ran). `POST …/supplier-bookings` with `quote_part_id` books a part by hand
  (another supplier, a replacement). With another supplier the part's room type / service (the old supplier's) is
  dropped: the booking names the new supplier's room type or service when the body gives one (checked against it,
  422 `supply_not_of_supplier`), else only the description (the body's `item_description`, or the part's); date, pax,
  quantity and net stay as sold. `POST …/supplier-bookings/parts/{part_id}/waive` (reason 20..500 characters,
  audited, refused while a live booking names the part) closes a part that needs no booking. **Behaviour change**: the
  supply view counts the parts, so a new B2B tour case reaches `pre_departure` only once every part is confirmed or
  waived. The old `supplier_bookings_item_live_uq` stays as it was (MIG-4: the running code's `ON CONFLICT` inferred
  it during the migration window). Agency vouchers and the confirmation name the tour line of a component booking.
- **Case statuses after the sale are system-managed** (critic B1): `change_status` refuses every post-sale target but
  `cancelled` (409 `status_system_managed`); `advance_case` moves `confirmed → supplier_confirming` on the first request
  and back when no live booking is left (empty actor, an "Auto: …" status note, a system audit row); the bk-026 guard
  `trip_cases_post_sale_guard` checks the fact behind each post-sale status whoever writes it (money statuses wait for
  bk-028; a B2C case reaches `pre_departure` only once paid, bk-028). A staff cancel cancels the pending bookings and
  sends one notification `supplier_booking.cancel_with_supplier` for requested / confirmed ones; reopening is 409
  `live_supplier_bookings` while one is live (also refused by the guard).
- **B2B cases** (memo seams 1, 4, 10): generate links each item held `on_request` to its hold line; confirm / decline of
  such a booking answers the line (events `line.confirmed` / `line.declined`, `booking.b2b.v1` unchanged); a line is
  answered once, so a linked booking whose line is confirmed is never cancelled or re-requested by staff (409
  `b2b_line_answered`; only the agency's cancel moves it) and a declined line is final (no replacement). Exception: a
  pending / requested booking of a line the system auto-accepted (no staff member on it) may be cancelled by staff
  (the line stays confirmed, nothing new for the agency). The agency's
  `POST /bookings/{id}/cancel` also cancels `supplier_confirming` / `pre_departure` cases (critic B2) with the same
  cascade. No voucher or document on a B2B case (DM-6.8; 422 `document_not_allowed_b2b`, refused by bk-026 too).
- **Documents** (`booking.ops_files`, design D10): `POST /booking/ops-files` (base64 JSON, PDF / JPEG / PNG / WebP read
  from the bytes, at most 3 MB through the staff BFF; DB cap 10 MB), stored in the private ops-docs bucket (SSE-S3)
  under `ops-docs/<kind>/<id>.<ext>`; `GET …/{id}/download` = a 300 s presigned GET forcing an attachment, audited
  `ops_file.downloaded`; `POST …/{id}/remove` (reason, final; a removed voucher leaves its booking). Kinds of bk-028 /
  bk-029 (payment evidence, bills, payouts) answer 422 `kind_not_available` until those slices.
- **The supplier request's answer on the booking** (AA-1403, `app/ops/request_answers.py`, no migration): every
  supplier booking read (case list, single read, cross-case list) carries `request_answer` = the confirmed supplier
  request behind it (`code`, the DMC's `supplier_ref`, `answered_at`, `answered_by`, `status`, the net: the request's
  new net when confirmed at a new net, else the item's net as asked; the net null without `pricing.read`). Matching:
  status `confirmed` / `confirmed_new_net` only, the same supplier, the item on the booking's quote or its final quote
  (`b2b_final_quotes`), and the part's `part_no` in the item's `part_nos` (a tour component: one hotel stay item answers
  every night) or the item's `trip_plan_id` = the confirmed hold line's plan at the version item's position (a
  hand-priced tour); the newest answer wins. Confirm on the Suppliers tab offers that ref for a **requested** booking
  with its source ("From SR-… answered …; check it against the DMC's reply"); staff still click Confirm on each booking
  (the request's yes is a provisional hold, the DMC learns the booking is final from "Mark requested" or the PO; no
  `system` confirm, no confirm on PO send, no "confirm all"). The `supplier_booking.confirmed` audit adds `ref_source`
  (`supplier_request` when the offered ref was kept, else `typed`) and `supplier_request_code`; undo is "Re-request".
  `net_missing` flags a pending / requested booking without a net (the hand tour's `NO_NET_NOTE` / `SPLIT_NET_NOTE`, or
  any booking added without one): "Create orders" skips it, so the Net column says "Enter the net before the PO". Only
  `confirmation_ref` is offered; `hotel_confirmation_ref` stays as staff type it. Room / service lines of a hotel or
  service quote (linked to the hold line) are not matched yet.
- Lock order hold → case → booking on every path (the B2B cancel locks the hold, then the case), so a staff confirm and
  an agency cancel of the same booking never deadlock (integration test).
- **Products sync**: `updated_since` filters on the latest of the plan row (touched by every component replace, also
  when the set is emptied), its component rows, the hotels / room types / services behind them and (AA-986 L5) the
  tour's `catalog.v_tour.updated_at` (follows the Master row, CIS 273, so a restored tour is listed again), and then
  also lists plans that stopped being sellable (`sellable = false`, no components). **Withdrawn** (AA-986 L5, root
  ADR 0015 decision 5): with `updated_since` and CIS 274, a plan that was offered to agencies (sellable, or with
  components) whose tour is `retired` in `catalog.v_tour_retired` is listed with `withdrawn: true`, `withdrawn_reason`, no components and `updated_at` = the retirement time; a
  `paused` tour is a temporary absence and is not listed (it is only missing). Without CIS 274 a removal shows only in
  a periodic full resync (no `updated_since`). A `product.withdrawn` event is not in the feed (the contract enum has
  none; the products delta carries it). The CRM should overlap its
  `updated_since` window by a few minutes (`updated_at` is the writing transaction's start time).
- **Tours that are not served (AA-986 L5, root ADR 0015 decision 5, Q4)**: `POST /quotes`, `POST /holds` and `POST
  /holds/{id}/confirm` refuse a `tp:` line whose plan's tour is not in `catalog.v_tour`, or is `retired` / `paused` in
  `catalog.v_tour_retired` (fail closed when the two disagree), with 409 `tour_not_served` + `tour`, `tour_state`
  (`retired` | `paused` | `not_in_catalog`) and `reason`; a catalog read error is 503 `unavailable`. `rt:` / `sv:`
  lines carry no tour and are not checked. Replays (same hold key, a confirmed hold's booking) still answer; confirmed
  bookings, holds and trip cases are **kept** (never cancelled automatically) with a staff flag and notification
  (below). Extending an active hold is not refused (its confirm is).
- **Quote**: net cost per line from the supplier rate in force on the service day (per night for rooms, by unit for
  services; infants not counted). Rooms are priced per entry of the line's room mix, the rate's pax band matched
  against that room's occupancy (single 1, double / twin 2, triple 3, family = the travellers left over shared by the
  family rooms, capped by `max_occupancy`); no `rooms` = doubles plus one single for an odd party; the rooms must hold
  the adults; a `rooms[].room_type_id` must name the line's room type (`rt:`) or the plan's only room type (`tp:`).
  Bounded work: a fixed number of queries per quote (items, plans, components, then one batched rate query,
  `app.supply.rates.rates_in_force_many`) and at most 1,000 rate lookups per quote (more = 422 `invalid` "quote too
  large", refused before any rate is read). Then the approved `b2b` rule in force today (seed 15 % / 10 % floor / 3 % card fee,
  policy data) and the approved FX rows in force today, through the AA-810 engine's functions (no second engine,
  `peak = false`). Each line's `b2b_price` is rounded up to the cent, the total is their exact sum. FX lock = the
  selling rate applied (rate x (1 + buffer)); `valid_until` = now + the pricing policy parameter
  `quote_validity_days` (AA-1091; the setting `b2b_quote_valid_hours` is retired).
  `price_hash` = SHA-256 of a canonical JSON of currency, FX lock, rule, rounding, lines and total (not the id, time or
  proposal ref): same request on the same data → same hash. Quote currencies = the engine's five + **VND** (AA-974, ADR
  0005a d3; B2B only, the engine's B2C `SELLING_CURRENCIES` is unchanged): the approved VND row in force on the UTC
  quote day, each VND line rounded **up to 1,000 VND** (proposed default, to confirm with Ms. Thư), amounts without
  decimals; the rounding rule (`line_ceil_1000` / `line_ceil_0.01`) is stored and hashed.
  Stored append-only in `b2b_quotes` / `b2b_quote_lines` with the net (`net_cost_usd`, `conf:commercial`) that never
  leaves Booking. No column, field or key is named `supplier_net` (unit test over the B2B OpenAPI, integration test
  over the schema).
- **Can operate** (AA-1149 B13; `app/catalog/operability.py`): before pricing, `POST /quotes` (and the staff desk
  booking, the same `quote_in`) refuses a tailor-made `tp:` line (no departure) whose tour cannot be operated, 422
  `invalid` naming the line and the findings, e.g. "line T1: this tour cannot be sold to agencies yet: night 2 has no
  hotel (N1)" (contract code unchanged; a `not_operable` code is part 2). Blocking: N1 a night without a hotel component
  (unless in `trip_plans.no_hotel_nights`), N2 a component without a published rate in the next 365 days (at the quote:
up to `max(today + 365, service date + days)`, so a tour quoted for a season past the horizon is judged on that
season's rates; the readiness report keeps 365 days), N3 a supplier
  not active or an inactive room type / hotel / service. Warnings only: N4 a hotel destination change with no transfer
  that day, N5 a guide on some days only. A line on a fixed departure is not checked. The admin **sale exception**
  (`trip_plan_operable_overrides`, `operable_exception.approve` = administrator, approve class: never a custom role)
  covers the exact N1 / N3-supplier findings listed when it was made, until it expires (default 14 days, at most 30:
  pricing policy, section operations) or is revoked; a new finding blocks again; a missing rate or an inactive item can
  never be covered. The quote line records the exception that covered it (`operable_override_id`); confirming its hold
  adds an open custom trip check "Sold under a sale exception: book by hand what is missing (…)". **The quote is the
  only gate**: placing and confirming a hold do not check again (a quote lives `quote_validity_days`).

## Invoices and manual payments (AA-682 S3, bk-028): retired (AA-1046)

The customer proforma invoices, their schedule and the manual payments (with maker-checker) were the money of the B2C
half. Their routes, services (`app/ops/invoices.py`, `app/ops/payments.py`), reminders and staff pages are gone; agency
money is agency billing (bk-041..044, below). The B2C drop file archives their rows whole into `booking.retired_b2c_record`
and drops the tables. The pure money helpers (`app/ops/money.py`: minor units, line amounts, the request hash, the
card-number refusal) stay for supplier bills and agency billing. The case money track is gone too: no case takes
`invoice_sent` / `payment_pending` / `paid` any more (the drop file makes the guard refuse them), and a kept b2c case left in
one never moves (`app.ops.track.next_status`).

## Supply model: contract terms, restrictions, stop-sale, child prices (AA-1145, bk-060; S285 advisories T12, B4, B7, B8, T7, T13)

One supply model that tours, activities and hotels share. AA's chain is AA -> supplier (DMC) -> hotel / operator: every
term here is the term the supplier gives AA under an AA supplier contract, never a hotel's own.

- **Contract terms** (`app/supply/contract_terms.py`, `GET` / `PUT /booking/contracts/{id}/terms`, `supply.read` /
  `supply.write`): tiered cancellation (`{min_days, fee_pct}`, the B2B tier rules), payment (deposit % + days after
  confirmation, then the balance days before the service OR credit days after it) and the contract's child %. Written
  while the contract is a draft; the writer becomes its maker, so a second person publishes the terms with the
  contract (bk-008). An offer (activity slice) overrides field by field (`contract_terms.effective`). The free-text
  `payment_terms` / `cancellation_policy` stay as the supplier's wording. AA-1361 (decision D4c): the payment fields
  also set the agency's per-booking deposit and balance dates of every booking the contract prices (strictest across
  contracts, `bk_booking_invoices`); staff edit them in the contract drawer (Suppliers > contract, "Deposit %", "Deposit
  due", "Balance due" / "Or on credit") or import them on the supplier pack's Terms sheet. AA-1362 (bk-086): these are
  the **only** supplier payment terms (the profile set was copied in and is read only); the supplier pack's Supplier
  sheet columns Payment basis / Deposit % / Payment due days fill the draft's terms when the Terms sheet sets none
  (`contract_terms.from_profile`; the basis must be an active administrator choice, `supplier_profile_option` kind
  `terms_basis`, else 422 `invalid_payment_terms`; an active basis the mapping does not know is not stored, a run note
  asks for the Terms sheet; Payment method / note are not stored, a run note says so; the template's Payment basis
  list is the active codes the mapping knows). The `terms_basis` / `terms_method` choices therefore only feed the
  supplier pack template and import now. The same fields give the supplier's own deposit and balance due days per booking
  (`app/ops/supplier_schedule.py`, see "Supplier bills and payouts").
- **Commercial rules** (AA-1355, root ADR 0024, bk-087; `app/terms/dmc.py`, `GET` / `PUT
  /booking/contracts/{id}/commercial-rules`, `supply.read` / `supply.write`): five nullable rules of the DMC contract
  over the AA defaults of Pricing > Policy (NULL = the default): `request_answer_hours` (default
  `supplier_request_answer_hours`; sets the due time of a request sent to the supplier), `auto_accept_full_confirm`
  (default `b2b_auto_accept_full_confirm`; false keeps a fully confirmed line for staff), `price_hold_hours` (no
  default: decision 12, "not stated" is a warning), `surcharge_notice_days` and `surcharge_free_cancel_pct` (defaults
  the agency surcharge values; stored, not enforced). Written on a draft like the terms (the writer becomes its maker,
  a second person publishes, then fixed); the upsert names only these five columns, so `PUT .../terms` and the supplier
  pack import never clear them. The answer carries each rule as set, as resolved (value, source contract / default /
  not_stated, the AA default) and the back-to-back warnings (decision 8, against the agency-side AA defaults:
  `price_hold_not_stated`, `price_hold_short` vs `b2b_hold_after_price_change_hours`, `answer_after_hold` vs
  `b2b_hold_hours`, `surcharge_notice_short`, `surcharge_free_cancel_above_agency`); never blocks. Staff: the contract
  drawer's "Commercial rules" fields, the "Commercial rules" row action of every contract, the publish dialog.
  The contract consulted for a supplier is its newest published contract in force on the day asked
  (`newest_contract` order). Never in `booking.b2b.v1` (DM-6.11).
- **Restrictions** (`app/supply/restrictions.py`, `booking.supply_restrictions`): per contract, component (`rt:` room
  type or `sv:` service) and inclusive date range, one `inventory_kind`: `allotment` (units per date, release days),
  `free_sale` (optional max travellers per booking), `on_request`, `stop_sale`. The first three are contract terms
  (`POST /booking/contracts/{id}/restrictions`, `PATCH` / `DELETE /booking/supply/restrictions/{id}`, draft only,
  `supply.write`), counted while the contract is published.
- **Stop-sale** (`POST /booking/contracts/{id}/stop-sales`, `stop_sale.write` = contracting + admin, sales 403): on a
  published contract, in effect at once (`pending`); a second person approves or rejects it later (`…/stop-sales/{id}/
  decision`, needs `stop_sale.approve` (AA-1150), never its maker: 403 `maker_checker`), its maker may withdraw it; an approved one ends only when a second
  person approves the end request (`…/end-request`, then `…/end`, which needs `stop_sale.approve`). Never deleted. The same T13 rule now applies to the
  stop-sale ranges of season calendars (`app/pricing/seasons.py`): a pending one already counts. A pending stop-sale
  whose dates are over leaves the review views (AA-1408, see "My work"); it is never approved by the system.
- **Engine** (`restrictions.evaluate`, one precedence for every caller): stop_sale > allotment (units left, not
  released) / free_sale (party within the limit) > on_request (also the default with no row). Allotment use = the
  component's requested or confirmed supplier bookings (one room per booking and night; a service's pax per day).
  `GET /booking/supply/availability?component_id=…&date_from=…&date_to=…&pax=…&units=…` shows the verdict per date.
  The B2B quote asks it for every night and component of every line (a `tp:` line for its plan's components): a
  stop-sale puts an available line `on_request` (`price_note.supply.stop_sale` names the dates). AA-1153 part 2
  (B8): an `rt:` room line is lifted to `available` by its DMC's allotment / free sale (hotel section below); a `tp:` /
  `sv:` line without a departure stays `on_request`. Reads: `app/supply/availability.py`.
- **Rates** (`app/supply/rates.py`): `pax_type` (adult / child / infant; child and infant per person only, with an
  optional age band). Every lookup asks one pax type (default adult), so a child rate never becomes an adult price; the
  cost sheet spans count adult rates only. **B7**: `net_amount` is the only price any calculation reads; a
  commissionable price keeps `published_amount` + `commission_pct` and the net is derived (70 at 20 % -> 56.00). The
  rate-sheet importer takes optional `Published` + `Commission %` columns (Net then empty or equal to the derived net)
  and, on service sheets, `Pax type`, `Age min`, `Age max`.
- **Child price B4** (`app/supply/child_price.py`, on an `sv:` per-person line of a B2B quote): the supplier's child
  rate, else the contract's child %, else the pricing policy `child_price_pct_by_service_type` (Pricing > Policy,
  approver group pricing; seeded 100 = adult price), else the adult price with an age note (`price_note.child`).
  Infants pay the infant rate when there is one, else nothing. A `tp:` line keeps the pricing rule's sell-side child %
  (AA-1075); rooms keep per-room prices (the hotel child policy is the hotel slice).

## Add-on offers: optional activities per place and day (AA-1151, bk-068; S285 advisories PR-29 B1, B3, B4, T7)

An add-on offer wraps one Booking service of an AA supplier (never an agency's own supplier) so travellers and agencies
can add it to a day of a tour without it entering the tour price (`app/supply/addons.py`, `app/routers/addons.py`;
implementation notes `docs/implementation-notes/AA-1151.md`).

- **Model** (`booking.addon_offers`, one per service; `booking.addon_offer_places`): the CIS places it is sold at
  (`catalog.v_destination` ids, checked like a supplier's place; `operates` | `pickup`), the T7 sale rules
  (`min_pax`, `cutoff_hours` before the earliest `start_times` of the day, ISO `operating_weekdays`) and two overrides
  of the contract terms (`child_pct` for B4, `cancellation_tiers`; `contract_terms.effective`). Inventory stays the rows
  of `booking.supply_restrictions` of the service (on request by default, `free_sale` up to N, `allotment`,
  `stop_sale`): one model for activities and hotels.
- **Who (B1)**: `addon.read` every role (no net shown), `addon.write` admin + contracting + content_creator (drafts,
  places, display order, reopen, retire), `addon.approve` admin + contracting (approve class) publishes a draft, never
  one of its writers (`writers` kept by trigger, `addon_offers_maker_checker_chk`, 403 `maker_checker`), except the
  business owner, flagged `owner_self_approved` (same rule as contracts). Publishing needs an active service and
  supplier, a place and an adult rate in force today or later under a published contract (409 `no_place` /
  `no_price` / ...). A published offer is fixed (409 `offer_published`, DB guard) except `sort_order` / `featured`;
  reopening makes it a draft again with the reopener as its only writer (a draft retired before any publish keeps its
  writers and adds the reopener: nobody approved its rules). Customer text and photos are written in CIS
  (`/admin/supply-content`, drafted from the `supply.service.v1` facts like any service).
- **Import** (`app/supply/activity_import.py`, `POST /booking/suppliers/{ref}/activity-sheets[?dry_run=true]`,
  `supply.write` + `addon.write`; template `GET /booking/activity-sheets/template`): a Contract sheet (the rate-sheet
  block) and one Activities row per activity (places by CIS id or exact name, rules, net adult / child, child %) ->
  per row an activity service, a draft offer and its rates in one draft contract; every problem by row and column,
  nothing written while one is left; a title the supplier already has at that place is refused.
- **Read model (B3)**: `booking.v_place_addons` (contract `supply.place_addons.v1`, SELECT to `tripplanner`): one row
  per published offer, place and day from today (UTC) for the policy value `addon_days_ahead` (seeded 365) on which it
  runs and has an adult rate in force under a published contract of its active supplier, without a stop-sale in
  effect; `inventory_kind` free_sale / allotment / on_request. No net, price or supplier. Staff preview:
  `GET /booking/add-ons/place-days`.
- **Agencies (AA-1152, contract `booking.b2b.v1` 1.11)**: `GET /booking/b2b/v1/add-ons` (scope `read`;
  `?destination_id=`, `?date=`, `?pax=` default 2, `?currency=`; `app/b2b/addon_list.py`, router
  `app/routers/b2b_addons.py`) lists the same view per offer (the asked day, else its first day) with its places
  (CIS name and country, fail soft) and, priced by the quote engine for `pax` adults on that day, the calling agency's
  `b2b_price_per_person` (its tier or contract discount off; a group or vehicle unit shared over the party) and AA's
  `rrp_per_person` (the sell price before the discount plus the B2B rule's RRP markup, up to the policy's rounding
  increment; VND like a quote line). An offer that cannot be priced today is listed with both null. At most 200
  offers (`truncated`). The CRM's "AA add-on" drawer and the agency's own "from" prices (B2 option C) read it; the
  chosen add-on is quoted with `POST /quotes` like any `sv:` line. Never a net, a margin or a supplier.
- **Quotes (T7, B4)**: an `sv:` line whose service has a published offer is 422 `invalid` on a day it does not run or
  past the cut-off; below `min_pax` it is priced and noted for staff, never refused (AA-1355, S308) (`app/supply/addon_rules.py`; local start times compared as UTC: the catalog has
  no place time zone yet). The B4 child order becomes supplier child rate > offer `child_pct` > contract child % >
  policy % > adult price (`price_note.child.basis` `offer_pct`).
- **Contracts ending (B3)**: the daily job `bk_contract_expiry_watch` (`app/supply/contract_expiry.py`, 01:00 UTC)
  announces once per contract and end date every published supplier contract ending within the policy value
  `contract_expiry_alert_days` (seeded 60): staff notification `contract.expiring`. `GET /booking/contracts/expiring`
  (`supply.read`; `?supplier=<UUID or code>` for one supplier) lists them live, every contract kind (the supplier's
  `categories`), with `announced` and `mailed`. Shown on Suppliers ("Contracts ending soon" panel and the KPI tile,
  both on the policy window; the old fixed 30-day KPI is no longer shown), on a supplier's Contracts tab (that
  supplier only) and on Supply > Add-ons; the dashboard My work tile `contracts_ending_soon` (`supply.write`) counts
  them and opens `/suppliers?contracts=ending`.
- **Contract expiry e-mail (AA-1177, Jira PR-31, bk-074)**: after announcing, the same job e-mails every announcement
  whose contract is still published and in the window and whose mail record is not done: one e-mail per contract and
  end date to each active `staff_users` row of the roles in `contract_expiry_mail_roles` (Pricing > Policy, section
  operations, pricing group; seeded `["admin", "contracting"]`; empty = no e-mail, the notification and lists stay)
  with an address, resolved at send time (deduplicated by address). The list holds built-in roles; a holder of a
  custom role (`booking.staff_role`, AA-1155) is mailed when that role is not archived, its `based_on` is in the list
  and it holds `supply.read` (the link's page). English then Vietnamese body: supplier, kind,
  contract, reference, end date, days left, link `STAFF_ADMIN_URL/suppliers/<code>?tab=contracts`; no personal data
  but the recipient's own address. The record is `data.mail` of the announcement row (`sent` / `refused` staff keys,
  never addresses; `done`; `at`; written after every message, S291, and never returned by the staff notifications
  API, which leaves `mail` out of `data`), so the announcement's `reminder_key` makes it once per end date: a second run sends
  nothing, a retry sends only to people not handled yet. An SES refusal that cannot change is recorded as `refused`;
  throttling / network failures leave the record open and the job raises at the end (retried); a sending pause fails
  the run. No `SES_FROM_ADDRESS`: skipped, nothing written (mailed once mail is configured). Nobody holding a mail
  role: `no_recipients`, nothing written (mailed once someone does). Someone given a role after a contract was mailed
  does not get that contract's e-mail. Job result `mail` = counts (`sent`, `refused`, `failed`, `contracts_done`).

## Hotel contracts through DMCs (AA-1153 part 1, bk-069; S285 advisories r2 hotels T8, T9, T10, T11, B7; Jira PR-30)

AA has no contract with a hotel: the chain is hotel -> DMC (AA's supplier) -> AA, so one hotel is sold to AA by several
DMCs, each under its own AA supplier contract. Part 2 (bk-072): allotment / free sale / release days on B2B room lines
(B8), the two-way rate sheet (export, Inventory sheet) and the policy row cap (implementation notes
`docs/implementation-notes/AA-1153.md`).

- **Property master** (`app/supply/hotel_master.py`): one `booking.hotels` row per real hotel; the DMCs that sell it
  are `booking.hotel_supplier_links` (the DMC's own code for it, unique per supplier; at most one **preferred** DMC;
  active / inactive, never deleted). `hotels.supplier_id` stays = the supplier that first listed it (backfilled and
  trigger-kept as a link); the hotel list's supplier filter finds every hotel a supplier is linked to. `POST
  /booking/hotels/{ref}/suppliers`, `PATCH …/suppliers/{supplier_id}` (code, preferred, status), `supply.write`.
- **Duplicates**: a create, or a change of the name / place / position, compares the cleaned name (accents,
  punctuation and words such as hotel / resort dropped; `difflib`) and the haversine distance with the hotels of the
  same place, country or nearby: 409 `hotel_duplicate` (similarity >= `hotel_match_block_pct` and closer than
  `hotel_match_block_m`, or the same place without a position) with the candidates, 409 `hotel_possible_duplicate`
  (similarity >= `hotel_match_warn_pct` at the same place or closer than `hotel_match_warn_m`) unless the body gives
  `not_duplicate_reason` (10..300 characters, audited). `GET /booking/hotels/duplicates` previews it. The four values
  are pricing policy parameters (Pricing > Policy, section hotels, approver group pricing; bk-069 seeds 85 / 300 /
  60 / 1000).
- **Room type aliases** (`booking.hotel_room_type_aliases`, `POST /booking/room-types/{id}/aliases`, `DELETE
  /booking/room-type-aliases/{id}`): the name a DMC (or any DMC) uses for an AA room type.
- **Facts confirmation** (T11): `facts_source` (`dmc_sheet` with the DMC, `hotel_website`, `site_visit`),
  `facts_confirmed_on` / `_by` (`POST /booking/hotels/{ref}/facts-confirmation`); due again after the policy
  `hotel_facts_reconfirm_days` (`facts_reconfirm_due` on the detail, the list filter `reconfirm=due`). `external_codes`
  (`{"<system>": "<code>"}`, a DMC code or a GIATA id later; no paid code). None of them is a `supply.hotel.v1` fact.
- **Rates**: a room rate is written (and counted) under a contract whose supplier has an **active link** to the hotel
  (the bk-069 guards `supplier_rate_guard` / `supply_restriction_guard`, `rates.create_rate`, `restrictions`). One rate
  choice for every caller (`rates.RATES_MANY_SQL`): per supplier the asked board first, then the supplier's newest
  published contract with a matching rate (`published_at`, then contract id: `supply.newest_contract`, the same order
  the allotment terms use, so a re-imported contract's new price applies on its dates and the older contract prices
  only the dates, boards or bands it alone covers; hotel child prices follow the room rate's contract), then as before
  (newest validity, pax band, lowest net); across suppliers the asked board, the preferred DMC, then the lowest net **in USD** (each
  net at the approved FX rate in force on the night, `booking.fx_rates`; a currency without one sorts last). Each found
  rate names its `supplier_id`. **One DMC per room**: every night and occupancy of one room type on one B2B line (and
  every night of a version item) is priced by the DMC of the first night; a unit another DMC was cheaper for is asked
  again pinned to it, and a unit that DMC cannot price refuses the line (never two DMCs' nets on one booking).
- **Board basis** (T9): a lookup asks a board or none (= the pricing policy's default board `hotel_default_board`,
  seeded BB, first; then a rate without a board, then any other board). The board comes from the quote line
  (`booking.b2b.v1` 1.10 `meal_plan`), else the tour night (`trip_plan_components.meal_plan`, set with the components),
  else the policy default (Pricing > Policy, section hotels; the quote reads it on its day, staff paths today); the cost
  sheet reads the tour night's board.
  A night on HB / FB / AI whose day also holds a dinner `meal` service (a tour component of that day, or another `sv:`
  meal line of the quote; AA-1369: the kind from the service's title, so a breakfast or lunch service never warns and
  a title naming no meal does) gets `price_note.board.warnings` `double_dinner` (a warning; the price is the rates').
  AA-1369 (contract 1.16): the agency sees it on the quote answer line (`QuoteLine.warnings`); staff on the case's
  Agency booking section ("Possible double dinner", from the staff-only `line_warnings` of
  `GET /booking/b2b-desk/bookings/{ref}/confirmation`) and on the B2B desk's On request row (`warnings` of
  `GET /booking/b2b-desk/on-request`, a "Possible double dinner" pill); the price is never changed by it.
- **Hotel child prices** (`booking.hotel_child_policies`, per contract and hotel: age band, sharing / extra bed,
  optional board, net per night; one row per contract, hotel, board, basis and band start): a room line charges them for
  the children its room mix does not hold (rooms given explicitly; the oldest children first by `child_ages`, an
  unknown age by the band reaching the oldest age; exact board first). Basis: `sharing` while the rooms' free places
  (`max_occupancy` less the occupancy) hold the child, `extra_bed` beyond them (the oldest first), the other basis
  only when the DMC gives none on it. None found = no extra, `price_note.child_room` says so (with `extra_bed`, the
  children counted on an extra bed; `app/b2b/hotel_children.py`).
- **The booking goes to the DMC of the price used**: a quote part stores its rate's supplier; Generate takes a version
  item's supplier from its first cost row's rate, else the B2B quote line's first rate, else the hotel's / service's.
  `supplier_bookings.hotel_confirmation_ref`: the hotel's own number the DMC passes on (confirm body or PATCH, while
  live; rooms only on confirm).
- **DMC rate sheets** (`app/supply/rate_sheet.py`, `rate_sheet_match.py`, `rate_checks.py`, `rate_review.py`): hotels
  matched by the DMC's code first, room types by name then alias; at most `rate_sheet_max_rows` rows (policy, part 2)
  over the rate, `Seasons`, `Hotel children` and `Inventory` sheets and again after the season expansion, 40 MB unpacked; optional `Seasons` (a season row with no dates becomes one rate per range,
  `booking.supplier_contract_seasons`) and `Hotel children` sheets; B7 `Published` + `Commission %` give the net. Checks:
  `season_overlap` (error: nothing imported), `season_gap`, `board_order` (HB below BB), `price_jump` (>=
  `rate_sheet_jump_warn_pct` against the supplier's previous contract) as warnings; the dry run shows them with the
  **diff** (added / changed / removed rates, and S291 `inventory`: added / changed / removed terms with `narrowed`, an
  allotment cut or released sooner, a term turned on request). The diff base is the contract the draft replaces: among
  the supplier's published contracts of the latest start on or before the draft's, the one with the draft's
  reference, then the one sharing most rate items, then the newest published; a draft made by an import keeps the
  base its import stored (`rate_sheet_imports.previous_contract_id`). An import writes `booking.rate_sheet_imports` (file hash and name, checks and
  diff at import time). `GET /booking/contracts/{id}/review` = the live checks and diff; publishing an imported draft
  with warnings needs `acknowledge_checks` (409 `checks_unacknowledged`).
- **Version items**: a room's default net is priced night by night (one cost row per run of nights at one rate; the
  first night's DMC for the whole stay).
- **Allotment on B2B room lines** (part 2, B8; `app/supply/availability.py`, `app/b2b/room_hold.py`): the terms of
  `booking.supply_restrictions` are per DMC: a quote's supply ask names the supplier of the rate that priced it and
  reads only that supplier's terms and stop-sales (the staff check `GET /booking/supply/availability` takes an optional
  `supplier_id`; without one every supplier's rows and use). An `rt:` line is `available` when every night has an
  allotment with rooms left and not released (`today <= night - release_days`) or a free-sale term the party fits,
  else `on_request` with `price_note.supply` (`inventory`: allotment / free_sale / mixed; or the dates per reason
  `allotment_full` / `released` / `over_max_pax` / `stop_sale`). Allotment use per room type, DMC and night = supplier
  bookings requested / confirmed (`quantity` rooms, min 1) + rooms of live B2B `rt:` lines held `available` (active
  and not expired, or confirmed and not cancelled; their own supplier booking is not counted twice) + the earlier
  lines of the same quote that were available as a whole (a line on request takes nothing, S291); the quote's own proposal-version hold is left out. The hold re-checks such a line under a
  transaction advisory lock per room type: still covered = held `available` (confirm confirms it at once, no desk
  line), else held `on_request`. An allotment term written without release days takes the pricing policy
  `allotment_release_days_default` (bk-072, seeded 7; stored on the row). With an allotment of 2 rooms and 7 release
  days, 2 rooms are available, the 3rd (in the line, the quote or after two were held) and any room inside the 7 days
  is on request. Staff UI: supplier › Rates › "Room and service inventory" (list; add / remove while draft).
- **Two-way rate sheet** (part 2, T10; `app/supply/rate_sheet_export.py`, `rate_sheet_inventory.py`,
  `rate_sheet_cells.py`): `GET /booking/contracts/{id}/rate-sheet` (`supply.read`) exports a contract in the import
  template (rates with the B7 Published + Commission %, Seasons, Hotel children, Inventory; a hotel by the DMC's own
  code when linked with one). Edited and imported back (`POST …/rate-sheets`, DRY RUN first) it is a new draft whose
  diff is against the supplier's published contract starting on or before it (a same-day contract counts since part
  2). Optional sheet `Inventory` (Hotel code, Room type, Service code, Kind, From, To, Units, Release days, Max pax,
  Notes) writes the allotment / free-sale / on-request terms with the draft (`restrictions.create_term`). The row cap
  of import and export is the pricing policy `rate_sheet_max_rows` (bk-072, seeded 2000; was the code constant
  `MAX_ROWS`); a bigger contract is refused at export (422 `rate_sheet_too_many_rows`) so an export always imports
  back. Staff UI: supplier › Rates › Excel. `GET /booking/supply/options?supplier_id=` also lists the room types of
  hotels the supplier is linked to as a DMC.

## Supplier pack (AA-1187 step 2; tech lead S295: two packs for the price setup maker)

One workbook per supplier instead of one template per table (`app/suppliers/pack_import.py`, `pack_sheet.py`,
`pack_template.py`, `pack_activation.py`; bk-077 lets a re-import replace the draft's import record). Staff UI: Suppliers › **Import supplier pack** (drawer:
download the blank pack, Check, Import, a results table), `supply.write`.

- **Routes**: `GET /booking/supplier-packs/template` (`supply.read`: Read me, Supplier, Hotels & room types, Services,
  Rates, Terms, and a Lists sheet of the live codes: active countries, payment basis / method choices of bk-067, the
  fixed vocabularies, AA-1382 the supplier currencies; no example data; AA-1382: a dropdown on every code column,
  `template_lists.PACK_PLAN`, and the Read me opens with "Advanced file. Pilot FIT: use the Package grid") and `POST /booking/supplier-packs[?dry_run=true]` (`supply.write`, the .xlsx as
  base64 JSON like a rate sheet; the staff BFF allows the 2 MB upload). Sheets: see the `pack_sheet` docstring.
  `Rates` is read by the rate sheet's own row reader (a row names Hotel code + Room type, or Service code) and
  `Terms` by its contract reader plus `contract_terms.parse` (Cancellation tiers `60:0, 30:25, 0:100`, deposit,
  balance or credit days, child %).
- **Check then Import**: both run the whole import inside a savepoint, each row in its own nested savepoint, through the
  services of the forms (`create_supplier` / `update_supplier`, `records.create_record` / `create_room_type`,
  `hotel_master.add_link` / `update_link` / `add_alias`, `create_contract` / `update_contract`, `put_terms`,
  `create_rate`) with their audit rows; a Check and any import with a problem roll back (422 `supplier_pack_invalid`,
  every problem by sheet, row and column). A Check that passes is the Import that runs; a Check may take numbers from
  the `SUP-` / `HTL-` / `SVC-` sequences (codes can skip), its answer shows no code for a new record. The rate review
  of rate sheets runs on the rates and an import writes `booking.rate_sheet_imports` (so the publisher's review and
  `acknowledge_checks` work the same); a re-import that replaces the draft replaces that record too (bk-077: file,
  rows, checks, diff, previous contract of the rates the draft now holds).
- **Pending supplier**: the pack may create a draft contract, hotels, services, room types and DMC links for a supplier
  still pending activation (`allow_pending` / `allow_inactive` options of those services, the pack only; the forms
  still need an active supplier). A pack record of a pending supplier is always `inactive`. **Activating the supplier**
  (pending -> active, the second person, unchanged rule) also activates the inactive hotels and services it first
  listed (only the pack can create them while it is pending), each audited "with the supplier"; the activation
  drawer shows the counts (`actions.activate.with_records`). Their creators count as makers of the activation
  (`pack_activation.makers`: a pack imported into someone else's pending supplier with no change to its fields leaves
  the bk-064 `writers` as they were), so the importer never activates it (403 `maker_checker`, left out of
  `approvable=me`), except the business owner, flagged. Publishing the contract stays the second person's step. So
  the second person approves two things: the supplier and the contract.
- **Re-import (idempotent)**: supplier by `Supplier code`, else name + country; pending = the file's values replace its
  data, active = never changed (notes list the differences), inactive = refused. Hotel by `AA hotel code`, else the
  supplier's Hotel code on its DMC link, else created (hotel-master duplicate check; `Not a duplicate because` for a
  near one); an existing hotel's facts are never changed, its link takes the file's code and preferred flag (a
  pending supplier never becomes the preferred DMC of a hotel the run did not create: that would clear a live DMC's
  flag before any approval; a note says so). A rate may price an inactive room type or service, like the rate form
  (a draft prices nothing; for an active supplier a note counts them), so the same file twice gives the same answer.
  Room type
  by name or alias, else added; `Supplier room name` becomes the supplier's alias once. Service by `SVC-` code, else
  type + title + place, else created (a different unit is refused). Contract by title + valid from: a draft is
  replaced (rates deleted and re-created, terms and fields from the file), a published or expired one is refused.
- **Upload safety**: the rate sheet's size limits (2 MB, 40 MB unpacked, `rate_sheet_max_rows` over all sheets: 422
  `supplier_pack_too_many_rows`), read-only values-only openpyxl (no formula runs, no macro); each sheet is read inside
  fixed bounds whatever dimension the file claims (twice its known columns; twice `rate_sheet_max_rows` rows, blank
  rows included, else the same 422), so one far-away cell cannot make the reader pad billions of cells; every text cell drops
  control and invisible characters, a text starting with `=` is refused; any label or header about bank details
  (IBAN, SWIFT, account number, ...) is refused (bank details only on the supplier's Bank tab, AA-1158).
- **Example rows, every importer** (`rate_sheet_cells.skip_row`): an empty row, or a row whose first filled cell starts
  with the upper-case word `EXAMPLE`, is skipped by the rate sheet (and its Seasons / Hotel children /
  Inventory sheets), the activity catalogue, the price setup workbook and the supplier pack (which lists them).
  `SYNTHETIC` is not a marker: the Dev E2E maker's real rows start with it.
- E2E sessions: the pack route is not on the E2E write allow-list (403 `e2e_read_only`); the live import is a
  person's step.

## Supplier bills and payouts (AA-682 S4, bk-030; S252 design §3.4, §4, §5, critic B4, B6)

- A **supplier bill** (`booking.supplier_bills`, `BIL-000123`) is what a supplier asks AA to pay: its own bill number
  (unique per supplier among bills not cancelled), currency, amount, issue / due date, optionally one trip case (a
  statement bill spans several), the supplier's document (`POST /booking/ops-files` kind `supplier_bill`, entity the
  bill, while received; never on a bill that touches a B2B case, DM-6.8), and **lines**
  (`supplier_bill_items`, one per CONFIRMED supplier booking of that supplier, and of the bill's case when it has one).
- Life: `received` (working draft: facts, lines and document change freely) → `approved` by **another person** than
  the creator and than `facts_edited_by` (the last person who changed the money facts or the lines; set by the guard,
  checked on every line insert, CHECK + guard at approval) (≥ 1 line, lines = amount; checked at once by `supplier_bills_guard`, no deferred trigger) → `paid`, **derived by the
  database** from the live payouts (`supplier_bill_settle`, locks the bill first); `received` / `approved` →
  `cancelled` (reason, final; an approved bill only with no live payout: 409 `bill_has_payouts`). No case status moves.
- A **payout** (`booking.supplier_payouts`, `SPO-000123`) records money AA sent against an approved bill: amount in the
  bill currency, never above the balance (409 `payout_exceeds_balance`), method, `paid_on`, bank reference (no card
  numbers), note, bank slip (`payout_evidence`, replaced but never removed while the payout is live). It counts at once
  (no verify step); the recorder is never the bill's creator nor its `facts_edited_by`; a mistake is voided (reason, final) and the bill steps
  back to `approved`. `Idempotency-Key` on `POST /booking/supplier-bills` (unique) and `…/payouts` (unique per bill).
- **Cost vs billed** (`GET /booking/trip-cases/{ref}/supplier-costs`): per supplier booking the expected net next to
  the bill lines (bills not cancelled) and the variance once the booking is billed (no FX conversion; another currency
  is flagged; per currency the sum of the line variances, so unbilled nets stay out of it). The panel links to the
  bills of the case (`/billing?tab=supplier-bills&case=TC-…`) and enters a bill for it (`bill.write`).
- **Kind, schedule and payout gate** (AA-1362, bk-086; Jira PR-33 steps 6 and 8): a bill names its `bill_kind`
  (`deposit` / `balance` / `full`, default and every older bill `full`; a fact of the received bill like its amount).
  The supplier's schedule comes from its contract terms (`app/ops/supplier_schedule.py`): the contracts of that
  supplier whose rates priced the agency booking's quote, else its published contract in force on the first service
  day; deposit due = the earliest supplier confirmation + `deposit_due_days`, balance due = the first service day -
  `balance_due_days_before` (or the last check-out + `credit_days_after`); the strictest value per field. `GET
  /booking/supplier-bills/schedule?supplier_id=&case=|bookings=` and the bill detail (`schedule`) show it (amounts
  with `pricing.read`, contract titles with `supply.read`); a bill entered without `due_date` takes the contract's day
  for its kind (422 `due_date_required` when none). **Payout gate** (`app/ops/payout_gate.py`): a payout of a deposit
  bill waits for the agency's deposit, of a balance or full bill for the agency's whole payment: the agency's own
  settlement invoice line of the booking (`agency_invoice_line.source_hold_id` + role, bk-084 per-booking invoices or
  an older monthly line) in status `paid` (approved payments; a payment waiting for its checker or a part payment does
  not count). A **cancelled** agency booking (`b2b_cancellations`) is settled by its cancellation fee whatever the
  bill's kind: no live line of it above 0 unpaid, and its monthly `cancellation_fee` line exists or the paid lines
  cover the fee (cancellation fee + partial cancellation fees). Refused with 409 `agency_deposit_unpaid` /
  `agency_balance_unpaid` / `agency_cancellation_fee_unpaid` (every unpaid booking cancelled) (message naming the cases and invoices,
  `payout_gate` in the body); the bill detail carries `payout_gate` (`open` / `blocked` / `released` /
  `not_applicable`: a bill with no line on an agency booking, such as a departure's shared costs, is never held) and
  turns `pay` off with `pay_blocker`. **Early payout** (`app/ops/early_payout.py`, `payout.write`): the business owner
  may pay a DMC early on purpose: one admin asks with a reason (`POST …/{bill}/early-payout`, only while the gate
  blocks), another approves (`…/early-payout/approve`; the requester gets 403 `maker_checker`, except the business
  owner under `owner_self_approval_allowed`, flagged `early_payout_owner_self`), or it is withdrawn before
  (`…/early-payout/withdraw`); fixed once approved (bk-086 CHECKs and trigger); from the ask on the bill's kind,
  amount, currency and lines are fixed (409 `early_payout_asked` on an edit, bk-086 triggers on the bill and its
  lines): withdraw a pending request to correct the bill, an approved one stays; each step audited, the ask notifies
  staff (`supplier_bill.early_payout_requested`); the payout it lets through is flagged `early_payout` in its audit row.
  No new policy value: the rule has no threshold (paid or not), the override is the reviewed escape hatch.
- Notifications `supplier_bill.due` / `supplier_bill.approved` / `supplier_bill.early_payout_requested` open the bill
  drawer (`/billing?tab=supplier-bills&bill=BIL-…`).
- `bk_ops_reminders` writes `supplier_bill.due` (to approve / to pay, due within `supplier_bill_due_soon_days`, then
  once more when overdue) to the shared staff queue. Staff UI: `/billing?tab=supplier-bills`, the supplier Bills tab,
  the bill drawer and payout modal, the case Suppliers tab's cost vs billed panel.

## Finance: FX-normalised costs, departure shared costs, purchase orders, profit (AA-1074, bk-045)

S275 study items bk-05 / bk-06 / bk-07 / bk-08 / bk-10 (root `docs/research/2026-11-10-odoo-tour-travel-plugin-comparison.md`;
our own code). Staff page `/finance` "Costs & profit" (tabs by permission), the case Suppliers tab's cost panel.

- **FX** (`app/pricing/fx.py`, SQL twin `booking.fx_plain_rate`): every native amount converted to USD at the plain
  APPROVED rate in force (no buffer; USD 1), **per line, half up to the cent**; totals are sums of cents. Snapshots:
  a supplier booking takes the rate of its net currency when **confirmed** (cleared by a re-request), a supplier bill
  when **approved** (set once). No approved rate: the snapshot stays empty and the views flag `fx_missing`.
  `fx_difference_usd` = the billed native amount at the bill's rate minus at the booking's rate.
- **Departure shared costs** (`app/finance/departure_costs.py`, `booking.departure_costs`): a coach / guide / group
  entrance of the whole departure; `rate` = the supplier rate band for the departure's **sold seats** (confirmed holds,
  line not declined / cancelled), basis = the rate unit (group / vehicle / day / person; person x seats), or `manual`.
  `bk_departure_cost_recompute` re-prices the unfrozen rate costs when the sold seats or a rate move (worker hook, a
  watermark like `bk_price_recompute`; it carries each departure's newest hold change, so seats that go back to an
  earlier count still re-price). *Order* makes one **departure-level supplier booking** (`departure_id`, no trip
  case; it moves no case status); the cost **freezes** when that booking is requested. Split to cases by seats
  (`v_departure_cost_share`, the remainder stays with the departure). A bill can name a departure (`departure_id`).
- **Purchase orders** (`app/finance/supplier_orders.py`, `PO-000123`): *Create orders* puts the pending bookings of
  the named B2B cases / departures on one draft per supplier + currency + service month; *Send* fixes the snapshot,
  total and the supplier's `contact_email`, then `bk_supplier_order_send` e-mails it (outside prod to
  `STAFF_NOTIFY_EMAIL`, `redirected`) and requests its pending lines (cases advance as for a hand request); a refused
  e-mail puts it back to draft with `send_error`. Confirmed / partly confirmed come from the lines' answers. The order
  names services, dates, pax, nets and AA references only (DM-6.8). Printable: `GET /supplier-orders/{ref}/document`.
- **Planned vs actual** (`v_cost_variance`): per booking, planned (net at the snapshot) against billed (approved / paid
  bill lines), variance only once billed. `GET /departures/{id}/costs`: shared costs, the sold cases with their share,
  the departure's bills, profit (revenue, profit and margin there and in `GET /finance/departures` are `null` without
  `profit.read`: sales and contracting see the costs only). The case cost panel adds USD per line, totals and the departure share;
  with the USD summary it keeps a per-currency line only for currencies other than USD. Every finance departure read
  (`GET /finance/departures`, `GET /departures/{id}/costs`, `GET /finance/profit/departures`) carries `tour_title`
  (`catalog.v_tour` by `source_id`, one read per page, the B2B desk lookup; `null` when the catalog has none or
  cannot be read); the UI shows it, else `Tour <key prefix>`, never the raw key.
- **Profit** (`v_case_profit`, `v_departure_profit`, `v_agency_profit_month`; `GET /finance/profit/cases | departures |
  agencies`, permission **`profit.read`** = admin, finance; proposed default): revenue = the confirmed quote total (or
  the cancellation fee), costs = billed, else planned, else the quote while nothing is booked; margin = profit /
  revenue. Never in `booking.b2b.v1`. AA-1318: the case totals add `costed` / `uncosted` (a case is costed when it is
  cancelled or its cost is above zero) and `margin_costed_only` (the margin of the costed cases alone); the Costs &
  profit Margin tile and the Today profit tile say "N with no cost yet" with that margin.
- Permissions: costs read `bill.read`, orders read `ops.read`, writes `ops.write`; both also need `pricing.read`.

## Supplier requests before the agency quotes (AA-1357, bk-081; Jira PR-33 pipeline steps 1 to 3)

- **When**: the CRM sends an AA line request as `POST /booking/b2b/v1/quotes` with `request_suppliers: true`
  (contract 1.15); every other quote (builder previews, re-holds, add-ons, the staff desk) leaves it off and asks
  nobody. The quote is priced and stored as before (`quotes.py` untouched); then `app.b2b.supplier_requests` asks the
  suppliers of its on-request lines in one transaction, before any hold exists. Missing timings refuse the quote first
  (503 `unavailable`).
- **What is asked**: lines answered `on_request` and not on a fixed departure. A tour line asks its stored parts
  (`b2b_quote_line_parts`); a hotel room or service line asks itself (supplier = the hotel's or the service's). A line
  `available` (allotment, free sale) or `sold_out` asks nobody. A tour priced by hand from a price version (no parts)
  asks its operating DMC (`trip_plans.supplier_id`) for the whole tour (AA-1383, bk-085: one item with `trip_plan_id`,
  the party split and room set-up, in the same request as that DMC's other items); such a tour with no DMC asks nobody
  and tells the staff once per quote line (`supplier_request.no_supplier`, on the trip plan). Consecutive nights of one
  room on one line merge into one stay; one request per supplier (`booking.supplier_requests`, `SR-000123`), items in
  `supplier_request_items`.
- **No traveller identity to a supplier** (AA-1383, D4a = A): Booking holds traveller counts only (DM-6.8); an item
  carries group size, party split, room set-up, dates and what is asked (`supplier_request_plan.SUPPLIER_FIELDS`), the
  e-mail the code, due time and item lines (`supplier_request_mail.mail_view`), the job payload the request id and
  reminder number. The agency's own references (proposal ref, line ref: free text) never reach the supplier. Guard
  tests: `test_aa1383_supplier_requests.py` (unit and integration).
- **Timings** (Pricing > Policy, section operations, pricing group, maker-checker): `supplier_request_answer_hours`
  (copied onto the request: its due time; AA-1355, root ADR 0024: the AA default of the DMC rule
  `request_answer_hours`, so the supplier's contract in force on the first service day asked may set its own; the
  resolved DMC rules are stored on the request as `terms_basis`, fixed, staff only), `supplier_request_first_reminder_hours`,
  `supplier_request_second_reminder_hours` (bk-085), `supplier_request_reminder_every_hours`,
  `supplier_request_max_reminders` (24 / 12 / 20 / 8 / 6 seeded). **Cadence** (AA-1383, D4a option C): reminder 1 at
  the first value, reminder 2 at the second, later ones every N hours, never at or after the due time; then the overdue
  alert is the last automatic step (staff may still "remind now"). Seeded: reminders at 12 h and 20 h, overdue at 24 h. The desk's list
  carries the ops time zone (`time_zone`, setting `b2b_ops_timezone`): the Due column shows each due time in that zone
  with its label ("5 Dec 2026, 14:00 GMT+7", like the CRM), whatever the browser's zone (S303).
- **E-mail and reminders** (`app.b2b.supplier_request_mail`): `bk_supplier_request_mail` e-mails the supplier's
  `reservations` contact (else `contact_email`); outside prod it goes to `STAFF_NOTIFY_EMAIL` with a test note, like
  purchase orders. No address or a refused message: `mail_status` `no_email` / `failed` and one staff notification
  (phone the supplier). `bk_supplier_request_tick` (hook `TickSchedule`, only while something is due) sends each
  reminder (staff notification `supplier_request.reminder` + a reminder e-mail job) and the overdue notice
  (`supplier_request.overdue`) once at the due time.
- **Requote**: a request is keyed by (agency, proposal ref, supplier, fingerprint of what it asks, never the price): a
  new quote that asks a supplier the same reuses its live request; a live request the new quote no longer asks is
  cancelled `superseded` (staff told when it was already confirmed).
- **The hold ends, its requests end** (AA-1383, bk-088, `app/b2b/supplier_request_hold_end.py`; the B2B pipeline
  rehearsal of 06/12/2026 found a released hold's requests still reminding the DMC): when the agency releases a hold
  (`hold_released`), the hold runs out (`hold_expired`, the expiry job or a release past expiry) or the agency cancels
  the booking (`booking_cancelled`), its live requests (open or confirmed) are cancelled with that reason, in the same
  transaction: those of the hold's agency request with an item on the hold's quote (or a provisional quote its final
  quote replaced) and none on a quote another live hold of the same request holds or on a quote priced after the hold
  was placed (a re-check: the CRM quotes the client's new choice, reusing the requests, before it releases the old
  hold). One audit row `supplier_request.withdrawn` (`after.reason`, `after.hold_id`), the `line.supplier_status`
  event, no more reminders. The DMC gets a "withdrawn" e-mail (`bk_supplier_request_mail`, payload `notice =
  'withdrawn'`, never touching `mail_status`; a refused one tells the staff once) only when the request e-mail reached
  it (`mail_status = 'sent'`); a request it had confirmed also tells the staff (`supplier_request.hold_ended`).
- **Answers** (B2B desk → "Supplier requests", `b2b_desk.write`, or the DMC's link below): confirmed (supplier
  reference), confirmed at a new net (reference, amount, currency), declined (`sold_out`, `supplier_unavailable`,
  `other`); withdraw an open or
  confirmed request; remind now. Each answer writes `line.supplier_status` to `booking.outbox` for the lines of the
  newest quote carrying the request, naming that quote (`quote_id`), so the CRM skips an answer about a quote its line
  no longer holds (a requote superseded the request) (agency feed, contract 1.15).
- **The DMC's answer link** (AA-1411, bk-096; tech lead S311 "light and friendly": no sign-in, no OTP, no terms;
  `app/b2b/supplier_request_links.py`, `app/routers/supplier_links.py`, page `frontend/app/supplier-answer/[token]/`):
  the request e-mail and every reminder carry a link of their own (`https://<staff admin>/supplier-answer/<token>`,
  32 random bytes; only the SHA-256 is stored in `booking.supplier_request_links`, one row per request and e-mail) to a
  public page of the staff admin web (`proxy.ts` PUBLIC_PATHS) that shows the e-mail's item lines, the due time and
  the nets AA expects, in the DMC's language when its country says so (Vietnamese for VN, else English; EN / VI
  switch), and three answers: Confirm, Can't do it (reason), Confirm with a new price (amount, currency, and the hours
  the DMC holds it when its contract states no price hold: `supplier_requests.answer_price_hold_hours`, counted from
  the answer like a contract hold, `app.terms.price_hold` source `dmc_answer`), each with an optional note
  (`answer_note`). The page server calls the public routes `GET /booking/supplier-link/v1` and `POST …/answer` with
  the token in the `X-Supplier-Link` header (never in an API path). An answer is `answer_locked` of the desk with
  actor `supplier:link` (`answered_by`, audit actor type `system`): same agency feed, final quote, hold rules,
  auto-accept and decline alternatives; staff get one `supplier_request.link_answer` notification. Each answer
  carries the version (time of the answer) the page showed: a replayed or second-tab submit writes nothing ("stale").
  A link works until its `expires_at` and only while the request takes an answer (open, or answered with no
  confirmed booking holding it); otherwise the page says so kindly (`locked` / `closed` / `expired` / `unknown`).
  Pricing > Policy, section operations, admin group: `supplier_request_link_answers` (true; off = no link in the
  e-mail, every page says to reply), `supplier_request_link_valid_days` (14) and `supplier_request_link_per_minute`
  (20 a minute per API task, counted before any database read: a link found this minute has its own allowance, every
  other token (new, unknown, malformed) counts in one shared allowance, so a flood of made-up tokens costs at most that
  many lookups and never fills the window map; over it the page says "try again in a minute"). A new price through the
  link is above 0 (a 0 price is a decline). A yes with no reference typed stores the request code as the reference
  (the DB wants one); every reader (`FIND_SQL`, `app.ops.request_answers`) drops a ref equal to the code, so it is
  never shown or prefilled (AA-1403) as the DMC's own.
- **The latest answer wins** (AA-1411, bk-096 replaced `supplier_requests_guard`): an answered request (confirmed,
  confirmed at a new net, declined) may be answered again, by the desk ("Change answer" in the row menu) or the link,
  with a later `answered_at`, until a confirmed booking holds a quote of it (409 `supplier_answer_locked`); a new net a
  final quote already carries never goes back to "as asked" (409 `new_net_passed_on`: give the price again or
  decline). A cancelled request's answer stays fixed, and so does a declined one whose case moved on (409
  `supplier_request_moved_on`, the link page reads `closed`): staff offered alternatives (AA-1365), the agency quoted
  the proposal again (a newer quote that does not carry it) or every hold on its quotes ended; a newer live request
  asking the same thing (`supplier_requests_live_uq`) is the same 409, never a 500. Every answer is one audit row whose `before` is the answer it
  replaced, so the history keeps both; the desk shows "Answered by the DMC via link · <time>" and the note. The price
  preview stays for open requests only.
- **A new net makes the final quote** (AA-1359, section below): `confirmed_new_net` stores the supplier's total net for
  the request's items; once every supplier of a held quote said yes, Booking prices it again from the confirmed nets
  (same margin). The confirm gate (AA-1358) lets a `price_changed` line pass; the final quote decides the price.
- **Remind now** past `supplier_request_max_reminders` is 409 `reminder_limit` (AA-1358; it used to answer "goes out
  within a minute" and send nothing).
- **Desk UX, phase 1** (approval-UX advisory, tech lead 05/12/2026; `docs/implementation-notes/AA-1355-desk-ux.md`):
  each list row says what is asked (first item, more items, first date, room nights, party size, supplier price as
  priced: `supplier_request_desk`), with `counts` per state filter; `GET …/{ref}/preview` (`new_net_amount`,
  `new_net_currency`; a read, `b2b_desk.read`) is the price the agency would see if the answer were saved, from
  `final_quote.price_quote` (the same function `settle_hold` stores from: no second rule); `POST …/remind` (`refs`,
  `b2b_desk.write`) reminds several at once, each through `remind_now` in its own transaction, a result per request
  (`reminded` / `skipped` + `closed`, `reminder_limit`, `not_found`, `unavailable`). **Test data**: every desk list and
  count (supplier requests, waiting for suppliers, on request, agency bookings, the summary, My work's on-request
  tile) leaves out synthetic agencies (`catalog.v_tenant_account_v1.is_synthetic`, feature-detected: nothing hidden
  without it) and superseded requests unless `include_test=true` ("Show test data" on the page). The Supplier requests
  list takes `q` (AA-1362: the tab's search box, URL `q`): request code, proposal ref, supplier or agency name,
  contains, case-insensitive, wildcards literal; the state chip counts stay unfiltered. `GET
  /b2b-desk/summary` adds `supplier_requests` (per filter), `supplier_gate.waiting` and
  `agency_bookings.awaiting_approval`, each read with its list's own condition (tile = tab badge = list length).
- **Per-line state** (view `v_supplier_request_lines`; quote answer `QuoteLine.supplier_request`): `waiting` (+ due
  time), `confirmed`, `price_changed`, `declined`, `not_requested`; the confirm gate of AA-1358 reads the same view. No
  agency personal data in the new tables (partner id only).

## AA confirms only once the suppliers confirmed (AA-1358; Jira PR-33 pipeline step 3 to 4)

Decisions in `docs/implementation-notes/AA-1358.md`. No migration.

- **Basis of each held line** (`app.b2b.confirm_gate`): `contract` (held `available`: an allotment or free-sale term
  of the pricing DMC, or a fixed departure that auto-confirms; no supplier is asked, AA-1357), `supplier` (on request,
  no departure, something Booking can ask: the same planner as AA-1357, `supplier_requests.quote_items`), `departure`
  (on request on an AA fixed departure: AA runs it) or `unaskable` (on request with nothing to ask: a hand-priced
  tour whose plan names no operating DMC, a hotel / service without a supplier; since AA-1383 a hand-priced tour with
  a DMC is a `supplier` line, asked of that DMC). Askable is judged on the component, never on the
  quote's answer: a room the quote answered `available` that the hold held `on_request` (its allotment or free sale
  no longer covered it at the hold, `app.b2b.room_hold`) is a `supplier` line `not_requested` (blocking) until staff
  ask its supplier from the hold (`quote_items` / `open_for_quote` take the hold's on-request lines, `held`).
- **Gate**: `POST /booking/b2b/v1/holds/{id}/confirm` and the staff desk booking refuse while a `supplier` line is not
  `confirmed` / `price_changed` on the hold's quote (`v_supplier_request_lines`): 409 `supplier_not_confirmed`,
  `lines: [{line_ref, supplier_state, due_at}]` (codes, an id, a time; never a supplier name), contract 1.17. A quote
  that never asked (no request row) reads `not_requested`. Nothing is written except one audit row
  `b2b_hold.confirm_refused`, in its own transaction after the rollback.
- **A passing confirm** makes `confirmed` the contract lines only (named one by one; the blanket flip of every
  `available` line is gone); every on-request line goes to the on-request desk as before, where accepting a supplier
  line is allowed now that its suppliers said yes (or its supplier booking answers it, AA-682 D13). Confirming
  supplier lines at the confirm itself waited for the slice that retires "Generate" after the confirm (a later
  supplier booking decline would meet an answered line). **Auto-accept** (desk UX, tech lead decision 2 of
  05/12/2026, `app.b2b.auto_accept`): a `supplier` line whose every supplier confirmed (as asked or at a new net) is
  accepted by the system, at the agency's confirm (before the desk is told) and at the supplier answer that completes
  it on a confirmed booking (`ActionOut.auto_accepted`); audit `b2b_line.accepted`, actor type `system`, with
  `after.auto_rule = supplier_full_confirm` (AA-1405, listed under Decided by rules), the line keeps
  `answered_at` with no `answered_by` (`OnRequestLine.auto_accepted`). A partial confirmation, a departure line, an
  unaskable line, an overridden line and a line with a live supplier booking stay manual; so does a line one of whose
  live supplier requests was sent under `auto_accept_full_confirm = false` (AA-1355, root ADR 0024 decision 7e: the
  DMC contract's rule, else the AA default `b2b_auto_accept_full_confirm`, read from the request's `terms_basis`; a
  request sent before bk-087 keeps the old behaviour). Its supplier booking may
  still decline an auto-accepted line (`line.confirmed` then `line.declined` to the agency), and staff may cancel a
  pending / requested supplier booking of it (the line stays confirmed); a line a staff member answered stays
  answered once.
- **On-request desk accept** needs the supplier's yes (a `supplier` line confirmed / `price_changed`) or a line on an AA
  departure; otherwise 409 `supplier_not_confirmed` (`supplier_state`, `nothing_to_ask` for an unaskable line). A line
  with a live supplier booking still answers from the case's Suppliers tab, and that path is not gated (the supplier
  booking's confirmation, with the supplier's own reference, is the supplier's yes; also after an override or a
  request that was later declined, withdrawn or superseded).
- **Administrator override** (`supplier_gate.approve`, approve class, never a custom role): accept a desk line, or book
  a staff desk booking (entry or price approval), before the suppliers confirmed, with a reason of 20 to 500
  characters (kept in the audit row `b2b_hold.supplier_gate_overridden` / `b2b_line.accepted`). An overridden line
  stays `on_request` on the desk; its supplier requests carry on. The agency API has no override.
- **Staff desk booking** (`app.b2b.desk_bookings`): "Ask suppliers first" (`POST /booking/b2b-desk/entries/ask-suppliers`,
  `b2b_desk.book`) quotes the agency reference and asks its suppliers (no hold); the entry with the same agency
  reference links its quote to those requests (`gate_desk.link_entry`), so it books once they confirmed.
- **Holds waiting for suppliers** (`GET /booking/b2b-desk/supplier-gate`, `b2b_desk.read`; B2B desk → "Waiting for
  suppliers"): live holds with a supplier line, each line's basis, state and the requests behind it (codes and
  supplier names, staff only); `POST /supplier-gate/{hold_id}/ask` (`b2b_desk.write`) asks the suppliers of a hold
  whose quote never asked, including the hold's own on-request lines the quote answered available. Labels: each line
  carries `title` (`holds.line_titles`: the CIS tour title, "hotel · room type" or the service title, as the trip case
  shows it), `service_date`, `nights` (rooms, services) or `days` (a tour); each hold `title` (its first tour line's,
  else its first line's), `start_date` and `end_date` (`plan_span.trip_end`). The tab leads with these; `line_ref` and
  `proposal_ref` (the agency's CRM keys) show only as a short reference ("crm-line · 72ed25fd", full key in the
  tooltip). The waiting count is a plural message ("1 line waits / 2 lines wait for suppliers", Vietnamese too). A hold
  whose suppliers all said yes shows "Waiting for the agency" with the hold's end (desk UX: the agency confirms in its
  CRM; the old "Ready for AA to confirm" pill named the wrong party).
- **Not done here**: `cancel_reason = 'quote_expired'` still has
  no producer (an open request of a quote nobody held outlives it until staff withdraw it or a requote supersedes it;
  a held one ends with its hold, AA-1383); a confirm the
  gate refused is not re-sent by Booking (the CRM decides).

## The final quote from the suppliers' confirmed nets (AA-1359, bk-083; Jira PR-33 rule R3, step 3 to 4)

Decisions in `docs/implementation-notes/AA-1359.md`; code `app/b2b/final_quote.py`; contract `booking.b2b.v1` 1.18.

- **Provisional, then final**: a quote is provisional (AA's stored contract rates). When every supplier line of a
  held quote has confirmed and one confirmed at a new net, Booking makes the **final quote**: a new `b2b_quotes` row
  (lines, parts with the request's nets scaled, the request items copied), its own `price_hash`
  (`booking.b2b.v1/final/1`: the provisional hash, each final line price, the total), and a
  `booking.b2b_final_quotes` row (hold, provisional and final quote, both totals, direction lower / higher /
  unchanged, status `applied`; append-only).
- **Same margin**: each line keeps its own price-to-net ratio (`price x new net / old net`, rounded up like a quote
  line; the quote's FX lock, margin, discount and child share stay). A request's net change (its new total - its
  items' priced nets, in USD at the rates in force on the quote's `priced_on`, else today's) is shared over its lines
  by priced net. No FX rate for the new net's currency refuses the staff answer (503 `final_quote_unavailable`).
- **A tour priced by hand with no supplier cost on file never re-prices** (AA-1383): its request item has no net, so
  its DMC's net is the tour's first one, already inside the hand sell price (not a change). A request holding such an
  item is left out of the final quote whole (`final_quote.repriceable`; its one new net cannot be split from the DMC's
  other items); the net stays on the request (`new_net_amount`) for supplier billing. A hand price with a net reprices
  like any line (same margin).
- **Every final price applies at once, lower or higher** (business owner meeting 04/12/2026, decision D4b = C: apply
  the DMC's change at once and report it to the agency, up or down; no acceptance step): the hold is re-pointed at the
  final quote (`b2b_holds.quote_id`), so its answer, the confirm, the trip case total and costs, the cancellation fee
  and the vouchers follow it. After a fall (or no change) a confirm presenting the provisional hash still books, at the
  final quote (`final_quote.replaced_hashes`); **after a rise it is 409 `final_quote_changed`** with the final quote
  and its `price_hash` in the body (AA-1355, root ADR 0024 decision 7d, contract 1.20: a rise is never confirmed
  unseen; `final_quote.stale_rise` compares the final total with the total of the quote the hash names); any other
  stale hash is 409 `price_changed`. A replay of `POST /holds` naming the provisional quote answers the same hold.
- **The hold is kept at the new price** (AA-1355, bk-089, root ADR 0024 decisions 5, 7c and 12;
  `app/terms/price_hold.py`, notes `docs/implementation-notes/AA-1355-hold-kept-409.md`): every final quote moves the
  hold's `expires_at` to at least `b2b_hold_after_price_change_hours` (Pricing > Policy, seeded 48, editable) from now
  (a later expiry the agency already had stays), never later than the earliest lapse of the DMC price holds behind the
  price: each new-net request's `price_hold_hours` (frozen on its `terms_basis`) **counted from that DMC's answer**
  (`supplier_requests.answered_at`), over every new-net request the hold's quote carries (an earlier final quote's
  too; a hand-priced tour's first net left out). It may shorten the hold: AA carries no gap. A DMC that stated none
  adds no limit, is counted in the basis (`dmc_not_stated`) and is flagged to staff. A hold's growth never passes the
  first departure start. The extension fields stay untouched; once a final quote passed a price on, an agency
  extension never passes the DMC lapse that final quote was kept on (`terms_basis.dmc.until`; 409 `extend_limit` when
  the hold already runs until it). Before that (the provisional price, some suppliers still pending) no DMC hold caps
  an extension: the agency has seen no new price (ADR 0024 caps only the hold after a price change). Decision 12 wins
  over 7c's "never shorter" (ADR 0024 Note S307). Releasing the hold stays free. The final quote row stores
  `hold_kept_until` and `terms_basis` (the agency value and source, the binding DMC hold with its contract, request,
  answer time and lapse, `dmc_not_stated`, `limited_by` = agency / hold / dmc / departure). No policy value in force
  is 503 `unavailable` on the staff answer, like a missing FX rate.
- **A DMC price hold that lapsed is not passed on** (ADR 0024 decision 12): no final quote is made, and the supplier
  gate blocks the confirm on that DMC's lines (`confirm_gate.mark_lapsed`; the agency reads the line `waiting` with no
  due time, staff see "Supplier's price hold lapsed") until staff withdraw the request and ask the DMC again from
  "Waiting for suppliers". An expired or released hold is 410 `hold_expired` before any unseen-rise check.
- **When**: in the staff answer's transaction for every live hold whose quote carries the request, when the agency
  places a hold on a quote whose suppliers already answered, after staff withdraw a request (best effort), and as a
  backstop just before every agency confirm (its own transaction). A staff desk booking is not re-priced.
- **No free-cancel right** (tech lead decision S305, 05/12/2026, superseding the same day's "legal guard"): every
  change is reported to the agency (up or down, the price it held at and the new one) and the agency decides what to
  do; a cancellation after it follows the booking's normal cancellation policy and fees (no threshold, no zero-fee
  path). Each final quote row still says whether it was made as the agency placed its hold (`stage` at_hold: the
  price it holds at) or while the hold was live (after_hold), the total the agency held at (`held_total`) and the
  change over it (`increase_pct`), as information. The bk-083 columns `free_cancel` / `free_cancel_above_pct` are
  unused (false / NULL, never written) and the Pricing > Policy value `final_quote_free_cancel_increase_pct` is
  retired (`policy_params.RETIRED`; its rows stay as history).
- **Agency view**: every `Hold` answer carries `final_quote` (status `applied`, direction, provisional quote id, final
  quote id, hash, both totals, each line's final and provisional price, `stage`, `held_total`, `increase_pct`, and
  since 1.20 `hold_kept_until` = the hold's `expires_at` after the final quote, never the basis; null
  when never priced again; contract 1.19: `free_cancel` / `free_cancel_above_pct` and `fee_basis.free_cancel`
  deprecated, never sent); event `hold.final_quote` (`quote_id`, `final_status`), which the CRM shows on the AA line
  and rings its bell for. Never a net, margin or supplier. Staff: "Waiting for suppliers" shows "Final price applied,
  agency told: provisional → final" and "Agency holds this price until <time> · <the rule that set it>"
  (`final_quote.hold_kept_until`, `hold_kept_by`, `dmc_not_stated`), and on each new-net request its DMC price hold
  (`price_hold`: held until `price_hold_until`, lapsed, or not stated).
- **Data filter, both ways** (root `docs/architecture/data-standards/02-data-management.md`, "B2B data filter
  policy"): agency to DMC, a supplier request and its reminders carry party size, ages, dates, room set-up and
  services, never a traveller's name, e-mail, phone, passport or address, nor the agency's free text
  (`supplier_request_plan.SUPPLIER_FIELDS`, `supplier_request_mail.MAIL_VIEW_KEYS`); DMC to agency, no
  `booking.b2b.v1` answer, event or document carries a supplier net, AA's margin, the supplier's contact or internal
  notes, or the supplier's answer reference (the root contract field policy and
  `tests/unit/test_b2b_data_filter.py` guard it). The one exception is a service document after AA confirms
  (vouchers, the confirmation's `supplier_confirmations`): the confirmation number the traveller must present. Since
  AA-1355 (root ADR 0024 decision 13, contract 1.22, bk-090) a voucher names only the place of service (a hotel
  night's hotel name and address) and the venue's confirmation number, never the DMC company.

## Changes after AA confirmed (AA-1365, bk-095; S302 gap analysis 2.3)

Decisions in `docs/implementation-notes/AA-1365.md`.

- **What a cancel costs AA** (`app/b2b/cancel_costs.py`): the staff cancel (dry run and real) answers `aa_view` for
  staff with `pricing.read`: the agency fee and whose schedule set it (`policy_scope` agency / tour / default), each
  supplier's fee and AA's net (`aa_net_usd`, `aa_net` in the quote currency; null while a fee is unknown). A supplier's
  fee: the cancellation tiers of its newest published contract in force on the service date x the net of each
  requested / confirmed supplier booking of the case, or of its confirmed supplier request when no live booking of that
  supplier exists yet; a request never answered costs nothing; no net or no tiers = no figure. Never in
  `booking.b2b.v1`. A supplier booking cancelled with no fee given records the tier fee (`supplier_cancel_fee`, the
  reason names the %); `GET /booking/supplier-bookings/{id}/cancel-fee-estimate` shows it first.
- **An agency cancel passes the DMC fees on; AA never absorbs them** (AA-1416, tech lead S312; ADR 0003, Accepted;
  replaces the AA-1412 "AA pays supplier fees" warning). Every agency cancel (`cancel_in`: the B2B path and the staff
  cancel for the agency, dry run and real) reads every DMC exposure of the case before it withdraws anything and
  charges the agency its schedule fee combined with the DMC fees passed on (`app/b2b/cancel_charge.py`: each DMC fee by
  its contract tiers, in the quote currency through USD, rounded up to the currency unit), by Pricing > Policy
  `b2b_cancel_fee_rule` (section payments, finance group, bk-098): `max_policy_or_supplier` (default) = the higher of
  the two, `supplier_plus_policy` = DMC fees + the schedule fee; never above the booking's remaining total. The rule is
  read only when a DMC fee is passed on (503 `unavailable` with none in force). `fee_basis.fee_pct` stays the
  schedule's %; `booking.b2b.v1` is unchanged and names no supplier. **Every DMC is asked to cancel**
  (`app/b2b/supplier_cancels.py`, `booking.supplier_cancel_requests`): one row per exposure with its contract fee, the
  share passed on and `told_via` (`request_mail` when its supplier request's e-mail reached it: the AA-1383 withdrawn
  e-mail of a `booking_cancelled` request is the cancellation e-mail asking the DMC to confirm with its fee; else
  `staff`), one staff notification `supplier_cancel.asked`, one audit row `supplier_cancel.asked`. The cancellation
  read (`GET /booking/b2b-desk/bookings/{ref}/cancellation`) lists them (`supplier_cancels`; fees with `pricing.read`);
  `POST …/supplier-cancels/{id}/confirm` (`ops.write` + `pricing.read`; `{fee, currency}`) records the DMC's
  confirmation and fee and cancels the supplier booking behind it with that fee (or records the fee on a cancelled
  one); cancelling a supplier booking with a fee on the Suppliers tab confirms its line too. **Contract mismatch**
  (`app/b2b/cancel_mismatch.py`): a DMC fee that cannot be computed (no net, no tiers, no rate: `fee_unknown`), DMC
  fees above the booking's total (`above_booking_total`), or a DMC confirming a fee above its contract
  (`dmc_fee_above_contract`) writes one audit row `b2b_cancellation.contract_mismatch` (actor `system:cancel_charge`)
  and one shared-queue notification `cancel_cost.contract_mismatch` (`audit.read`); at the cancel it runs in a
  savepoint and never raises. Watch tile `cancellations_contract_mismatch` (`audit.read`, in the cross-app registry;
  "Cancellations with a contract mismatch (last N days)"): the rows of Pricing > Policy
  `cancellation_aa_loss_window_days` (key kept from bk-097; security section, administrator group; ICT days, today
  included), read with the audit list's WHERE (`/audit-logs?action=b2b_cancellation.contract_mismatch&from=<day>&
  ops_days=true`), each named item a case with the gap and the suppliers. The staff `aa_view` shows the policy fee,
  the DMC fees passed on, the rule, AA's net (zero or more) and `contract_mismatch`; no "AA loses". The bk-097
  `b2b_cancellation.aa_loss` rows stay as history and are no longer written.
- **The agency's own cancellation policy**: a `cancellation_policies` row with `party_tenant_id` (agency-wide) wins
  over the tour's and the default at the quote, the confirm lock, the hold answer and `GET /terms`. Staff: Pricing >
  Policy > Cancellation fees, "Agency (its own fees)"; same maker-checker.
- **Amendments** (`app/b2b/booking_amend.py`, staff `b2b_desk.book`, case page "Dates and party"): `POST
  /booking/b2b-desk/bookings/{ref}/amendments` (`start_date`, `party`, `reason_code`, `note`, `child_ages`;
  `?dry_run`) prices the booking's lines again (dates shifted, the sold board kept from `price_note.board`, the new
  party on every line, rooms then the engine default; children's ages asked again when a hotel priced children by age,
  422 `amend_child_ages_needed`) and asks the suppliers under `<proposal ref>~amend-N` (the booking's confirmed
  requests stay). `…/{code}/apply` once every supplier line of that quote said yes (409 `supplier_not_confirmed`; 409
  `amendment_quote_expired`): a new net re-prices at the same margin, the result is a `b2b_final_quotes` row
  (provisional = the quote held, stage `after_hold`, event `hold.final_quote`), the hold holds it, its seats and the
  trip case (start, end, party) move. The earlier requests (by their items on the hold's quotes, so an earlier
  amendment's too) end `superseded` through `supplier_request_hold_end.end_requests` (audit row, line event, the DMC's
  withdrawn e-mail); supplier bookings not yet confirmed are cancelled, confirmed ones stay live as on a case cancel
  (notification `b2b_booking.amended`: cancel them with the supplier and record the fee, then Generate again).
  `…/{code}/withdraw` and the agency's cancel end the amendment's requests the same way; once applied, the amendment's
  requests are the booking's (`withdraw_for_hold` reads the applied amendments' keys). Refused: a fixed-departure
  line, after a partial cancellation, a party change on lines of different parties, a past start, no change, a second
  waiting amendment. The approved version stays as sold; money follows the hold's quote.
- **Alternatives after a decline** (`app/b2b/alternatives.py`; B2B desk > Supplier requests, a declined row,
  "Alternatives"): `GET /booking/b2b-desk/supplier-requests/{ref}/alternatives` lists per item other hotels of the
  same class (destination + star rating) or services of the same type and destination, of another active supplier,
  with a rate check on the first service date (nets only with `pricing.read`); `POST …/alternatives/offer`
  (`b2b_desk.write`) audits the offer and answers the text staff send the agency (names, dates, `rt:` / `sv:` ids; no
  price or contact). The agency chooses by quoting again.

## Agency booking operations (AA-1075, bk-047; S275 study items bk-11..bk-15, bk-18)

- **Staff-entered bookings** (`app.b2b.desk_bookings`, staff `/booking/b2b-desk/entries`, page B2B → "Agency
  bookings", `/agency-bookings` since AA-1322): an agency booking that arrives by e-mail or chat is keyed in for the agency (`b2b_partners`). One
  transaction runs the agency API's own quote → hold → confirm (`quotes.quote_in`, `holds.place_in`,
  `holds.confirm_in`) with the partner's M2M client on the rows, so every rule applies (served tours, seats and
  allotments, credit stop, re-hold limit, the policy locked at confirm). The trip case says `entered_via = 'staff'`
  and `entered_by`; the bk-047 hold trigger emits `booking.created_by_aa` before the `line.confirmed` events so the
  agency's CRM imports it. The agency reference is the proposal ref (next free version). The form sends the tour's
  room mix (empty = the engine default) and any extra hotel rooms or services from supply as their own lines, for the
  same travellers (`ui/booking/deskEntry.ts`). **Price override**: staff
  may set the total with a reason; the quote lines are scaled to it before hashing (`quotes.scale_prices`). At or above
  the floor (the rule's floor margin, `quotes.floor_price`; never above the rule price when the agency discount is
  lower) it books at once; below it the row waits `awaiting_approval` (the hold keeps the seats for
  `b2b_hold_hours`) until a second person approves (confirm → `booked`) or rejects (hold released); a hold that
  expires first reads `lapsed`. Rows: `booking.b2b_desk_bookings` (facts fixed, status moves once). Same
  `Idempotency-Key` = same row.
- **Vouchers** (`app.b2b.vouchers`; agency `GET /booking/b2b/v1/bookings/{id}/vouchers`, contract 1.7; staff `GET
  /booking/b2b-desk/bookings/{ref}/vouchers`, case header "Vouchers"): one generated voucher per confirmed supplier
  booking (AA's booking reference first, service, date, local time, pick-up, drop-off, voucher note, the place of
  service, the confirmation number, travellers of the line by age band, AA's ops desk line from the setting
  `b2b_ops_contact`). No traveller names, no prices and no contact field (the contract field policy keeps phones and
  e-mails out); the CRM prints its lead traveller on its copy. Staff fill the voucher fields on the Suppliers tab
  ("Voucher details", live bookings only). **AA-1355 (root ADR 0024 decision 13, AA-1363 scope 1, contract 1.22,
  bk-090):** a voucher names only the place of service (`place`: a hotel night's hotel name and address) and the
  venue's confirmation number (`hotel_confirmation_ref`, else the supplier's ref), never the DMC company (1.7 printed
  it). The agency gets its vouchers only once the booking is paid in full (its settlement lines `full`, or `deposit`
  and `balance`, are `paid`: the supplier payout gate's rule), no supplier booking of the case waits and the first
  service is at most `b2b_voucher_release_days_before` days away (Pricing > Policy, seeded 7; ops time zone). Until
  then the agency answer has no voucher and `release` says what it waits for (`payment`, `suppliers`, `date`,
  `cancelled`) and `from_date`; staff always preview them with the same `release` (the HTML says "Preview: not yet
  issued to the agency"). **AA-1363 (bk-094):** `suppliers` now means any blocker of the case
  (`v_trip_case_supply_blockers`: a desk line, a part-less tour line, a waiting or missing booking), and the staff
  download (`preview` false, the file staff send the agency) is refused 409 `voucher_unpaid` / `voucher_lines_open`
  (with `waiting_for` and the open `lines`) while the booking is unpaid or a line is open; `?preview=true` always
  answers, but while the download is refused the preview is no usable voucher (`vouchers.not_valid`): every voucher has
  `confirmation_ref` null and `not_valid` true (JSON), and every printed voucher page carries "PREVIEW - NOT VALID" and
  "Withheld until issued" in place of the confirmation number (HTML). The case header then shows why ("Vouchers wait: …") and a "Preview vouchers" button instead of the
  download. The agency route keeps contract 1.22 (no voucher, `release.waiting_for`; never a 409).
- **Manifest, step 1** (`app.b2b.manifest`, `GET /booking/b2b-desk/departures/{id}/manifest`, page
  `/b2b-desk/manifest/{id}` from the desk's Departures tab, `format=html` prints): confirmed bookings on a departure
  (agency, its ref, case, travellers by age band less partial cancellations, rooms, line status) and the supplier
  bookings of those cases and of the departure. Counts only. Step 2 (a rooming list with names pushed by the CRM)
  needs the DM-6.8 / ADR 0019 amendment first; nothing stores names today.
- **Cancellation** (`app.b2b.amendments`): staff cancel for the agency (`POST /booking/b2b-desk/bookings/{ref}/cancel`,
  dry run, `entered_via = 'staff'` on `b2b_cancellations`), optionally asking a lower fee % or a waiver with a reason;
  `…/cancellation/override` asks later, `…/approve` (a second person) lowers `fee_amount` / `refundable_amount` (the
  only update the bk-047 guard lets through) and emits `booking.fee_changed`; `…/reject` clears the request. One open
  request at a time (409 `override_pending`: a new value needs the pending one rejected first) and the approver sends
  the fee % they saw (`{fee_override_pct}`; a different stored value is 409 `override_changed`), so a second person
  never approves a value they did not see. Erasure: `waive_reason` / `override_reason` may be set to `[redacted]` (the
  guards allow only that move, as `bk_owner` in a reviewed run-script). On any
  case cancel, pending and requested supplier bookings are cancelled (a request is withdrawn: staff tell the
  supplier) and confirmed ones raise "cancel with supplier"; the supplier's fee is recorded on the cancelled booking
  (`supplier_cancel_fee` + currency, `POST /booking/supplier-bookings/{id}/cancel-fee` or with the cancel) and is the
  booking's cost in `v_cost_variance` / `v_case_profit` until a bill of it is approved.
- **Partial cancellation** (`amendments.reduce_line`; agency `POST /booking/b2b/v1/bookings/{id}/lines/{ref}/reduce`,
  contract 1.7; staff `POST /booking/b2b-desk/bookings/{ref}/lines/{line_ref}/reduce`, case "Fewer travellers"): fewer
  travellers on one per-person line (tour, activity, entrance, meal; rooms, transfers and guides are re-quoted), at
  least one adult stays. Removed share = current line price x removed seats / current seats (infants hold no seat);
  fee = that share x the policy % of today (the locked policy; none on a departure AA cancelled). The hold line's
  seats go back on sale, the case pax follows the biggest line, staff are told to update live supplier bookings, the
  agency gets `booking.line_reduced`. Rows: `booking.b2b_line_reductions` (append-only, the amendment record: the
  approved version stays as sold because bk-003 locks it). A later cancel charges its fee on the rest; the settlement
  draft takes the refundable part off the total and bills the fees; `v_case_profit` revenue follows.
- **Child, infant and single prices**: the b2b rule may carry `child_pct` (a child pays that share of the adult price
  of a tour line) and `infant_flat_usd` (net per infant, priced by the rule): the quote engine applies them to `tp:`
  lines (`quotes.pax_sell_usd`; component lines and the tariff price as before). The cost sheet fills
  `child_amount`, `infant_amount` and `single_supplement_amount` (+ nets) on computed matrix rows (single supplement
  per night = single rate - half the double rate); hand rows may carry them. Plans carry `child_age_max` /
  `infant_age_max` (`PUT …/trip-plans/{source_id}/age-bands`; defaults the pricing policy parameters `b2b_child_age_max` 11,
  `b2b_infant_age_max` 1). The agency reads them (contract 1.7): `GET /products` `age_bands` (the plan's, else the
  defaults) and three sell-side tariff fields priced by the quote engine (`tariff._by_age_and_room`):
  `child_price_per_person`, `infant_price` (what one infant adds) and `single_supplement_per_person` (the party in
  single rooms less the twin share, since 1.12 a party of one too; null when a single room has no rate), CSV columns
  17-19. Never a net. `GET /terms` (1.12, AA-1188) adds `quote_rules`: the policy's `quote_validity_days`,
  `group_on_request_min_pax` (always null since 1.14, AA-1356) and default `age_bands` (null when one has no approved value), for the CRM's "Booking
  conditions with AA".
- **Per-tour terms** (`booking.trip_plan_billing_terms`, staff `/booking/tour-terms/{source_id}`, trip plan page →
  "Agency terms"): a tour's deposit % and balance days for every agency or one. Most specific wins: agency + tour >
  tour > agency > default (`config.plan_terms`), on the per-booking invoices (the tour of the hold's first `tp:` line,
  AA-1361) and on the agency's `GET /terms?source_id=` (`PaymentTerms.scope`). A separate table so `v_tenant_billing_status` (read
  by CIS) and the reminder job keep reading `billing_terms` per agency.

## My Payments: customer routes (AA-682 S5, contract `booking.customer.v1`): retired (AA-1046)

`/booking/customer/v1` and its traveller verifier (`app.auth.customer`) are gone with the B2C half; TripPlanner
removed My Payments in the same change. The root contract file is marked retired.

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
  instead (today the two retention kinds, see below). A job is left to the lease reaper (300 s) only when the process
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
  failed counter answers `available: false`; one 1.8 s deadline for all counters). Switch and limits: the dedicated
  row `booking.settings` key `workqueue` (bk-093; `app/workqueue_settings.py`, admin route `GET|PUT
  /booking/workqueue-settings`, capability `workqueue.approve` = admin only, never a custom role; one action, audited
  in `booking.audit_logs`, clamped 1-120 per person and 10-3000 per peer client a minute; the admin edits it on
  Settings > General). Off when the row cannot be read, and off outside dev / test / local until root ADR 0025 Phase B
  (`PHASE_B_LIVE`). Rate windows in memory per task (429 `rate_limited`), both checked before either is counted. The
  CRM peer client id has a Dev default only in dev / test / local; other environments set it in the task definition.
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
| `bk_tour_lifecycle_pull` | AA-986 L5 (root ADR 0015, Q4): queued by a maintenance hook only when `catalog.v_tour_lifecycle_outbox` (CIS 274, feature-detected) has a row `booking.inbox_events` lacks (idempotency key per UTC minute). One transaction per batch of 200: each new event goes into the inbox (source `cis`, contract `catalog.tour`, the producer key; `ON CONFLICT DO NOTHING`) and is applied: `retired` → one staff notification `tour.retired` (shared queue) per open trip case using the key (leg, the case's own key, or an item of a live version) and per trip plan (with its confirmed bookings on future departures, and its active B2B holds, which can no longer be confirmed: the text tells staff to contact the agency, `data.active_hold_list` names them); `restored` → `tour.reinstated` to the same, only when a retirement was notified; `paused` / `superseded` → nothing. AA-1128: each text names the tour by its title (`catalog.v_tour`, else the newest trip case itinerary line of the key, the key only as a last resort; `data.tour_title`). Nothing is cancelled or changed. `inbox_cursor.safe_id` advances behind a 600 s window (contract rule 4). Not deploy-gate exempt (seconds). |
| `bk_tenant_pull` | AA-1028 R1 slice 2 (root ADR 0019 d1 / d9): queued by a maintenance hook once per 5-minute slot while `catalog.v_tenant_account_v1` (CIS 357, feature-detected) is readable; `not_configured` without `COGNITO_M2M_CRM_CLIENT_ID`. One transaction: every CIS tenant except kind `internal` gets one `booking.b2b_partners` row (name, `active` only while in service with `trade.book`, else `suspended`; `m2m_client_id` = the AA-Partner client; USD on insert); a changed row is updated; a row it projected before whose tenant left CIS is suspended (never deleted); adoption guard: a staff-registered row (`projected_at` NULL) whose tenant CIS does not hold (CRM-seeded agencies, the AA-972 synthetic partner) is left untouched and staff-editable, counted `awaiting_cis`, and adopted once CIS holds the tenant; `projected_at` (bk-037) marks every row it derived from a CIS tenant; one audit row per change (`system:bk_tenant_pull`). Not deploy-gate exempt (seconds). |
| `bk_tenant_erase` | AA-1093 L3 (bk-057, contract tenant.erasure.v1, tech lead decisions D3 / D8): the Booking step of the tenant offboarding erasure, `app/b2b/tenant_erase.py`. Queued by the `EraseSchedule` hook once per 5-minute slot while `catalog.v_tenant_erasure_v1` (CIS 410, feature-detected) is readable: for the newest row of each request `WHERE app = 'booking'` whose step is `active` and past its `not_before`, one job per (request, round, phase) for phase `dry_run`, `apply` (only with an `approved_plan_hash`) or `verify` that has no report yet (idempotency key `bk_tenant_erase:<request>:<round>:<phase>`). The job reads the request again (a moved round or phase is `superseded`, no report) and appends one report (`ok` / `blocked` / `refused` / `failed` with a code). The apply also needs the kill switch `TENANT_ERASE_APPLY_ENABLED` (default off: `refused` / `apply_disabled`). Without the view: the CLI only. See "Tenant erasure". Not deploy-gate exempt (seconds). |
| `bk_trip_plan_sync` | AA-1029 R4 (root ADR 0005 d3 / d7): queued by a maintenance hook once per 15-minute slot while `catalog.v_tour` is readable. One transaction: every catalog key without a plan gets one (`sellable = false`, `synced_at`, `created_by` NULL; `INSERT … ON CONFLICT DO NOTHING`); a staff plan of a key in the catalog gets `synced_at` once; a plan whose tour left the catalog is left alone. With `catalog.v_tour_price_reference_v1` readable (feature-detected), the CIS source price text is kept on the plan with the parsed amount / currency (reference only), a changed text clears the review; with `catalog.v_tour_price_reference_v2` (CIS 402, AA-1091) readable it is read instead, and CIS's confirmed or parsed structured reference replaces the parse (a needs-review value keeps the text only, no amount, AA-1128). One audit row per run that changed something (`system:bk_trip_plan_sync`, `trip_plan.synced`). Then the season calendar step (AA-1091 bk-055, AA-1128 bk-059): up to `season_sync_batch_size` plans without a calendar get their first day's destination calendar, each catalog read cut at `season_sync_read_timeout_seconds`; a plan without a result waits `season_sync_recheck_days` or a CIS lifecycle event of its tour before it is read again (bk-075 `booking.season_sync_checks`, count `deferred`); a skipped or cut step answers `outcome: degraded` with `degraded: ["calendars"]` (the job row stays `succeeded`; its result and a warning log line say degraded). Not deploy-gate exempt (seconds). |
| `bk_price_recompute` | AA-1029 R4 (root ADR 0005 d3, ADR 0019 b15): queued by a maintenance hook whenever the watermark of its inputs moves (approvals, contract / rate / plan edits, component count, the UTC day; key = its hash). For every plan with a component or a computed row, one transaction each: the cost sheet (see "Tour price chain"), hand rows kept, the set stored only when it changed (audit `trip_plan.prices_recomputed`, dated history `cost_sheet`). A plan that fails is counted and the run raises at the end (retried; the others are stored). Payload `{plan_id?}`. Not deploy-gate exempt (seconds to a minute). |
| `bk_case_lifecycle` | AA-682 S2 (bk-027): queued once per UTC day by the `OpsDailySchedule` hook (first pass at or after 01:00 UTC, key `bk_case_lifecycle:<UTC date>`). Moves open sold cases along the travel dates (`pre_departure`, `on_trip`, `completed`; see "Trip checks and the case lifecycle"), one gate notice `trip_case.gate_blocked` per blocked case / target / reasons (`notifications_reminder_uq`), and clears emergency contacts + check notes at trip end + 90 days. Batches of 200 cases, `FOR UPDATE SKIP LOCKED`, a savepoint per move. **DRY RUN first** (DM-7.2): a manual run is a DRY RUN unless `dry_run: false`; the scheduled run stays a DRY RUN until one live run over every case (no `case_ids`) has succeeded. Payload `{trigger, dry_run?, case_ids?}` (ids only, ≤ 50); result = mode, ops date + zone, move counts, moved / blocked case codes (≤ 50), cleared counts. Runs readable at `GET /booking/case-lifecycle/runs`. Not deploy-gate exempt (seconds). AA-969 (root ADR 0019 d16): the clearing never touches a case of the pilot tenant (`party_tenant_id`). |
| `bk_ops_reminders` | AA-682 S2: same daily hook and key pattern. Notifications only, each once (`reminder_key`, `ON CONFLICT DO NOTHING`): `supplier_booking.waiting` (requested more than `supplier_answer_days` ago; to the requester, else the shared queue; again after a re-request) and `trip_check.due` (open check due within `trip_check_reminder_days` or overdue; to the assignee, else the shared queue; again when the due date changes). S3 (bk-028): `payment.due_soon` (a schedule row of a sent invoice due within `payment_due_soon_days`) and `invoice.overdue` (past due, at the steps of `payment_overdue_reminder_days` [1, 7], the highest step reached), each one staff row (the case's sales owner, else the shared queue) + one customer My Trips row (no e-mail); read in the ops time zone. S4 (bk-030): `supplier_bill.due` (a received or approved bill due within `supplier_bill_due_soon_days`, then once more when overdue; shared staff queue). Never writes money. Not deploy-gate exempt. |
| `bk_open_lines_alert` | AA-1363 (bk-094): queued once per UTC day by the `OpenLinesDailySchedule` hook (first pass at or after 01:00 UTC, key `bk_open_lines_alert:<UTC date>`), or by staff (`POST /booking/open-lines-alert/runs` `{dry_run, case_ids}`, ops.write, a DRY RUN by default). B2B trips before travel (confirmed, supplier confirming, pre-departure) starting within `open_lines_alert_days` (14) with a blocker of `v_trip_case_supply_blockers` or, once the reconfirmation window opened, a booking not reconfirmed: one staff notification `trip_case.open_lines` per trip and ops day (`reminder_key` `open_lines:<ops date>`, shared queue) naming the lines (at most 10). Scheduled runs are live (an alert only). Payload ids only (`trigger`, `dry_run`, `case_ids` ≤ 50); result = mode, ops date, window, counts, case codes. Runs readable at `GET /booking/case-lifecycle/runs`. Not deploy-gate exempt (seconds). |
| `bk_saas_invoice_draft` | AA-1037 R4 (root ADR 0019 d9): the software-fee drafts of a month (payload `period` YYYY-MM, optional `tenant_id`): every live subscription (active, past_due) of `catalog.v_tenant_billing_v1` (CIS 377; `skipped` without it) gives `subscription` / `extra_seats` lines on the agency's draft (AA-1116 S284: a per-seat plan's seats above its included seats on the `extra_seats` line, at the plan's extra-seat price, else the seat price; the CIS quote's rule) (one live invoice per agency, kind, period start and currency); a plan without a price gives a zero line (`price_missing`); a re-run replaces the job lines of a draft and leaves an issued invoice alone. Queued daily by `DraftSchedule` for the current month (key per month) and by staff (`POST /booking/agency-billing/runs`). One transaction per agency; a failing agency is counted and the run raises at the end. Not deploy-gate exempt (seconds). |
| `bk_agency_invoice_reminders` | AA-1037 extras G4: once a day (`ReminderSchedule`, key per day; payload `day`), the overdue issued agency invoices with a balance (at most 500): per invoice the highest step reached (`agency_reminder_steps_days` + the credit stop at `suspend_after_days`) not yet in `booking.agency_invoice_reminder` is e-mailed (outside prod to the staff inbox) and recorded, or recorded `skipped` without a billing e-mail. No `SES_FROM_ADDRESS` (or no staff inbox outside prod): `skipped`, nothing written. A failed send is counted, the others are kept and the run raises (retried); a sending pause fails it. Not deploy-gate exempt (seconds). |
| `bk_settlement_draft` | AA-1037 R4, fees only since AA-1361 (bk-084): the tour settlement drafts of a month (default: the closed month): one `cancellation_fee` line per booking cancelled before the period end (the fee less what was billed on any invoice, monthly or per booking; a credit when negative) and one `departure_fee` line per approved departure fee; one live line per (hold, role), so nothing is billed twice and an unbilled earlier event lands on the next run. A confirmed booking's deposit / balance / full are per-booking invoices (`bk_booking_invoices`). Queued daily by `DraftSchedule` for the previous month and by staff. Not deploy-gate exempt. |
| `bk_booking_invoices` | AA-1361 (bk-084; Jira PR-33 steps 4, 5, 7, business owner decision D4c of 04/12/2026: the deposit deadline follows the DMC and AA applies it again to the agency): per-booking agency invoices, written and issued by the job (`agency_invoice.source_hold_id`, one line each, AAT- numbers). **Terms** (`app/agency_billing/booking_terms.py`): the supplier contracts whose rates priced the booking (`b2b_quote_lines.supplier_rate_ids` and the tour parts' `b2b_quote_line_parts.supplier_rate_ids` → `supplier_rates` → `supplier_contract_terms`, bk-060) give the highest deposit %, the earliest deposit due day (AA confirmation day in the ops time zone + the fewest `deposit_due_days`) and the earliest balance date (the most `balance_due_days_before`), each recorded with the contract that set it; a value no contract sets is the **AA default** (the agency's deposit % and balance days, agency + tour > tour > agency > default; the deposit due `agency_deposit_due_business_days` business days after the confirmation, pricing policy, finance, seed 3; Mon-Fri in the ops time zone, SQL `booking.b2b_answer_due`); credit terms after the service never give the agency credit. Each invoice keeps what it used in `agency_invoice.terms_basis` (`conf:commercial`, staff only: shown as "DMC terms: <supplier>" or "AA default" on the staff invoice and on the case's Agency booking section, `GET /booking/b2b-desk/bookings/{ref}/payment-terms`; never in booking.b2b.v1). The **deposit** when AA confirms, due on the deposit due day; the **balance** issued `settlement_due_days` before the balance date and due on it; one **full** invoice for a late booking (the balance invoice day is on or before the confirmation, or no departure), due on the later of the deposit due day and the balance date; a 0 % deposit gives one full invoice on the balance invoice day. Every due date lies between the issue day and the day before departure. A voided per-booking invoice comes back as a **draft** for finance (never a second automatic issue). A configuration refusal (no billing entity, no terms, a currency not enabled) rolls the booking back and is counted in `blocked` (tried again next run); another error is counted and the run raises (retried). Queued by the confirm in its transaction (payload `hold_id`, key per hold) and once per UTC day by `BookingInvoiceSchedule` (balances, catch-up). Overdue invoices follow `bk_agency_invoice_reminders` (e-mails, then the credit stop pauses new holds); nothing cancels a booking for an unpaid invoice. When a booking is cancelled, the cancel transaction voids its unpaid issued per-booking invoices and deletes its per-booking drafts (actor `system:agency_billing`, fixed reason; one with an approved or waiting payment stays for finance), so a cancelled booking gets no reminder or credit stop and the monthly `cancellation_fee` line bills the whole fee. Not deploy-gate exempt (seconds). |
| `bk_departure_cost_recompute` | AA-1074 (bk-045): queued by a maintenance hook whenever the watermark (per departure with an unfrozen rate-priced shared cost: sold seats and newest hold / hold line change; the newest rate change) moves; key = its hash. One transaction per departure: each active, unfrozen `rate` cost re-reads the band for the sold seats; a pending booking behind it follows (net, pax, day). Audit `departure_cost.repriced`. Payload `{departure_id?}`. Not deploy-gate exempt (seconds). |
| `bk_departure_watch` | AA-1073 (bk-046): queued once per UTC day by `DepartureDailySchedule` (first pass at or after 01:00 UTC, key `bk_departure_watch:<UTC date>`) and by staff (`POST /booking/b2b-desk/departure-checks/runs`, key per UTC minute; `dry_run` reports only). Scheduled departures with a minimum, not started, at most 500 per run, `FOR UPDATE SKIP LOCKED`: sold >= minimum → `guaranteed` (audit, event); else on or after the decision date and not stamped → `at_risk_at` (event `departure.at_risk`, one staff notification per departure, audit). Not deploy-gate exempt (seconds). |
| `bk_contract_expiry_watch` | AA-1151 (bk-068) + AA-1177 (bk-074): queued once per UTC day by `ExpiryDailySchedule` (first pass at or after 01:00 UTC, key `bk_contract_expiry_watch:<UTC date>`; payload `day`, `dry_run`). One transaction: a staff notification `contract.expiring` (`reminder_key` `expiring:<valid_to>`) for every published supplier contract ending within `contract_expiry_alert_days` not announced for that end date. Then, outside it, the contract expiry e-mail to the active staff of `contract_expiry_mail_roles` (recorded per message on the notification, `data.mail`, never returned by the notifications API; see "Add-on offers"); result `mail`. A failed send is counted, the others kept, the run raises at the end (retried); a sending pause fails it. Not deploy-gate exempt (seconds). |
| `bk_allotment_release` | AA-1073 (bk-046): same daily hook and staff run. Stamps `released_at` on the allotments in force whose release date (`start_date - release_days_before`, UTC day) is today or earlier (at most 500, `SKIP LOCKED`); the trigger emits `allotment.released`; one audit row each. Not deploy-gate exempt (seconds). |
| `bk_supplier_order_send` | AA-1074 (bk-045): one per Send of a purchase order (key per order and press). E-mails the order's snapshot through SES (outside prod to the staff inbox), then marks it `sent` and requests its pending lines; a permanent SES refusal (or no sender / staff inbox) puts the order back to `draft` with `send_error`; throttling retries. At least once (a worker dying after SES accepted re-sends). Not deploy-gate exempt. |
| `bk_noop_sleep` | AA-993 G4 proof, **Dev only**: registered only when `JOB_TEST_KINDS` is truthy (`Settings.job_test_kinds`; AA-CIS-Infra sets it on the Dev task). Sleeps `payload.seconds` (1..3600) in 5 s steps, writes `progress.slept_seconds` each step and resumes from it after a release; a cancel request (`cancel_requested`, SQL only) ends its own row `cancelled`. Port of CIS `noop_sleep`. Deploy-gate exempt; never deploy-blocking. Touches nothing else; the serial worker runs nothing else while it sleeps. |
| `bk_b2b_hold_expire` | AA-973: queued by a worker maintenance hook only while a B2B hold is due (idempotency key per UTC minute, no row otherwise); moves due `active` holds to `expired` in batches of 500 (`FOR UPDATE SKIP LOCKED`, at most 20 batches). Idempotent; reads never wait for it. Not deploy-gate exempt (a run takes seconds). Each status write emits `hold.expired` (bk-022 trigger). |
| `bk_notify_email` | One per new inquiry notification (idempotency key `bk_notify_email:<notification_id>`): reads the notification, trip case, lead customer, legs and (live, soft) the CIS `catalog.v_tour` titles/countries, sends one e-mail to `STAFF_NOTIFY_EMAIL` through SES; result `{outcome: sent, message_id, ...}`. Not configured → `skipped` with the reason; an SES refusal that cannot change (rejected, sender not allowed, paused) fails at once, throttling / network errors retry with backoff. At least once: a worker that dies after SES accepted the message re-sends it. |

**The pilot tenant** (AA-969 part 2, root ADR 0019 d16, `app/pilot.py`): the one real agency allowed on Dev for at
most 8 weeks, read from the CIS contract view `catalog.v_tenant_account_v1` (`is_pilot`, feature-detected). The two
clean-up paths that change tenant data on a schedule skip it: `bk_case_lifecycle`'s clearing of trip-check contacts
and notes, and `bk_retention_inbox_redact` (an inbox row whose trip case is the pilot tenant's). Fail-closed (logged
`pilot_view_unreadable`) when the view is unreadable: the pilot is unknown, so the clearing is skipped that run and the
inbox redaction stays a DRY RUN (`pilot_unknown`). The other
kinds do not clean up tenant data (job-row retention, hold expiry, projections, reminders, the case moves).

Retention runs (both kinds, `app/retention/jobs.py`, DM-7.2): a manual run is a **DRY RUN** unless it says
`dry_run: false` with `max_rows` (the approved count); the worker queues one `trigger: schedule` run per kind per UTC day
(maintenance hook, first pass at or after 19:00 UTC), which stays a DRY RUN until a live run of the same windows
succeeded, then runs live unless the candidates exceed 2x the last live run (floor 1,000): then **held** (nothing
written, a notification to each active admin). Batches of at most 1,000 rows (keyset on `(ts, id)`, `FOR UPDATE SKIP
LOCKED`, 30 s statement timeout), at most 50,000 rows per run, `max_attempts = 1` and **not released on shutdown**
(the run keeps no progress checkpoint, so a second run could exceed the approved `max_rows`; a shutdown fails it at
once, the next run counts afresh), one advisory lock per kind. Every run writes its counts to the job result **and** one `booking.audit_logs` row
(`entity_type = 'retention'`, action `retention.dry_run|live|held|failed`); the last live run is read from the audit log.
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

## Health contract (ADR 0004 decision 9)

- `GET /booking/health` → 200 `{"status":"ok","service":"aa-booking-api","git_sha":"<sha>"}`.
  No DB call. Used by the ALB target group, so a DB outage never trips the ECS circuit breaker.
- `GET /booking/health/ready` → 200 `{"status":"ok","db":"ok","schema_version":"bk-005"}` when the
  DB answers and **every** `bk-NNN` in `REQUIRED_SCHEMA_VERSIONS` is registered (a gap, e.g. bk-005 in but
  bk-004 missing, is not ready); otherwise 503 with `db` = `ok` | `error` | `not_configured` (plus
  `missing_schema_versions` when the DB answers). Bodies never contain the DSN or error messages. Whenever the
  schema read succeeds (200 or 503) the body also carries `registered_keys`: every registered `bk-NNN`, sorted
  (AA-993 M4a, root ADR 0017 d7; read by the Deploy Dev `schema-gate` job). Every body also carries `storage`
  (AA-682): `{"supply_media": …, "ops_docs": …}`, each `configured` or `not_configured` (the bucket env is set on the
  task or not; the bucket name is never shown). Informational only: it never makes the API not ready, since the
  routes without a bucket still work and the upload routes answer 503 themselves.
- **Post-deploy verify (AA-993 V2, ADR 0016 D3)**: after every Deploy Dev, `post-deploy-verify.yml` checks ECS rollout
  COMPLETED with desired >= 1 and the running image = `<registry>/<repo>:<sha>`, `/booking/health` `git_sha` + `version`
  of the deployed commit, and `/booking/health/ready` 200 with `schema_version` >= the newest `REQUIRED_SCHEMA_VERSIONS`
  key of that commit. Red, never a warning: desired count 0 is red (no automatic scale-up), and so is an unset
  `AWS_ROLE_ARN` (the `config` job fails). The **Deploy Dev result** job is red when any job did not succeed.

## Database rules

- Migrations live in `migrations/`, are reviewed here, then **byte-copied** to
  `AA-CIS-Infra/db/migrations/booking/` (Migration Sync opens the copy PR) and applied on Dev. Never applied from a
  laptop. Root ADR 0017 sorts each file into one of two classes: **expand** (first line `-- migrate: expand`; new
  tables, nullable columns, plain indexes and the like) ships in the code PR and is applied by Infra's Migration Apply
  with no hand step (bk-034 was the first); **contract** (anything else: constraints on existing tables, cross-owner
  grants, data rows) merges as a migration-only PR first and waits for a manual DB Migrate apply before the code that
  needs it merges (MIG-4). Add a key to `REQUIRED_SCHEMA_VERSIONS` only when the code reads its shape; Deploy Dev's
  Schema gate then waits until Dev has it.
- **Owner of `booking.*` = NOLOGIN role `bk_owner` from bk-014** (X1, ADR 0008 decision 6; created by
  AA-CIS-Infra `db/migrations/roles/001`, granted to the RDS master). Until bk-014 DB Migrate ran every
  file as the RDS master `aa_cis_admin`, which owned everything (default privileges `FOR ROLE
  aa_cis_admin`, ADR 0004 decision 6). bk-014 moves the schema and all 34 relations, 5 standalone
  sequences and 12 functions to `bk_owner`, restates the default privileges `FOR ROLE bk_owner` and
  revokes the old rows; role `booking`'s privileges are unchanged. From bk-015 on DB Migrate runs
  each file as `bk_owner` (`SET ROLE`, it follows the live owner of schema `booking`; since X1 S22 its login is
  `db_migrator`, a member of `bk_owner`, no longer the RDS master), so new objects
  are owned by `bk_owner` and new default privileges say `FOR ROLE bk_owner`. `bk_owner` needs USAGE on
  `shared` + SELECT, INSERT on `shared.schema_versions` (CIS 243): registration, and
  `booking.v_schema_versions` (a view reads with its owner's rights) for readiness. Rollback of bk-014
  is an Infra `roles/` undo file (the master), never a `booking/` file.
- **Isolation from CIS (X1 done, 19/10/2026).** The CIS runtime logs in as `cis_app` since X1 S18 and its
  task role is denied the master and `booking/*` secrets since S19, so it cannot read `booking.*` (42501;
  isolation probe cell "CIS runtime → `booking.customers` 42501" passes, 58/58 after S22). `cis_app` reads only the
  contract views granted in bk-017 and bk-023. The RDS master `aa_cis_admin` still inherits `bk_owner` (rl-001; on
  PostgreSQL 15 the grant follows the member's INHERIT, per-grant `INHERIT FALSE` needs 16), so it can read and
  alter `booking.*`, but it is break-glass only (data standards DM-8.9): no app, workflow or ECS-exec script logs
  in as the master, and the nightly probe cell `sessions.master_break_glass_only` flags any session of it.
- The app connects as role `booking`: `USAGE` on schema `booking` only (no `CREATE`), DML on its
  tables, `audit_logs` append-only, views read-only. Its LOGIN password is set out-of-band by
  Nghiep and stored only in Secrets Manager `booking/dev/database-url`. **No password in Git.**
- The migration guard (unit test, required check) rejects any file that is not wrapped in
  `BEGIN/COMMIT`, does not register its own `bk-NNN`, touches anything outside schema `booking`
  (the `shared.schema_versions` row is the one exception), creates logins/passwords/extensions/
  `SECURITY DEFINER` functions, grants to anyone but `booking`, or leaves a view writable. One exception (bk-017,
  AA-858): a contract read of another app's runtime role (`CONSUMER_ROLES` = `cis_app`) may get `USAGE ON SCHEMA
  booking` and `SELECT` on `booking.v_*` views only (rule `consumer-grant`); every such grant is listed in AA-CIS-Infra
  `db/owners.yaml` `booking.consumer_grants`, which the isolation probe checks.
- X1 (per-app owner roles, AA-Ecosys `docs/audits/2026-10-17-S241-x1/x1-plan.md`): DB Migrate runs a
  file as the **live owner of schema `booking`** (`SET ROLE` when that is not its login). The guard's
  migration role is therefore per file (`tests/migration_guard.py` `migration_role`): `aa_cis_admin`
  for bk-001 … bk-014, `bk_owner` from bk-015 on (default privileges `FOR ROLE bk_owner`; `FOR ROLE
  aa_cis_admin` only as bk-014's REVOKE). Only bk-014 may `ALTER … OWNER TO bk_owner`; no file may
  switch roles (`SET`/`RESET ROLE`, `SESSION AUTHORIZATION`, `set_config('role', …)`).
- Integration Tests replay the migrations as a **non-superuser** `aa_cis_admin` (CREATEROLE, member
  of `bk_owner`, and of `cis_app` as on Dev, the bk-017 grantee), the RDS shape:
  `tests/integration/bootstrap_roles.py` sets the roles up with the container superuser, which the tests never use.
- Grants on other apps' objects are written by **their** owners, in their migrations, unguarded,
  after role `booking` exists (ADR 0004 decision 6).
- **Column tags (data standards DM-6.1, bk-018, AA-877).** A column holding personal data carries
  `COMMENT 'pii:<class>; <free text>'` (`contact`, `name`, `address`, `profile`, `online_id`, `free_text`, `travel`,
  `payment`; further classes named later as `also pii:<class>`), commercial secrets `conf:commercial; …`, credentials
  and their hashes `conf:credential; …`. bk-008/009/010/012 tagged their own columns; bk-018 tagged the rest. A new
  column holding such data ships its tag **in the same migration file** that creates it (COMMENT replaces the whole
  comment, so keep any earlier text after the tag; a view rebuilt with DROP + CREATE must restate its tags).
  `tests/integration/test_bk018_pii_tags.py` fails on an untagged column named like personal data that is not on its
  allowlist; the schema reference section *Personal and confidential data tags (DM-6.1)* (AA-CIS-Infra
  `db/gen_schema_reference.py`, the authority) lists every tag and is the column inventory of the RoPA
  (AA-Ecosys `docs/legal/register.md`). bk-018 is COMMENT only: `REQUIRED_SCHEMA_VERSIONS` is unchanged.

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

`suppliers` (code `SUP-000123`, `company_name`, `categories[]` from hotel / transport / guide / entrance / activity /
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

## Out of scope today

A payment provider (money is marked by hand, AA-682 D6), tax lines / the legal VAT e-invoice on the B2C invoices
(proforma only, D7; agency invoices carry a tax rule and the manually recorded e-invoice number, AA-1037), the
e-invoice provider API (later; phase 1 = manual `e_invoice_no`), invoice PDF and e-mail of agency invoices (only the
overdue reminders are e-mailed, AA-1037 G4; documents are printable HTML, no PDF renderer),
maker-checker on the other billing settings (tax rules, terms: audited only; the payment details and the default
issuer are pending changes since AA-1158), a customer notifications feed (the customer rows
of AA-682 are written but `booking.customer.v1` serves payments only; critic note 11),
**customer e-mail** (proposal send, invoice send and reminders write customer notification rows only and say so; the
only e-mail today is the staff new inquiry e-mail, AA-811), Booking-side SES bounce/complaint suppression, a catalog
sync of content (D4: live reads instead; the only catalog outbox consumer is the tour lifecycle pull, AA-986; the
AA-1029 bridge copies catalog keys and the reference price text only), catalog titles on trip case legs (Q11),
supply facts from a rate sheet (the import only prices existing hotels / services; the one exception is the
price-anchor service of a DMC package, AA-1360), the tax table (ADR 0005 d10),
contract document upload, supplier hard delete,
editing or withdrawing a pending pricing rule / FX row (append-only: enter a new row with another date), any use of
`shared.job`, the `trip_case.status_changed` back-channel, CIS grant migrations, the frontend's custom domain (the ECS
service `aa-booking-dev-admin` serves `booking.lumiguides.it.com` since AA-911, root `frontend/`).

## AI boundary for high-risk advice (AA-820)

AA-Booking must not use AI to advise travellers on insurance (choice, underwriting or claims), financing or
instalments, refunds or claims decisions, or visas and immigration, unless a qualified staff member reviews each
recommendation, with authority to change it, before it is sent, **and** the traveller is clearly told that AI was
used. AI-drafted proposals and quotes stay behind the existing staff review before sending. Any traveller-facing chat
must disclose AI at the start of each session. Source: Anthropic Usage Policy high-risk use case requirements
(effective 12/11/2026). The same rule binds agencies through clause .3(8) of the tenant AI Schedule v1.0 (root
`docs/legal/tenant-ai-schedule.md`, approved by the tech lead under root ADR 0019 b20; counsel reviews it before the
first paying agency, and a rewrite there is mirrored here). Today Booking makes no AI calls, so this is a rule for
future features. When a feature
needs AI it goes through CIS jobs (as the supply content writer does, AA-835) or the shared AI gateway core of
AA-CIS-App (`shared/aa_llm/`, vendored), so every call is budgeted and written to the shared ledger (root ADR 0009
decision 13); never a provider SDK called directly.

Booking has no AI calls; any future call goes through the shared AI core gateway (root ADR 0009: route, budget, one
ledger row per call), never a direct provider call. `backend/tests/unit/test_gateway_bypass.py` (AA-642 L6) fails CI
on a Bedrock / vendor SDK call, a vendor SDK import or a vendor endpoint in `backend/app`, `backend/scripts` or
`frontend/`.

## Staff admin frontend (AA-683)

- `frontend/` is a Next.js app for Booking staff (UI spec S236). The browser only talks to its own BFF.
- **Sign-in (AA-680 Phase 2): "Sign in with company email"** = Cognito WORKFORCE managed login on
  `staff-auth.lumiguides.it.com` through the confidential **booking-staff** client (authorization code + PKCE S256;
  `lib/cognito.ts`, ported from CIS `frontend/lib/cognito.ts`): `GET /api/auth/signin/cognito?next=…` →
  `GET /api/auth/callback/cognito` (state / nonce / iss / client checks, then `GET /booking/staff/me` decides: 403
  `no_booking_role` → no session, refresh token revoked, `/login?reason=no_booking_role`) → cookies `bk_access` (the
  access token; the cookie lives for the 12 h session) + `bk_staff_rt` (refresh token, path `/api`). `proxy.ts` sends a
  page whose Cognito token is under 2 min from expiry to `GET /api/auth/refresh?next=…`; the BFF proxy refreshes
  itself (single-flight). `POST /api/auth/logout` revokes the refresh token and returns the Cognito `/logout` URL.
  Offered only on the registered host with the client secret set: the `booking-staff` client
  (`COGNITO_BOOKING_STAFF_CLIENT_SECRET`, from the task's secret `booking/dev/admin-web`) on `booking.lumiguides.it.com`;
  `next dev` adds `localhost:3001`. Any other host gets no company e-mail sign-in.
- **Preview sign-in: retired (AA-911, S272; root ADR 0006a A11 superseded by A13).** The fixed Preview host
  `booking-preview.lumiguides.it.com`, the Vercel alias `aa-booking-admin.vercel.app`, the Vercel project
  `aa-booking-admin` and the Preview-only `booking-staff-preview` client are gone. The API keeps the read-only cap for
  a client set through `COGNITO_BOOKING_STAFF_PREVIEW_CLIENT_ID` (`app/auth/staff.py`: any non-GET/HEAD/OPTIONS is
  403 `preview_read_only`; permissions limited to `PREVIEW_PERMISSIONS`), but the default is empty, so a token of the
  deleted client is 401.
- **Legacy CIS password bridge: retired (AA-911, S271).** `POST /api/auth/login` and the password form are gone;
  `proxy.ts` sends a browser that still holds `bk_cis_session` (or a non-Cognito `bk_access`) to `/login` with the
  cookies cleared, and the BFF answers 401 without a company e-mail session.
- `/api/booking/<path>` → `<BOOKING_API_URL>/booking/<path>` with the access token as Bearer. Tokens live only in
  httpOnly cookies. Booking roles of company sign-in profiles are read-only on `/staff` (set in CIS → Platform →
  Staff, API 409 `managed_in_directory`); Activate / Deactivate stays.
- **Pages follow capabilities (AA-1155 T7, root spec R4.5).** `lib/rbac.ts` `PAGE_RULES` name the capabilities that
  open a page (any of; empty = any signed-in staff member) and `canSeePage(me.permissions, path)` decides the shell,
  sidebar, command palette, bottom nav and dashboard; never the role name, so a custom role opens exactly the pages its
  capabilities serve. Each rule is the read capability of the API the page calls; `lib/rbacPermissions.test.mjs`
  proves every built-in role opens the same pages as the old role lists, with the backend matrix in
  `lib/rbac.permissions.fixture.json` (kept equal to `app/auth/staff.py` by `tests/unit/test_aa1155_frontend_fixture.py`).
  A sign-in refused with `custom_role_unavailable` lands on `/login?reason=custom_role_unavailable`.
- **One name per page (AA-1328, S300 UI audit J-15..J-17, M5).** The sidebar groups are Overview, B2B, Sales,
  Operations, Supply, Pricing (calculator, rules & FX, agency tiers, price setup, policy, seasons, holiday events),
  Catalog (from CIS), Admin; a nav entry's label is its page's h1 and its breadcrumb (`ui/local/nav.tsx` `pageTitle`),
  in sentence case ("Trip cases", "Audit log"), and a route has one entry (the former "Partners" / "Settlement" pair is
  "Agency billing"); `lib/navPageNames.test.mjs` reads the nav source and each page's PageFrame title and metadata.
  The audit log's ChangeDiff reads a status with the words of the record's own page, for suppliers, departures,
  agency invoices and agency payments too (`ui/booking/auditStatusLabels.ts`, kept equal to those pages by
  `ui/booking/audit.test.mjs`).
- UI kit (AA-994 S4b, root ADR 0016): `frontend/ui/core/` is the kit core, a byte copy of AA-CIS-App
  `frontend/app/_kit/core/` written by the root `tools/kit/kit-sync.sh` and pinned in `frontend/kit.lock.json`; it is
  never edited here (the kit-sync bot opens the sync PR after a CIS core change). It carries the one `--aa-*` token set
  (`ui/core/tokens.css`, imported by `app/globals.css`), the primitives, Modal / ConfirmModal, Drawer, Toast, DataTable,
  PageFrame, Section, KpiTile, FilterBar + `useUrlFilters`, RowMenu, DateField, Money / DateText and the kit lint
  (`ui/core/eslint-kit.mjs`). `frontend/ui/local/` is the Booking staff shell (sidebar, topbar, bottom nav, ⌘K
  palette, staff context, nav, `shell.css`, the theme store bound to `bk_theme`; the sidebar state uses the core key
  `cis_sidebar`, carried over once from `bk_sidebar`). `frontend/ui/booking/` holds Booking components (Tailwind
  utilities on the same variables) and pure helpers; Booking-only CSS values are `--bk-*` (`ui/booking-tokens.css`).
  Pages import everything from `@/ui` (the barrel `ui/index.ts`; `ConfirmDialog` is the core `ConfirmModal`,
  `PageFrame` the core frame with the Booking wide column and gutter; `PageFrame bleed` for a detail page with an
  edge-to-edge header band). Frontend Build checks the copy (integrity,
  `--aa-*` definitions only in the core tokens, provenance of the lock's CIS commit on CIS main) and lints `app/**`
  and `ui/booking/**` with the kit `tailwind` preset at error, plus the staged rule `no-raw-form-control` (AA-994
  S6d: every form uses the kit `Field` / `Input` / `Select` / `Textarea` / `Checkbox` / `Radio` / `DateField`); no page
  writes a raw `<main>` (the pages outside the staff shell use `ui/local/StandaloneFrame.tsx`). Violations from before
  S4b live in `frontend/eslint-suppressions.json`, which may only shrink (S6d: hand-styled buttons and four hex shadows
  are what is left).
- Case workspace and proposals (AA-996 audit slice 4, S254): the case header names the customer, the sales agent and
  the date range with its length; Overview puts the trip facts (two columns, Edit pencil, approved total) in the main
  column, a custom trip's empty legs card is one line, the TripPlanner inquiry panel shows the client's message,
  budget, travel window, style and party when the snapshot carries them, and Countries falls back to `leg_countries`
  (`GET /booking/trip-cases/{ref}`: the CIS tour country of each keyed leg, then the countries of the inquiry's
  route-day places; read live, fail soft). AA-1013: the builder and the customer-style preview show "CIS has newer
  text for this tour" when an item's CIS day title moved on (the builder: "CIS now: …" per item and Refresh from CIS on
  a draft); an item that is not a day copy (a leg, a B2B line, one-day ones included) names its CIS tour; the preview's day column is a `minmax(0, 1fr)` track (it
  scrolled sideways by 257 px at 390). The Proposals tab rows have Preview / Send / Discard draft. A sent or
  approved version's price panel shows the saved total, channel, FX lock and dates and asks for no live quote; a
  read-only session's 403 on the quote (`e2e_read_only`, `preview_read_only`) is explained, not shown as a role
  problem. Approving a version with no items is 422 `version_empty`. Convert / Decline dialogs use the Modal footer.
- Compact density (AA-996, S254): pages import `DataTable` from `@/ui`, which is the Booking wrapper
  `ui/booking/DataTable.tsx` around the kit core table. From 768 to 1199 px CSS wide (zoomed laptops) cells are tighter, the
  sidebar is the icon rail, the page gutter is 20 px (`app/globals.css`, pure CSS) and columns marked
  `meta: { compact: "drawer" }` move into a row details drawer; at 1200 px and wider nothing changes.
- List and date pieces (AA-996 audit slice 1, S254): a list page passes its `FilterBar` to the table through the
  DataTable `filters` prop, which gives every list the Figma shape: row 1 search box + the table's Columns / CSV, row 2
  the filters (labels inline) + "Reset filters" (always drawn, disabled at the defaults). Every list page (a
  sidebar list and the Supplier bills and case Proposals tabs; not the small tables inside a detail page, tab or drawer)
  exports CSV (`enableCsv`; a display-only column gets an `accessorFn` with sorting off; `csv` on the wrapper when a
  cell groups two facts; the Countries grid uses `ExportCsvButton` in the bar's `tools` slot). Every Booking CSV goes
  through the wrapper's button: row tools (row menu, open link, details) are left out and every value passes the
  spreadsheet formula guard `ui/booking/csvCell.ts`. Dates are typed and shown en-GB through the kit
  `DateField` ("28 Oct 2026", day-first input; `ui/core/DateField.tsx` since AA-994 S4a/S4b; `DateField` from `@/ui` is
  `ui/booking/FormDateField.tsx`, the kit field with the kit control look, `size="sm"` next to small Inputs) and the Booking
  `TimeField` (24 h, `ui/booking/TimeField.tsx`) instead of the browser's
  locale inputs; the box always shows the value the page holds (an out-of-range day is passed up and marked invalid so
  the page's own checks block it; unreadable text is dropped on blur); date-only values ("2026-10-09") are formatted as calendar days (`ui/booking/dates.ts` `formatDay`,
  `DateText`), and ISO dates inside notification text are localised (`localizeIsoDates`). `npm run test:unit` runs the
  pure helpers' tests.
- Light table (AA-996, S254): `LightTable` from `@/ui` (`ui/booking/LightTable.tsx`, an ARIA table on a CSS grid)
  is the sanctioned exception to "DataTable for tables", only for short, fixed lists inside one record's card (the
  invoice's lines, payment schedule and payments): no pager, search or Columns menu, stacked rows under 640 px. Every
  real list (anything that can grow, be filtered or paged) uses `DataTable`.
- Auth hardening: `lib/safeNext.ts` (post-login target stays same-origin), `lib/sameOrigin.ts` (BFF writes, login and
  logout refuse cross-origin requests), `ui/booking/QueryProvider.tsx` (a 401 anywhere goes to `/login?next=…`; 4xx is
  never retried). The kit core `ui/core/Providers.tsx` is not mounted.
- Every route of UI spec §3 exists. Wave 1 pages, `/audit-log` (S237, over `GET /booking/audit-logs`) and
  `/pricing/rules` (S237, AA-810: rules + FX tabs, new-row drawers, Approve), `/suppliers` (S237, AA-822: list with
  KPIs, add / edit form with the CIS place typeahead, detail with Profile + Contracts + Rates tabs (AA-823: rates per
  contract, editable while the contract is a draft); Bookings / Bills tabs are frames), `/catalog/trip-plans` (S237,
  AA-679: list, detail with CIS days / photos tagged "From CIS", commercial drawer, "Use for trip case" modal; CIS
  photos load from the CIS public API, `lib/config.ts` `CIS_MEDIA_URL`), `/hotels` (S237, AA-823; AA-1325: the table
  by default with a Sellable column, the photo grid at `?view=grid`, the drawer `?hotel=HTL-…` a one-screen quick look,
  and the hotel page `/hotels/{HTL-…}` with tabs Overview (facts, CIS content, supplier photos, recent activity),
  Rooms, Suppliers and Rates) and `/services` + `/services/{SVC-…}` (S237, AA-823; AA-1326: a Sellable column and the
  same chip in the service header) read the real API; **supply records** (AA-1324 / AA-1325 / AA-1326, UI audit S300
  P3-B08): a hotel or a service is *sellable* when it is active (a service: and its supplier), a hotel has an active
  room type, and a rate is in force today; an add-on offer when it is published and the API lists nothing missing
  (`frontend/lib/supplyReadiness.ts`). The supplier page has a readiness strip under its header on every tab
  (contract in force and its end, warned inside the Pricing > Policy window `contract_expiry_alert_days`; rates in force
  today; bank account, only for a bank account reader; supplier bookings still `pending`), from the `readiness` block
  of `GET /booking/suppliers/{ref}` (`app.suppliers.service.readiness`); Recent activity on the supplier, hotel and
  service pages shows the newest 5 rows with "Open in audit log"; the supplier form has a contents rail, a bottom
  action bar ("N field(s) need attention", an edit's changed fields) and focuses the first field in error; AA-986 L5: Trip plans has a "Show: Orphaned plans" filter (KPI tile + table of plans whose tour left
  the catalog, with reason and what is attached; a paused tour is not listed; AA-1327: now the "Left CIS" segment),
  AA-1327 (S300 UI audit): the Trip plans list opens on **Sellable**; segment tabs with counts replace the KPI strip
  and the Status / Show filters: Sellable · Ready to make sellable · Needs prices (both from the price workbench next
  step, `GET /booking/catalog/trip-plans?stage=ready_to_sell|needs_prices` and `/facets?stages=true`, `pricing.read`;
  `price_workbench.STAGES`) · Not for sale · Left CIS · All tours (URL key `seg`; `show=orphaned` / `sellable=no` still
  open their segment); the plan page is Booking-first: tabs Selling (commercial panel, price matrix, agency terms),
  Departures, Hotels & services, then the CIS Tour content / Day by day / Photos, and one primary in the header (Make
  sellable for a priced plan off sale, Set up prices for one without prices, none for a sellable plan), the case page flags each leg whose tour
  is retired / out of the catalog and shows an alert box for them (a pause carries no staff flag, ADR 0015), and the bell labels `tour.retired` / `tour.reinstated`; AA-975: `/b2b-desk` (Operations → B2B desk: KPI tiles, an "On
  request" tab with SLA badge, Accept / Decline (reason code), and a "Departures & incidents" tab with Flag incident /
  Clear; the bell's `b2b.on_request` opens it; AA-1322: the "Inbox" tab first and by default, kind chips with counts,
  "Waited longest" / "Due first", a detail drawer per row, the bell opens `?tab=on-request`; Agency bookings at
  `/agency-bookings`); the proposal
  item drawer can book a room type or service (its net defaults from the rate); AA-835 S4: the hotel drawer and the
  service Overview show "Customer content (From CIS)" (status, published text and photos, "Edit in CIS" = the
  `NEXT_PUBLIC_CIS_ADMIN_URL` origin + the path CIS serves; hidden while the API sends `content: null`) and "Supplier
  photos" (upload, usage rights, remove: `supply.write`; every photo is re-encoded in the browser first (no EXIF
  reaches S3; downsized to at most 3 MB), and the BFF lets only that upload route carry up to 4.4 MB of body, under Vercel's 4.5 MB limit); the proposal builder and
  preview show the published description under an item that books supply; AA-682 S1: the case page has a
  **Suppliers** tab (Generate from the approved version, Add booking, Mark as requested, Confirm with the supplier's ref
  and on a B2C case a voucher / confirmation file (PDF as is, photos re-encoded; the BFF lets `POST ops-files` carry the
  same 4.4 MB as photo uploads), Declined, Cancel, Change with supplier; documents download through a 5-minute link),
  the header shows the supply badge ("Suppliers n/m" or "Confirmed & Booked"), "Change status" never offers a post-sale
  status, the supplier **Bookings** tab lists its bookings (link to the case), the dashboard has a "Supplier answers
  pending" tile, and the B2B desk links a line covered by a supplier booking to the case instead of Accept / Decline;
  AA-1318 (root ADR 0025 slice 4): the landing page is **Today** (`/today`; `/` answers 307 to it with the query kept,
  in `proxy.ts` so the redirect carries the nonce CSP): "Needs you now" (kit NeedsYouNow over the My work summary read
  with `?items=5`, bands Late / Due today / Waiting / Keep an eye on; a queue whose items all came is drawn by name,
  a larger one is one row with its filtered link, `lib/todayRows.ts`), then at most four KPI tiles (Profit for trips
  this month with the costed-only flag `profit.read`, In progress, Proposals sent, Supplier answers pending, Inactive
  staff, in that order by capability; S309: Supplier answers pending opens `/suppliers?bookings=requested`, the same
  requested bookings of open cases, `open_case=true` on the list), the price setup card ("N sellable of M served tours (K not served)", step
  "Ready to make sellable"; the price setup page says "Sellable" for done) and the sales block. My work v2
  (`open_items.v1`, `app/my_work_open_items.py`): each tile also answers `band` (late / due_today / decide / do /
  watch), `severity`, `late` / `due_today` (from the tile's own due column, ops time zone `b2b_ops_timezone`; null
  when the queue has no due date), `due_at`, `counts_toward_total` (false only for the self-approvals) and with
  `?items=N` (0-5) the first named items, read with the list's WHERE (on-request lines by answer deadline). Overdue
  trip checks (the tiles and the /trip-checks Overdue badge) count only trips that have not departed, and the Overdue
  tab lists them with `upcoming=true`; my open cases needs `trip_case.write` (AA-1318). AA-1394 (root ADR 0025
  decision 5, Note S308): the **business owner's Today**. `GET /booking/today/owner` (`app/owner_today/`, contract
  `owner_today.v1`, read-only, no cache) answers `viewer` = `business_owner` (her CIS `is_business_owner` marker,
  `app.auth.self_approval.is_business_owner`, read server side and uncached, fail closed), `preview` (`?preview=true`
  from a holder of the platform owner marker `is_owner`, never from a Preview-only, inactive or view-as session; the
  page asks for it with `/today?view=owner`) or null (only `{contract, viewer, as_of}`, nothing else is read). For a
  viewer it adds `decide`, the "Only you decide" queues in order (supplier payouts `payout.write`, supplier bills
  `bill.approve`, supplier bank changes `supplier_bank.approve`, all three counted by the My work tile's own counter;
  agency terms clauses `terms_clause.approve`, the drafts she did not last edit; agency prices `pricing.approve`, the
  tier discounts, rate cards and assortment rules the staff lists mark pending with `can_approve`; billing-detail
  changes `billing_config.approve`, count only), each with up to 5 named rows (`{id, kind, ref, label, detail, amount
  {value, currency, usd}, change {before, after}, since, due_at, href}`; a bank account only as bank name and last 4
  digits), `funnel` (quotes, holds and agency trip cases of the calendar month, `b2b_desk.read` + `trip_case.read`; the
  booked count uses the case list's WHERE), `sellable` (per country from the price workbench rows, `pricing.read`) and
  `pilots` (the B2B partners of the pilot tenants with holds, bookings and invoices open / overdue,
  `agency_billing.read`). A row opens a drawer (the bill drawer, the supplier's bank card, or a price / clause card
  whose Approve posts to the row's own approve endpoint, which re-checks everything); nothing on the page approves from
  a row. Money this month = the Today profit tile (costed-only flag) plus revenue, cost and overdue agency invoices.
  The "Tour content to approve (CIS)" row links to the CIS review queue without a number until the cross-app counts
  ship. Her sidebar leaves out the engineering entries (Staff, Roles; `NavEntry.engineering`), display only. Before AA-1318 (the band on
  the dashboard), AA-1159: the dashboard opened with a **My work** band (`GET /booking/my-work/summary`,
  `app/my_work.py`): one tile per
  work queue the caller's capabilities allow, never per person (my open cases `trip_case.read`, overdue trip checks
  `ops.read`, open on-request lines `b2b_desk.read`, supplier bills overdue / due soon `bill.read`, agency invoices
  overdue `agency_billing.read`, supplier contracts ending soon `supply.write` (AA-1177, the policy window
  `contract_expiry_alert_days` as `days`); "To approve or pay": supplier bills to approve `bill.approve`, to pay `payout.write`,
  agency payments to approve `agency_payment.approve`, stop-sales to review `stop_sale.approve`). The approval tiles
  count only what the caller may act on (maker-checker: never a bill they entered or last changed, a payment they
  recorded, a stop-sale they entered or asked to end), through the same `approvable=me` filter of `GET /supplier-bills`
  and `GET /agency-payments` ("Entered by" / "Recorded by" on their pages) and `review=me` of
  `GET /supply/restrictions`, whose `review=waiting|me` lists the stop-sales waiting for a second person across every
  contract (page **/stop-sales**, Supply group: approve / reject, approve lifting). AA-1408: a pending stop-sale is in
  effect from the moment it is entered, so it waits (list and tile) only while its `date_to` is on or after today in
  the ops time zone (`b2b_ops_timezone`, bound as a date); `review=past` lists the pending ones whose dates are over
  (the page's "Past dates (nothing to decide)" view; still decidable); an end request waits whatever its dates. The
  page's section reads "In effect · waiting for a second look". Nothing is decided or written by itself. Each tile is a count, the oldest item or the earliest due date,
  and a link to its list with the filter it was counted with: the count runs that list's own WHERE (`bill_filters.bill_filter`,
  `case_filter`, `invoice_filter`, `payment_filter`, `restriction_filter`, trip checks `COUNT_WHERE` + `OVERDUE`, desk
  `STATE_WHERE`), so
  the tile equals the list total. "Due soon" is the `supplier_bill.due` reminder's window (policy
  `supplier_bill_due_soon_days`), also a `due_soon` filter of `GET /supplier-bills` and "Due: Due soon" on /billing.
  A role with no tile capability gets 403 and no band; a tile it cannot read answers `available: false`. The band
  links "CIS: My work" (`/admin/my-work`) for a person with a CIS role. AA-1190 (My work slice 1): every staff member
  starts at the dashboard, so My work is the landing page; approvals come first, then the work queues, and the tiles
  with nothing waiting fold into one line ("Nothing waiting in N queues"). Overdue trip checks split into the caller's
  own (`owner=me`, `ops.read`) and the unowned ones (`owner=none`, `ops.write`); more approval tiles: price versions to
  approve (`price_version.approve`, `GET /catalog/price-versions?status=pending&approvable=me`, opened on the price setup
  page with `?pending_versions=me`), add-ons to publish (`addon.approve`, `/add-ons?approvable=me`), season changes
  (`season.approve`, `/pricing/seasons?approvable=me`) and holiday event changes
  (`/pricing/holiday-events?approvable=me`), each only the changes the viewer may approve (never their own, unless the
  business owner may self-approve). The price setup makers (`price_version.write` + `pricing.read`) also get a
  **Price setup progress** card (`GET /booking/my-work/price-setup`: the trip plans per next step of the price
  workbench, each step opening `/pricing/workbench?next_step=<step>`). Below My work the sales block is open for
  `trip_case.write` holders and folded under "Sales overview" for the others; the Inactive staff tile follows
  `staff.admin`;
  AA-682 S2: **/trip-checks** (checks across the open sold cases, filters status / due / owner / check / search, the
  check drawer, the latest daily lifecycle runs) and the case **Checks** tab (derived checks, standard + custom checks,
  Add check, the same drawer; emergency contact fields on a B2C trip only); AA-1323: /trip-checks opens "By trip", the
  readiness board (tabs Needs attention / Ready / All with counts, a row per upcoming B2B trip: departure and days to
  go, checks resolved, open and overdue, next due, suppliers, opening the case's Checks tab); "All checks" is the
  check list, and a URL with a check-list filter (`status`, `due`, `owner`, `check`: the Today tiles) opens it
  (`ui/booking/tripReadiness.ts`); **/departures** is a capacity timeline (an ARIA grid, a row per trip plan, a column
  per day, a block "sold/capacity" per departure outlined by its state, one tab stop and arrow keys; the plans as a
  list on a phone) or the table; the
  other wave 2/3 pages render their layout frame with "Coming in wave N". Each nav entry in
  `frontend/ui/nav.tsx` carries its own `shipped` flag (set it when that page reads the API), so pages ship one at a
  time. The UI spec lives in `docs/ui-spec.md` (AA-683).
- Environment (server): `BOOKING_API_URL` (default: the Dev execute-api stage), `CIS_API_URL` (default: the live CIS
  API), `COGNITO_BOOKING_STAFF_CLIENT_SECRET` (secret, Production target; unset = no company sign-in),
  `COGNITO_BOOKING_STAFF_PREVIEW_CLIENT_SECRET` (secret, Preview target only, AA-911), optional
  `COGNITO_BOOKING_STAFF_CLIENT_ID` / `COGNITO_BOOKING_STAFF_PREVIEW_CLIENT_ID` / `COGNITO_WORKFORCE_DOMAIN` /
  `COGNITO_WORKFORCE_ISSUER` (Dev defaults in code).
  Public: `NEXT_PUBLIC_CIS_ADMIN_URL`. Staff never sign in with Google (ADR 0006a A9): the AA-703 Google placeholder is
  removed.
- Frontend on Vercel: retired (AA-911, S272). `vercel-deploy.yml`, `frontend/vercel.json`,
  `.github/scripts/check_security_headers.sh`, the per-PR previews and the `preview-signin` label are gone. Per-PR UI
  evidence is the required check `Visual (next start, mocked API + kit gallery)` (root ADR 0019 d23 R7).
- Frontend on ECS (AA-911, root ADR 0019 d23): the app runs as the `booking-admin` container (port 3001) of
  its own service `aa-booking-dev-admin` (AA-CIS-Infra `modules/environment/staff_web.tf`, S271 amendment of ADR 0019
  d23: one service per staff app; the CIS admin is a separate service). `.github/workflows/deploy-admin-dev.yml` builds `frontend/Dockerfile` (Next standalone, only when
  `NEXT_OUTPUT=standalone`) on an arm64 runner, pushes `aa-booking-dev-admin:<sha>`
  (IMMUTABLE), copies the latest revision of family `aa-booking-dev-admin` with only the image of `booking-admin` swapped (env and secrets from that revision;
  any other container of the family is kept as it is: AA-1060, the non-essential WordPress test site sidecar `test-wp` that
  AA-CIS-Infra `modules/environment/test_wp.tf` adds; the deploy requires exactly one essential `booking-admin`), rolls the service
  and checks `https://booking.lumiguides.it.com/api/healthz` answers this commit from ECS (resolved to the ALB on the
  runner through `vars.STAFF_WEB_ALB_DNS`); `booking.` points at the shared ALB since the cut-over (root runbook
  `docs/ops/runbooks/staff-web-ecs-cutover.md`). Behind the ALB the standalone server's `request.url` /
  `nextUrl` name its bind address (`https://0.0.0.0:3001`), so the auth redirects use a relative Location
  (`lib/redirect.ts`) and `lib/sameOrigin.ts` takes the public origin from `Host` when `X-Forwarded-Proto` is https.
- Security headers (AA-879; AA-1111 S284 after the ZAP baseline): the same set as the CIS admin
  (`frontend/lib/securityHeaders.ts`): HSTS (two years, sub-domains, no preload), `nosniff`, `X-Frame-Options: DENY`,
  `Referrer-Policy`, `Permissions-Policy`, `Cross-Origin-Opener-Policy: same-origin` from `next.config.ts`, and a full
  CSP (`default-src 'self'`, scripts only with a per-response nonce + `'strict-dynamic'`, `style-src` keeps
  `'unsafe-inline'` for the kit's inline styles, images from any https host, `connect-src` self + the Sentry DSN
  origin, `frame-ancestors 'none'`). `frontend/proxy.ts` sends it with the nonce on every path but `/api/*` and the
  build chunks (static files pass without the session gate, `isStaticFile`); `app/layout.tsx` puts the nonce
  (`x-nonce`) on the restore scripts; `/api/*` and `/_next/*` get the policy without a nonce. The API adds `nosniff`
  + HSTS to every response (`backend/app/observability/security_headers.py`) and uvicorn runs with
  `--no-server-header`. Every deploy checks the admin set on the production host through the public smoke below.
- Public smoke (AA-993 V5): after a verified deploy the job `smoke` of `deploy-admin-dev.yml` runs the Playwright project
  `smoke-public` (`frontend/e2e/smoke-public/`) against `booking.lumiguides.it.com` after the deploy: GET `/login` 200
  on the same host, the card and "Sign in with company email" render, no console error, no failed same-origin request,
  every `next.config.ts` header with its value. Signed out, no secret; screenshot artifact `booking-admin-smoke-public`.
  Job `result` is red unless config, deploy, verify and smoke succeeded (verify and smoke may skip only when the
  service runs no task). Job `visual-production` then runs `visual.yml` (public pages, report-only).
- Signed-in smoke (AA-910 design, built for AA-1073 / AA-1074; agent-run, no CI job yet):
  `frontend/e2e/SIGNED-IN-SMOKE.md`, specs `frontend/e2e/signed-in/` (Playwright projects `signed-in-setup` +
  `signed-in`, `npm run test:signed-in` with `AWS_PROFILE=aa365-sso`). E2E staff user
  `e2e-booking@e2e-mail.lumiguides.it.com`, group `booking-admin` only, email code read from the SES test mailbox
  (root ADR 0006a A10a); no password, no secret. Its session is read-only on every client: non-safe methods are
  403 `e2e_read_only` before any DB access (`app/auth/staff.py` `E2E_TEST_STAFF_EMAIL`), reads keep admin.
- Dev-only E2E write identities (AA-1087, root ADR 0006a A10e; agent-run, never CI): `e2e-booking-staff@`
  (`booking-sales`: send and confirm a supplier booking), `e2e-booking-maker@` (`booking-finance`: record an agency
  payment) and `e2e-booking-checker@` (`booking-finance`: approve or reject it), all on `e2e-mail.lumiguides.it.com`,
  codes in the MFA-admin-only mailbox prefix `inbound-admin/`. `app/auth/e2e_staff.py`, called from
  `current_staff`: refused outside `ENVIRONMENT` exactly `dev` (403 `e2e_not_allowed_here`, reads too), with any
  other group set (403 `e2e_scope`), on any write outside the identity's own allow-list (403 `e2e_read_only`, before
  any DB access), and on an allowed write whose record does not belong to an agency CIS marks synthetic (403
  `e2e_synthetic_only`, before the staff row sync or the route): `catalog.v_tenant_account_v1.is_synthetic` (CIS 401,
  contract tenant.entitlements.v1 1.6), fail closed when the column is missing. Reads keep the role's permissions.
  A10e-1 (S278 l18): the staff identity may also cancel a departure (PATCH `/booking/catalog/departures/{id}` with
  exactly `{"status": "cancelled"}`, else 403 `e2e_read_only`) only when that identity created it (the seeder), at
  least one agency hold has a line on it, and every agency with a hold line, an allotment (any state) or a departure
  fee on it is synthetic (a cancel ends every open allotment); that one request holds `trip_plan.write`
  (`Staff.e2e_grants`), which `sales` lacks.
  Fixtures: `python -m app.e2e_fixtures [--apply] [--run R] [--agency-tenant T | --any-synthetic]` (Dev only, DRY RUN
  by default, ECS Exec on the API task; default agency: the CRM's E2E agency, so its CRM opens the aa_cancel_case)
  makes per run a departure, a synthetic agency's booking on it (desk booking), a pending supplier booking on that
  case and an issued settlement invoice, through the services, as the staff identity.
  Smoke: `frontend/e2e/e2e-writers/` (Playwright project `e2e-writers`, `BOOKING_E2E_WRITERS=1`, dry run
  `BOOKING_E2E_WRITERS_DRY_RUN=1`, `BOOKING_E2E_FIXTURES=<seeder output>`). Removed at go-live with the A10 family
  (AA-1054).
  A10e-2 (AA-1091 S279, the pricing pair for the AA-1091 live check with SYNTHETIC prices): the maker is the CIS
  A10d address `e2e-cis-cs@` once the owner gave it the CIS Staff page "Pricing team" preset (groups exactly
  `cis-customer_success` + `booking-contracting`); the checker is `e2e-booking-pricing-checker@`
  (`booking-contracting`). Maker writes: PUT plan components, POST price-import (DRY RUN and import), POST
  price-workbench actions (body exactly `{"action": "make_sellable" | "make_not_sellable", "tour_keys": [...]}`), PUT a
  price version, POST its submit / withdraw, and approve / reject (which the service refuses, 403 `maker_checker`).
  Checker writes: approve / reject / withdraw. "Synthetic" is per plan: no agency CIS does not mark synthetic has a
  quote line (`tp:<plan id>`), a hold line, an allotment or a departure fee on it (`PLAN_SYNTHETIC_EXPR`); a price
  version also needs the E2E maker as its creator (`VERSION_SYNTHETIC_SQL`), so the checker decides only the maker's
  versions. The workbook import checks every tour key of the parsed file inside the route (`e2e_staff.check_import`,
  `Staff.e2e_writer`) and refuses a file with a Departures row (403 `e2e_read_only`).
  A10e-3 (AA-1091 S280, the synthetic supply the live check prices from): the maker also creates a supplier (body: a
  name starting `SYNTHETIC`, only `company_name`, `categories`, `country_code`, `destination_id`), its hotels and
  services (`supplier_id` = that supplier, marked name, facts only: no contact, address, note or link) and room types,
  imports its rate sheet (a draft contract) and deactivates the supplier, hotels and services (no reason body); the
  checker publishes or expires the contract (body exactly `{"status": "published" | "expired"}`; the maker may send it
  too, and the service refuses the draft's maker 403 `maker_checker`). A supply record is synthetic only when its
  supplier was created by the E2E maker and still carries the mark (`SUPPLIER_SYNTHETIC_SQL`; paths by UUID or
  `SUP-` / `HTL-` / `SVC-` code).
  A10e-4 (AA-1151 S289, the add-on live check): the maker also imports the activity catalogue of that supplier (POST
  `/booking/suppliers/{ref}/activity-sheets`, DRY RUN and import: services, draft add-on offers, one draft contract);
  the supplier is checked from the path and the route refuses a file with an activity title not starting `SYNTHETIC`
  or with inclusions text (`e2e_staff.check_activity_sheet`, 403 `e2e_read_only`). The checker publishes the contract
  (A10e-3); the A10h E2E owner, who wrote none of it, publishes the offers (the maker's own publish is 403
  `maker_checker`).
  A10e-5 (AA-1153 S289, the hotel-contract live check): the maker links its synthetic hotel to a second synthetic DMC
  (POST `/booking/hotels/{ref}/suppliers`; body `supplier_id`, optional `supplier_hotel_code` / `is_preferred`; the
  hotel from the path and the DMC from the body both the maker's synthetic supply) and enters a desk booking of that
  hotel's rooms (POST `/booking/b2b-desk/entries`: the agency reference starts `SYNTHETIC`, no price override, room
  lines `rt:` only, no departure, no room's own room type; the agency synthetic in CIS and every room type on a
  synthetic hotel all of whose DMC links are synthetic, one query `e2e_staff_supply.DESK_ENTRY_SYNTHETIC_SQL`). That one
  request holds `b2b_desk.book` (its `contracting` role lacks it). Checks in `app/auth/e2e_staff_supply.py`
  (`check_record`), body checks in `app/auth/e2e_staff_bodies.py`.
  A10e-6 (AA-1175 / AA-1158 S290, the band-change and payout live checks): the checker approves or rejects a Pricing ›
  Policy version (POST `/booking/pricing/policy/{id}/approve`, no body; `/reject`, body exactly a `reason` starting
  `SYNTHETIC`) only when it is a `price_pax_bands` version the A10h E2E owner proposed; the maker enters a supplier bill
  (POST `/booking/supplier-bills`: bill number starting `SYNTHETIC`, a trip case, no departure, no notes, plain lines)
  only for its synthetic supplier and a trip case of an agency CIS marks synthetic (the bk-045 line trigger holds each
  line to that supplier and case); the checker approves (no body) only a bill the maker entered and last edited, of
  that supplier, on a synthetic agency's case. No grant: `contracting` holds `bill.write`, `bill.approve` and
  `pricing_policy.approve`. Checks in `app/auth/e2e_staff_finance.py` (`check_record`).
  A10e-7 (S305, the full B2B pipeline E2E: supplier answer to final quote): the staff identity and the pricing maker
  record a supplier's answer to a booking request (POST `/booking/b2b-desk/supplier-requests/{ref}/answer`, id or
  `SR-` code; body the route's own fields with a `supplier_ref` starting `SYNTHETIC`, a decline without one) only when
  the request's supplier is the pricing maker's synthetic supply AND its agency is synthetic in CIS (one query
  `e2e_staff_supply.SUPPLIER_REQUEST_SYNTHETIC_SQL`); else 403 `e2e_synthetic_only`. No grant: `sales` and
  `contracting` hold `b2b_desk.write`. The route's audit row and `answered_by` name the identity.
  A10e-8 (AA-1383 S306, the B2B pipeline rehearsal's cleanup): the staff identity (not the maker) also withdraws such
  a request (POST `/booking/b2b-desk/supplier-requests/{ref}/withdraw`, no body; the same record check), the fallback
  when the agency's ended hold did not already close it. No grant: `sales` holds `b2b_desk.write`.
  A10e-9 (AA-1381 S307, the one-tour package price live check): the pricing maker also sends Quick add DMC (POST
  `/booking/suppliers/quick-add`; body exactly the five fields, `company_name` starting `SYNTHETIC`, `contact_email`
  on `example.invalid`, `payment_terms` only `basis` / `deposit_percent` / `due_days`; a new record, like the A10e-3
  supplier create, so the pending DMC is the maker's synthetic supply and its deactivate and activation by the checker
  follow the A10e-3 rule) and the package price (POST `/booking/suppliers/{ref}/package-price`, `?dry_run=true` too;
  body the route's fields with no `notes`; the DMC from the path is the maker's synthetic supply AND the body's
  `tour_key` is a synthetic trip plan by canonical UUID, the A10e-2 rule, AND the plan has no component other than a
  package of the maker's synthetic supply, since the publish relinks the tour's package and reprices it; a SKU or any
  other UUID spelling is refused). The checker's contract status change is record checked since A10e-9: the contract
  is the maker's synthetic supply's (A10e-3), and a publish also needs every tour its package rates relink to pass the
  same two plan rules at publish time (a real DMC's link made after the save, or a package grid row of a rate sheet
  import, is refused); an expire (cleanup) needs the contract only. Reachable: a catalog trip plan no real agency used
  and no other supplier prices (a real CIS tour included); its synthetic package link stays after the cleanup's
  expire (`trip_plan.package_set` audit rows name it). No grant: `contracting` holds `supply.write`. Checks in
  `app/auth/e2e_staff_supply.py`.
  A10e-10 (AA-1400, the review-sheet live check): the checker also sends the batch approve (POST
  `/booking/catalog/price-versions/approve-batch`, body exactly `{"items": [{"id", "diff_sha256"}, ...]}`) only when
  EVERY id is the maker's version of a synthetic plan (one query, `e2e_staff_pricing.VERSIONS_SYNTHETIC_SQL`; one real
  id refuses the request); the maker sends it too, as a probe the service refuses (403 `maker_checker`). The maker
  submits one import file (POST `…/{id}/submit-import-file`, body exactly `{reason}`) only when the path's version is
  its version of a synthetic plan and every open draft of that file is on a synthetic plan
  (`e2e_staff_pricing.FILE_SYNTHETIC_SQL`). No grant. Checks in `app/auth/e2e_staff_pricing.py`.
- Image scan (AA-879): Trivy in "Docker Build Check" fails on any fixable CRITICAL/HIGH finding (`ignore-unfixed`);
  accepted ones go into `.trivyignore` with a `# reason` line and `exp:YYYY-MM-DD` ≤ 90 days ahead.

## Working rules

- Trunk-based: branch → PR → 5 required checks (Lint, Security Audit, Unit Tests, Integration
  Tests, Docker Build Check) → human merge to `main`. Agents never merge.
- Commits: `feat|fix|chore|refactor|test|docs: <english>` + body `Refs AA-xxx` (never `Fixes` /
  `Closes`, never `[AA-xx]` in the subject).
- Everything in Git is English. Done = merged + CI green + Dev rollout COMPLETED + live
  `/booking/health/ready` verified (`aa-ship`).
- A new contract version: copy the root file byte-for-byte into `backend/app/contracts/`, pin its
  SHA-256 in `tests/unit/test_inquiry_contract.py`, accept every minor of the major (contract rule 2).
