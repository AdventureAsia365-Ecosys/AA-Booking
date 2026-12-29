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
  (granted in CIS → Platform → Staff). No other issuer is accepted: the CIS bridge
  token (ADR 0004 O1) ended with AA-911 (S271) and its code was deleted with AA-1054 (S327). Booking keeps only a thin staff profile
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

## Detail pages

This file is the short entry point (AA-1353: it had grown to 4,345 lines, 460 KB). The detail moved, unchanged, to
[`docs/context/`](docs/context/); read the page of the area you change before designing or changing code there, and
update that page in the same PR as the code. A section that code or another document names as CONTEXT.md "<heading>"
is on the page whose row lists that heading.

| Page | What it holds | Sections, as headed in the old file |
|---|---|---|
| [Repository layout](docs/context/layout.md) | The annotated tree of `backend/`, `frontend/`, `migrations/` and the scripts | Layout |
| [Runtime, releases, logs, e-mail and health](docs/context/runtime-and-ops.md) | The request path, releases, logs and request ids, e-mail, the retired B2C part and the health contract | Runtime and request path; Releases (AA-891); Logs, request ids and errors (AA-871); E-mail (AA-811); The B2C part is retired (AA-1046; AA-1034 R0 and AA-1037 before it; root ADR 0019 d8); Health contract (ADR 0004 decision 9) |
| [Staff authentication, permissions and approval rules](docs/context/staff-auth-and-approvals.md) | Staff sign-in, roles and permissions, and the approval rules of the three-person team | Staff authentication and permissions (AA-680; root ADR 0006 / 0006a, ADR 0004 O1); Approval rules for a three-person team (AA-1158 part 1, bk-064; tech lead S285 Q4 / Q5 / Q9) |
| [B2B API](docs/context/b2b-api.md) | The partner agency API, contract `booking.b2b.v1` | B2B API (AA-972; root ADR 0005a, ADR 0006b decision 7; contract `booking.b2b.v1`) |
| [Tour price chain, agency price tiers and assortment](docs/context/pricing.md) | The tour price chain, agency price tiers and the per-agency assortment | Tour price chain (AA-1029; root ADR 0005 d3 / d6 / d7, ADR 0019 b15); Agency price tiers (AA-1030, bk-043; root ADR 0019 b15); Agency assortment (AA-1189 D2, bk-079; S295 pricing decision D2, root ADR 0019 b15 amended S299) |
| [Trip checks, cases and supplier bookings](docs/context/trip-cases-and-supplier-bookings.md) | The trip case lifecycle with its checks, supplier bookings and the supply track | Trip checks and the case lifecycle (AA-682 S2, bk-027; S252 design §3.2, §4, §9); Supplier bookings and the supply track (AA-682 S1, bk-026; S252 design §3.1, §4, §5); Invoices and manual payments (AA-682 S3, bk-028): retired (AA-1046) |
| [Supply model, add-ons, hotel contracts and the supplier pack](docs/context/supply-model.md) | Contract terms, restrictions, stop-sale, child prices, add-on offers, hotel contracts through DMCs and the supplier pack | Supply model: contract terms, restrictions, stop-sale, child prices (AA-1145, bk-060; S285 advisories T12, B4, B7, B8, T7, T13); Add-on offers: optional activities per place and day (AA-1151, bk-068; S285 advisories PR-29 B1, B3, B4, T7); Hotel contracts through DMCs (AA-1153 part 1, bk-069; S285 advisories r2 hotels T8, T9, T10, T11, B7; Jira PR-30); Supplier pack (AA-1187 step 2; tech lead S295: two packs for the price setup maker) |
| [Supplier bills, payouts and finance](docs/context/supplier-bills-and-finance.md) | Supplier bills and payouts, FX-normalised costs, departure shared costs, purchase orders and profit | Supplier bills and payouts (AA-682 S4, bk-030; S252 design §3.4, §4, §5, critic B4, B6); Finance: FX-normalised costs, departure shared costs, purchase orders, profit (AA-1074, bk-045) |
| [Supplier requests, AA confirmation and the final quote](docs/context/supplier-requests-and-quotes.md) | Supplier requests before the agency quotes, AA confirming after the suppliers, the final quote and changes after confirmation | Supplier requests before the agency quotes (AA-1357, bk-081; Jira PR-33 pipeline steps 1 to 3); AA confirms only once the suppliers confirmed (AA-1358; Jira PR-33 pipeline step 3 to 4); The final quote from the suppliers' confirmed nets (AA-1359, bk-083; Jira PR-33 rule R3, step 3 to 4); Changes after AA confirmed (AA-1365, bk-095; S302 gap analysis 2.3) |
| [Agency booking operations](docs/context/agency-booking-operations.md) | Staff agency bookings, vouchers, cancellations and the retired customer payment routes | Agency booking operations (AA-1075, bk-047; S275 study items bk-11..bk-15, bk-18); My Payments: customer routes (AA-682 S5, contract `booking.customer.v1`): retired (AA-1046) |
| [Deferred work (`booking.job`) and tenant erasure](docs/context/jobs-and-erasure.md) | The `booking.job` kinds and the tenant erasure flow | Deferred work (`booking.job`, O3/O9); Tenant erasure (AA-1093 L3, bk-057; root plan `docs/audits/2026-11-13-S279-session/aa1093-plan.md` Part 2) |
| [Database rules](docs/context/database-rules.md) | How migrations ship, the owner and runtime roles, the migration guard, isolation from CIS and the column tags | Database rules |
| [Migrations `bk-001` onwards](docs/context/migrations.md) | One section per migration file: what it adds and what it needs | `bk-001` to `bk-098`, one section per migration (the migration guard reads none of them) |
| [Out of scope today](docs/context/out-of-scope.md) | What Booking deliberately does not do yet (payment provider, e-invoice API, customer e-mail and more) | Out of scope today |
| [Staff admin frontend](docs/context/staff-admin-frontend.md) | The Next.js staff admin: sign-in, BFF, pages and checks | Staff admin frontend (AA-683) |

