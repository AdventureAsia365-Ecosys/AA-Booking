# AA-1364: E2E proof of "supplier bill paid, then close" (root ADR 0006a A10e-14)

Lane l16 of S321 (tech lead decision S321 13:00, option b). The close itself is in `AA-1364.md`, the queue in
`AA-1364-close-queue.md`. This slice only widens the Dev-only E2E writers so the paid-bill branch of the close can be
proven live; it changes no close, bill or payout behaviour.

## Decisions

- **Who does what.** A bill is entered by the A10e-2 pricing maker (existing) or the A10h E2E owner (a plain admin);
  the A10e-2 pricing checker approves it (existing write, wider record rule); the A10e finance maker records its
  payout; the A10e finance checker closes the case. Four identities, so the three-person bill rule (creator / facts
  editor != approver != payer) holds without any self-approval, which an E2E session never gets.
- **One bill rule for the approval and the payout.** `e2e_staff_finance.BILL_SQL` now accepts a bill whose creator and
  last facts editor are the same identity, the pricing maker or the E2E owner, still of the maker's synthetic supplier
  (the A10e-3 rule) on a synthetic agency's trip case. A bill another E2E identity entered, or one two people edited,
  stays refused.
- **`payout.write` for one request.** It stays admin only in `PERMISSIONS`; the finance maker holds it as a
  route-scoped grant on `BILL_PAYOUT` only, after the body check (marked `bank_transfer` reference, no note, no
  duplicate-reference override) and the bill check. Not an approval of the AA-1451 list, so the "only the pricing
  checker holds an approval" guard is unchanged.
- **The close takes no grant.** `finance` already holds `trip_case.approve_close` and `profit.read`; the E2E fence only
  limits the finance checker to cases of agencies CIS marks synthetic (`CASE_SQL`, the bill-entry case rule).
- **A body check binds only the identity that holds the write.** `check_body` now skips a write off the identity's
  list: such a write never runs (refused by `check_session`, or an A10g approve probe answered 403 `forbidden` by
  `check_probe`). Without it the new payout body check answered the custom-role maker's payout probe `e2e_read_only`
  instead of the route's own `forbidden`.
- **No setting.** The allow-list entries are constants of the temporary A10 family (removed at go-live, AA-1054), not
  thresholds.

## Changed

- `backend/app/auth/e2e_staff_routes.py`: `BILL_PAYOUT`, `CASE_CLOSE`.
- `backend/app/auth/e2e_staff.py`: the finance pair's writes and the maker's grant, `BODY_CHECKS`, `FINANCE_CHECKED`,
  the module docstring.
- `backend/app/auth/e2e_staff_finance.py`: `BILL_SQL` takes the owner's address as `$3`; payout and close checks.
- `backend/app/auth/e2e_staff_bodies.py`: `payout_body_ok`.
- Tests: `tests/unit/test_aa1364_e2e_close.py` (new); `test_aa1087_e2e_writers.py` and `test_aa1175_e2e_policy_bills.py`
  (the reviewed lists); `tests/integration/test_aa1175_e2e_policy_bills.py` (owner bills, payout, close on PostgreSQL).
- `docs/context/staff-admin-frontend.md`: A10e-14.

## Tradeoffs

- The finance maker (a "records money" identity) pays rather than the E2E owner: an owner-entered bill could not be
  paid by the owner (its creator), so a third payer is needed either way; one rule covers both entry paths.
- The close is fenced by the case's agency only, not by every bill on the case being synthetic: the bills of a
  synthetic agency's case are reachable only through the same fence, and `case_close` refuses anything unpaid.

## Should know

- `POST /booking/supplier-bills` and the payout both take an `Idempotency-Key` header; send one in the live steps.
- Removal: with the A10 family at go-live (AA-1054), like every A10e entry.
