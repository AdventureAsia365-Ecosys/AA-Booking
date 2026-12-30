# Supply model, add-ons, hotel contracts and the supplier pack

> Detail page of [CONTEXT.md](../../CONTEXT.md): contract terms, restrictions, stop-sale, child prices, add-on offers, hotel contracts through DMCs and the supplier pack.
> Moved from CONTEXT.md on 15/12/2026 (AA-1353), unchanged except that relative links now start from this
> folder; edit it here and keep CONTEXT.md short.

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
- **Publishing without cancellation tiers** (AA-1486, `app/suppliers/contract_tiers.py`): a contract without tiers gives
  no supplier fee when a booking is cancelled (`cancel_costs` basis `no_tiers`: staff find it by hand), so `PATCH
  /booking/contracts/{id}` with `status=published` needs `no_tiers_reason` (up to 500 characters) for a draft without
  them, for every supplier category: 409 `cancellation_tiers_missing` without one, after the permission, status,
  maker-checker and rate-review answers, which do not change. The trimmed reason is kept in the audit row
  `supplier_contract.published` (`after.no_cancellation_tiers_reason`); with tiers it is ignored and not kept; with any
  other body it is 422 `reason_without_publish`. The publish dialog warns and asks for it when the contract list says
  `has_cancellation_tiers` false. `GET /booking/contracts/without-cancellation-tiers` (`supply.read`; `?supplier=<UUID or
  code>`) lists the published contracts not yet ended without tiers, with the reason (null = none recorded): the section
  "Published without cancellation tiers" on Suppliers and on a supplier's Contracts tab. Read only: contracts published
  before the rule are listed, never changed.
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
  places, display order, reopen, retire), `addon.approve` admin only since AA-1451 (approve class) publishes a draft, never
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
- **Re-import (idempotent)**: supplier by `Supplier code` (AA-1489: refused when the company
  name is clearly another, `supplier_name_mismatch`), else name + country; pending = the file's values replace its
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

## Test suppliers (AA-1489, bk-115; tech lead 30/12/2026)

- A supplier's code says what it is: `TEST-000019` belongs to a test run (its name started with SYNTHETIC or ZZ when it
  was created), `SUP-000001` is a real company. The database gives the code at the insert; it never changes afterwards.
- `app/suppliers/code_series.py` is the one rule. `sees(reader)` is true for an E2E identity only: a staff member, an
  administrator too, meets no test supplier in the supplier list, its counts, the approval queues, My work, the expiring
  contracts (also not in their notification and e-mail), the contracts without cancellation tiers, the supply / activity / departure pickers, the component and
  DMC suggestions, the alternatives after a decline, the price workbook's code list and the DMC list's duplicate check.
- Opening one by its id or code, and every record that names one, still works. **A new read that lists or offers
  suppliers takes `include_test` and passes `code_series.sees(staff)`.**
- It is not `hidden_at`: a hidden supplier leaves the pickers of the runs too.
- `suppliers.former_code` holds the code from before the renumbering. An old code can be another company's code today, so
  an import never trusts a code alone: the price workbook carries its code series (`docs/context/pricing.md`), the DMC
  list and the supplier pack compare the company name and country (`list_match.same_company`,
  `supplier_name_match_pct`; another country is a mismatch when a supplier there has the name). The DMC list template
  carries the series too: a code in Replaces from another series is a row problem, exact names always work, and a count
  is compared with its apply by supplier id.

## The real DMC list (AA-1430, bk-100; tech lead 17/12: old DMCs hidden, never deleted)

- **Fields** (`app/suppliers/list_fields.py`): `countries_served` (ISO-2 list; the supplier's own country stays
  `country_code`), `lead_source` + `lead_source_note`, `contact_stage` (codes of `supplier_profile_option` kinds
  `lead_source` / `contact_stage`, administrator data), `specialties`, `contact_channel2`, `document_url`. Edited with the
  other supplier fields (`PATCH /booking/suppliers/{ref}`); an edit while the supplier is not live makes the editor a
  maker (bk-064).
- **Hidden** (`app/suppliers/hiding.py`): `POST /booking/suppliers/{ref}/hide {reason, merged_into?}` and `/unhide`
  (`supply.write`, one audit row each). A hidden supplier keeps its status and history and leaves every picker
  (`list_fields.PICKABLE`; the supplier list unless `hidden=include|only`). `merged_into` is the supplier of the new list
  that replaces it; no chains.
