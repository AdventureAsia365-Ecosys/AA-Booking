# AA-1363 — bk-094: pre-travel gates (migration only)

Slice 7 of the B2B booking pipeline epic (PR-33 steps 8 and 9; S302 gap analysis 2.3). This PR is the migration-only
half (MIG-4). The code PR (`app.ops.pretravel`, the lifecycle gates, the reconfirm action, the daily open-lines alert,
the voucher refusals) raises readiness to bk-094. Its note is `AA-1363.md`.

## Decisions

- **One blockers view, five kinds.** `booking.v_trip_case_supply_blockers` lists what keeps a sold trip from being
  ready: `desk_open` (an agency line still on request), `tour_no_parts` (a confirmed tour line with no components and
  no confirmed booking of its itinerary item), `booking_waiting`, `item_not_booked` and `part_not_booked`. The guard,
  the lifecycle job, the alert job and the case page all read this one list.
- **The supply state counts the two leaking line kinds.** `v_trip_case_supply_state` is `confirming` while a
  `desk_open` or `tour_no_parts` row exists. Its columns stay the same: an older migration's replay (the Integration
  Tests re-run files) replaces the view with its own body, and `CREATE OR REPLACE VIEW` cannot drop a column.
- **A part-less tour line is ready when its itinerary item has a confirmed booking.** Every hold line has a version
  item at its position (`holds._open_case`). The hand-priced tour booking (AA-1362) already books that item; staff can
  now book it by hand too (code PR). No new column is needed.
- **Reconfirmation on the supplier booking.** `reconfirmed_at` + `reconfirmed_by` (staff id, like `confirmed_by`). A
  separate trigger keeps the rules (never on insert, only a confirmed booking, never before its confirmation, never
  cleared by hand) and clears it on a re-request. The existing `supplier_bookings_guard` stays untouched.
- **The guard checks supply on both travel gates.** `pre_departure` and `on_trip` need the supply `booked` or `none`
  and name up to 10 blockers. The T-N reconfirmation is checked by the app: the database has no reader of policy
  values.
- **Two day counts** in Pricing > Policy, section operations, group pricing: `supplier_reconfirm_days` (7) and
  `open_lines_alert_days` (14), approved by another actor in the seed.

## Changed

- `migrations/094_pretravel_gates.sql`.
- `backend/tests/integration/test_bk094_schema.py`: registration, re-run, seeds, grants, the blockers and the state,
  both travel gates (blocked and allowed), the reconfirmation rules.

## Tradeoffs

- At apply, a case on Dev with an open desk line or a part-less tour line stops reaching `pre_departure` until the
  line is answered or booked. That is the fix. The running code reports it as blocked `not_booked` and notifies staff.
- The blockers list repeats the supply state's item and part rules. The state view keeps its own counts so its columns
  and its other readers do not change.

## Should know

- Contract class (ALTER of `supplier_bookings`, replaced view and function, config rows): Infra Migration Apply
  applies it once every job table is idle.
- Number bk-094 = main max + 1 (bk-093 on main).
