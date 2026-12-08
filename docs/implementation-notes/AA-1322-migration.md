# AA-1322 — migration bk-091 (when an agency hold counts as ending soon on the B2B desk inbox)

Migration-only PR of the MIG-4 chain (lane ui stage 1, S308). The code PR's note is `AA-1322.md` (the inbox API, the
page, the Agency bookings route, the "service date passed" state).

## Decisions

- **One pricing policy parameter, not a settings row**: `b2b_desk_hold_ends_soon_hours` = 24 hours, section `desk`
  of Pricing > Policy (next to `b2b_on_request_due_soon_hours`), approved by the pricing group. Every threshold is an
  admin-edited policy value (tech lead S279); the inbox reads the value in force each time it lists.
- **24 hours**: one working day, the same horizon as the supplier answer window (`supplier_request_answer_hours`, 24):
  a hold that ends within it can still be saved by one chase of a supplier or one reminder to the agency. Bounds in
  the code PR: 1 to 168 hours.
- Version 1 made by `seed:bk-091`, approved by another actor (maker-checker), like bk-072 / bk-074.

## Changed

- `migrations/091_desk_hold_ends_soon_policy.sql` (contract class), `backend/tests/integration/test_bk091_schema.py`,
  `CONTEXT.md` (the bk-091 entry).

## Tradeoffs

- A policy parameter needs this migration (and the code PR's readiness bump) where a code constant would not; the
  thresholds rule wins. The code PR does not fail without it: the inbox reports the "Hold ends soon" kind as
  unavailable until a value is in force, every other kind still lists.

## Should know

- Number: first assigned bk-094 by the S308 coordinator (bk-090 to bk-093 held for other lanes), then renumbered to
  bk-091 (file, header, post-check, registration, ids `…b91000…`, test file `test_bk091_schema.py`, CONTEXT.md and the
  code PR's readiness key) once only one other lane needed a migration: bk-090 is that lane's voucher migration, which
  merges first. If the number moves again, rename the same places before any copy to AA-CIS-Infra or apply.
- Nothing changes at apply: the running code does not know the key (`policy_values` ignores it).
- `test_migration_numbers_are_unique_and_contiguous` fails on this branch alone (gap at bk-090) until the voucher
  migration PR (bk-090) is on main; merge this PR after it, then rebase. Every other migration guard test passes.
