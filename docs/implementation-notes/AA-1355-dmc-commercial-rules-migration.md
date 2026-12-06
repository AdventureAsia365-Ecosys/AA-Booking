# AA-1355 — migration bk-087 (DMC commercial rules, the rules a supplier request was sent under)

Migration-only PR of the MIG-4 chain (lane l2-b2b-terms, S306; root ADR 0024, slice "DMC commercial rules"). The code
PR's note is `AA-1355-dmc-commercial-rules.md` (gap list, resolver, API, staff UI).

## Decisions

- **Typed nullable columns on `booking.supplier_contract_terms`** (ADR 0024 decision 3), not a rule table: the DMC
  rules follow the contract's existing draft -> second-person publish -> fixed flow (bk-008 / bk-060), so the DMC side
  needs no new maker-checker. NULL = "use the AA default" of Pricing > Policy.
- **Five keys** (ADR 0024 rule inventory, DMC rows): `request_answer_hours`, `auto_accept_full_confirm`,
  `price_hold_hours` (decision 12 names it so; the ADR migration list called it `confirmed_net_hold_hours`),
  `surcharge_notice_days`, `surcharge_free_cancel_pct`.
- **DMC bounds are wider than the agency policy bounds**: notice 0-365 days (the agency policy is 20-90) and free
  cancel above 0 to 100 % (the agency policy is 1-8). The DMC columns record what the DMC signed; the back-to-back
  warnings (decision 8) can only show "the DMC gives AA less than AA gives the agency" if a DMC value outside the agency
  range can be stored. Answer hours and price hold use 1-720 (the bound of `supplier_request_answer_hours`).
- **`price_hold_hours` has no AA default** (decision 12: a DMC that states no hold is asked again before a price is
  passed on); the code flags it as "not stated".
- **`supplier_requests.terms_basis`** (decision 5: a decision keeps the rules it was made under): the resolved DMC rules
  with their source, written once at the insert and fixed by the replaced `supplier_requests_guard()` (the bk-081 body
  plus one column in the "what a supplier request asked is fixed" list). NULL on requests sent before bk-087.
- **Two policy seeds**, version 1 approved by a second actor (the tech lead decisions of 05/12/2026):
  `b2b_auto_accept_full_confirm` = true (today's behaviour) and `b2b_hold_after_price_change_hours` = 48 (the hold
  itself is a later slice; this slice's contract warnings compare the DMC price hold with it).

## Changed

- `migrations/087_dmc_commercial_rules.sql` (contract class), `backend/tests/integration/test_bk087_schema.py`,
  `CONTEXT.md` (the bk-087 entry).

## Tradeoffs

- One CHECK for the five columns instead of five: one name to replace when a bound moves.
- Replacing the whole guard function body (copied from bk-081) vs a second trigger: one guard keeps one place that
  says what is fixed; the post-check verifies the new body names `terms_basis`.

## Should know

- Nothing changes at apply: the running code's terms upsert lists its own six columns (the new ones stay NULL on a
  re-save, the supplier pack import included), it never writes `terms_basis`, and `policy_values` ignores keys the
  code does not know.
- No new table (no DM-7.1 row); no personal data; the new columns are `conf:commercial`.
- Tests: `test_bk087_schema.py` (7 tests) passed on a local PostgreSQL with bk-085 / bk-086 schema tests.
- Review fix (S306): the header of `087_dmc_commercial_rules.sql` no longer names a "DMC template asks >= 48" number for
  `price_hold_hours`; it points at the policy `b2b_hold_after_price_change_hours` the warning compares with (the seed
  of 48 is a policy row an administrator can change, not a fixed rule). Comment only, no SQL change.
