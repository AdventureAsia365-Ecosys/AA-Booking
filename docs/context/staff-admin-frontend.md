# Staff admin frontend

> Detail page of [CONTEXT.md](../../CONTEXT.md): the Next.js staff admin: sign-in, BFF, pages and checks.
> Moved from CONTEXT.md on 15/12/2026 (AA-1353), unchanged except that relative links now start from this
> folder; edit it here and keep CONTEXT.md short.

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
  `proxy.ts` sends a browser with a non-Cognito `bk_access` to `/login` with the cookies cleared, and the BFF answers
  401 without a company e-mail session. The old cookie `bk_cis_session` is no longer read or cleared (AA-1054).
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
- **Tabs per role (AA-1432, owner meeting 17/12/2026).** Each person holds one standard role (Admin, "B2B desk" =
  sales, "Product & operations" = contracting; `lib/rbac.ts` `STANDARD_ROLES`, the only roles the Staff role picker
  offers) and sees only the tabs an administrator ticked for it on Admin > Roles > Tabs per role (`RoleTabsSection`,
  `GET/PUT /booking/role-tabs`, settings row `role_tabs`, bk-101). `GET /booking/staff/me` `tabs` is that list, or null
  for admin and for a role not narrowed; `canSeePage(permissions, path, tabs)` applies it everywhere (sidebar, bottom
  nav, palette, dashboard), and a hidden tab typed in shows the "no access" state. The tabs only narrow: a ticked tab
  the capabilities do not open stays hidden (the editor shows it locked). A tab id is the page path without its slash
  (`lib/rbac.ts` `TAB_IDS` = backend `app/role_tabs.py` `TABS` = the sidebar entries, `lib/roleTabs.test.mjs`); Today,
  Notifications, Settings and one's own profile are not tabs. "New role" is gone (custom roles are archived, never
  deleted).
- **One name per page (AA-1328, S300 UI audit J-15..J-17, M5).** The sidebar groups are Overview, B2B, Sales,
  Operations, Supply, Pricing (calculator, rules & FX, agency tiers, price setup, policy, seasons, holiday events),
  Catalog (from CIS), Admin; a nav entry's label is its page's h1 and its breadcrumb (`ui/local/nav.tsx` `pageTitle`),
  in sentence case ("Trip cases", "Audit log"), and a route has one entry (the former "Partners" / "Settlement" pair is
  "Agency billing"); `lib/navPageNames.test.mjs` reads the nav source and each page's PageFrame title and metadata.
  The audit log's ChangeDiff reads a status with the words of the record's own page, for suppliers, departures,
  agency invoices and agency payments too (`ui/booking/auditStatusLabels.ts`, kept equal to those pages by
  `ui/booking/audit.test.mjs`).
- **The shell is the kit `AppShell` (AA-1297).** `ui/local/AdminShell.tsx` passes the configuration and the slots (staff
  card, Apps menu, bell, view-as banner, palette); `ui/local/useBookingShell.tsx` makes the data: the menu of `nav.tsx` for
  this person, the phone's bottom bar, the crumb and the account menu. The sidebar, top bar and bottom bar have no code
  or CSS in this repo. A phone's top bar never cuts the page's name at 390 px: the language and theme switches are in the account
  menu there, and the bell is Alerts in the bottom bar with the unread number (`ui/local/shell.css`). Browser test:
  `e2e/layout/shell.spec.ts`. Reference: AA-CIS-App `docs/context/kit-app-shell.md`.
- **Command palette and keys (AA-1293, AA-1294).** Ctrl K opens the kit palette (`ui/core/CommandPalette.tsx`); Booking
  gives it the pages the person may open, found by their English and Vietnamese names, and the trip cases
  (`ui/local/StaffPalette.tsx`, rules in `lib/staffSearch.ts`), the latter only for a person who sees `/cases`. No "New"
  action: staff do not create cases (AA-1046). `[` folds the sidebar through the kit `useShortcuts`
  (the kit sidebar), not in the compact window, and stands in the `?` list, whose switch turns the single keys off.
  A page adds keys and palette actions with `useShortcuts` / `usePaletteActions` from `@/ui`, in a component inside the
  shell; it adds no `keydown` listener for a page-wide key. Browser test: `e2e/layout/command-palette.spec.ts`.
