# AA-1355 — bk-091: when the agency gets its traveller vouchers (migration only)

Slice of the B2B pipeline epic: root ADR 0024 decision 13 (data filter exception, traveller vouchers) and the
pre-travel slice's first scope item ("vouchers only when the agency has paid in full and every line is confirmed").
This PR is the migration-only half (MIG-4); the code PR (`app.b2b.vouchers`, contract booking.b2b.v1 1.22) raises
readiness to bk-091.

## Decisions

- **One policy value, seeded 7.** ADR 0024 decision 13 names "a policy value, default 7 days before the first service".
  Key `b2b_voucher_release_days_before`, integer days, bounds 0 to 60, section operations, approved by the pricing
  group (the product / operations lead), like the other ADR 0024 AA defaults.
- **Approved by "another actor"** in the seed events (the tech lead's decision of S305), like bk-085 / bk-087 / bk-094.

## Changed

- `migrations/091_voucher_release_policy.sql`: version 1 of the parameter, its submitted and approved events, a post-check
  and the registration.
- `backend/tests/integration/test_bk091_schema.py`: registration, re-run no-op, the seed approved by another actor.

## Tradeoffs

- Payment and supplier confirmation are not policy values: they are the rule itself (decision 13 and the pre-travel
  slice). Only the day count is a value.

## Should know

- Number bk-091 was assigned to this lane (bk-090 unused by its lane; bk-092 to bk-094 kept for other lanes).
- No table, column or grant changes; no personal data. Nothing reads the key until the code PR.
