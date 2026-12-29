# Repository layout

> Detail page of [CONTEXT.md](../../CONTEXT.md): the annotated tree of `backend/`, `frontend/`, `migrations/` and the scripts.
> Moved from CONTEXT.md on 15/12/2026 (AA-1353), unchanged except that relative links now start from this
> folder; edit it here and keep CONTEXT.md short.

## Layout

```text
backend/
  app/main.py              FastAPI app factory; every path is under /booking
  app/routers/health.py    GET /booking/health, GET /booking/health/ready
  app/routers/docs.py      GET /booking/openapi.json, GET /booking/docs (staff.admin outside test/local, AA-876)
  app/routers/staff.py     GET /booking/staff/me, admin GET/PATCH /booking/staff (PATCH `reason`: audit row only, AA-996)
  app/routers/staff_roles.py  the role editor (AA-1155 T6): GET/POST /booking/staff-roles, PATCH /booking/staff-roles/{code}
  app/routers/trip_cases.py  staff trip case + version endpoints (/booking/trip-cases*, /booking/versions)
  app/routers/notifications.py  /booking/notifications* (staff feed, per-staff read state)
  app/routers/reference.py  /booking/settings, /booking/countries, /booking/audit-logs (admin; `q` text search, AA-996)
  app/auth/                identity_verifier.py (byte copy of AA-CIS-App api/core/identity_verifier.py, the multi-issuer
                           verifier; never edited here), identity_config.py (accepted issuers + clients, JWKS prefetch,
                           AA-680), profile / Cognito identity link / permissions (staff.py), admin ops (admin.py),
                           deploy workflow GitHub OIDC verifier (ci.py, AA-751) over the single-issuer cache (tokens.py)
  app/auth/m2m.py          aa-m2m client-credentials tokens for the B2B API (AA-972): IssuerConfig over the vendored
                           verifier (scope claim as groups), 401 / 403 split, scope constants
  app/b2b/                 booking.b2b.v1 (AA-972): access.py (scope + partner check), errors.py (contract Problem),
                           components.py (component ids, net cost of a line from rates in force), quotes.py (price,
                           price_hash, append-only store), reads.py (products, FX rates, price parity), partners.py and
                           plan_components.py (staff admin); AA-973: departures.py (capacity, held / sold counted under a
                           departure row lock, line availability, staff departure edits), holds.py (place / read /
                           release / confirm → B2B trip case + approved version), expiry.py (bk_b2b_hold_expire job + hook);
                           AA-974: holds.py also extend once + re-hold limit, cancellation.py (fee policies: tiers,
                           in force, staff admin; cancel / dry run → b2b_cancellations), cancel_adjust.py (AA-1426: the
                           charge after a DMC confirms its fee); AA-1030: agency_pricing.py
                           (partner tiers, tier discounts, contract rate cards: the discount a quote line gets,
                           maker-checker staff admin, partner tier assignment); AA-1073 (bk-046): departures.py also
                           the minimum / sales cutoff / decision date, the allotment seat count and the recurring
                           generator, allotments.py (agency seat allotments: propose, approve maker-checker, end,
                           bk_allotment_release), departure_watch.py (bk_departure_watch: guarantee at the minimum,
                           at risk on the decision date; DepartureDailySchedule; staff "Run checks now"); AA-1073
                           rest (bk-048): departure_board.py (the board over v_departure_occupancy + drill-down),
                           departure_ops.py (meeting point / time / note, departure_staff), departure_fees.py (fees
                           charged to agencies, maker-checker), price_adjustments.py (per-departure price changes,
                           maker-checker; applied by quotes.py with the early-booking discount)
  app/routers/b2b.py       /booking/b2b/v1/products, /quotes, /fx-rates, /price-parity (M2M only, AA-972); /departures,
                           /holds, /holds/{id} (GET, DELETE), /holds/{id}/confirm (AA-973); /holds/{id}/extend,
                           /bookings/{id}/cancel (AA-974); /bookings/{id}/confirmation, /terms (AA-1037, minor 1.3)
                           /tariff (AA-1030, 1.4; twin share + availability 1.12, AA-1188); /invoices, /invoices/{number}, /billing-status (AA-1037, 1.5)
                           /assortment (AA-1189 D2, 1.13: the agency's assortment rules; see "Agency assortment")
  app/routers/b2b_partners.py  /booking/b2b-partners (GET, POST, PATCH /{id}; b2b.admin = admin)
  app/routers/ops.py       GET /booking/ops/deploy-gate (machine route: Deploy Dev workflow OIDC token only, AA-751)
  app/ops/                 AA-682 operations after the sale (bk-026): supplier_bookings.py (generate / add / edit /
                           request / confirm / decline / cancel / re-request, supply state, case auto-advance, case-cancel
                           cascade, B2B line tie-in), files.py (ops-docs bucket: base64 upload, attachment download);
                           S2 (bk-027): trip_checks.py (list / case / custom / patch, derived checks, B2C-only emergency
                           contact), lifecycle.py (bk_case_lifecycle + bk_ops_reminders, OpsDailySchedule hook);
                           money.py (Decimal amounts, request hash, card refusal; the S3 customer invoices are retired,
                           AA-1046), track.py (case auto-advance over the supply track);
                           S4 (bk-030): supplier_bills.py (enter / edit / approve / cancel bills, payouts and their
                           void, billable bookings, KPIs), case_costs.py (case cost vs billed);
                           AA-1362 (bk-086): payout_gate.py (a payout waits for the matching agency payment),
                           early_payout.py (ask / approve / withdraw, maker-checker), supplier_schedule.py (supplier
                           deposit and balance due days from the contract terms);
                           AA-1364 (bk-108): case_close.py (close and settle a completed B2B case, the stored margin),
                           closed_case.py (a closed case takes no new supplier bill: 409 trip_case_closed)
  app/agency_billing/      AA-1037 R4 (bk-041 / bk-042): config.py (billing entity, tax rules, payment terms), invoices.py
                           (list, detail, draft lines, issue with the gap-free AAS- / AAT- number + snapshots, void,
                           e-invoice no), payments.py (record = maker, approve / reject = checker), drafts.py
                           (bk_saas_invoice_draft, bk_settlement_draft, DraftSchedule), cis.py (catalog.v_tenant_billing_v1);
                           AA-1037 extras (bk-044): reminders.py (bk_agency_invoice_reminders + ReminderSchedule, G4),
                           export.py (accountant CSV, G5), clauses.py (partner terms clauses, G6);
                           AA-1361 (bk-084): booking_invoices.py (bk_booking_invoices + BookingInvoiceSchedule:
                           per-booking deposit / balance / full invoices, PR-33 steps 4, 5, 7), booking_terms.py (the
                           strictest supplier contract payment terms of a booking, decision D4c)
  app/routers/agency_billing.py  /booking/agency-invoices*, /booking/agency-payments*, /booking/agency-billing/status|runs,
                           /booking/billing-entities*, /booking/tax-rules*, /booking/billing-terms* (agency_billing.read /
                           .write, agency_payment.approve, billing_config.write = admin, finance);
                           /booking/agency-billing/export.csv, /booking/partner-terms-clauses* (terms_clause.approve = admin)
  app/routers/supplier_bookings.py  /booking/trip-cases/{ref}/supplier-bookings (GET, POST, …/generate),
                           /booking/supplier-bookings (list, summary, GET/PATCH /{id}, …/request|confirm|decline|cancel|
                           rerequest), /booking/ops-files (POST, /{id}/download, /{id}/remove) — ops.read / ops.write
  app/routers/trip_checks.py  /booking/trip-checks (GET, PATCH /{id}), /booking/trip-cases/{ref}/checks (GET, POST),
                           /booking/case-lifecycle/runs (GET) — ops.read / ops.write (AA-682 S2)
  app/trip_cases/          trip case service (list, summary, detail, activity, edit, status, assign), versions (items
                           upsert by id, approve, soft delete, cross-case list), sql.py fragments
  app/b2c.py               the retired B2C half (AA-1046): the 410 guards on b2c cases, the retired job kinds
  app/notifications/       staff feed + notify helpers (service.py, rows)
  app/mailer.py            SES v2 send helper (boto3 sesv2 send_email, From + configuration set from settings, AA-811)
  app/paging.py            keyset cursors (next_before) + ILIKE escaping; app/reference.py settings/countries
  app/audit.py, errors.py  audit_logs writes; service errors → HTTP 404/409/422
  app/dates.py             FOREVER (9999-12-31, a range without an end date), day_after (saturates there) and follows
                           (never true after FOREVER): use them for an inclusive end that may be open, not + 1 day
  app/db.py                lazy asyncpg pool + readiness probe (every REQUIRED_SCHEMA_VERSIONS row)
  app/observability/       AA-871: JSON logs (log_config.py), X-Request-ID middleware (request_id.py), PII / secret
                           redaction (scrub.py), Sentry init + before_send (sentry.py); set up once by main.build_app()
  app/settings.py          environment → Settings
  app/jobs/                booking.job queue (claim/lease/reap/backoff/release) + Worker loop (O3, maintenance hooks,
                           release on shutdown, AA-751); kinds.py (EXPECTED_SECONDS per kind, DEPLOY_GATE_EXEMPT,
                           DEPLOY_BLOCKING_KINDS, TEST_KINDS); noop_sleep.py (Dev-only test kind bk_noop_sleep, only
                           with JOB_TEST_KINDS, AA-993 G4 proof) +
                           metrics.py (backlog sampler, AA-751) + ops_checks.py (S263 in-app job checks -> alerts
                           SNS topic, once per check per UTC day; ledger kind bk_ops_alert)
  app/retention/           retention kinds bk_retention_job / _inbox_redact (AA-825) and _notifications / _case_text /
                           _audit_redact (AA-1475: case_text.py, audit_values.py): policy (windows, dry-run switches),
                           redact (inbox payload PII), archive (S3 JSONL.gz), runner (batched count/delete/redact),
                           jobs (modes, handlers, daily schedule hook, admin status)
  app/routers/retention.py /booking/retention (status), POST /booking/retention/runs (DRY RUN default),
                           GET /booking/retention/runs/{job_id} — retention.admin (admin only)
  app/inquiry/             leg catalog tour key resolve / back-fill (leg_keys.py, `python -m app.inquiry.leg_keys`) of
                           the kept b2c cases; the intake and its contract parser are retired (AA-1046)
  app/pricing/             ADR 0005 pricing: pure Decimal engine (engine.py) + rule/FX reads (repository.py, approved
                           rows only) + rules/FX admin with maker-checker (policy.py, bk-007); AA-1091 (bk-050, root
                           ADR 0005b d15): the pricing policy parameters: policy_params.py (keys, types, units,
                           allowed ranges, approver group: never a value), policy_values.py (THE reader every pricing,
                           quote, deposit, cancellation and validity path uses: approved value in force on a day, no
                           fallback), policy_admin.py (Pricing > Policy: versions, draft / pending / published /
                           rejected / withdrawn, maker-checker by approver group); CI guard
                           tests/unit/test_aa1091_policy_guard.py (no policy literal in the pricing modules);
                           policy_guides.py (AA-1096 l23: the operator's guide of every parameter, EN + VI, shown
                           on the page; guard tests/unit/test_aa1096_policy_guides.py)
  app/routers/catalog.py   GET /booking/catalog/destinations (place picker, any active staff, AA-822);
                           GET /booking/catalog/trip-plans (+ /facets, /{source_id}), PUT …/{source_id}/commercial,
                           POST …/{source_id}/trip-cases (AA-679, bk-009); GET|PUT …/{source_id}/components (AA-972);
                           GET|POST …/{source_id}/departures, PATCH /booking/catalog/departures/{id} (AA-973);
                           POST …/{source_id}/departures:generate, GET|POST /booking/catalog/departures/{id}/allotments,
                           POST /booking/catalog/allotments/{id}/approve|end (AA-1073; b2b_desk.read / .write, approve b2b_desk.approve; end b2b_desk.write for the maker's own pending row, else b2b_desk.approve)
                           GET /booking/catalog/geo/destinations[/{id}], GET /booking/catalog/geo/countries[/{iso}]
                           (catalog.read), PATCH of both (catalog.admin) (AA-996, bk-029)
                           GET /booking/catalog/price-readiness?status=&country=&q=&format=json|csv (pricing.read,
                           AA-1029)
  app/catalog/geo.py       AA-996: Catalog → Countries / Destinations: CIS places (v_destination, v_destination_photo
                           when served) and countries from CIS ISO codes (catalog.v_country; places by
                           v_destination.country_iso2, tours by v_tour.country = v_country.name), joined to the Booking
                           state of bk-029 (country_profiles / destination_profiles: status active | inactive, reason,
                           area, internal notes; soft, audited, no row = active). A country outside booking.countries
                           is listed read-only (booking_reference false; PATCH 409; bk-031 added the AA tour countries
                           KG / PK / TW / UZ, so only a non-AA cross-border country is left there). Images = distinct CIS photo paths
                           of its places + its tour photos not tied to a place with a country (v_destination_photo,
                           v_tour_photo; fail soft); cover_photo_path = first photo of its best-covered place, else
                           tour; the detail adds photo_items (first 24, cover first). Every path comes with the
                           finished URL of each size as CIS publishes it (cover_url_* / url_*, CIS 566, AA-1480);
                           ui/booking/CisPhoto.tsx shows it as sent (neutral tile when missing or broken)
  app/catalog/destinations.py  reads of catalog.v_destination (fail closed on writes, soft on reads; re-exported by
                           app/catalog/__init__.py)
  app/catalog/trip_plans.py  catalog.v_tour LEFT JOIN booking.trip_plans (live), commercial upsert, items from v_tour_day;
                           list_orphaned (AA-986 L5: plans whose tour left v_tour, not paused; reason + attached);
                           AA-996: supplier on the commercial row (kept when left out), list sellable first, page rows
                           + destinations (v_tour_day places), first-photo cover fallback, from_price (LATERAL per row)
  app/catalog/trip_plan_prices.py  AA-996 (bk-032): the per-person price matrix of a plan; rows by hand or priced
                           from a net cost with app.pricing.service (quote-preview's rule / FX / rounding); PUT
                           replaces the set (audited), no overlaps per channel + currency; AA-1029: computed rows,
                           the b2b RRP, store() shared with the cost sheet, from price = b2b RRP for 2 pax
  app/catalog/trip_plan_sync.py  AA-1029: bk_trip_plan_sync (catalog.v_tour keys -> a plan per tour, the CIS reference
                           price text when catalog.v_tour_price_reference_v1 is readable; AA-1091: the structured
                           reference of catalog.v_tour_price_reference_v2 when readable) + SyncSchedule
  app/catalog/cost_sheet.py  AA-1029: bk_price_recompute (components x rates in force -> computed matrix rows per
                           window x pax band, priced by the rules in force, hand rows kept) + RecomputeSchedule;
                           AA-1175: the bands = the pricing policy price_pax_bands in force on the recompute day
                           (app/pricing/pax_bands.py); its job SQL in cost_sheet_sql.py
  app/catalog/package_rates.py  AA-1360 (bk-082): DMC package rates (a package service per DMC and tour, the package
                           or the components price a tour, never both: effective(); link_ready); package_sheet.py:
                           the cost sheet of a package tour; app/b2b/package_quote.py: the quote entry point
                           (price_lines) and a package line's nets and sell price; app/supply/rate_sheet_package.py:
                           the rate sheet's Package sheet; AA-1379: app/supply/rate_sheet_grid.py the Package grid
                           sheet (one tour per row, split into package rates), package_grid_export.py the per-DMC
                           download, package_grid.py a grid re-import replacing its draft; AA-1380:
                           package_rates.publish_contract (the publish activates and links the new packages);
                           AA-1381: app/supply/package_price.py the one-tour package price form (a grid row into the
                           DMC's open package draft), app/suppliers/quick_add.py Quick add DMC,
                           app/routers/package_price.py their routes
  app/catalog/price_history.py  AA-1029 (bk-039): dated price history (close open rows, insert the new set; as_of)
  app/catalog/price_versions.py  AA-1091 (bk-054): price list versions (draft / submit with frozen diff + impact /
                           approve / reject / withdraw + preview, maker-checker; workbook import drafts)
  app/catalog/version_matrix.py  AA-1091: the overlap rule (winning dates, superseded, uncovered) and the hand rows of the
                           effective matrix cut by version and season
  app/catalog/version_diff.py  AA-1091: the frozen diff of a version; AA-1189 D3: its b2b rows' margin against the
                           tour's component cost (cost_sheet.compute), flagged under the b2b rule's floor; the impact
  app/catalog/price_version_batch.py  AA-1400: the review sheet (which pending versions are clean, why not), the batch
                           approve (each version its own approval + audit row) and the submit of one import file
  app/b2b/hand_price.py    AA-1189 D3: a tour without components is quoted from its published b2b version rows
                           (price_version_id, provisional; 409 price_not_published); quote_hash.py / quote_store.py:
                           the quote's price hash and stored lines (split out of quotes.py)
  app/pricing/seasons.py   AA-1091 (bk-055): the one season function (calendar ranges, festive from holiday events,
                           stop-sale overlay); seasons_admin.py: calendars, ranges, holiday events (maker-checker), the
                           default calendar of a plan; season_approvals.py (AA-1190): the waiting changes a viewer may
                           approve (My work tiles, the pages' approvable=me views);
                           season_timeline.py (AA-1320): all calendars of one year in one read
  app/routers/price_versions.py  /booking/catalog/trip-plans/{source_id}/price-versions, /booking/catalog/price-versions*,
                           …/season-calendar; /booking/pricing/season-calendars*, /season-timeline, /season-ranges/*,
                           /holiday-events*
  app/catalog/price_readiness.py  AA-1029: catalog-wide price readiness (one status per plan: priced, hand_priced, or the
                           cost sheet's reason: missing_rates / missing_fx / no_rule / no_components /
                           inactive_component; components without a published rate in the next 365 days by code, never
                           a net; summary per status and country; staff CSV) + the rate-sheet dry-run impact
  app/supply/rate_sheet.py AA-1029: supplier rate-sheet Excel import (openpyxl, read-only) into a draft contract
                           (the dry run adds `impact`: the plans that use the sheet's items, priced once it is published)
  app/supply/workbook_lists.py  AA-1382: the dropdowns (Excel list validation over a Lists sheet) and the "Advanced
                           file. Pilot FIT: use the Package grid" Read me line of the item-by-item templates;
                           template_lists.py: which code column of the rate sheet, the supplier pack and the tour price
                           workbook gets which list, and the lists from the database
  app/suppliers/pack_import.py  AA-1187: the supplier pack (one workbook per supplier -> the supplier pending, its
                           hotels, room types, services, a draft contract with rates and terms; Check then Import);
                           pack_sheet.py reads the workbook, pack_template.py builds the blank one, pack_activation.py
                           activates the pack's hotels and services with the supplier
  app/catalog/liveness.py  AA-986 L5: served state of a catalog key (served | retired | paused | not_in_catalog) from
                           v_tour + v_tour_retired, feature detection of the CIS 274 views, strict / soft reads
  app/catalog/lifecycle.py AA-986 L5: bk_tour_lifecycle_pull (outbox → inbox → staff notifications) + PullSchedule
  app/b2b/tenant_pull.py   AA-1028: bk_tenant_pull (catalog.v_tenant_account_v1 → booking.b2b_partners) + TenantPullSchedule
  app/b2b/served.py        AA-986 L5: 409 tour_not_served for a tp: line of a tour that is not served
  app/b2b/confirmation.py  AA-1037 G2: the booking confirmation (JSON / printable HTML; no traveller names, no prices)
  app/b2b/terms.py         AA-1037 G6: GET /booking/b2b/v1/terms (payment terms, credit status, policy, approved clauses)
  app/b2b/invoices.py      AA-1037 (1.5): the agency's own AA invoices + billing status (partner-scoped, field allow-list)
  app/b2b/supplier_requests.py  AA-1357 (bk-081): supplier requests before the agency quotes (create / reuse / supersede
                           per quote, answers, per-line state, line.supplier_status); supplier_request_plan.py (merge
                           hotel nights, one group per supplier, fingerprint); supplier_request_mail.py (bk_supplier_request_mail,
                           bk_supplier_request_tick + TickSchedule: e-mail, reminders, overdue notice, AA-1383 withdrawn
                           notice); supplier_request_hold_end.py (AA-1383, bk-088: a released / expired / cancelled
                           hold withdraws the requests only it needed); supplier_request_links.py (AA-1411, bk-096:
                           the DMC's answer link: hashed token per e-mail, the public page's states, answers through
                           the desk's answer_locked as supplier:link; rate windows in app/rate_window.py)
  app/routers/supplier_links.py  AA-1411: /booking/supplier-link/v1 (public, token in X-Supplier-Link: the page, the
                           answer); the page is frontend/app/supplier-answer/[token]/ (proxy.ts PUBLIC_PATHS)
  app/routers/supplier_requests.py  AA-1357: /booking/b2b-desk/supplier-requests (list, detail, answer, withdraw, remind;
                           desk UX: preview, bulk remind); app/b2b/supplier_request_desk.py the desk list (what each
                           request asks), counts per state filter, remind_many; app/b2b/answer_preview.py the answer's
                           price preview (final-quote pricing, nothing written); app/b2b/auto_accept.py a line whose
                           suppliers all said yes is accepted by the system; app/b2b/desk_filters.py test data off the
                           desk; app/b2b/desk_counts.py the desk header's numbers from each list's own query;
                           app/b2b/desk_inbox.py (AA-1322) GET /booking/b2b-desk/inbox, what agencies wait on from AA
  app/terms/               AA-1355 (root ADR 0024): registry.py (the contractable rules: owner, override column, AA
                           default key, range, schedule line), resolve.py (one pure merge: contract > AA default > not
                           stated; the stored basis), dmc.py (DMC commercial rules: GET / PUT
                           /booking/contracts/{id}/commercial-rules, the supplier's contract in force, back-to-back
                           warnings); the CRM and CIS never resolve terms
  app/b2b/confirm_gate.py  AA-1358: the supplier gate of the AA confirmation (basis + state per held line, 409
                           supplier_not_confirmed, the refusal audit, the administrator override); gate_desk.py the
                           staff side (holds waiting for suppliers, ask a hold's suppliers, the desk booking's supplier step)
  app/routers/supplier_gate.py  AA-1358: /booking/b2b-desk/supplier-gate (list, ask)
  app/routers/pricing.py   POST /booking/pricing/quote-preview (pricing.read); GET/POST /booking/pricing/rules,
                           /booking/pricing/fx-rates and /booking/pricing/cancellation-policies (AA-974), POST
                           …/{id}/approve|reject|withdraw (reads pricing.read, writes and withdraw pricing.write, approve and reject
                           pricing.approve, AA-1155); AA-1091: GET/POST
                           /booking/pricing/policy, POST …/policy/{id}/submit|withdraw|approve|reject (pricing_policy.*)
  app/routers/agency_pricing.py  AA-1030: /booking/pricing/partner-tiers (GET, POST, PATCH /{code}),
                           /partner-tier-discounts and /partner-rate-cards (GET, POST, POST /{id}/approve),
                           /partner-terms (GET, PATCH /{partner_id}: the partner's tier); pricing.read / pricing.write, the approvals
                           pricing.approve (AA-1155); AA-1189 D2: /partner-assortment (GET, POST, POST /{id}/approve) and
                           /partner-assortment/{partner_id}/preview (app/b2b/assortment.py)
  app/pricing/service.py   rule + FX in force + engine, shared by quote-preview and POST …/versions/{n}/price
  app/routers/suppliers.py /booking/suppliers* (list, summary, detail, create, edit, deactivate/activate, contracts)
                           and /booking/contracts/{id} (edit a draft, publish, expire) — supply.read / supply.write
  app/suppliers/           supplier + contract service (bk-008): place check, maker-checker publish, audit rows
  app/routers/supply.py    /booking/hotels*, /booking/room-types/{id}, /booking/services*, /booking/contracts/{id}/rates,
                           /booking/rates/{id}, /booking/supply/options, /booking/supply/rate-in-force (bk-010, AA-823);
                           GET|POST /booking/{hotels|services}/{ref}/media, PATCH /booking/media/{id} (AA-835, bk-023)
  app/supply/              hotels + room types + services (records.py, one implementation for both kinds) and supplier
                           net rates + the default net of a version item (rates.py); AA-835 S4: supplier photos
                           (media.py: base64 upload, type and size read from the bytes, S3 put to SUPPLY_MEDIA_BUCKET,
                           presigned previews, usage_rights / removal; the hotel list's photo count + first photo,
                           one grouped read per page, AA-994 S6d) and the CIS content read-back (content.py)
  app/contracts/           byte copies of AA-Ecosys docs/contracts/*.json (SHA-256 pinned by a test)
  tests/unit/              unit tests + migration guard (tests/migration_guard.py)
  tests/integration/       real Postgres: applies migrations/, checks role privileges, /ready, booking.job vs template
  tests/job_template/      byte copies of AA-CIS-App shared/jobs/job_table_template.sql + job_table_shape.py (AA-751;
                           never edited here, drift-checked by CI "Vendored CIS copies")
  scripts/                 check_vendored_copies.py (that drift check, also for app/auth/identity_verifier.py; stdlib,
                           GitHub contents API); export_openapi.py (writes docs/api/openapi.json, AA-899)
  Dockerfile               python:3.12-slim, port 8000, non-root, stdlib healthcheck
migrations/NNN_*.sql       schema booking, key bk-NNN (byte-copied to AA-CIS-Infra)
docs/adr/                  repo ADRs (0001 implements root ADR 0004)
docs/ui-spec.md            staff admin UI spec (AA-683; routes, waves, API per route)
docs/api/                  openapi.json (generated API reference, AA-899; never edited by hand) + README (how the
                           breaking-change check works, the api-breaking escape hatch)
docs/implementation-notes/ per-issue decisions (AA-678.md, AA-679.md, AA-680.md, AA-681-slice2.md, AA-681-slice3.md, AA-681-w1.md,
                           AA-683.md, AA-751.md, AA-751-release.md, AA-751-metrics.md, AA-751-B3-B4.md, AA-810.md,
                           AA-811.md, AA-822.md, AA-823.md, AA-825.md, AA-871.md, AA-891.md, AA-972.md, AA-973.md,
                           AA-974.md, AA-835.md, AA-682.md, AA-993.md)
.github/workflows/         ci.yml (5 required checks + non-required Frontend Build, Layout mock (AA-1289: the Playwright
                           project layout-mock, four shards), Vendored CIS copies and Migration
                           preflight, AA-993 M4b: expand / contract class, number = main max + 1, no edit of a copied
                           file, AA-1024 l22: no added line naming a migration by an old number after a renumber,
                           .github/scripts/migration_refs.py), deploy-dev.yml (its Schema gate job waits until /booking/health/ready lists every
                           bk- key the commit needs), migration-sync-wake.yml (after a push to main touching
                           migrations/, rings the AA-CIS-Infra Migration Sync doorbell),
                           post-deploy-verify.yml (AA-993: called by deploy-dev.yml, also dispatchable with expected_sha),
                           release-please.yml (AA-891: release PR + tag, App token of aa-ecosys-ci-bot),
                           docs-lint.yml (AA-888: front-matter, ADR index, single-line AWS CLI, offline links; weekly
                           freshness report), api-contract.yml (AA-899: oasdiff breaking-change check of
                           docs/api/openapi.json against the base branch)
.github/scripts/           booking-deploy-preflight.sh (the Deploy Dev job guard, AA-751 B4), openapi_breaking.sh (AA-899,
                           byte copy of the AA-CIS-App script), post_deploy_verify.sh (AA-993, same file as AA-Partner)
.github/verify/            booking.rows (AA-993: the HTTP rows of the post-deploy verify; a PR that adds an endpoint worth
                           guarding adds a row)
.github/oasdiff/           severity-levels.txt (AA-899: oasdiff checks raised to error)
tools/docs/                docs lint tools vendored from AA-Ecosys tools/docs (AA-888; README says how to keep them identical)
docs/templates/            frontmatter.schema.json, copy of the AA-Ecosys schema the front-matter check uses
frontend/                  staff admin (AA-683), see "Staff admin frontend" below
```
