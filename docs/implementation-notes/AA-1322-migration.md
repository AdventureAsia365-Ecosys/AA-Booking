# AA-1322 — migration bk-094 (when an agency hold counts as ending soon on the B2B desk inbox)

Migration-only PR of the MIG-4 chain (lane ui stage 1, S308). The code PR's note is `AA-1322.md` (the inbox API, the
page, the Agency bookings route, the "service date passed" state).

## Decisions

- **One pricing policy parameter, not a settings row**: `b2b_desk_hold_ends_soon_hours` = 24 hours, section `desk`
  of Pricing > Policy (next to `b2b_on_request_due_soon_hours`), approved by the pricing group. Every threshold is an
  admin-edited policy value (tech lead S279); the inbox reads the value in force each time it lists.
- **24 hours**: one working day, the same horizon as the supplier answer window (`supplier_request_answer_hours`, 24):
  a hold that ends within it can still be saved by one chase of a supplier or one reminder to the agency. Bounds in
  the code PR: 1 to 168 hours.
- Version 1 made by `seed:bk-094`, approved by another actor (maker-checker), like bk-072 / bk-074.

## Changed

- `migrations/094_desk_hold_ends_soon_policy.sql` (contract class), `backend/tests/integration/test_bk094_schema.py`,
  `CONTEXT.md` (the bk-094 entry).

## Tradeoffs

- A policy parameter needs this migration (and the code PR's readiness bump) where a code constant would not; the
  thresholds rule wins. The code PR does not fail without it: the inbox reports the "Hold ends soon" kind as
  unavailable until a value is in force, every other kind still lists.

## Should know

- Number: bk-094 was assigned to this lane by the S308 coordinator (bk-090 to bk-093 for other lanes). If those lanes
  need no migration, renumber to the next free key before any copy to AA-CIS-Infra or apply: file name, header,
  post-check, registration, ids (`…b94000…`), test, CONTEXT.md and the code PR's readiness key.
- Nothing changes at apply: the running code does not know the key (`policy_values` ignores it).
- `test_migration_numbers_are_unique_and_contiguous` fails on this branch alone (gap bk-090 to bk-093) until the other
  lanes' migration PRs are on main; merge this PR after them (or renumber, above). Every other migration guard test
  passes.
