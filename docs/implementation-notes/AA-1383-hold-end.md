# AA-1383 (lane l12, S306) — a supplier request ends with its agency hold

The B2B pipeline rehearsal of 06/12/2026 (run b2b20261206-1) made two supplier requests on a synthetic DMC, then its
cleanup withdrew the CRM proposal and marked the trip Lost; both requests stayed open in Booking, and the DMC would
have kept getting the 12 h and 20 h reminders and the staff an overdue alert. The schema is the migration-only PR
before this one (`docs/implementation-notes/AA-1383-bk088.md`, bk-088); this code PR raises readiness to bk-088.

## Decisions

- **Three triggers, one function** (`app/b2b/supplier_request_hold_end.py`, `withdraw_for_hold`, in the caller's
  transaction): the agency's release (`DELETE /b2b/v1/holds/{id}`, reason `hold_released`; a release that finds the
  hold past its expiry writes it expired and uses `hold_expired`), the expiry job (`bk_b2b_hold_expire`,
  `hold_expired`) and the agency's booking cancel (`booking_cancelled`, the staff desk cancel goes through the same
  `cancel_in`). The hold's own status change and the requests' cancel commit together.
- **Which requests**: the live ones (open, confirmed, confirmed at a new net) of the hold's agency request with an item
  on one of the hold's quotes (its quote, or a provisional quote its final quote replaced), and none on a quote of
  another live hold of the same request, nor on a quote priced after the hold was placed. The last rule keeps the CRM's
  re-check working: it quotes the client's new choice first (the quote reuses the live requests and adds its items),
  then releases the old hold, then holds the new quote; without it the release would cancel the requests the new hold
  is about to need.
- **Confirmed requests end too**, not only open ones: a DMC that confirmed is holding space for a hold nobody will
  book. The staff get a notice (`supplier_request.hold_ended`, as a superseded confirmed request does) so they make
  sure the DMC lets it go.
- **Telling the DMC**: only when the request e-mail reached it (`mail_status = 'sent'`), through the existing
  `bk_supplier_request_mail` job with a new payload field `notice = 'withdrawn'` (no new job kind): one short e-mail
  that the request is no longer needed, the same address and the same staff-inbox redirect outside prod. It never
  writes the request's `mail_status` (that describes the request e-mail); a refused or unsendable notice tells the
  staff once (`supplier_request.withdrawn_mail_failed`). A request whose e-mail never left (queued, failed, no
  address, as every synthetic DMC on Dev) tells nobody: nothing was asked of the DMC.
- **Audit**: one `supplier_request.withdrawn` row per request (the action of a staff withdraw) with `after.reason` and
  `after.hold_id`; the actor is the hold's caller (the agency's M2M client, or the staff member of a desk booking) or
  `system:bk_b2b_hold_expire`.
- **Agency feed**: each cancel pushes `line.supplier_status` like a staff withdraw (the line reads `not_requested`;
  the CRM moves an option back to on request, it never treats it as confirmed).
- **E2E fallback (A10e-8, auth change)**: the staff identity may withdraw a supplier request of the pricing maker's
  synthetic supplier on a synthetic agency (`SUPPLIER_REQUEST_WITHDRAW`, no body, the A10e-7 record check, 403
  `e2e_synthetic_only` otherwise, before the staff row sync). Needed for the requests of run b2b20261206-1: that
  proposal was withdrawn before this change, so its hold never reached the release path, and for a synthetic run whose
  hold release fails. Only the staff identity (the rehearsal's desk user), not the pricing maker.

## Changed

- New `app/b2b/supplier_request_hold_end.py`; `app/b2b/holds.py` (`release_hold`, `_end_requests`),
  `app/b2b/expiry.py` (`expire_due`), `app/b2b/cancellation.py` (`cancel_in`), `app/b2b/supplier_request_mail.py`
  (`run_withdrawn`, the withdrawn renderers, the handler's `notice` field), `app/db.py` (readiness bk-088).
- `app/auth/e2e_staff.py` / `app/auth/e2e_staff_supply.py`: A10e-8.
- `frontend/lib/api/supplierRequests.ts`: the three new `cancel_reason` values (type only; no screen shows the reason).
- `CONTEXT.md`: module map, B2B holds, "Supplier requests" (the hold ends, its requests end), A10e-8.
- Tests: new `tests/unit/test_aa1383_hold_end.py` (the function, the three callers, the e-mail, A10e-8 through the
  real app), new `tests/integration/test_aa1383_hold_end.py` (release, re-check then expiry, booking cancel, over HTTP
  on PostgreSQL); the reviewed allow-list tests of AA-1087 and AA-1153. `test_bk022_b2b.py` / `test_bk026_b2b.py`:
  their fixtures put bk-081 / bk-083 back (see Should know) and the bk-022 feed now ends with the cancelled
  booking's `line.supplier_status` (`not_requested`) for the room.

## Tradeoffs

- A request shared with a quote priced after the hold stays open even when that newer quote is never held (the agency
  looked at a new choice and walked away): it then waits until staff withdraw it, as an unheld quote's request did
  before. Cancelling it would break the CRM's re-check, which is the common path. `quote_expired` stays without a
  producer (out of scope).
- The withdrawn notice reuses the request e-mail job (a payload field) rather than a new job kind: no new registry
  entry, deploy gate or retention row; the handler refuses any other `notice` value.
- No new threshold, limit or setting, but **new supplier-facing wording**: the withdrawn e-mail's subject and body
  lines (`render_withdrawn_text`, `render_withdrawn_html`, the subject in `_message`) are hard-coded like the AA-1357
  request and reminder e-mails, because Booking has no admin-editable e-mail template setting yet. A business owner
  may want to change what the DMC reads, so this is a deferral, not a design choice: a follow-up issue (proposed to the
  tech lead in the lane report) moves all three supplier e-mails' wording (request, reminder, withdrawn: subjects and
  body lines) into Booking's admin-editable settings together, seeded with today's text, editable by the
  administrator and audited, with the renderers filling in only code, due time and items (which keeps the
  `MAIL_VIEW_KEYS` no-identity guard). Moving only the new e-mail now would leave the other two behind.

## Should know

- Chain: bk-088 (migration-only PR) must be applied on Dev before this PR merges (readiness bk-088). If the other
  lane's bk-087 moves, both renumber together.
- The CRM side (AA-Partner, same lane): withdrawing a sent proposal now releases its Booking hold, which is what
  reaches `release_hold` here; so does marking its trip Lost (or cancelling it) once the stage Undo window is over
  (the CRM's Booking sync releases the sent version's hold). Only a hold the CRM cannot release (Booking gave no
  answer for good) waits until it runs out (48 h), then the expiry job ends the requests.
- Not a trigger: a new hold of the same proposal version writing down an old one already past its expiry
  (`holds._create`). The new quote it holds either reuses those requests (kept) or superseded them already.
- A10e is TEMPORARY like the whole A10 family: removed at go-live (AA-1054).
- No paid call, no personal data: codes, ids and a reason. Fixtures use invented names only.
- Integration tests: the agency cancel now writes `line.supplier_status` as role `booking`. A test re-run of
  bk-022 (its table-level `REVOKE` on `booking.outbox` drops the later column grants) or bk-023 takes back the
  bk-081 column grants and CHECK, so the cancel failed with `permission denied for table outbox` in CI. Dev is
  not affected (each file runs once there); the B2B fixtures re-apply bk-081 / bk-083 first, as AA-1357 does.
