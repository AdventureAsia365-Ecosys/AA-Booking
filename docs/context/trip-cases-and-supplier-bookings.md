# Trip checks, cases and supplier bookings

> Detail page of [CONTEXT.md](../../CONTEXT.md): the trip case lifecycle with its checks, supplier bookings and the supply track.
> Moved from CONTEXT.md on 15/12/2026 (AA-1353), unchanged except that relative links now start from this
> folder; edit it here and keep CONTEXT.md short.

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
- **Case close and settlement** (AA-1364, bk-108; PR-33 step 10; `app.ops.case_close`): a `completed` B2B case with a
  confirmed hold is **closed** by finance or the administrator (`trip_case.approve_close`, approve class: never a custom
  role) once every supplier bill of the case (by `trip_case_id` or a line on one of its supplier bookings; cancelled
  aside) is `paid`, every supplier booking AA owes money for is billed (else `supplier_not_billed`: a `confirmed`
  booking, or a `cancelled` one with a `supplier_cancel_fee`, that no line of a live bill names; the fee is billed by a line on the
  cancelled booking, bk-110; a zero amount owes nothing, an unknown net blocks, a departure's shared booking belongs to no case), the agency is invoiced for the whole booking (a `full` line, `deposit` + `balance`, or lines adding
  up to the booking total; else `agency_not_invoiced` / `agency_not_fully_invoiced`) and every agency invoice line of
  its hold is on a `paid` invoice. `POST
  /booking/trip-cases/{ref}/close` stores one row of `booking.trip_case_closures` (append-only, one per case) and an
  audit row `trip_case.closed` without the money (the case activity feed is `trip_case.read`; the amounts stay
  behind `profit.read`); a new supplier bill on a closed case (or a line on one of its bookings) is 409
  `trip_case_closed`, and so is confirming a supplier booking of it or recording a supplier's cancellation fee; otherwise 409 `case_close_blocked` in staff wording with `open_bills`, `unbilled_bookings`,
  `open_invoices`, `fx_missing` and `reasons` (or `case_not_completed`, `case_already_closed`, `not_a_b2b_booking`).
  The margin is computed from stored money in the case currency: `received` (paid agency invoice lines of the hold,
  before tax) - `supplier_cost` (paid bills, in full: AA never absorbs a supplier fee, so a loss is stored as a loss;
  a bill without a trip case counts only its lines on this case's bookings) - `shared_cost`
  (`v_case_profit.shared_cost_usd`: billed share where billed, else planned). Other currencies go through USD, each at the rate of its own currency: a bill's own
  snapshot rate, the rate locked on the quote for the quote's currency only, else the approved rate in force today
  (ops time zone), the case currency included when it differs from the quote's; every currency without a rate is named
  in `fx_missing` and blocks the close; `fx_basis` keeps the rate used per currency and every amount counted. No threshold or tolerance. `GET …/close` (`profit.read`) answers the stored closure, or the
  blockers and the margin a close would store; the Suppliers tab shows it as the "Close and settle" card. The status
  stays `completed` (a closure row, not a new status); the bk-108 guards then refuse a new bill on the case, a new bill
  line on one of its bookings and a status / amount / currency change of its bills, a bill without a trip case with a
  line on the case included (a voided payout too).
- **Trips waiting to close** (AA-1364 scope item 2; `app.ops.close_queue`): `GET /booking/trip-cases/close-queue`
  (`trip_case.approve_close`, the close's own permission; `reason`, `q` part of the case code, paged) lists every
  completed B2B case without a closure, oldest end date first, each with the close's own check (`case_close._evaluate`,
  no second copy of the rule): `reasons`, `open_bills` and `unbilled_bookings` (code, supplier, amount), `open_invoices` (number), `fx_missing`
  and `ready` (nothing blocks); `counts` = all, ready and each reason under `q`. Every waiting case is evaluated per
  call (a few reads each), so the filter and the counts see the whole queue. No age threshold. UI: the "To close" tab
  of `/cases` (finance, admin), with the close button on a ready row.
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
- **The case workspace of a sold B2B trip** (AA-1319, frontend only; `ui/booking/caseNextStep.ts`): the header names
  the one **next step**, first match wins: create the bookings still bookable, request the `pending` ones, answer the
  agency line on the B2B desk (a `line_not_confirmed` component or a `desk_open` blocker), record the answers of
  `requested` bookings, resolve the other readiness blockers, reconfirm, else "Nothing waits on you now"; a completed
  trip not closed yet asks to be closed (`trip_case.approve_close` + `profit.read`). Its button only opens the place;
  without the step's permission (`ops.write`, or `b2b_desk.write` for the desk) the sentence stands alone; without
  `ops.read`, while loading or on a failed read there is no step. The progress has five steps (Agency confirmed,
  Suppliers confirmed n/m, Ready to travel, On trip, Completed; `ui/booking/b2bSteps.ts`): the supplier step is done
  only with supply `booked` / `none`, and shows "open again" when supply reopened. On the Suppliers tab staff select
  many lines and "Request selected" calls `…/request` once per `pending` booking, one after another; it is a record
  only, **no e-mail is sent**. The Activity tab and the cancelled banner never show a staff id or a record id
  (`ui/booking/caseNotes.ts`).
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
  not active or an inactive room type / hotel / service, or (AA-1455, S318 tech lead decision) the tour's operating DMC
  (`trip_plans.supplier_id`) not active, whatever prices the tour (key `N3:operator:<code>`, never covered by a sale
  exception; the workbench and the tour page's DMCs panel say why). Warnings only: N4 a hotel destination change with no transfer
  that day, N5 a guide on some days only. A line on a fixed departure or priced from a published version (no
  component) gets the operating DMC check alone. The refusal goes to the agency word for word, so an operator or
  supplier finding reads "the tour's operator is not active" / "a supplier of the tour is not active" with no code
  (root ADR 0024 d13); staff read the full findings on the workbench and the tour page. The admin **sale exception**
  (`trip_plan_operable_overrides`, `operable_exception.approve` = administrator, approve class: never a custom role)
  covers the exact N1 / N3-supplier findings listed when it was made, until it expires (default 14 days, at most 30:
  pricing policy, section operations) or is revoked; a new finding blocks again; a missing rate or an inactive item can
  never be covered. The quote line records the exception that covered it (`operable_override_id`); confirming its hold
  adds an open custom trip check "Sold under a sale exception: book by hand what is missing (…)". **Checked again at
  the hold and the confirm** (AA-1466, S318 audit BK-06; `app/b2b/sale_dmc.py`): placing and confirming a hold run
  the same gate on the stored quote lines, fixed-departure and hand-priced lines included, and refuse 409
  `not_operable` naming the line (`line_refs`), never a supplier code; nothing is held or booked. Each line is judged
  as it was sold: the operator check reads the DMC the line stores (`operating_supplier_id`), not the tour's, and a
  line priced by another DMC's package (the agency's price option) is judged on that package (its rates, its state).

## Invoices and manual payments (AA-682 S3, bk-028): retired (AA-1046)

The customer proforma invoices, their schedule and the manual payments (with maker-checker) were the money of the B2C
half. Their routes, services (`app/ops/invoices.py`, `app/ops/payments.py`), reminders and staff pages are gone; agency
money is agency billing (bk-041..044, below). The B2C drop file archives their rows whole into `booking.retired_b2c_record`
and drops the tables. The pure money helpers (`app/ops/money.py`: minor units, line amounts, the request hash, the
card-number refusal) stay for supplier bills and agency billing. The case money track is gone too: no case takes
`invoice_sent` / `payment_pending` / `paid` any more (the drop file makes the guard refuse them), and a kept b2c case left in
one never moves (`app.ops.track.next_status`).
