# Tour price chain, agency price tiers and assortment

> Detail page of [CONTEXT.md](../../CONTEXT.md): the tour price chain, agency price tiers and the per-agency assortment.
> Moved from CONTEXT.md on 15/12/2026 (AA-1353), unchanged except that relative links now start from this
> folder; edit it here and keep CONTEXT.md short.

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
- **Sellable today** (AA-1465; `app/catalog/sellable_today.py`, `GET /booking/catalog/sellable-today`, `pricing.read`):
  the live tours (rows of `catalog.v_tour`) an agency can buy today, in total and per country, and what each plan still
  misses (`live_tour`, `components`, `hotel_nights`, `price`, `supplier`, `operating_dmc`, `sell_switch`). One rule,
  `price_workbench.sale_missing` on `operability.sale_blocking`: next step `done` and the quote's can-operate gate
  passes. The workbench shows the same number as `summary.sellable_today`; the root session snapshot prints it. An
  unreadable catalog gives null, never 0.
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
  compares with the database alone. AA-1489: bk-115 renumbered the suppliers, so every workbook says on a hidden sheet
  `Supplier code series` which numbering its codes belong to; a Supplier code the file sets while that is not the
  database's (no sheet = the old one) is `supplier_code_outdated`: export again. The dry run names each code's company. A Room boards change on a tour whose set holds an inactive room type or service is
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
- **Spans, repeat, gaps and end reminders** (AA-1446, bk-102; the business owner's pricing request of 18/12/2026;
  `app/catalog/price_version_spans.py`, `app/catalog/price_version_expiry.py`, `…_expiry_mail.py`). Four pricing policy
  values (Pricing > Policy, section prices, seeded by bk-102; tech lead 18/12: settings, never constants):
  `price_version_max_years` (2: a version's travel dates, checked when a draft is made, saved and submitted, 400
  `version_too_long`), `price_range_max_years` (1: each typed range, a version's price row that the cost sheet did not
  compute and a season range of a calendar, 400 `range_too_long`; the `season_ranges_dates_chk` bound is a ten-year
  technical bound since bk-102), `price_version_reminder_days` (7, 30, 60) and `price_version_reminder_mail_roles`
  (admin, contracting: who gets the end e-mail). A year is a calendar year (29 February
  counts as 28 February). Ranges of one series never overlap (`overlapping_prices`, unchanged); a **gap** (travel dates
  of the version a series of rows, channel + currency + pax band, does not price) is returned as `gaps` on `GET
  …/price-versions/{id}`, a warning only. **Repeat for next year** (`POST …/price-versions/{id}/repeat`,
  `price_version.write`): a new draft of the same tour whose window and hand ranges are those of the version moved on
  by the whole calendar years its window spans (one for a version of up to a year, two for a two-year version, so the
  copy never overlaps the source; moved rows checked against the longest range when made; moved as half-open spans, so back-to-back ranges stay back to back), amounts as stored,
  `replaces_id` the version; then the usual submit and approval (a mid-version price change is always a new version).
  **Reminders**: a published version whose last travel day is within the earliest step and that no other published
  version of the tour follows is listed by `GET /booking/catalog/price-versions/ending` (Price setup
  `?ending_versions=all`, the Booking-only My work tile `price_versions_ending`, `price_version.write`, on Today); the
  daily job `bk_price_version_expiry_watch` writes one staff notification `price_version.ending` per version, last
  day and step reached (`reminder_key` `ending:<last day>:<step>`: each step once; in the bell only for staff holding
  `price_version.write`, `notifications.ROLE_FAMILY_CAPABILITY`) and mails it once to the active staff of the roles
  in `price_version_reminder_mail_roles` (custom roles cloned from them that still hold `price_version.write`), with
  the contract expiry e-mail's record and loop (`contract_expiry_mail.mail_item`). **After the end** (contract
  `booking.b2b.v1` 1.23): a sellable plan priced from its versions whose last published b2b price ended and that no
  later version prices stays in `GET /b2b/v1/products` with `awaiting_prices: true` and its `tp:` component
  (`updated_at` = the day after the last price, for delta syncs); its quote stays 409 `price_not_published` until the
  next version is approved; a sent quote keeps its frozen price until its `valid_until`.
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
- Year timeline (AA-1320): `GET /booking/pricing/season-timeline?year=` (`pricing.read`, `app/pricing/season_timeline.py`)
  answers every calendar with an approved range, a stop-sale (pending ones count) or a default season other than `low`:
  the same `segments` and `stop_sales` as the calendar route, the holiday event behind each `festive` span, the
  destination's country (null for a supplier contract or when the catalog cannot be read) and `missing_events`, the
  events a calendar names without an approved row in that year. A fixed number of queries for any number of calendars.
  The Seasons page draws it above its list (`docs/context/staff-admin-frontend.md`).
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

