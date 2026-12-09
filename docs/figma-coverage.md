# AA-Booking: Figma coverage matrix

Status: the checklist of AA-996 (S254, the tech lead's decision in S253: Booking covers **every** Figma screen), cut
back to the B2B screens by root ADR 0019 d8 (AA-1046; matrix updated in S301). Every PNG
exported from the Figma file (120 files, formerly `AA-Ecosys/docs/AAA/figma_AAA/`; since S287 in the private media
archive, see `AA-Ecosys/docs/ops/repo-media-archive.md`) has exactly one row below. The route map and
the modal table of [`ui-spec.md` §3](ui-spec.md#3-route-map) say what each route does; this file says which route or
dialog answers each Figma frame.

Statuses:

- **built**: an existing route, drawer or dialog covers the frame.
- **new (AA-996)**: built by AA-996 (the Countries and Destinations pages, the country / destination profile drawers,
  the "From CIS" blocks of the content forms, Sign-in & security, Make not sellable, the country / destination
  deactivate dialogs).
- **replaced-by**: the frame asks for something Booking does differently on purpose, and the row names the Booking
  equivalent. Two rules drive every replacement:
  - **No hard delete** (ui-spec Q23): every "Delete …" dialog becomes deactivate, archive, cancel, void, "not
    sellable" or a soft delete of a draft. All of them use the Figma dialog layout (warning icon, title, the record
    name in bold, Cancel + a danger button) through `ui/booking/ConfirmDialog.tsx`.
  - **CIS owns accounts and content** (ADR 0004 O1 / O7, ADR 0002): passwords and invites become links to CIS →
    Platform → Staff; content fields are shown read-only with a "From CIS" tag and an "Edit in CIS ↗" link, while the
    Booking-owned commercial fields stay editable in the same Figma form layout.
- **duplicate / misfiled**: the export shows another module's screen (the row names the route that covers it).
- **retired (ADR 0019)**: a B2C frame. Adventure Asia sells to partner agencies only (root ADR 0019 d8, AA-1046), and
  d8 reverses the "every Figma screen" rule for the B2C screens: the customer directory, customer invoices and
  payments, Send to the customer, the case Billing tab and the staff-made trip case. The Booking route column is "—";
  the note names the old route ("Was `…`", gone from `frontend/app`) and the B2B counterpart when there is one. A
  counterpart is not claimed to follow the frame's layout.

How to keep it true: a new Figma export gets a row here in the PR that builds (or replaces) it; a route that changes
updates its rows. `frontend/lib/figmaCoverage.test.mjs` (unit tests, CI) holds the matrix to the code: every route in
the Booking route column and in the note of a live row is a `page.tsx` under `frontend/app` (a `?tab=` key must appear
in that page's folder), every "Was `…`" route of a retired row is gone, a retired row cites ADR 0019 and names no
route, and the 120 frames each have one row. A retired route that people may still have bookmarked redirects
(`frontend/lib/retiredRoutes.ts`, `next.config.ts`).

## Not drawn: Price readiness (folded into Price setup, AA-1260)

`/pricing/readiness` had no Figma frame (AA-1029, a staff report). It is **retired with a redirect to
`/pricing/workbench`** (Price setup): the S300 UI audit found both pages listing the same tours with different numbers.
Price setup now carries what the report had: the price status filter, the "Can operate" column with the
administrator's "Allow sale" drawer and its filter, the components without a rate under each tour's rates check, and
"Download CSV" (the readiness staff CSV). A step rail over the table filters it by next step. The redirect keeps the
query (`status`, `country`, `q`, `operable` are the same keys on both pages). Its page rule went with it
(`lib/rbac.ts`) and its nav entry with it (`ui/local/nav.tsx`).

## Not drawn: the rate-sheet review placeholder (retired, S301)

`/suppliers/rate-sheets/[id]` was a wave-2 frame ("Coming in wave 2"; no Figma export, ADR 0005 §7–8) kept since S236.
It is **retired with a redirect to `/suppliers`**: the rate-sheet import shipped on the supplier detail (Contracts →
Import rate sheet: dry run, row problems and the business checks of the rates, AA-1029 / AA-1153), and the publish
review with maker-checker is the contract publish dialog. The placeholder read no rate sheet, was linked from no page,
and would have shown a second, empty review page for a flow that exists. Its page rule went with it (`lib/rbac.ts`).

| Figma file | Booking route / dialog | Status | Note |
|---|---|---|---|
| `ACTIVITY  DETAILS-1.png` | Deactivate service dialog | replaced-by | Unpublish → Deactivate. |
| `ACTIVITY  DETAILS-2.png` | Deactivate service dialog | replaced-by | Delete → Deactivate (rates and history kept). |
| `ACTIVITY  DETAILS.png` | `/services/[id]` | built |  |
| `ACTIVITY MANAGEMENT-1.png` | `/services` | built | Activities → Services (spec §2.2). |
| `ACTIVITY MANAGEMENT-2.png` | `/services` | built | Activities → Services (spec §2.2). |
| `ACTIVITY MANAGEMENT.png` | `/services` | built | Activities → Services (spec §2.2). |
| `ADD COUNTRY.png` | Country profile drawer (`/catalog/countries`, `/catalog/countries/[iso]`) | new (AA-996) | CIS fields read-only ("From CIS"); Booking status, area, internal notes editable. Countries are not created in Booking. |
| `ADD DESTINATION.png` | Destination profile drawer (edit) | new (AA-996) | Name, country, coordinates, photos read-only "From CIS"; status + internal notes editable. New places are created in CIS. |
| `ADD NEW ACTIVITY-1.png` | Edit service drawer (`/services/[id]`) | new (AA-996) | Published CIS content read-only + "Edit in CIS ↗". |
| `ADD NEW ACTIVITY-2.png` | Edit case details drawer (`/cases/[code]`) | built | Misfiled: it is "Edit Trip Case". |
| `ADD NEW ACTIVITY.png` | Add service drawer (`/services`) | new (AA-996) | Commercial facts editable; customer text "From CIS" note (CIS drafts it after save). |
| `ADD NEW HOTEL.png` | `/hotels?new=1` | built |  |
| `ADD NEW TRIP 8.png` | — | retired (ADR 0019) | Was `/cases/new` (redirects to `/cases`). A staff-made case was always a B2C case (the API answers 410). A B2B trip case starts from an agency booking (partner API); "Use for trip case" (TRIP TEMPLATE DETAILS-1) fills an existing case from a trip plan. |
| `ADD SUPPLIER.png` | `/suppliers/new` | built |  |
| `ADMINS.png` | `/staff` | built |  |
| `AUDIT LOGS.png` | `/audit-log` | built |  |
| `Activity Log.png` | `/staff/[cisUserId]?tab=activity` | built |  |
| `Assigned Trips-1.png` | `/cases/[code]` workspace layout | built |  |
| `Assigned Trips.png` | `/staff/[cisUserId]?tab=cases` | built |  |
| `BLOCK ADMIN.png` | Deactivate staff member dialog | replaced-by | Block → Deactivate (Booking profile only; the CIS account is untouched). |
| `CANCEL INVOICE.png` | — | retired (ADR 0019) | Cancel customer invoice dialog, retired with the customer invoices. B2B counterpart: agency invoices and payments, `/agency-billing` and `/agency-billing/invoices/[ref]`. An agency invoice is voided there, never deleted. |
| `COUNTRY DETAILS-1.png` | `/catalog/countries/[iso]` | new (AA-996) |  |
| `COUNTRY DETAILS.png` | `/catalog/countries/[iso]` | new (AA-996) | Drawer variant folded into the detail page (spec 06 recommendation). |
| `COUNTRY MANAGAMENT-1.png` | `/catalog/countries` | new (AA-996) | Countries from CIS places + Booking status. |
| `COUNTRY MANAGAMENT-2.png` | `/hotels` (grid) | duplicate / misfiled | Misnamed: Hotel Management list. |
| `COUNTRY MANAGAMENT-3.png` | `/hotels` (grid) | duplicate / misfiled | Misnamed: Hotel Management list. |
| `COUNTRY MANAGAMENT.png` | `/catalog/countries` | new (AA-996) | Countries from CIS places + Booking status. |
| `CREATE INVOICE.png` | — | retired (ADR 0019) | Create invoice stepper of the case Billing tab (Was `/cases/[code]?tab=billing`). B2B counterpart: agency invoices and payments, `/agency-billing` and `/agency-billing/invoices/[ref]`. Settlement drafts come from a job, not from a case. |
| `CREATE NEW TEMPLATE-1.png` | Commercial drawer (`/catalog/trip-plans/[sourceId]`, `…/commercial`) | new (AA-996) | Figma form layout: tour content (title, duration, country, summary, days, inclusions / exclusions) read-only "From CIS" + "Edit in CIS ↗"; commercial fields editable: Supplier (active suppliers) and the per-person price matrix (channel × season / validity × pax band × currency, bk-032) replace the Figma Supplier and Pricing cards (AA-996 slice 2). |
| `CREATE NEW TEMPLATE-2.png` | Commercial drawer (`/catalog/trip-plans/[sourceId]`, `…/commercial`) | new (AA-996) | Figma form layout: tour content (title, duration, country, summary, days, inclusions / exclusions) read-only "From CIS" + "Edit in CIS ↗"; commercial fields editable: Supplier (active suppliers) and the per-person price matrix (channel × season / validity × pax band × currency, bk-032) replace the Figma Supplier and Pricing cards (AA-996 slice 2). |
| `CREATE NEW TEMPLATE.png` | Commercial drawer (`/catalog/trip-plans/[sourceId]`, `…/commercial`) | new (AA-996) | Figma form layout: tour content (title, duration, country, summary, days, inclusions / exclusions) read-only "From CIS" + "Edit in CIS ↗"; commercial fields editable: Supplier (active suppliers) and the per-person price matrix (channel × season / validity × pax band × currency, bk-032) replace the Figma Supplier and Pricing cards (AA-996 slice 2). |
| `DELETE ACTIVITY.png` | Deactivate service dialog | replaced-by | Delete → Deactivate (rates and history kept). |
| `DELETE COUNTRY.png` | Deactivate country dialog | replaced-by (new (AA-996)) | Booking status → inactive (soft); reactivation is the same dialog. |
| `DELETE DESTINATION.png` | Deactivate destination dialog | replaced-by (new (AA-996)) | Booking status → inactive (soft). |
| `DELETE HOTEL.png` | Deactivate hotel dialog | replaced-by |  |
| `DELETE ITINERARY BUILDER.png` | Delete draft version dialog | replaced-by | Soft delete of an unsent draft (`deleted_at`); a sent version is never deleted. |
| `DELETE SUPPLIER.png` | — | retired (ADR 0019) | Misnamed export of the Delete User dialog on the retired customer directory (Was `/customers`). The supplier equivalent is DELETE USER-1 → Deactivate supplier. |
| `DELETE TRIP.png` | Make not sellable dialog (`/catalog/trip-plans`, trip plan detail) | replaced-by (new (AA-996)) | Drawn over the Trip Templates list: the trip plan stays in CIS, Booking stops selling it. A trip case is cancelled (status), never deleted. |
| `DELETE USER-1.png` | Deactivate supplier dialog | replaced-by | Off-module export (Suppliers list). |
| `DELETE USER.png` | — | retired (ADR 0019) | Archive customer dialog of the retired customer directory (Was `/customers`). The end traveller lives only in the agency's CRM (AA-Partner); Booking keeps no customer record. |
| `DELETE.png` | — | retired (ADR 0019) | Void customer payment dialog, retired with the customer payments. B2B counterpart: agency invoices and payments, `/agency-billing` and `/agency-billing/invoices/[ref]`. An agency payment is approved or rejected by a second person. |
| `DESTINATION DETAILS.png` | Destination drawer (view) | new (AA-996) |  |
| `DESTINATION MANAGEMENT-1.png` | `/catalog/destinations` | new (AA-996) |  |
| `DESTINATION MANAGEMENT.png` | `/catalog/destinations` | new (AA-996) |  |
| `EDIT ACTIVITY.png` | `/services` | built | Activities → Services (spec §2.2). |
| `EDIT COUNTRY.png` | Country profile drawer (`/catalog/countries`, `/catalog/countries/[iso]`) | new (AA-996) | CIS fields read-only ("From CIS"); Booking status, area, internal notes editable. Countries are not created in Booking. |
| `EDIT DESTINATION.png` | Destination profile drawer (edit) | new (AA-996) | Name, country, coordinates, photos read-only "From CIS"; status + internal notes editable. New places are created in CIS. |
| `EDIT HOTEL-1.png` | `/hotels?view=[id]` hotel drawer | built | AA-1325: the drawer is a quick look; the full record is `/hotels/[code]`. |
| `EDIT HOTEL.png` | `/hotels?edit=[id]` | built | Its Delete button → Deactivate hotel. |
| `EDIT PAYMENT.png` | — | retired (ADR 0019) | Edit customer payment dialog, retired with the customer payments. B2B counterpart: agency invoices and payments, `/agency-billing` and `/agency-billing/invoices/[ref]`. |
| `EDIT PROFILE.png` | Staff role / activation dialog (`/staff`, `/staff/[cisUserId]`); profile read-only in `/settings` | built |  |
| `EDIT SUPPLIER.png` | `/suppliers/[id]/edit` | built |  |
| `EDIT TEMPLATE-1.png` | Commercial drawer (`/catalog/trip-plans/[sourceId]`, `…/commercial`) | new (AA-996) | Figma form layout: tour content (title, duration, country, summary, days, inclusions / exclusions) read-only "From CIS" + "Edit in CIS ↗"; commercial fields editable: Supplier (active suppliers) and the per-person price matrix (channel × season / validity × pax band × currency, bk-032) replace the Figma Supplier and Pricing cards (AA-996 slice 2). |
| `EDIT TEMPLATE-2.png` | Commercial drawer (`/catalog/trip-plans/[sourceId]`, `…/commercial`) | new (AA-996) | Figma form layout: tour content (title, duration, country, summary, days, inclusions / exclusions) read-only "From CIS" + "Edit in CIS ↗"; commercial fields editable: Supplier (active suppliers) and the per-person price matrix (channel × season / validity × pax band × currency, bk-032) replace the Figma Supplier and Pricing cards (AA-996 slice 2). |
| `EDIT TEMPLATE.png` | Commercial drawer (`/catalog/trip-plans/[sourceId]`, `…/commercial`) | new (AA-996) | Figma form layout: tour content (title, duration, country, summary, days, inclusions / exclusions) read-only "From CIS" + "Edit in CIS ↗"; commercial fields editable: Supplier (active suppliers) and the per-person price matrix (channel × season / validity × pax band × currency, bk-032) replace the Figma Supplier and Pricing cards (AA-996 slice 2). |
| `Group 1410084962.png` | `/login` (background) | built |  |
| `HOTEL DETAILS.png` | `/hotels?view=[id]` hotel drawer | built | AA-1325: facts, rooms, suppliers, rates and activity moved to the hotel page `/hotels/[code]` (tabs); the drawer keeps a one-screen quick look. |
| `HOTEL MANAGEMENT.png` | `/hotels` | built | AA-1325: the table by default with a Sellable column; the photo grid (AA-994 S6d, S254 audit #19: first supplier photo or the neutral tile, photo count, place chip, name, code, stars, supplier, status, updated, row menu) at `?view=grid`; the switch keeps the same filters, paging and CSV. |
| `ITINERARY BUILDER-1.png` | `/proposals` (+ row actions) | built |  |
| `ITINERARY BUILDER-2.png` | — | retired (ADR 0019) | Send proposal dialog: Send to the customer is retired. A version sent before stays locked; the preview offers no Send. |
| `ITINERARY BUILDER-3.png` | `/cases/[code]/proposals/[n]` builder | built |  |
| `ITINERARY BUILDER-4.png` | `/cases/[code]/proposals/[n]` builder | built |  |
| `ITINERARY BUILDER.png` | `/proposals` (+ row actions) | built |  |
| `ITINERARY PREVIEW.png` | `/cases/[code]/proposals/[n]/preview` | built |  |
| `NOTIFICATION.png` | `/notifications` | built |  |
| `OVERVIEW-1.png` | Notification popover (topbar bell) | built |  |
| `OVERVIEW.png` | `/today` Today | built | AA-1318: was the Dashboard at the root address, which redirects here; the queues by urgency band (kit NeedsYouNow), at most four KPI tiles, the price setup card and the sales block. AA-1394: for the business owner the page opens with "Only you decide" (decisions in a drawer), then money this month, the B2B funnel, sellable tours by country and the pilot agencies. |
| `PAYMENT & INVOICE-1.png` | — | retired (ADR 0019) | Customer invoices and payments list (Was the Invoices / Payments tabs of `/billing`). `/billing` is now the supplier bills, which keep this layout (KPI row, filters, table, drawer). B2B counterpart: agency invoices and payments, `/agency-billing` and `/agency-billing/invoices/[ref]`. |
| `PAYMENT & INVOICE-2.png` | — | retired (ADR 0019) | See `PAYMENT & INVOICE-1.png`. |
| `PAYMENT & INVOICE-3.png` | — | retired (ADR 0019) | See `PAYMENT & INVOICE-1.png`. |
| `PAYMENT & INVOICE.png` | — | retired (ADR 0019) | See `PAYMENT & INVOICE-1.png`. |
| `PAYMENT DETAILS.png` | — | retired (ADR 0019) | Was `/billing/payments/[ref]`. B2B counterpart: agency invoices and payments, `/agency-billing` and `/agency-billing/invoices/[ref]`. |
| `PAYMENT MANAGEMENt.png` | — | retired (ADR 0019) | Customer payments list (Was the Payments tab of `/billing`). B2B counterpart: agency invoices and payments, `/agency-billing` and `/agency-billing/invoices/[ref]`. |
| `RECORD PAYMENT.png` | — | retired (ADR 0019) | Record customer payment dialog. B2B counterpart: agency invoices and payments, `/agency-billing` and `/agency-billing/invoices/[ref]`. Record payment on an agency invoice needs a document reference and a second person to approve. |
| `RESET PASSWORD.png` | `/settings?tab=security`, staff row "Sign-in & invites in CIS ↗" | replaced-by (new (AA-996)) | No password exists to reset: the company e-mail code is sent by Cognito; access is managed in CIS → Platform → Staff. |
| `SEND REMAINDER.png` | — | retired (ADR 0019) | Frame duplicates CANCEL INVOICE; the customer invoice reminder is retired. Agency invoice reminders are e-mails of a daily job, listed on `/agency-billing/invoices/[ref]`. |
| `SETTINGS-1.png` | `/settings?tab=notifications` | built | Figma's notification list becomes per-type preferences. |
| `SETTINGS-2.png` | `/settings?tab=security` Sign-in & security | replaced-by (new (AA-996)) | Change password → sign-in facts (company e-mail code, session) + "Manage staff & invites in CIS ↗". Booking holds no password. |
| `SETTINGS.png` | `/settings?tab=general` | built | Profile is read-only (CIS owns name, e-mail). |
| `SUPPLIER  DETAILS.png` | `/suppliers/[id]` | built | Tabs not drawn; the Bills tab (AA-682 S4, bk-030) is built without a frame. No Figma export draws a supplier bill or payout: `/billing` (the supplier bills) follows the PAYMENT & INVOICE layout (KPI row, filters, table, drawer). |
| `SUPPLIER MANAGEMENT-1.png` | `/suppliers` | built |  |
| `SUPPLIER MANAGEMENT-2.png` | `/suppliers` | built |  |
| `SUPPLIER MANAGEMENT.png` | `/suppliers` | built |  |
| `TEMPLATE MANAGEMENT-1.png` | `/catalog/trip-plans` | built | -1 / duplicate exports included. |
| `TEMPLATE MANAGEMENT.png` | `/catalog/trip-plans` | built | -1 / duplicate exports included. |
| `TRIP CASES  DETAILS-1.png` | `/cases/[code]?tab=proposals` | built |  |
| `TRIP CASES  DETAILS-2.png` | — | retired (ADR 0019) | Was `/cases/[code]?tab=billing` (the customer invoice of the case). Supplier costs of a case: Cost vs billed on `/cases/[code]?tab=suppliers`. |
| `TRIP CASES  DETAILS.png` | `/cases/[code]` Overview | built |  |
| `TRIP CASES MANAGEMENT.png` | `/cases` | built | TRIP PLAN MANAGEMENT is the Trip cases list (spec 05; nav "Trip cases"). |
| `TRIP CHECKS.png` | `/trip-checks` | built |  |
| `TRIP PLAN MANAGEMENT.png` | `/cases` | built | TRIP PLAN MANAGEMENT is the Trip cases list (spec 05; nav "Trip cases"). |
| `TRIP PLAN TEMPLATES-1.png` | `/catalog/trip-plans` | built | -1 / duplicate exports included. |
| `TRIP PLAN TEMPLATES.png` | `/catalog/trip-plans` | built | -1 / duplicate exports included. |
| `TRIP TEMPLATE DETAILS-1.png` | Use trip plan for a trip case dialog | built |  |
| `TRIP TEMPLATE DETAILS-2.png` | `/catalog/trip-plans/[sourceId]` | built |  |
| `TRIP TEMPLATE DETAILS.png` | `/catalog/trip-plans/[sourceId]` | built |  |
| `TRIP TEMPLATES-1.png` | `/catalog/trip-plans` | built | -1 / duplicate exports included. |
| `TRIP TEMPLATES.png` | `/catalog/trip-plans` | built | -1 / duplicate exports included. |
| `UNPUBLISH ACTIVITY.png` | Deactivate service dialog | replaced-by | Unpublish → Deactivate. |
| `UNPUBLISH TEMPLATE.png` | Make not sellable dialog | replaced-by (new (AA-996)) | Unpublish → not sellable in Booking; CIS publishing is untouched. |
| `UNPUBLISHED COUNTRY.png` | Deactivate country dialog | replaced-by (new (AA-996)) | Booking status → inactive (soft); reactivation is the same dialog. |
| `USER  DETAILS-1.png` | — | retired (ADR 0019) | Was `/customers/[id]`. The end traveller lives only in the agency's CRM (AA-Partner); Booking keeps no customer record. |
| `USER  DETAILS-2.png` | — | retired (ADR 0019) | Was `/customers/[id]`. The end traveller lives only in the agency's CRM (AA-Partner); Booking keeps no customer record. |
| `USER  DETAILS-3.png` | `/cases/[code]` inquiry panel | built |  |
| `USER  DETAILS-4.png` | `/cases/[code]` inquiry panel | built |  |
| `USER  DETAILS-5.png` | `/cases/[code]` inquiry panel | built |  |
| `USER  DETAILS-6.png` | Convert inquiry dialog (case workspace) | built |  |
| `USER  DETAILS-7.png` | Decline inquiry dialog (case workspace) | built |  |
| `USER  DETAILS.png` | — | retired (ADR 0019) | Was `/customers/[id]`. The end traveller lives only in the agency's CRM (AA-Partner); Booking keeps no customer record. |
| `USER DETAILS.png` | `/staff/[cisUserId]` | built |  |
| `USER MANAGEMENT-1.png` | — | retired (ADR 0019) | Was `/customers`. The end traveller lives only in the agency's CRM (AA-Partner); Booking keeps no customer record. |
| `USER MANAGEMENT-2.png` | — | retired (ADR 0019) | Was `/customers`. The end traveller lives only in the agency's CRM (AA-Partner); Booking keeps no customer record. |
| `USER MANAGEMENT-3.png` | — | retired (ADR 0019) | Was `/customers`. The end traveller lives only in the agency's CRM (AA-Partner); Booking keeps no customer record. |
| `USER MANAGEMENT-4.png` | — | retired (ADR 0019) | Was `/customers`. The end traveller lives only in the agency's CRM (AA-Partner); Booking keeps no customer record. |
| `USER MANAGEMENT.png` | — | retired (ADR 0019) | Was `/customers`. The end traveller lives only in the agency's CRM (AA-Partner); Booking keeps no customer record. |
| `USER.png` | `/staff` + "Invite staff in CIS ↗" action | replaced-by (new (AA-996)) | The Invite modal becomes a link to CIS → Platform → Staff (accounts and invites live in CIS, O1). |
| `View Details-1.png` | — | retired (ADR 0019) | Was `/billing/invoices/[number]` (customer invoice). B2B counterpart: agency invoices and payments, `/agency-billing` and `/agency-billing/invoices/[ref]`. |
| `View Details-2.png` | — | retired (ADR 0019) | Was `/billing/invoices/[number]` (customer invoice). B2B counterpart: agency invoices and payments, `/agency-billing` and `/agency-billing/invoices/[ref]`. |
| `View Details-3.png` | Trip check drawer | built |  |
| `View Details.png` | — | retired (ADR 0019) | Was `/billing/invoices/[number]` (customer invoice). B2B counterpart: agency invoices and payments, `/agency-billing` and `/agency-billing/invoices/[ref]`. |

Totals (120 files): 55 built, 19 new (AA-996), 16 replaced-by (8 of them built by AA-996:
Sign-in & security for SETTINGS-2 and RESET PASSWORD, the CIS invite link for USER, Make not sellable for DELETE TRIP and
UNPUBLISH TEMPLATE, Deactivate country for DELETE COUNTRY and UNPUBLISHED COUNTRY, Deactivate destination for DELETE
DESTINATION), 2 duplicate / misfiled, 28 retired (ADR 0019). Before ADR 0019 (S254): 78 built, 19 new, 19 replaced-by,
4 duplicate / misfiled.
