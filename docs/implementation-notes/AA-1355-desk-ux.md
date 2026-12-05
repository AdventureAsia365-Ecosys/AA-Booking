# AA-1355 — B2B desk usability, phase 1 (lane l18, S305)

Source: the approval-UX advisory approved by the tech lead on 05/12/2026 (root
`docs/audits/2026-12-05-S305-approval-ux/README.md`, decisions 1 yes, 2 yes, 3 48 h, 4 keep, 5 later). This slice
holds only the items that do not wait for the coming per-DMC / per-agency policy model. The removal of the free
cancel after a price rise and the E2E permission are another lane (no change here to the final-quote free-cancel code
or `app/auth/e2e_staff*.py`). The 48-hour hold after a price change waits for the policy model (not added).

## Decisions

- **What is asked, on the row**: the list query summarises the newest quote's copy of each request item (a requote
  copies items) with one `LEFT JOIN LATERAL`: first item description, item count, first service date, checkout after
  the last room night, room nights (hotel items only), the largest group of an item (party size) and the supplier
  price as priced (only when every item has a net in one currency). No new column, no migration.
- **Price preview = the stored rule**: `final_quote.price_quote` is extracted from `settle_hold` (same code, moved),
  and both `settle_hold` and the new `answer_preview` call it. The preview adds the typed answer as a new-net row,
  applies `answered_since` / `repriceable` like the real settle, and writes nothing. An integration test asserts the
  previewed total equals the stored final quote after the answer.