## Rules agents must not break

- Migrations are `migrations/NNN_*.sql` (key `bk-NNN`): the migration guard must pass; never a password, LOGIN or a
  grant outside schema `booking`; applied only by AA-CIS-Infra (the bot copy, then Migration Apply; DB Migrate only for
  a destructive file), never from a laptop. Expand or contract (root ADR 0017), the owner role and the guard:
  [database rules](docs/context/database-rules.md); one section per file: [migrations](docs/context/migrations.md).
- A new personal, commercial or credential column ships its tag in the migration that creates it (DM-6.1,
  [database rules](docs/context/database-rules.md)).
- DB access: asyncpg, plain SQL, `ssl="require"`, as role `booking`. Table and column names come from the migration
  files or `AA-Ecosys/docs/architecture/db-schema-reference.md`, never from memory.
- Who may do what: read [staff authentication and approval rules](docs/context/staff-auth-and-approvals.md)
  before changing a staff route, a role or an approval.
- Underscore environment variable names are set by Terraform (AA-CIS-Infra) or the orchestrator, not by hand-written
  scripts here.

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

## Working rules

- Trunk-based: branch → PR → 5 required checks (Lint, Security Audit, Unit Tests, Integration
  Tests, Docker Build Check) → human merge to `main`. Agents never merge.
- Commits: `feat|fix|chore|refactor|test|docs: <english>` + body `Refs AA-xxx` (never `Fixes` /
  `Closes`, never `[AA-xx]` in the subject).
- Everything in Git is English. Done = merged + CI green + Dev rollout COMPLETED + live
  `/booking/health/ready` verified (`aa-ship`).
- A new contract version: copy the root file byte-for-byte into `backend/app/contracts/`, pin its
  SHA-256 in `tests/unit/test_inquiry_contract.py`, accept every minor of the major (contract rule 2).
