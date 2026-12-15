# Supplier requests, AA confirmation and the final quote

> Detail page of [CONTEXT.md](../../CONTEXT.md): supplier requests before the agency quotes, AA confirming after the suppliers, the final quote and changes after confirmation.
> Moved from CONTEXT.md on 15/12/2026 (AA-1353), unchanged except that relative links now start from this
> folder; edit it here and keep CONTEXT.md short.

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
  reason names the %; after an agency's cancel, the tier of the agency's cancel day); `GET
  /booking/supplier-bookings/{id}/cancel-fee-estimate` shows it first.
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
  one); cancelling a supplier booking with a typed fee on the Suppliers tab, or recording its fee there (empty = the DMC
  charges nothing, confirmed as 0), confirms its line too; a fee the system computed from the contract does not. **Contract mismatch**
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
- **The agency's charge follows the fee a DMC confirms later** (AA-1426, bk-099; ADR 0003 amendment;
  `app/b2b/cancel_adjust.py`): each confirmation (the desk's confirm route or a fee on the Suppliers tab) recomputes the
  charge by the cancellation's own rule (`b2b_cancellations.fee_rule`; null = the rule in force on the cancel day) with
  the confirmed fees in place of their estimates, unconfirmed DMCs at their estimate, the same cap at the booking's
  total and the same conversion (the supplier booking's rate in its net currency, else the approved rate of the cancel
  day, else of the confirmation day; rounded up). **Adjustment = that charge less everything already charged** (the fee
  of the cancel, never rewritten, plus the earlier adjustments), never a per-DMC difference: above zero billed, below
  zero credited, zero nothing. One append-only row in `booking.b2b_cancel_adjustments` and one audit row
  `b2b_cancellation.fee_adjusted`, under a lock of the cancellation row (lock order: hold, case, DMC line,
  cancellation), so two DMCs confirming at once never bill twice; then a `bk_settlement_draft` run of the current month
  for the agency is queued. Pricing > Policy `b2b_cancel_adjustment_waive_limit_usd` (section payments, finance group,
  seeded 0 = bill everything): an increase up to it is recorded as waived, and counts again with the next confirmation.
  DMC fees above the booking's total, and a fee with no exchange rate, are **not billed** and stay a contract mismatch.
  An approved lower fee (two-person) covers the charge of the cancel: only what the DMC fees add above that charge comes
  on top; approving one after an adjustment re-checks the charge. Staff see it on the cancellation read: `adjusted` per
  DMC line and `aa_side` (`pricing.read`: charged in all, supplier fees, `aa_net`, `waived`, `not_billed`), `adjusted` /
  `charged` on the cancellation; the mismatch row, its notification and the My work item say "Billed to the agency
  <amount>" (or credited / not billed). The agency sees only a neutral cancellation fee line on its settlement invoice;
  `booking.b2b.v1` is unchanged and a repeated cancel answers the fee of the cancel.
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
