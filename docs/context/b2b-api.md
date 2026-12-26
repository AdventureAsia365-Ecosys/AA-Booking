# B2B API

> Detail page of [CONTEXT.md](../../CONTEXT.md): the partner agency API, contract `booking.b2b.v1`.
> Moved from CONTEXT.md on 15/12/2026 (AA-1353), unchanged except that relative links now start from this
> folder; edit it here and keep CONTEXT.md short.

## B2B API (AA-972; root ADR 0005a, ADR 0006b decision 7; contract `booking.b2b.v1`)

- **Caller**: AA-Partner's API server, client credentials of the Cognito M2M pool `aa-m2m-<env>` (resource server
  `booking.b2b`, scopes `read`, `quote`, `hold`, `book`). `app/auth/m2m.py` builds a second verifier from the same
  vendored module (the `scope` claim read as groups). No staff token is accepted on `/booking/b2b/v1`, no M2M token
  on staff routes. Refusals use the contract's Problem body `{error, message}`: bad / missing token 401
  `unauthorized`; a validly signed token of another client, a missing scope or a client that is not the partner's
  `m2m_client_id` 403 `forbidden`; no active `b2b_partners` row for `X-AA-Tenant-Id` 403 `unknown_partner`; not
  configured, JWKS never loaded or pricing data missing 503 `unavailable`; bad input 422 `invalid`.
- **Tenant binding (AA-1092, AA-1479; bk-049, bk-053, bk-111)**: every connection a B2B request takes comes from
  `app.b2b.access.TenantBoundPool`, which sets `app.agency_scope` (the session acts for an agency) and `app.tenant_id`
  (which one) at session level while the connection is held; they are cleared before it returns to the pool, the
  connection terminated if that fails. The partner lookup binds `X-AA-Tenant-Id`, the handlers the tenant of the partner
  the token was proven to act for. Under row level security such a connection sees only its own agency's rows in every
  table that carries them (also through the `bk_owner` views), so a partner query that forgets its `partner_id` filter
  still cannot see or change another agency's; a scope without a tenant reads nothing. **Shared stock** (free seats,
  allotments, rooms left) is counted over every agency by the bk-111 functions (`app.b2b.departures`,
  `app.supply.availability`), which answer totals only: never count it with a query of your own on a B2B connection.
  Staff routes and jobs use the plain pool, bind nothing and see every agency.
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