**One bad plan never fails the tariff; no end date (AA-1477, contract 1.27).** Each plan's rows (its cells, their
price, the join of its pieces) are built inside a guard (`tariff.Skipped`): a plan that raises is left out, logged with
its plan id and the reason, counted in `skipped` (agency and staff; staff also get `skipped_plans`, plan id + reason)
and reported to Sentry once per build; the other plans still answer 200. A lost database connection or a systemic
database error (a missing grant, table or column, a cancelled statement) still fails the whole read, and a build where
every plan was left out answers 503 `unavailable`, never an empty 200 (the CRM keeps its last published prices). A row without an end date (stored `9999-12-31`, `app.dates.FOREVER`) reaches the agency as
`valid_to: null` (JSON) and `no end date` (both CSVs); the staff JSON keeps the stored date. The "to" date filters
(audit log, quote / hold lists, trip cases, proposals) take their exclusive bound from `app.dates.end_bound`:
`9999-12-31` means no upper bound, never a day added to it.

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

## Several DMCs per tour (AA-1447, bk-103; business owner 18/12/2026)

One tour can be run by several DMCs, each pricing it with its own **package** (AA-1360: one package service per DMC
and tour key, its rates in the DMC's contracts). AA decides which DMC price an agency sees (`app.b2b.dmc_choice`).

- **Chosen DMC**: the DMC whose package is linked to the tour and prices it (cost sheet, readiness, the matrix RRP).
  Since AA-1447 a newly ready package of another DMC never replaces a link that is still ready (active, a published
  adult rate in the horizon): the tour gains one DMC. Staff move the tour to another DMC with `PUT
  /booking/pricing/tour-dmcs/{source_id}` (`supplier_id`; `package_rates.choose`, audited, recomputed at once). The
  rate sheet preview says `joins_supplier_id` (kept) or `replaces_supplier_id` (the old link is no longer ready).
- **The tour's choice** `trip_plans.dmc_display`: `one` (default: the chosen DMC only) or `all` (the chosen DMC
  first, then every other DMC whose active, not hidden supplier has an active package with a rate in the horizon).
- **Agency override** `booking.partner_dmc_display` (`GET` / `PUT /booking/pricing/partner-dmc-display`, `DELETE
  …/{id}`): one tour or every tour (a tour row beats the every-tour row, which beats the tour); a one-tour `one`
  row may name the DMC that agency sees. A named DMC without a ready package offers that agency nothing for the tour
  (quote 422, tariff row unpriced), never another DMC. Reads `pricing.read`, writes `pricing.write`; no maker-checker
  (it changes which DMC is offered, never a price or margin); every change audited before / after
  (`trip_plan.dmc_display_set`, `partner_dmc_display.set` / `.removed`).
- **Agency API** (`booking.b2b.v1` 1.24): `GET /products` lists `price_options` (the agency's options only: an opaque
  `price_option_ref` and `default`); `POST /quotes` takes a line's `price_option_ref` (only one of the agency's
  options; an unknown ref is 422 `invalid`, a ref AA withdrew or hides waits for a new pick: AA-1466 below) and prices a line naming none by the default; the answer
  line names its `price_option_ref`. `GET /tariff` prices one row set per option (`price_option_ref` on each row and
  the last CSV column; the matrix RRP, the chosen DMC's, is shown only on its rows). **Never the DMC's identity**
  (root ADR 0024 d13, the contract field policy and `test_b2b_data_filter`): the business owner's "show the DMC name
  if AA turns it on" waits for a decision that relaxes that rule. Every option is priced by the same quote engine, so
  AA's margin rules and the agency's discount apply whichever DMC prices it. An amendment re-prices a tour line with
  the DMC of its original quote line (`b2b_quote_line_parts`).
- **A sale cannot change under a hold** (AA-1466, bk-107, contract 1.26; `app/b2b/sale_dmc.py`, `app/b2b/repick.py`;
  S318 audit BK-06). Each tour quote line keeps the DMC of its sale (`b2b_quote_lines.operating_supplier_id`: the
  picked option's package DMC, else the tour's operating DMC at the quote); the supplier request of a hand-priced tour
  and its supplier booking (Generate) read it, the tour's DMC only for a line quoted before bk-107. **While an agency
  holds the tour** (an active hold, or a confirmed one until its trip is over) staff cannot change its chosen DMC
  (this panel) nor move its operating DMC to another one or to none (trip plan form, price setup workbook): 409
  `dmc_change_blocked_by_hold` with the hold ids; the undo of a suggestion batch skips the tour (`held_by_agency`).
  A first DMC on a tour without one stays allowed. **Before a hold**, a line naming an option AA no longer offers that
  agency (it was an option of the tour: a DMC with a package for it) is not priced and never switched to another
  option: `POST /quotes` answers 201 with the other lines and lists it in `lines_to_repick` (`price_option_withdrawn`,
  the agency's options now, the default first, each with the line's price at it now or null); an unknown ref stays
  422. A hold of an older quote priced at such an option is 409 `price_option_withdrawn` (`line_refs`); a hold after
  the tour's operating DMC moved is 409 `price_changed` (re-quote). The staff desk keeps the 422 (staff pick again on
  the spot).