- **Pricing policy, typed editors (AA-1320).** The Change drawer has one editor per `ParamType`
  (`pricing/policy/_parts/PolicyValueField.tsx`, exhaustive map) over one text in the encoding of `lib/api/policyParams.ts`;
  a row that is not complete is written behind `?` (`lib/policyValueEdit.ts`), which `textToValue` refuses. Kit drawers
  and modals are not portaled: `app/globals.css` sets their text alignment, so a table cell's does not reach them.
- **Pricing policy, one section at a time (AA-1320).** `/pricing/policy?section=<key>` shows one section
  (`_parts/PolicySections.tsx` over the pure `lib/policySections.ts`; missing, unknown or empty: the first with
  parameters): a rail of links from 1024 px, one Select below it, both with the open changes (drafts and pending) of
  each section. A row opens its Details in place (key, version, approver, history, guide); a parameter no code reads yet
  (`in_use` false) sits in the closed "Planned (n)" fold (`ui/booking/Fold.tsx`). `?q=` shows every matching section with
  its fold open, and choosing a section ends the search. A link to one parameter uses `?q=<key>`, never the bare page.
- **Holiday events, "Copy last year" (AA-1320).** `pricing/holiday-events/_parts/CopyYearDrawer.tsx` over the pure rules of
  `lib/holidayCopy.ts`: the events approved for the year before the target year, each sent as its own ordinary proposal
  (`POST /booking/pricing/holiday-events`) and approved in the page's band. A row starts with days only when the same
  country and code had the same days in the two years before; the first day must be in the target year.
- **Seasons, the year timeline (AA-1320).** `pricing/seasons/_parts/SeasonTimeline.tsx` over the pure `lib/seasonTimeline.ts`
  draws `GET /booking/pricing/season-timeline?year=`: one bar per calendar by country, then supplier contracts, then
  places without a known country, with the same ranges in words under each bar. Its query key starts with
  `season-calendars`, so every change on the page renews it; an action on a holiday event does too. `CalendarList.tsx`
  keeps the calendars with a range, a waiting change or another default season than low in view and folds the empty ones;
  `?approvable=me` shows neither timeline nor fold.