- **List import** (`app/suppliers/list_sheet.py`, `list_match.py`, `list_import.py`, `list_batches.py`; tech lead
  17/12 and 18/12): `GET /booking/supplier-lists/template` and `POST /booking/supplier-lists` (the .xlsx as base64;
  count-only unless `dry_run=false` with the count-only run's `expected_sha256`). The count-only run needs
  `supply.read` (pricing, sales, finance may count); apply needs `supply.write` (operations = contracting, and admin;
  403 `forbidden`). The hidden sheet `Template` carries the version: 3 (AA-1489, address and payment columns, all optional) and
  2 are read; another version or a missing required column (Company name, Country) is refused before any row is read (422
  `supplier_list_template`, the columns named). Bank and payment-instruction columns are never read; the row says to
  enter them on the bank-detail approval screen (the pending / approval / 24 h lock flow stays the only path).
  - Cells (`list_cells.py`, AA-1489; the count and the load read them the same way): a new supplier without a category
    is a row problem, never a default DMC. A website gets `https://` when the rest is a clean host; a remark next to it
    goes to the notes; a cell without an address, or longer than the supplier form allows, is a row problem. Address,
    Region and Postal code fill their fields. Place, Deposit, Balance, Payment basis / method / note have no supplier
    field (contract terms are the only structured payment terms, AA-1362): they are kept as stated, as labelled lines
    in the internal notes (`note_lines`), added to a matched supplier's own notes. A cell with bank details is dropped
    and its column named.
  - Duplicate keys, in order: Supplier code, tax / business registration code, contact e-mail domain (not on the
    policy `supplier_free_mail_domains`), cleaned name (accents, case, punctuation, Co. / Ltd / JSC / Travel / Tours
    dropped) + country. One supplier on a key = `matched`; several, or only names at least `supplier_name_match_pct`
    similar = `possible_duplicate` with candidates the person resolves (`match`: `new` or a candidate's code); never
    merged on its own. A Supplier code whose company has a clearly different name is a `possible_duplicate` too
    (AA-1489), and what a row hides or re-points is shown with its company name (`names`). Both thresholds are Pricing > Policy parameters (section hotels), never code constants.
  - Rows sort into new / matched / unchanged / possible_duplicate / conflicting / invalid (a required field missing,
    a bad e-mail, phone or country: skipped with the reason; the drawer downloads them as a CSV error report). A
    matched row's `diff` lists each differing field, old -> new (`fill`, `add`, `replace`); a blank cell is never a
    change. Apply takes per-row `decisions`: `update` = `all`, the chosen fields, or `skip`; without one only `fill` /
    `add` fields are written (a stored value is replaced only when chosen). The drawer always shows a confirmation
    dialog first (new rows, old -> new per supplier, field boxes, Update all, Skip, hides and re-points, possible
    duplicates linked or created) and sends each row's `expect`; apply re-sorts on suppliers locked `FOR UPDATE` and
    refuses a row that changed since the count (409 `supplier_list_changed_since_count`). Placeholder tax codes are
    never keys; bank values in free-text cells are dropped like bank columns; a hidden supplier without a replacement
    is a candidate that linking shows again. `create_blocked` says why a possible duplicate cannot be created (no
    category, or a stored supplier has the same name and country); chosen anyway it is a row problem and the other rows
    load. A value only the database refuses is 422 `supplier_list_row_refused` with the row number.
  - Apply creates the new suppliers pending, writes the chosen fields, hides the suppliers a row's Replaces column
    names, in one transaction and one **import batch** (`supplier_import_batches`: who, when, sha256, counts;
    `supplier_import_changes`: one row per supplier write with before / after), plus one `supplier_list.imported` audit
    row. `GET /booking/supplier-lists/batches` lists them; `POST /booking/supplier-lists/batches/{id}/undo`
    (`supply.write`) reverts the field changes, shows the hidden suppliers again, re-points the re-pointed ones back and
    hides (never deletes) the created ones; refused (409 `import_batch_changed_since`) once a supplier it touched
    changed after it. The same file applied twice changes nothing.
  - The count-only run checks Replaces across rows (a chain inside the file or two rows replacing one supplier is a
    conflict; suppliers hidden earlier that point to a replaced one are re-pointed to the row's supplier), so apply
    does what was counted. The CIS supplier list (`v_supply_suppliers`) carries `hidden` and `merged_into` from bk-100.
    Row cap: the pricing policy `rate_sheet_max_rows`.
