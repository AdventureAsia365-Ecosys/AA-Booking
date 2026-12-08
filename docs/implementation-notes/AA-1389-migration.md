# AA-1389 — migration bk-093 (the switch and limits of the cross-app counts route)

Migration-only PR of the MIG-4 chain (S308 wave 2, lane counts, Booking). The code PR's note is `AA-1389.md` (the
serve route `GET /booking/workqueue/v1/counts`, the admin route `GET|PUT /booking/workqueue-settings`, the Settings >
General block).

## Decisions

- **A dedicated `booking.settings` row, not a pricing policy parameter**: root ADR 0025 decision 6.7 says the switch
  and limits live in "a dedicated workqueue settings row, not the maker-checker pricing policy params". Turning an edge
  off must be one admin action that applies at once (no second approver, no `effective_from`).
- **Seeded on** (`serve_enabled` true, 30 requests per person and minute, 300 per peer client and minute): Dev runs
  all six edges (ADR 0025 Note S308). Outside dev / test / local the code fence `PHASE_B_LIVE = False` keeps the route
  off whatever the row says.
- **Shape CHECK** `settings_workqueue_shape_chk`: exactly three keys, a boolean and two whole numbers within 1-120 and
  10-3000 (the same bounds as the code, which also clamps what it reads). Other rows are not affected.
- **One-row write for the app**: `GRANT UPDATE (value, updated_at)` to role `booking` plus the trigger
  `settings_update_guard`, which refuses role `booking` any row but `workqueue` and any change of its key. The other
  rows stay read-only to the app, as since bk-005.

## Changed

- `migrations/093_workqueue_settings.sql` (contract class), `backend/tests/integration/test_bk093_schema.py`,
  `CONTEXT.md` (the bk-093 entry), `backend/tests/integration/test_bk005_w1.py` (`GET /booking/settings` lists every
  row, so the new row is in its expected values), `backend/tests/unit/test_migration_guard.py` (bk-092 reserved for the
  B2B desk custom role PR of the same wave).

## Tradeoffs

- A column grant and a trigger on `booking.settings` rather than a new table (DM-7.1: no new table for one row); the
  trigger keeps the app's write to that one row.
- The row shows in the read-only `GET /booking/settings` list like every row; the admin edits it only through its own
  route (capability `workqueue.approve`).

## Should know

- Number: bk-092 at lane time, renumbered to bk-093 because bk-092 is the B2B desk custom role (AA-1393, PR #444).
  The CI "Migration preflight" refuses 093 as "not the next one" until bk-092 is on main; merge after #444, then merge
  `origin/main` in. If the number moves again, rename the file, header, guard, registration, test file and CONTEXT.md
  entry (`git grep '093_'` and `bk-093`) before any copy to AA-CIS-Infra or apply.
- Nothing changes at apply: the running code does not read the row. The code PR raises readiness to bk-093 and merges
  after this file is applied on Dev.
- Undo (a later bk- file, after the code is reverted): drop the trigger and its function, revoke the column grant, drop
  the CHECK, delete the row.
