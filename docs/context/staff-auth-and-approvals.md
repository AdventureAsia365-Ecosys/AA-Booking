# Staff authentication, permissions and approval rules

> Detail page of [CONTEXT.md](../../CONTEXT.md): staff sign-in, roles and permissions, and the approval rules of the three-person team.
> Moved from CONTEXT.md on 15/12/2026 (AA-1353), unchanged except that relative links now start from this
> folder; edit it here and keep CONTEXT.md short.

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
  or supplier bank accounts. The CIS preset "Content + B2B desk" (CIS 532) grants it. AA-1432 (owner meeting
  17/12/2026): custom roles are retired; the built-in Sales role is now the standard role "B2B desk" and lost
  `bill.read` itself, so it equals the custom one, which an owner archives once nobody holds it (never deleted).
  **Supplier bank account list**: even the masked list (bank, last 4, call-back note) needs `supply.read` and one of
  `bill.read` / `supplier_bank.read|write|approve` (`app.suppliers.bank_accounts.LIST_NEEDS_ANY`, AA-1393); every
  built-in supply reader but sales holds `bill.read` (AA-1432), so sales, such custom roles and Preview sessions are refused, and the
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
  one, and the same decisions on a season calendar's stop-sale range); all three = admin only since AA-1451 (tech lead
  18/12/2026: only Admin approves; the built-in `contracting`, shown as "Product & operations", enters and approves
  nothing), none in the preview cap. **Approve split (AA-1155 T4.1, root spec
  R4.3)**: the approvals the remaining write rights carried are split the same way, each checked in the service before
  anything is read (403 `forbidden`): `pricing.approve` (approve / reject a pricing rule, FX rate or cancellation
  policy, approve an agency tier discount or rate card, approve a departure price adjustment, reject another person's
  pending one or withdraw one in force; making a row and withdrawing one's own pending row stay `pricing.write`),
  `b2b_desk.approve` the same for an agency allotment (proposing one and withdrawing one's own pending one stay
  `b2b_desk.write`, so sales proposes and no longer decides), and `supplier.activate` also activates a hotel or a
  service (deactivating stays `supply.write`; a hotel or service created by a role without it starts `inactive`, a
  holder's starts `active`, so a Product & operations entry now starts `inactive` until an admin activates it). Each =
  admin only (AA-1451); a custom role never holds one (root spec D4). The rest of the matrix:
  read trip cases = admin, sales, contracting, finance; customers read = admin, sales, contracting; write / assign / versions / customers write = admin,
  sales; staff directory (pickers) = admin, sales, contracting; pricing (margins, net costs, FX: `pricing.read`) =
  admin, sales, contracting, finance; new pricing rule / FX rows (`pricing.write`) = admin, contracting, their approval (`pricing.approve`) = admin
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
  parameters `pricing_policy.approve` = admin (AA-1451; contracting before), the FX, tax, surcharge and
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
  approve, reject, or withdraw a published version `price_version.approve` = admin (AA-1451; before it also contracting, the product / pricing
  lead), never the version's maker (403 `maker_checker` + table CHECKs). Season calendars, ranges and holiday events:
  propose `season.write`, approve / reject / approve a removal `season.approve` (write admin, contracting; approve admin, AA-1451), never one's
  own change; the calendar of a trip plan is set with `trip_plan.write`.
  Operations (AA-682 S1, bk-026): supplier bookings and their documents `ops.read` / `ops.write` = admin, sales,
  contracting (`ops.read` also finance since AA-1150; `ops.read` is in the preview cap); confirming or declining a booking of an on-request B2B line also
  needs `b2b_desk.write`; net amounts in the responses need `pricing.read`. Trip checks and the lifecycle runs (AA-682
  S2, bk-027) use the same `ops.read` / `ops.write`; the customer name in the check list also needs `customer.read`.
  Billing (AA-682 S3, bk-028): invoices and payments `billing.read` / `billing.write` = admin, sales (contracting sees
  no customer money; the case detail hides its `money` badge without `billing.read`); verifying a payment
  `payment.verify` = admin and never the person who recorded it (403 `maker_checker`); voiding a verified payment needs
  `payment.verify` too. None of the three is in the preview cap (critic note 8: bill-to snapshots, payment refs).
  Supplier bills (AA-682 S4, bk-030): `bill.read` = admin, contracting, finance (sales lost it, AA-1432); `bill.write` = admin,
  contracting, `bill.approve` = admin (AA-1451; never approving a bill they entered or whose amounts / lines they last changed, `facts_edited_by`: 403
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
  cancellation fee are approved with `b2b_desk.approve` = admin (AA-1451), never by the person who asked (403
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
