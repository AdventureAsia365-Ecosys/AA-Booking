# AA-1361 — migration bk-084 (per-booking agency invoices)

Migration-only PR of the MIG-4 chain (lane l2-deposit-invoices, S304). The code PR's note is `AA-1361.md`.

## Decisions

- `booking.agency_invoice.source_hold_id` (nullable FK to `b2b_holds`) marks a per-booking settlement invoice; a CHECK
  keeps it off software-fee invoices.
- The bk-041 rule "one live invoice per agency, kind, period start and currency" now covers the monthly invoices only:
  `agency_invoice_month_uq` (same columns, `WHERE status <> 'void' AND source_hold_id IS NULL`) is built before
  `agency_invoice_period_uq` is dropped. Per-booking invoices are unique by their key `booking:<hold>:<role>`
  (`agency_invoice_idempotency_uq`) and their line (`agency_invoice_line_hold_uq`).
- One pricing policy value `agency_deposit_due_business_days` = 3 (decision A), version 1 approved, like bk-080 / 081.

## Changed

- `migrations/084_booking_agency_invoices.sql` only. Class contract (ADD COLUMN + CHECK on an existing table, an index
  replaced, config rows).

## Tradeoffs

- No new table (DM-7.1 row not needed); no guard-function change (the app never updates `source_hold_id`).

## Should know

- Number 084: the parallel lane (AA-1359) holds bk-083; this file is applied after it in the same wave batch.
- Until the code PR, running code never writes `source_hold_id`, so the new index holds exactly the old rows.
