# AA-1416 — migration bk-098 (the DMC cancel requests of an agency cancellation and the cancel fee rule)

Migration-only PR of the MIG-4 chain (lane l0, S313). The code PR's note is `AA-1416.md` (the fee rule, the cascade to
every DMC, the confirmation, the contract-mismatch alert, ADR 0003).

## Decisions

- **One row per DMC exposure** (`booking.supplier_cancel_requests`), not new columns on `supplier_bookings`: a DMC can
  hold the booking through a confirmed supplier request with no supplier booking yet (AA confirmed the agency before
  "Generate"), and the agency cancel must reach that DMC too. The row records how the DMC was told, the fee its
  contract tiers charge on the cancel day, the share charged on to the agency and the DMC's confirmation.
- **`passed_on` is fixed at the cancel** (role `booking` cannot update it, nor the contract fee): the agency's fee is
  written once on `b2b_cancellations`; a DMC fee confirmed later above it is a contract mismatch (an alert to fix the
  terms), never a silent re-price of the agency or an AA cost.
- **The fee rule is a Pricing > Policy parameter** (`b2b_cancel_fee_rule`, type code, section payments, finance
  group), seeded `max_policy_or_supplier`; the business owner may switch to `supplier_plus_policy` there (tech lead
  S279: a business rule is an admin setting, never a code literal).

## Changed

- `migrations/098_supplier_cancel_requests.sql` (contract class, no `-- migrate:` line),
  `backend/tests/integration/test_bk098_schema.py`, `CONTEXT.md` (the bk-098 entry).
- `backend/app/b2b/partner_restore_drill.py`: the new table joins the per-agency restore drill footprint (`EXTRA`,
  by `trip_case_id`), in this PR as bk-096 did, so the drill's "every keyed table is listed" test (replaying every
  migration) and the Dev restore drill stay green once the file is applied.

## Tradeoffs

- The DMC confirmation is recorded by the desk (from the DMC's reply to the cancel e-mail); a DMC answer page for
  cancels (the AA-1411 link) is a later slice. The table already holds what that page would write.

## Should know

- Number bk-098, right after bk-097. If it moves: file name, header, guard, policy id (`...b980000...`), registration,
  `backend/app/db.py` of the code PR and the tests that name it (`git grep '098_'`, `git grep 'bk-098'`).
- DM-7.1: the table's retention row (kept with its agency cancellation) is in the root data standards, merged before
  the Infra bot copy.
