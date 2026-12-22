# AA-1471 — migration: the pilot rehearsal set and its cap

The migration-only PR of AA-1471 (MIG-4; the code PR carries the full note, `AA-1471.md`). File
`migrations/106_rehearsal_set.sql` (key bk-106).

## Decisions

- One settings row, not a column on `trip_plans`: the set is one administrator decision with one reason, read and
  emptied as a whole, and nothing of it stays on the plans after the pilot starts. The mechanism is the one of
  `role_tabs` (bk-101): the app may update that row only, the route audits it.
- The cap is a Pricing > Policy parameter (`rehearsal_set_max`, 50, the upper end of the business owner's 30 to 50
  pilot tours), so changing it needs a second person. The CHECK holds the technical bound of 100.
- Number bk-106, the next free one on main (a real number, not the `NEXT_bk` placeholder: the code PR names the key in
  its readiness list, and the migration guard test refuses a file name without a number).

## Changed

- `migrations/106_rehearsal_set.sql` (contract: config rows, a CHECK, the body of `settings_update_guard`).
- `docs/context/migrations.md`: its entry.
- `backend/tests/integration/test_aa1471_rehearsal_set_schema.py` (new); the settings list of `test_bk005_w1.py`.

## Tradeoffs

- The trigger body is replaced once more for one row name; a later file that replaces it must keep all three names.

## Should know

- Applied on Dev by Infra Migration Apply once every job table is idle; the running code reads neither the row nor the
  key.
- `test_aa1432_role_tabs_schema.py` replays bk-101, which would put the older trigger body back: it now runs this file
  after it.