- The staff desk (`POST /booking/b2b-desk/entries` and `…/entries/ask-suppliers`) prices a tour line for the chosen
  agency exactly like that agency's own quote: by the line's `price_option_ref` (one of that agency's options; a
  hidden or unknown ref is the same 422 `invalid`), else the agency's default. A DMC AA hides from an agency never
  prices a desk hold, booking or invoice the agency API shows it. Desk assortment refusals stay recorded, not refused.


## Hotels like DMCs (AA-1448, bk-104; business owner 18/12/2026)

A tour priced by its components names a hotel per night (a hotel room type on `trip_plan_components.day_no` N is the
night after day N): the **DMC hotel**. AA may assign one **independent hotel** per night instead
(`booking.trip_plan_hotel_assignments`: the hotel and the room type that prices it; `app.catalog.tour_hotels`), and
chooses what agencies see (`app.b2b.hotel_choice`).

- **Fit** (`PUT /booking/pricing/tour-hotels/{source_id}/nights/{night_no}`, `pricing.write`; 422 with the reason):
  the night is in the CIS itinerary (`1 <= night_no < catalog.v_tour.duration_days`, else `night_not_in_itinerary`);
  the room type is an active room type of that active hotel (`inactive`); the tour's price lists that night's hotel
  separately, i.e. a hotel component on that night among the components that price it (`hotel_part_not_separate`: a
  tour priced by a DMC package, by a hand price version, or a night without a hotel component, is refused, never a
  guessed hotel share); the hotel is at the night's overnight destination (`catalog.v_tour_day_route`,
  `night_destination_unknown` / `hotel_not_at_night_destination`); its star rating equals the DMC hotel's
  (`hotel_class_unknown` / `hotel_class_mismatch`, exact: no tolerance); not the DMC hotel itself (`same_hotel`).
  `DELETE` of the same path removes it. `GET /booking/pricing/tour-hotels/{source_id}` lists each night with the DMC
  hotel it replaces and whether it prices today (`prices`, `reason`).
- **The tour's choice** `trip_plans.hotel_display` (`PUT /booking/pricing/tour-hotels/{source_id}`): `dmc` (default:
  the DMC hotels, as before), `aa` (the AA hotels) or `both` (two options, the DMC hotels first as the default).
  **Agency override** `booking.partner_hotel_display` (`GET` / `PUT /booking/pricing/partner-hotel-display`,
  `DELETE …/{id}`): one tour or every tour, a tour row first. No maker-checker; every change audited before / after
  (`trip_plan.hotel_assigned` / `.hotel_unassigned` / `.hotel_display_set`, `partner_hotel_display.set` / `.removed`).
