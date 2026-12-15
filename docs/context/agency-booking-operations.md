# Agency booking operations

> Detail page of [CONTEXT.md](../../CONTEXT.md): staff agency bookings, vouchers, cancellations and the retired customer payment routes.
> Moved from CONTEXT.md on 15/12/2026 (AA-1353), unchanged except that relative links now start from this
> folder; edit it here and keep CONTEXT.md short.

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
  booking's cost in `v_cost_variance` / `v_case_profit` until a bill of it is approved. AA-1426: that fee also moves the
  agency's charge ([Changes after AA confirmed](supplier-requests-and-quotes.md)): an adjustment row billed or credited on
  the monthly settlement, counted in the revenue of `v_case_profit`; the stored `fee_amount` stays.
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
