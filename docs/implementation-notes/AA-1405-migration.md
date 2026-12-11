# AA-1405 — migration bk-097 (the "Decided by rules" watch tile; also seeds the AA-loss cancellation window)

Migration-only PR of the MIG-4 chain (lane l14, S311). The code PR's note is `AA-1405.md` (the tile, the audit filter,
the marker write); the AA-loss cancellation warning (the second parameter of this file) has its own note `AA-1412.md`
in its code PR.

## Decisions

- **Two pricing policy parameters, one file**: `rule_decisions_window_days` = 1 day and
  `cancellation_aa_loss_window_days` = 30 days, both in Pricing > Policy section `security` (next to the
  owner-oversight switches), approved by the administrator group (`pricing_policy.approve_admin`). Every window is an
  admin-edited value (tech lead S279), never a code literal. The second one was added here because the file was not
  merged yet: one Migration Apply run carries both (one copy, one apply).
- **The closed list of rule decisions is a DB CHECK** (`audit_logs_auto_rule_chk`), not a convention: only a system
  `b2b_line.accepted` by `system:supplier_confirmation` with `auto_rule = supplier_full_confirm` may carry the
  marker. A money, approval, staff or housekeeping row never can. `COALESCE(..., false)` so a row without `actor_ref`
  (NULL in the row-value IN) is refused, never let through by a NULL CHECK result.
- **Done-when reworded**: the issue named an existing "DB CHECK: system is never the approver"; no such CHECK exists in
  the live schema (every `- check` line of `docs/architecture/db-schema-reference.md` read: the money approver CHECKs
  enforce approver <> maker, nothing about `system:`; the approver always comes from the staff session in code). The
  safety control is shown with this new CHECK (no money row can carry the rule marker) plus the existing maker-checker
  tests, which stay unchanged.
- Partial index on the marker, the bk-064 `audit_logs_owner_self_idx` pattern (`created_at DESC WHERE ...`).

## Changed

- `migrations/097_rule_decisions_audit.sql` (contract class, no `-- migrate:` line),
  `backend/tests/integration/test_bk097_schema.py`, `CONTEXT.md` (the bk-097 entry).

## Tradeoffs

- ADD CONSTRAINT NOT VALID then VALIDATE takes a short ACCESS EXCLUSIVE lock on `booking.audit_logs` (about 1.8k rows,
  `lock_timeout` 5s); applied when every job table is idle. VALIDATE only reads, so the erase guard (an UPDATE trigger)
  is not hit.
- A new rule needs a new migration and a review. That is on purpose: the list of what the system decides alone is a
  reviewed decision.

## Should know

- Number bk-097, right after bk-096 (the DMC answer link migration of another S311 lane). If it moves: file name,
  header, post-check, registration, ids `…b97000…` / `…b97001…`, the test file, `CONTEXT.md` (git grep '097_' and
  'bk-097').
- The running code ignores both keys (`app.pricing.policy_values` ignores a key not in `PARAMS`) and never writes the
  marker until the code PRs.