- **Agency API**: the hotel options are `price_options` like the DMC options of AA-1447 (an opaque
  `price_option_ref` and `default`; `dmc_choice.offer` answers both), so `GET /products`, `POST /quotes`, `GET /tariff`
  and the staff desk use them alike; a hidden or unknown ref is the same 422 `invalid`. The AA option prices each AA
  night with the AA room type instead of the DMC hotel's room types (`LineAsk.hotel_swaps`,
  `hotel_choice.swap_nights`: the night's board kept, the rest of the tour unchanged); the same rate choice, margin
  rules and agency discount apply. **Never the hotel or its supplier** on the agency API (root ADR 0024 d13). A tour
  with no AA night that prices today, or priced by a DMC package, gets no hotel option and prices as before. The
  tariff row of the AA option shows no RRP (the matrix RRP is the DMC hotels'). A quote line priced with AA hotels records
  them (`price_note.aa_hotels`, never sent to an agency); an amendment re-prices those nights at the same AA hotels
  whatever AA assigns later (the supplier booking stands there), as AA-1447 keeps the DMC of the original quote.
- **Itinerary**: `bk_trip_plan_sync` drops an assignment whose night left the itinerary (past the last night, or the
  night now sleeps at another destination), audited `trip_plan.hotel_assignment_dropped` (`hotels` in the run's
  result; a catalog error skips the step and the run is `degraded`). The root tour sync check
  `booking_hotel_assignment_off_itinerary` counts what is left.
- **Staff screens** (AA-1455): the tour page's "DMCs & hotels" tab (`pricing.read`; edits `pricing.write`, picking a
  hotel also `supply.read`) lists one row per night (the DMC hotel of the tour's components, the AA hotel, whether it
  prices and why not), flags a night that left the itinerary before the sync drops it (`off_itinerary` per night in
  `GET /booking/pricing/tour-hotels/{source_id}`, the sync's own rule; `itinerary_checked` false while the catalog
  cannot be read), sets the tour's choice, picks or removes an AA hotel (the API's 422 reason shown) and the agency
  overrides of this tour.
- Not built: the agency Commercial panel (every-tour overrides), the cost sheet and matrix RRP on the AA hotels (the
  tour's matrix stays the DMC hotels').

## Suggested operating DMC from the CIS tour-supplier link (AA-1438, bk-105)

CIS knows the AA supplier of most live tours; Booking reads it (never writes CIS) and suggests each trip plan's
operating DMC (`trip_plans.supplier_id`, bk-032). Service `app/catalog/tour_dmc_suggest.py`.

- **Source**: `catalog.v_tour_supplier_v1` (CIS 557, contract `catalog.tour_supplier.v1`, SELECT to role `booking`
  only; `supplier_id` is a `booking.suppliers` id, NULL = not linked yet), joined to `trip_plans` on
  `source_system` + `source_id`. Feature-detected (`app.catalog.liveness.view_ready`): without the view the list says
  `view_ready: false` and a confirm is 503 `catalog_view_unavailable`.
- **Which DMC**: the linked supplier; an old DMC that is hidden and merged into another (`merged_into`, bk-100) is
  replaced by its target, following the chain (reason `merged_from_hidden`, else `cis_link`). A supplier that is
  hidden (not merged), not `active` or not in the `dmc` category is never suggested; `skip_reason` says why
  (`supplier_hidden`, `supplier_inactive`, `not_dmc`, `unknown_supplier`, `not_linked`, `not_in_catalog`).
- **`GET /booking/pricing/tour-dmc-suggestions`** (`pricing.read`, `?state=pending|set|none`): every CIS trip plan
  with its supplier now, the suggestion (`id`, `code`, `name`), the reason, the CIS supplier and the state (`pending`:
  no supplier and a suggestion; `set`: staff set one, `matches` says whether it is the suggestion; `none`), and the
  totals of the whole list. AA-1455: `?source_id=` reads one tour (the tour page's DMCs panel; its totals are that
  tour's).
- **`POST …/confirm`** (`pricing.write`): `items` (`source_id` + the suggested `supplier_id` it confirms; a plan whose
  suggestion changed since is skipped `suggestion_changed`) or `all_pending: true`. Only an empty `supplier_id` is
  filled (the UPDATE requires it NULL): a supplier staff set is never overwritten. At most `tour_dmc_confirm_max`
  plans (Pricing > Policy, section prices, seeded 500 by bk-105): more items are 422 `too_many_items`, "every
  pending" stops there and answers `remaining`. One `trip_plan.dmc_suggestion_confirmed` audit row per plan (before /
  after, reason, CIS supplier, `batch_id`).
