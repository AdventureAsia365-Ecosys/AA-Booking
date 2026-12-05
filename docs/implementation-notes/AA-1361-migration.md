# AA-1361 — migration bk-084 (per-booking agency invoices)

Migration-only PR of the MIG-4 chain (lane l2-deposit-invoices, S304). The code PR's note is `AA-1361.md`.

## Decisions

- `booking.agency_invoice.source_hold_id` (nullable FK to `b2b_holds`) marks a per-booking settlement invoice; a CHECK
  keeps it off software-fee invoices.
- The bk-041 rule "one live invoice per agency, kind, period start and currency" now covers the monthly invoices only:
  `agency_invoice_month_uq` (same columns, `WHERE status <> 'void' AND source_hold_id IS NULL`) is built before
  `agency_invoice_period_uq` is dropped. Per-booking invoices are unique by their key `booking:<hold>:<role>`
  (`agency_invoice_idempotency_uq`) and their line (`agency_invoice_line_hold_uq`).
- **Rework after the business owner meeting of 04/12/2026 (decision D4c = other: the deposit deadline follows the DMC
  and AA applies it again to the agency).** The supplier side already has structured payment terms
  (`booking.supplier_contract_terms`, bk-060: `deposit_pct`, `deposit_due_days` after the supplier confirms,
  `balance_due_days_before` the service, `credit_days_after`), the supplier pack import already reads them (Terms
  sheet) and the contract terms API already writes them, so bk-084 adds **no column to the contracts**. It adds
  `booking.agency_invoice.terms_basis` (jsonb object, per-booking invoices only, `agency_invoice_terms_chk`): the terms
  the job used and which supplier contract set each one, or null for the AA default. Tagged `conf:commercial` (supplier
  names and their terms): staff only, never in the agency contract.
- One pricing policy value `agency_deposit_due_business_days` = 3, version 1 approved, like bk-080 / 081: now the AA
  default deposit due when no supplier contract of the booking sets a deposit.

## Changed

- `migrations/084_booking_agency_invoices.sql` only. Class contract (ADD COLUMNs + CHECKs on an existing table, an
  index replaced, config rows).
- D4c rework (not applied anywhere yet, so the file itself changes): `terms_basis` + `agency_invoice_terms_chk`, the
  header and the policy seed's reason.

## Tradeoffs

- No new table (DM-7.1 row not needed); no guard-function change (the app never updates `source_hold_id` or
  `terms_basis`: both are written once, when the job inserts the invoice).
- A jsonb snapshot instead of an FK column to `supplier_contracts`: one invoice can take its deposit % from one
  contract, its deposit due day from another and its balance date from a third (strictest per field), and the snapshot
  keeps the supplier name as it was when the invoice was made.

## Should know

- Number 084: the parallel lane (AA-1359) holds bk-083; this file is applied after it in the same wave batch.
- Until the code PR, running code never writes `source_hold_id`, so the new index holds exactly the old rows.
- Review fix (S304): main tops out at 082 while bk-083 is still on the AA-1359 lane's branch, so the unit guard
  `test_migration_numbers_are_unique_and_contiguous` failed on the 083 gap. 83 is now in `RESERVED_ON_OTHER_BRANCHES`
  (harmless once bk-083 lands; drop the entry in a later tidy). The CI Migration preflight still wants main max + 1,
  so this PR ships as batch booking 083-084: after the bk-083 migration PR merges, main is merged in (preflight then
  sees 084 = 083 + 1), never with the out-of-order label. Checked locally on a tree of bk-083 + these commits.