- UI kit (AA-994 S4b, root ADR 0016): `frontend/ui/core/` is the kit core, a byte copy of AA-CIS-App
  `frontend/app/_kit/core/` written by the root `tools/kit/kit-sync.sh` and pinned in `frontend/kit.lock.json`; it is
  never edited here (the kit-sync bot opens the sync PR after a CIS core change). It carries the one `--aa-*` token set
  (`ui/core/tokens.css`, imported by `app/globals.css`), the primitives, Modal / ConfirmModal, Drawer, Toast, DataTable,
  PageFrame, Section, KpiTile, FilterBar + `useUrlFilters`, RowMenu, DateField, Money / DateText and the kit lint
  (`ui/core/eslint-kit.mjs`). `frontend/ui/local/` is the Booking staff shell (the kit AppShell's data and slots, ⌘K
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
  photos load from the URL the API passes on from CIS, whose photo host is a CIS setting (AA-1480: no code joins a host
  and a path, guard `tests/unit/test_aa1480_photo_host_guard.py`)), `/hotels` (S237, AA-823; AA-1325: the table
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
  viewer it adds `decide`, the "Only you decide" queues in order (tour price versions `price_version.approve`, supplier
  payouts `payout.write`, supplier bills `bill.approve`, supplier bank changes `supplier_bank.approve`, all four counted
  by the My work tile's own counter;
  agency terms clauses `terms_clause.approve`, the drafts she did not last edit; agency prices `pricing.approve`, the
  tier discounts, rate cards and assortment rules the staff lists mark pending with `can_approve`; billing-detail
  changes `billing_config.approve`, count only), each with up to 5 named rows (`{id, kind, ref, label, detail, amount
  {value, currency, usd}, change {before, after}, since, due_at, href}`; a bank account only as bank name and last 4
  digits), `funnel` (quotes, holds and agency trip cases of the calendar month, `b2b_desk.read` + `trip_case.read`; the
  booked count uses the case list's WHERE), `sellable` (per country from the price workbench rows, `pricing.read`) and
  `pilots` (the B2B partners of the pilot tenants with holds, bookings and invoices open / overdue,
  `agency_billing.read`). A row opens a drawer (the bill drawer, the supplier's bank card, or a price / clause card
  whose Approve posts to the row's own approve endpoint, which re-checks everything); nothing on the page approves from
  a row. A **tour price version** row (S314) names the
  tour, the version, its travel dates and what the frozen diff changes (new / up / down / removed, and the price before
  and after when one price changes); it is a link to the version itself,
  `/pricing/workbench?tour=<key>&tab=versions&version=<id>`, because the approval carries the SHA-256 of the diff on screen. **The preview reads as the business
  owner** (`app/auth/owner_reader.py`): every queue read takes a `Reader`, the signed-in staff member or an
  `OwnerReader` (her maker rule and switches, the capabilities both hold), so the tech lead's own work and the bank
  accounts are in the band and, with `GET /booking/my-work/summary?preview=true`, in the list under it. An `OwnerReader`
  has no staff key, role or Cognito subject, so no write path accepts it. In the preview a row opens a drawer without any
  approval, and links open the page's "everything waiting" view (`pending_versions=all`, no `approvable=me`).
  Money this month = the Today profit tile (costed-only flag) plus revenue, cost and overdue agency invoices.
  AA-1390 (root ADR 0025 decision 6): Today also shows what waits for the person **in CIS**, counted by CIS
  (`GET /booking/today/peers`, `lib/api/todayPeers.ts`; rules in `lib/peerRows.ts`, a copy of the CIS block of the
  workqueue registry that a test keeps in step). It is asked once after Booking's own rows, never polled. A queue with
  something waiting, or without a number, is a row "CIS: ..." that opens the CIS admin in a new tab; CIS is a source chip
  of the list, so loading, stale, unavailable, `rate_limited`, `link_required`, `mfa_required` and `view_as` are said and
  never read as "all clear"; only `none` and `disabled` add nothing. A person without My work gets the list when CIS is a
  source for them. On the business owner's page the "Tour content to approve (CIS)" row opens `/admin/today/to-publish`
  with CIS's number, `review_waiting` is a second row when something waits, "N waiting" stays Booking's own total, and
  "Nothing waits for your decision." needs a fresh zero from CIS. The preview asks CIS nothing and shows no number. The
  top bar's **Apps** menu (`ui/booking/AppsMenu.tsx`, was the "CIS console" link) shows the total of the same rows, asked
  when it opens, "–" when it is not known. Settings › General › Cross-app counts has the relay switch and its four
  limits. Her sidebar leaves out the engineering entries (Staff, Roles; `NavEntry.engineering`), display only. Before AA-1318 (the band on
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
  codes in the MFA-admin-only mailbox prefix `inbound-admin/`. `app/auth/e2e_staff.py` (its routes:
  `app/auth/e2e_staff_routes.py`), called from `current_staff`: refused outside `ENVIRONMENT` exactly `dev` (403 `e2e_not_allowed_here`, reads too), with any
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
  price version, POST its submit / withdraw, and approve / reject (refused: since AA-1451 the route gate answers 403
  `forbidden`, as `contracting` holds no approval; before, the service's 403 `maker_checker`). Checker writes: approve
  / reject / withdraw, each holding `price_version.approve` for that request only (route-scoped grant, AA-1451; the
  same for its contract publish = `contract.publish` + `supplier.activate`, its supplier, hotel and service activation
  = `supplier.activate`; AA-1451 added hotel and service activation, as the maker's new ones now start `inactive`). "Synthetic" is per plan: no agency CIS does not mark synthetic has a
  quote line (`tp:<plan id>`), a hold line, an allotment or a departure fee on it (`PLAN_SYNTHETIC_EXPR`); a price
  version also needs the E2E maker as its creator (`VERSION_SYNTHETIC_SQL`), so the checker decides only the maker's
  versions. The workbook import checks every tour key of the parsed file inside the route (`e2e_staff.check_import`,
  `Staff.e2e_writer`) and refuses a file with a Departures row (403 `e2e_read_only`).
  A10e-3 (AA-1091 S280, the synthetic supply the live check prices from): the maker also creates a supplier (body: a
  name starting `SYNTHETIC`, only `company_name`, `categories`, `country_code`, `destination_id`), its hotels and
  services (`supplier_id` = that supplier, marked name, facts only: no contact, address, note or link) and room types,
  imports its rate sheet (a draft contract) and deactivates the supplier, hotels and services (no reason body); the
  checker publishes or expires the contract (body exactly `{"status": "published" | "expired"}`, or, AA-1486, a publish
  with `no_tiers_reason`, 1 to 500 characters, for a contract without cancellation tiers; the maker may send it
  too, and the service refuses the draft's maker 403 `maker_checker`). A supply record is synthetic only when its
  supplier was created by the E2E maker and still carries the mark (`SUPPLIER_SYNTHETIC_SQL`; paths by UUID or
  `SUP-` or `TEST-` / `HTL-` / `SVC-` code).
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
  that supplier, on a synthetic agency's case. AA-1451: `contracting` holds `bill.write` but no approval, so the
  checker's bill approve holds `bill.approve` and its policy decisions `pricing_policy.approve` for that request only
  (`PRICING_CHECKER_GRANTS` in `app/auth/e2e_staff.py`). Checks in `app/auth/e2e_staff_finance.py` (`check_record`).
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
  A10e-11 (AA-1446, the two-year price version live check): the maker (never the checker) makes a draft (POST
  `/booking/catalog/trip-plans/{source_id}/price-versions`) only on a synthetic plan (the A10e-2 plan rule), body
  the route's own fields with `copy_from` absent, `none` or `in_force`; and repeats a version (POST
  `…/price-versions/{id}/repeat`, no body) only when it is its own version of a synthetic plan. No grant.
  A10e-13 (AA-1471 S319, the pilot rehearsal): the maker's pricing writes (components, package price and its publish,
  versions, workbook, workbench) need a plan of the pilot rehearsal set or a SYNTHETIC tour, and synthetic items only;
  a tour nothing prices is closed outside the set (`docs/context/pricing.md` "Pilot rehearsal set").
  A10e-12 (AA-1457, the live checks of several DMCs per tour and hotels like DMCs): the maker (no other E2E identity)
  sends PUT `/booking/pricing/tour-dmcs/{source_id}`, PUT `/booking/pricing/tour-hotels/{source_id}`, PUT
  `…/tour-hotels/{source_id}/nights/{night_no}`, PUT `/booking/pricing/partner-dmc-display` and PUT
  `/booking/pricing/partner-hotel-display` only on a SYNTHETIC tour: the key is a canonical lower-case UUID, the A10e-2
  plan rule holds, the plan is priced (a component or a DMC package) only by the maker's marked synthetic supply (every
  DMC of a component's hotel too) and its chosen DMC is none or synthetic (`e2e_staff_tours.TOUR_SYNTHETIC_SQL`). A
  named DMC is the maker's synthetic DMC, a night hotel is a synthetic hotel with its own room type, an override's
  agency is synthetic in CIS and names one tour; no note on any of them. AA-1455 (S318): the maker also removes what
  it may set, with no body: DELETE `…/tour-hotels/{source_id}/nights/{night_no}` (the path's tour is SYNTHETIC and the
  night's stored AA hotel is a synthetic hotel with its own room type), DELETE
  `/booking/pricing/partner-dmc-display/{override_id}` and DELETE `/booking/pricing/partner-hotel-display/{override_id}`
  (the stored override names one SYNTHETIC tour, its agency is synthetic and, for a DMC override, its DMC is none or
  the maker's synthetic DMC); an unknown row or an override for every tour is `e2e_synthetic_only`. No other pricing
  delete. No grant (`contracting` holds `pricing.write`). Checks in `app/auth/e2e_staff_tours.py`.
  A10e-14 (AA-1364 S321, the "supplier bill paid, then close" live check): the pricing checker also approves a bill
  the A10h E2E owner entered and last edited (same supplier and case rule as the maker's bills; a bill of any other
  identity, or one whose facts two people wrote, stays `e2e_synthetic_only`). The finance maker records its payout
  (POST `/booking/supplier-bills/{bill}/payouts`; body exactly `amount`, `method` `bank_transfer`, `paid_on` and a
  `reference` starting `SYNTHETIC`; no note, no duplicate-reference override; `Idempotency-Key` as for any payout) on a
  bill of that same rule (`e2e_staff_finance.BILL_SQL`), holding `payout.write` (admin only) for that request only;
  the three-person rule stays `bill_approvals.payer_checks` and the DB guard's (never the bill's creator, facts editor
  or approver; an E2E session never self-approves). The finance checker closes a trip case (POST
  `/booking/trip-cases/{case_ref}/close`, no body) only when its agency is synthetic in CIS (the bill-entry case rule);
  no grant (`finance` holds `trip_case.approve_close`); every settlement rule stays `app/ops/case_close.py`'s. Checks in
  `app/auth/e2e_staff_finance.py`.
- Image scan (AA-879): Trivy in "Docker Build Check" fails on any fixable CRITICAL/HIGH finding (`ignore-unfixed`);
  accepted ones go into `.trivyignore` with a `# reason` line and `exp:YYYY-MM-DD` ≤ 90 days ahead.