- **SYNTHETIC fence** (AA-1469, root ADR 0006a A10e-12): a confirm never gives a SYNTHETIC plan (priced, and only by
  the E2E pricing maker's synthetic supply) a DMC that is not the maker's synthetic one, nor a plan that is not
  SYNTHETIC the maker's synthetic DMC. Such a plan is skipped `synthetic_plan_real_dmc` / `synthetic_dmc_real_plan`
  (explicit items and "every pending" alike, before the cap). The rules reuse the A10e-12 tour fragments
  (`app.auth.e2e_staff_tours`) without its chosen-DMC and agency clauses and go with the A10 family at go-live.
  The one-off `backend/scripts/aa1469_synthetic_supplier_fence.py` lists every mixed pair (both directions) and, with
  `--apply`, repointed the three S318 rehearsal tours to their synthetic DMC.
- **`POST …/undo`** (`pricing.write`, `batch_id`): clears the supplier of each plan of that confirm that still has
  the confirmed supplier (`trip_plan.dmc_suggestion_undone`); a plan changed since keeps its supplier
  (`changed_since`).
- **Price setup file**: the prefilled workbook (`GET /booking/catalog/price-import/template` with the workbench filter)
  shows the suggested DMC's code in the Tours "Supplier code" cell of a plan without a supplier, with a note; the
  hidden export base keeps the empty value, so uploading the file unchanged sets the suggestion through the import's
  own checks and audit, and clearing the cell leaves the plan without a supplier.
- Staff only: the agency API never names a DMC (root ADR 0024 d13, `test_b2b_data_filter`). Staff screen (AA-1455):
  the tour page's DMCs panel shows the operating DMC and its status (not active blocks selling, N3), the suggestion of
  a tour with no operating DMC and its Confirm (`pricing.write`), the DMCs with a ready package (default, "Make
  default", shown / hidden under the tour's choice) and the agency overrides of the tour.
- **Who runs the bulk confirm on Dev**: the A10h E2E owner (`app.auth.e2e_owner`), a plain administrator session on
  Dev (Dev data is simulated, so a catalogue-wide confirm is allowed and reversible with `undo`). The read-only E2E
  admin (A10a) and every A10e writer (fixed route allow-lists, synthetic plans only) are refused 403 `e2e_read_only`
  before the service runs (tested). No E2E grant was added for these routes. Outside Dev a person with
  `pricing.write` (admin, contracting) runs it from the staff screen.

## Pilot rehearsal set and simulated prices (AA-1471, bk-106; root ADR 0006a A10e-13; Dev only, temporary)

The Dev-only E2E pricing maker may simulate prices on the trip plans of the **rehearsal set**, until the pilot data date.

- **The set**: `booking.settings` row `rehearsal_set`, `GET` / `PUT /booking/rehearsal-set` (`staff.admin`; service
  `app/rehearsal_set.py`). The PUT replaces the whole set with a reason (audit `rehearsal_set.updated`): at most
  `rehearsal_set_max` plans (Pricing > Policy, section prices, seeded 50), known plans only, added on Dev only. Each
  item says what still closes it to the maker (`blocked_by`: `real_operating_dmc`, `real_component`, `real_package`,
  `real_price_version`).
- **The maker's reach** (`app/auth/e2e_staff_sql.py` `PLAN_REACH_EXPR`): components, DMC packages, price versions, the
  workbook import and the workbench need a plan whose price sources and operating DMC are none or the maker's synthetic
  supply, with no price version of anyone else on it (pending, published or superseded; a `cost_sheet` version
  counts only when it holds a hand or overridden row), AND that is in the set or already a SYNTHETIC tour; the items a
  write names are synthetic supply too. Else 403 `e2e_synthetic_only`. A tour whose operating DMC is a real one needs an
  administrator to set the synthetic one first.
- **The label** (`app/simulated.py`): `simulated_label` = `simulated - rehearsal` on every read that shows such a price
  (price versions, the tour's prices and page, the workbench, the DMCs panel; `booking.b2b.v1` 1.25 products, tariff
  rows with a CSV column, quote lines), null on a real one. Derived from who made the price, never stored. A tariff row or
  quote line with a `price_version_id` is labelled by that version's maker, a quoted room (`rt:`) or service (`sv:`) by its
  supplier; a product, or a row priced from components, by its tour (any simulated price).
- **The removal** (`backend/scripts/aa1471_remove_simulated_prices.py`, api container, DRY RUN default, `--apply`):
  deletes the simulated price rows, components, night hotels, DMC overrides and draft rates; withdraws the maker's
  versions, expires its suppliers' contracts and deactivates their services (never deleted in Booking); clears the
  synthetic operating DMC, switches a tour left without a price off sale and empties the set. One transaction, rolled
  back if anything simulated is left. Go-live checklist GL-29.
