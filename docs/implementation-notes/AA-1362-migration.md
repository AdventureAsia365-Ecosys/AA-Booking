# AA-1362 — migration bk-086 (supplier bill kinds, early payout, one set of supplier payment terms)

Migration-only PR of the MIG-4 chain (lane l15-supplier-payout, S305). The code PR's note is `AA-1362.md`.

## Decisions

- **One source of truth for supplier payment terms: the contract** (`booking.supplier_contract_terms`, bk-060). The
  per-booking agency invoices (bk-084, business owner decision D4c) already read it, the supplier pack's Terms sheet
  and the contract terms API already write it. The second set on the supplier profile (`suppliers.payment_terms`,
  bk-067) is retired: bk-086 copies it into the contracts that state no payment term; the code PR stops taking new
  values. The column stays (a later destructive file drops it once nothing reads it).
- **Mapping** (profile basis code -> contract fields): prepayment -> balance before the service = due days (0 when
  unset); deposit_balance -> deposit % = the profile %, deposit due 0 days after the supplier confirms, balance before
  the service = due days; on_arrival -> balance before = 0; after_service and monthly_statement -> credit after the
  service = due days. An unknown code (administrators can add codes) and a mapping with no field are not copied; the
  post-check names them in a NOTICE.
- **Published contracts get the copy too**, with the bk-060 guard switched off inside the migration transaction
  only (checked back on in the post-check). Each copied contract gets one audit row (`actor_type` system,
  `actor_ref` migration:bk-086, the copied fields and the profile terms they came from).
- `supplier_bills.bill_kind` (deposit / balance / full, default full) and the early payout columns live **on the
  bill** (no new table, so no DM-7.1 row). The business-owner flag of an early payout reuses
  `booking.owner_self_approval_guard` (bk-064), final.
- **What an early payout covers is fixed from the request on** (review S305): while a request exists, pending or
  approved, `supplier_bills_kind_guard` refuses a change of `bill_kind`, `amount`, `currency`, `supplier_id`,
  `trip_case_id` or `departure_id`, and the new `supplier_bill_items_early_payout_guard` refuses adding or deleting a
  line. Otherwise a deposit bill approved for an early payout could be turned into a full bill, or get lines of other
  agency bookings, and still pass the gate as "released". Refuse, not reset: a pending request is withdrawn first
  (one click, audited); an approved one stays, so a wrong bill is cancelled and entered again.

## Changed

- `migrations/086_supplier_payout_gate.sql` (contract class), `backend/tests/integration/test_bk086_schema.py`.
- Review S305: the scope freeze above (one more trigger, on `booking.supplier_bill_items`; locks noted in the header).

## Tradeoffs

- Copying into published contracts skips the contract maker-checker for those payment fields. The alternative (copy
  into drafts only) would leave most live suppliers without structured terms, and the payout schedule and the agency
  deposit (D4c) would keep falling back to defaults. The values are the supplier's own terms that staff had already
  entered; the audit rows say exactly which contract got what.
- `deposit_due_days = 0` for `deposit_balance`: the profile had one day count, which its form defines as days before
  the service (the balance date). A deposit "on booking" is the usual DMC wording; staff change it on a new contract.
- The copy is one statement (data-modifying CTEs) because the migration guard refuses a temp table and reads
  `ON CONFLICT DO UPDATE SET` as an update outside schema booking.

## Should know

- Effect at apply: per-booking agency invoices issued after the apply use the copied deposit and balance terms
  (D4c), for bookings priced by those contracts. Invoices already issued keep their `terms_basis` snapshot.
- The full integration suite passed locally with this file (5882 tests, one throwaway Postgres).
- No test needed beyond `test_bk086_schema.py`: the running code does not read the new columns until the code PR.
