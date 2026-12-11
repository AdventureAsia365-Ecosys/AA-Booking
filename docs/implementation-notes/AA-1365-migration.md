# AA-1365 — bk-095: changes after confirmation (migration only)

Slice 9 of the B2B booking pipeline epic (PR-33, S302 gap analysis 2.3 "changes"). This PR is the migration-only half
(MIG-4). The code PR (supplier cancellation fees from the contract tiers, AA's net in the cancel dry run, the agency's
own cancellation policy, the amendment flow, same-class alternatives after a decline) raises readiness to bk-095. Its
note is `AA-1365.md`.

## Decisions

- **The agency's own cancellation policy is a row of `cancellation_policies`.** A new column `party_tenant_id` (the
  agency's tenant) keeps the existing maker-checker (`policy_approvals`), the history and the staff page. An agency
  policy is agency-wide (CHECK: no trip plan). The business owner's default (question 5) is "the agency's terms when
  it has its own, else the tour's policy", so the app resolves agency > tour > default.
- **The scope index includes the agency.** `cancellation_policies_scope_v2_uq` on (channel, trip plan, agency, day),
  NULLS NOT DISTINCT; the bk-021 index is dropped, else a second agency (or the default) could not have a policy dated
  the same day. The running code inserts without `ON CONFLICT` (it catches the unique violation), so no code names the
  index.
- **An amendment is its own record.** `b2b_amendments` keeps the quote the booking held, the quote for the new dates /
  party and, once applied, the final quote. Old quotes are never changed (quotes are append-only), so the audit trail
  is the three quote ids plus the audit rows.
- **No free text.** The staff reason is a code (`client_request`, `agency_request`, `other`); any words go to the
  audit row of the trip case, which the tenant erasure already redacts. Travellers are counts only (DM-6.8).
- **One waiting amendment per booking** (partial unique index). A second change waits until the first is applied or
  withdrawn.
- **The app updates only the decision columns** (column grant) and the guard keeps what was asked fixed and the status
  moving once.

## Changed

- `migrations/095_after_confirm_changes.sql`.
- `backend/tests/integration/test_bk095_schema.py`: registration and re-run, the agency scope (one per agency and
  day, agency-wide), the amendment life and its fixed facts, the column grant.
- `backend/app/b2b/partner_restore_drill.py`: `b2b_amendments` (by partner) and `cancellation_policies` (by
  `party_tenant_id`) join the drill's footprint; its integration test lists every booking table with a partner key, so
  it would fail on this migration alone.

## Tradeoffs

- One contract file holds both the column and the new table. The table alone would be expand, but splitting it would
  cost a second migration round for the same slice.
- An older migration's replay in the integration tests (bk-021) recreates the old scope index; tests that write
  agency policies re-run bk-095 first, as the bk-021 tests re-run their own file.

## Should know

- Apply bk-095 before the code PR merges (MIG-4). Nothing changes for the running code: no agency policy exists until
  the new code creates one, and the old code never reads `b2b_amendments`.
- The restore drill names the two tables from this PR on; a drill run on Dev between this merge and the apply would
  fail on the missing table (the drill is a manual go-live run, so apply first).
- The new table needs its DM-7.1 retention row in the root data standards (a root PR, merged before the Infra copy).
