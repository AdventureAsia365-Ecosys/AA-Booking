---
id: SEC-08-booking-agency-isolation
title: "AA-Booking per-agency data isolation review"
description: Every Booking route that can reach agency-scoped data, the evidence that it only answers the agency the request was proven to act for (or why only AA staff reach it), the guards that keep it so and the open findings.
type: report
status: active
owner: nghiep
audience: [engineer, agent]
applies_to: [aa-booking-api]
last_reviewed: 2026-12-26
review_every_days: 90
linear: [AA-1476, AA-1479]
related: [ARCH-06-booking, APP-05-booking]
---

# AA-Booking per-agency data isolation review

Go-live line DATA-05: before real agency data, every Booking read and write on agency-scoped data (trip cases,
quotes, holds, bookings, travellers, invoices, events) must be scoped to the agency. This page is the review of the
whole route table as of 24/12/2026 (row level security added on 26/12/2026) and names the guards that keep it true.

**Result: no leak found.** Every agency-facing route scopes its SQL by the partner (or the partner's tenant) that
`app.b2b.access` resolved from the authenticated caller, never by a value in the body or the path. Every other route
is reachable only by AA staff (who see every agency by design: AA's back office), or by a narrow non-agency caller
listed below. Since AA-1479 the database holds the same boundary a second time (see "Database fence"). Two
defence-in-depth findings are open (end of page); none is a leak today.

## Principals

| Caller | How Booking authenticates it | What decides the agency |
|---|---|---|
| A partner agency, through the AA-Partner (CRM) API server | Cognito M2M client credentials (`booking.b2b` scopes), verified by `app/auth/m2m.py`; the token's client must be the partner row's `m2m_client_id` | `X-AA-Tenant-Id` names the tenant; `app.b2b.access.require_scope` loads the active `booking.b2b_partners` row for it (403 `unknown_partner` otherwise) and hands the handler a `B2BContext` whose `partner_id` / `partner["tenant_id"]` every query uses |
| AA staff (back office) | WORKFORCE pool tokens only (`app.auth.identity_config.booking_staff_issuers`), `app.auth.staff.current_staff` and its permission gates | Not agency-scoped: AA staff serve every agency |
| A supplier (DMC) answering a request | The one-request link token (`X-Supplier-Link`), no identity | The token's own supplier request |
| CI deploy gate, CIS alerts catalogue, peer apps' work queue | Their own verifiers (see "Other routes") | No agency data |

Agency members never hold a WORKFORCE token (they sign in to the partner pool), and an M2M token is refused on staff
routes (`tests/unit/test_b2b_api.py::test_m2m_token_is_refused_on_staff_routes`), so an agency can only reach the
`/booking/b2b/v1` routes below.

## Agency-facing routes (`/booking/b2b/v1`)

Every connection these routes take acts for one agency only (`TenantBoundPool`, AA-1092 and AA-1479): the SQL filter
named in the table is the first control, row level security the second.

| Route | Scope | Scoping evidence |
|---|---|---|
| `GET /booking/b2b/v1/products` | read | Catalogue data; the agency's own assortment and DMC options by `ctx.partner_id` (`reads.list_products`) |
| `GET /booking/b2b/v1/assortment` | read | `assortment.for_partner(conn, ctx.partner_id)`: `WHERE r.partner_id = $1` |
| `POST /booking/b2b/v1/quotes` | quote | Writes a quote with `partner_id = ctx.partner_id` (`quotes.create_quote`); the replaced set is looked up `WHERE partner_id = $1 AND proposal_ref = $2 ...`; supplier requests and DMC picks by `ctx.partner_id` |
| `GET /booking/b2b/v1/fx-rates` | read | Approved rates: shared reference data, no agency data |
| `GET /booking/b2b/v1/price-parity` | read | Public "from" price; agency assortment check by `ctx.partner_id` |
| `GET /booking/b2b/v1/events` | read | `booking.outbox WHERE stream = 'b2b' AND partner_id = $1` (`events.list_events`) |
| `GET /booking/b2b/v1/departures` | read | Shared departures; free seats are an aggregate (held, sold and the other agencies' unused allotments are counted, never named) |
| `POST /booking/b2b/v1/holds` | hold | The quote is loaded `WHERE id = $1 AND partner_id = $2` (`holds._quote`, else 404 `not_found`); idempotent replays and re-hold counts `WHERE partner_id = $1 ...` |
| `GET /booking/b2b/v1/holds/{hold_id}` | read | `holds._find`: `WHERE h.id = $1 AND h.partner_id = $2`, else 404 `not_found` |
| `DELETE /booking/b2b/v1/holds/{hold_id}` | hold | Same lookup as get, then the release |
| `POST /booking/b2b/v1/holds/{hold_id}/confirm` | book | Same lookup (`FOR UPDATE`) before anything is written; creates the trip case and its travellers for that partner |
| `POST /booking/b2b/v1/holds/{hold_id}/extend` | hold | Same lookup (`FOR UPDATE`) |
| `POST /booking/b2b/v1/bookings/{booking_id}/cancel` | book | `cancellation.BOOKING_SQL`: `WHERE h.trip_case_id = $1 AND h.partner_id = $2`, else 404; the dry run reads the same row |
| `GET /booking/b2b/v1/bookings/{booking_id}/confirmation` | read | `confirmation.load(..., partner_id=ctx.partner_id)`: `AND h.partner_id = $2` on the id and on the case code; travellers are counts only, never names; JSON and printable HTML from the same document |
| `GET /booking/b2b/v1/bookings/{booking_id}/vouchers` | read | `vouchers.load` loads the confirmation above first (same partner filter), then the vouchers of that hold only; no traveller names, no prices |
| `POST /booking/b2b/v1/bookings/{booking_id}/lines/{line_ref}/reduce` | book | `amendments.HOLD_READ_SQL` / `HOLD_LOCK_SQL`: `WHERE trip_case_id = $1 AND partner_id = $2`, else 404; the idempotent replay is looked up by that hold |
| `GET /booking/b2b/v1/terms` | read | `booking.v_tenant_billing_status WHERE tenant_id = $1` with the partner's tenant; tour payment terms are shared data |
| `GET /booking/b2b/v1/invoices` | read | `app.agency_billing.invoices` filtered by `party_tenant_id` = the partner's tenant; drafts never listed |
| `GET /booking/b2b/v1/invoices/{number}` | read | Same tenant filter; another agency's number is the same 404 `invoice_not_found` as an unknown one |
| `GET /booking/b2b/v1/billing-status` | read | `booking.v_tenant_billing_status WHERE tenant_id = $1` (the partner's tenant) |
| `GET /booking/b2b/v1/add-ons` | read | Published add-ons; the agency's own price by `partner_id = ctx.partner_id` (`addon_list.list_addons`) |
| `GET /booking/b2b/v1/tariff` | read | The agency's own tariff by `partner_id = ctx.partner_id` (`tariff.build`); the CSV export is the same rows |

## Staff routes

All 423 route methods in the other 35 router modules (`addons`, `agency_billing`, `agency_pricing`, `b2b_desk`,
`b2b_desk_changes`, `b2b_funnel_lists`, `b2b_partners`, `catalog`, `finance`, `my_work`, `notifications`,
`operability`, `owner_today`, `package_price`, `price_versions`, `pricing`, `reference`, `rehearsal_set`,
`retention`, `role_tabs`, `staff`, `staff_roles`, `staff_view_as`, `supplier_bank`, `supplier_bills`,
`supplier_bookings`, `supplier_gate`, `supplier_profile_options`, `supplier_requests`, `suppliers`, `supply`,
`supply_model`, `tour_hotels`, `trip_cases`, `trip_checks`, `workqueue_settings`) depend on
`app.auth.staff.current_staff` (directly or through a permission gate). They serve AA's own staff, who work across
every agency (the B2B desk, trip cases, travellers and manifests, agency billing), so they are not agency-scoped and
need not be; what keeps agencies out is the token: WORKFORCE pool only, never an M2M or partner-pool token.

## Other routes

| Route | Caller and why it carries no agency data |
|---|---|
| `GET /booking/health` | Liveness, no data |
| `GET /booking/health/ready` | Readiness (schema version, database reachable), no agency data |
| `GET /booking/docs` | API docs page; staff sign-in outside local / test environments (`require_docs_access`) |
| `GET /booking/openapi.json` | The OpenAPI document; same gate as the docs page |
| `GET /booking/ops/deploy-gate` | CI deploy guard (`app.auth.ci.deploy_caller`): job counts only |
| `GET /booking/ops/checks` | The CIS alerts catalogue, with a WORKFORCE CIS admin token (`platform_reader`): the job check registry, no rows |
| `GET /booking/workqueue/v1/counts` | Other apps' staff (WORKFORCE CIS admin / CRM staff clients, own verifier in the handler): counts per queue, never rows or names |
| `GET /booking/supplier-link/v1` | A supplier with its one-request link token: that request only (AA-1411) |
| `POST /booking/supplier-link/v1/answer` | The same token: the answer to that request only |

## Database fence (AA-1479, migrations bk-049, bk-053, bk-111)

| Caller | Connection | Rows it sees |
|---|---|---|
| Every `/booking/b2b/v1` route, the partner lookup included | `TenantBoundPool`: `app.agency_scope` = `agency` and `app.tenant_id` = the agency | Its own agency's rows |
| The same with no agency set (a broken binding) | scope without a tenant; the pool also refuses to be built without an agency | None (AA's shared defaults aside) |
| Staff routes, every `booking.job` kind, the supplier link, ops routes | The plain pool, nothing set | Every agency, as before |
| Other apps (`cis_app`, `tripplanner`) | Their own sessions, through the contract views only | Every row of the view, as before |

- 49 tables have row level security enabled and forced: every `booking` table with an agency key and every table reached
  only through one. The list by kind of access, and the tables without a policy with the reason, are in
  [the migrations page](../context/migrations.md) (`bk-111`) and the header of the migration.
- An agency connection writes only what a B2B request writes (quotes, holds, trip cases, supplier requests, events). AA's
  registry, prices, allotments and payments are read only for it. Of its invoices it can only end the unpaid ones of its
  own cancelled bookings, which its cancel does (issued to void, a draft deleted); supplier bills, payouts, the
  settlement of a closed case (AA's margin), files, staff assignments and link tokens are not visible at all.
- Shared stock (free seats, allotments, rooms left) is counted over every agency by five database functions that answer
  totals; another agency's allotment comes back without its name.
- Limit: `audit_logs`, `notifications`, `job` and `supplier_orders` have no agency key and no policy, so an agency
  connection could still read them; no B2B route does.
- Limit: the application role sets the scope itself. The fence stops a forgotten filter, not somebody who can run SQL as
  `booking`.

## Guards

- `backend/tests/unit/test_aa1476_route_isolation.py` walks every router: a `/booking/b2b/v1` route must depend on
  `app.b2b.access.require_scope` and never on staff auth; every other route must depend on staff auth or be one of
  the "Other routes" above; and the two route lists on this page must equal the code's. A new B2B or open route
  therefore fails CI until it is reviewed here.
- `backend/tests/integration/test_aa1476_agency_isolation.py` (real PostgreSQL, role `booking`): two synthetic
  agencies on the same CRM client. Agency A books a trip, keeps a hold open and has an issued invoice; agency B gets
  the same 404 an unknown id gets on every get by id (holds, confirmation by id and by case code, vouchers, JSON and
  HTML), every update (release, extend, confirm, a hold on A's quote, cancel and reduce, dry run and real), and sees
  nothing of A's in the event feed or the invoice list; nothing of A's changes, and A still reads all of it.
- `backend/tests/integration/test_aa1479_agency_rls.py`: a **planted fault** cuts every agency filter out of the API's
  SQL; agency B still gets 404 on A's ids, lists only its own rows and changes nothing. Agency A's own cancel through
  the route still voids its booking's unpaid invoice. The control run without the
  scope does leak, so the test proves the fence and not the filter.
- `backend/tests/integration/test_bk111_schema.py`: a new `booking` table with an agency key, or a foreign key that
  leads to one, fails CI until it has its policies or a written reason; unfiltered reads and writes of two agencies
  never meet.
- Existing: `tests/integration/test_aa1092_b2b_tenant_binding.py` (every B2B statement runs on a tenant-bound
  connection), `tests/integration/test_aa1037_b2b_invoices.py` (invoice fields and cross-agency 404s),
  `tests/unit/test_b2b_api.py` (auth chain, M2M refused on staff routes).

## Findings (defence in depth; none is a leak today)

- **F1: row level security covered only `booking.b2b_partners`. Closed on 26/12/2026 (AA-1479, bk-111)**: see "Database
  fence". Go-live line GL-30.
- **F2 (open): one M2M client serves every agency.** Booking trusts the AA-Partner API server to send the tenant its
  member was proven to belong to (AA-Partner checks membership per request in `app.tenancy.tenant_tx` before it
  calls Booking with `X-AA-Tenant-Id`). A leaked CRM client secret would reach every agency's B2B data. Proposed
  go-live line: keep the CRM client secret on the secret rotation register and confirm the AA-Partner side in its own
  isolation review.
- **F3 (open, fenced by F1): shared loaders take `partner_id: str | None`, where `None` means "staff, every agency".**
  `confirmation.load`, `vouchers.load`, `dmc_choice` and `assortment` read `($n IS NULL OR partner_id = $n)`. Every B2B
  handler passes `ctx.partner_id`, which is always set, and the integration test proves the routes; a future B2B handler
  must never pass `None`. Since F1 closed, `None` on an agency connection still answers that agency's rows only.