- **Preview targets**: every live hold whose quote carries the request; with no live hold, the newest quote that
  carries it (the agency's hold will be priced at that price as it is placed). `waits_for_others` says another
  supplier of the quote is still open (the price applies with that answer); `kept = unpriced_tour` explains a price
  that stays although a new net was typed.
- **Preview is a GET** (query parameters): it is a read, so the read-only E2E staff user may open the drawer too
  (any non-GET is refused 403 `e2e_read_only` for that user, and that list is another lane's file).
- **Auto-accept** (decision 2): only a `supplier` line whose every supplier confirmed (`confirmed` / `price_changed`,
  the confirm gate's own rule) on a confirmed booking, with no live supplier booking. Two moments: the agency's confirm
  (run before `desk.open_requests`, so the staff notification counts only the lines still open) and the supplier
  answer that completes a line of an already confirmed booking (an administrator override booked it first).
- **Who accepted**: `b2b_hold_lines.answered_by` references `booking.staff_users`, so a system accept leaves it NULL
  (with `answered_at`); the audit row says actor type `system`, actor `system:supplier_confirmation`. The desk list
  derives `auto_accepted` from that (no new column).
- **A supplier booking may still decline an auto-accepted line**: the AA-1358 note warned that a later supplier booking
  decline would meet an answered line. Staff accepts stay "answered once"; a system accept is reopened by its supplier
  booking's decline only (the supplier's later no to the booking itself), so the D13 tie-in keeps working.
- **A supplier booking of an auto-accepted line may still be cancelled** (review fix): with auto-accept at the
  agency's confirm, almost every on-request line is `confirmed` before ops generate its supplier booking, and the
  old guard (409 `b2b_line_answered` whenever the linked line is confirmed) left a wrong or duplicate
  pending / requested booking stuck. `supplier_bookings.cancel` now allows it when the line is system-accepted
  (`auto_accept.withdrawable`, on `is_auto_accepted`: answered, no staff member) and the booking is not confirmed.
  The helper lives in `auto_accept` because `supplier_bookings.py` is at its code-health file-size baseline. The line keeps its
  `confirmed` status (nothing new reaches the agency). A confirmed booking, or a line a staff member answered, keeps
  the old refusal; `rerequest` (confirmed to requested) stays refused for every linked booking, as before.
- **Test data**: one helper (`desk_filters.agency_filter`) for every desk list and its count, on the
  `b2b_partners` alias, against `catalog.v_tenant_account_v1.is_synthetic`, feature-detected (no view: nothing hidden,
  so a missing view never hides real work). Superseded requests are hidden with the same switch. My work's on-request
  tile follows the On request tab's default (hidden).
- **Counts match lists**: `desk_counts.summary` reads each number with its list's own condition (supplier requests
  per filter, waiting holds = the gate list's own length, agency bookings awaiting approval). The header tiles and tab
  badges read the summary; the integration test asserts tile = badge = list length with and without test data.
- **One name per state**: `frontend/lib/deskLabels.ts` holds the desk's vocabulary ("Waiting for supplier", "Supplier
  overdue", "Supplier confirmed", "Confirmed, new price", "Supplier declined", "Supplier not asked", "Withdrawn",
  "Waiting for the agency"); the requests tab, the drawer and the gate tab use it ("Confirmed at a new net" is gone).
- **Bulk remind**: kit `DataTable` `enableSelection` + `bulkActions` (no kit core change); the server takes the
  codes, reminds each through `remind_now` in its own transaction (open, under the reminder limit) and answers per
  item. The toast reads "2 reminded, 1 skipped: 1 already answered or withdrawn".
- **Wall clock in the UI**: due chips use a `useNow` hook (read in an effect, every minute) so render stays pure
  (react-hooks/purity).

## Changed

- Backend: new `app/b2b/{answer_preview,auto_accept,desk_counts,desk_filters,supplier_request_desk}.py`;
  `final_quote.price_quote` extracted; `supplier_requests.answer` returns `auto_accepted`; the list moved to
  `supplier_request_desk`; `holds.confirm_in` auto-accepts; `desk.answer_line` lets a supplier booking decline an
  auto-accepted line; `supplier_bookings.cancel` withdraws a pending / requested booking of an auto-accepted line;
  `include_test` on summary, on-request, entries, supplier-gate and supplier-requests.
- Routes: `GET /booking/b2b-desk/supplier-requests/{ref}/preview`, `POST /booking/b2b-desk/supplier-requests/remind`
  (both in the existing `supplier_requests` router module: no new route group for the catalogue).
- Frontend: the Supplier requests tab rows, the Record answer drawer (`RecordAnswerDrawer.tsx`), shared cells, the
  desk header (six tiles incl. "Waiting for supplier" and "Supplier overdue", tab badges, "Show test data" switch),
  the gate tab's "Waiting for the agency", the On request tab's "Accepted on the supplier's yes".
- Tests: unit `test_aa1355_desk_ux.py` (100 % of the new modules), integration `test_aa1355_desk_ux.py`, node
  `lib/deskLabels.test.mjs`, layout-mock `e2e/layout/s305-b2b-desk-ux.spec.ts` (1440 / 1280 / 390, light and dark).
  Existing desk tests follow the auto-accept (aa1358, bk020, aa1153); bk022 / bk026_b2b keep their lines on the desk
  (they test the desk and the D13 tie-in of a line the system does not accept); the D13 flow with auto-accept on
  (agency confirm, generate, request, cancel, then a declined booking) is in integration `test_aa1355_desk_ux.py`,
  and the cancel branches in unit `test_aa1355_desk_ux.py`.

## Tradeoffs

- Auto-accept at the confirm changes the agency's confirm answer (`lines[].status` is `confirmed` for such a line,
  and `line.confirmed` follows at once) — the contract already allows both values; no CRM change is needed.
- The gate's "waiting" count reruns its list (≤ 100 holds, a few queries each) on every summary read (60 s refresh).
  Fine on Dev; a SQL count is a follow-up if the list grows.
- Bulk remind's cap (`BULK_MAX = 200`) is a request-size guard equal to the list's default page, not a business
  threshold; no admin setting added for it.
- The preview shows each affected quote; the drawer lists them all (usually one).

## Should know

- Lane l16 (no free cancel) edits `final_quote.py`, `SupplierGateTab.*`, `supplier_gate.py`, `CONTEXT.md` and
  `docs/api/openapi.json` too. The hunks here avoid its lines (the `price_quote` extraction stops before the
  `stage = …` / `_store(...)` call; the gate pill is below `finalPriceText`), but `docs/api/openapi.json` will need a
  regeneration after both merge (`python3 scripts/export_openapi.py`).
- No migration, no new setting, no new job kind, no new permission.
