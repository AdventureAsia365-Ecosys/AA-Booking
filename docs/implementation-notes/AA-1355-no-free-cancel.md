# AA-1355 follow-up — no free cancel after a final quote; B2B data filter guards (S305)

Booking half. Supersedes the "legal guard" of AA-1359 (same day). Root: ADR 0023 amendment note S305, contract
`booking.b2b.v1` 1.19, the "B2B data filter policy" section of the data standards. CRM half: AA-Partner
`docs/implementation-notes/AA-1355-no-free-cancel.md`.

## Decisions

- **Rule (tech lead decision S305, 05/12/2026):** when a DMC confirms at a new net, AA's agency price is updated at
  once with the same margin (unchanged AA-1359 behaviour), the agency is told (up or down, with the price it held at
  and the new one) and the agency decides what to do. There is **no free-cancel right and no threshold**: a
  cancellation after a change follows the booking's normal cancellation policy and fees. Why: the tech lead prefers
  the agency to decide on clear information over a percentage rule.
- **No migration.** The bk-083 columns `free_cancel` / `free_cancel_above_pct` stay (contract, append-only table):
  the code no longer writes them (the INSERT leaves them to their defaults, false / NULL) and never reads them. The
  Pricing > Policy value `final_quote_free_cancel_increase_pct` is retired through the existing mechanism
  (`policy_params.RETIRED`, AA-1356): its seeded rows stay as history, `policy_values` ignores the key, the page no
  longer lists it, a unit test keeps it out of `PARAMS`.
- **Kept as information:** `stage` (at_hold / after_hold), `held_total` and `increase_pct` on the row and in
  `Hold.final_quote` (the price the agency held at and the change over it). They help the agency decide; nothing
  depends on them.
- **Removed:** `final_quote.free_cancel()`, `legal_guard` (now `hold_stage`, no policy read, no 503 for a missing
  value), the second audit row `b2b_hold.free_cancel_granted`, the "free cancel" wording in the audit summary and the
  case status note, the zero-fee path of `cancellation.cancel_in`, `FeeBasis.free_cancel`, `FinalQuote.free_cancel` /
  `free_cancel_above_pct`, `GateFinalQuote.free_cancel` and the staff sentence "The agency may cancel at no charge".
  Contract 1.19 marks the three fields deprecated (still optional, never sent).
- **Data filter, both ways** (written in root data standards; guarded here by `tests/unit/test_b2b_data_filter.py`):
  - agency to DMC: the reminder e-mails (reminder 1 and 2) carry no traveller identity even when the query hands the
    mail extra columns (the first send and the item fields were already guarded by AA-1383);
  - DMC to agency: the feed event, the final quote, the confirm refusal, the line supplier state and the cancel
    answer pick their keys, so extra supplier columns in a row (name, code, answer reference, contact, internal notes,
    net, margin) never reach the agency; every response schema of `/booking/b2b/v1` in `docs/api/openapi.json` is
    walked for forbidden field names. The reviewed exception is exactly three fields: `Voucher.supplier` (the
    provider's name), `Voucher.confirmation_ref` and `ConfirmationLine.supplier_confirmations`: service documents
    after AA confirms, which the traveller presents to the provider. The test fails on a new hit and on a stale
    exception.
  - the integration test of the final quote also checks over HTTP that the answered request's supplier name, code,
    contact and answer reference appear in none of the hold answer, the feed, the cancel answer and the booking.

## Changed

- `app/b2b/final_quote.py`, `app/b2b/cancellation.py`, `app/routers/b2b.py`, `app/routers/b2b_types.py`,
  `app/routers/supplier_gate.py`, `app/pricing/policy_params.py` (RETIRED), `policy_params_supplier_requests.py`
  (spec gone), `policy_guides_supplier_requests.py` (guide gone); staff admin `SupplierGateTab.tsx` and its messages,
  `lib/api/supplierGate.ts`; `docs/api/openapi.json` (regenerated, fastapi 0.142.2 / pydantic 2.13.5).
- Tests: `test_aa1359_final_quote.py` (unit + integration), `test_b2b_commercial.py`, `test_bk021_b2b.py`,
  `test_aa1356_fit_only.py` (unit seed list via `fakes.RETIRED_POLICY_ROWS`, integration listing), new
  `test_b2b_data_filter.py`. `test_bk083_schema.py` is unchanged: the schema did not change.
- `CONTEXT.md`: the final quote section, the bk-083 entry and the data filter paragraph.

## Tradeoffs

- Leaving the two bk-083 columns in place vs a contract migration dropping them: dropping is destructive on an
  append-only table for no runtime gain; they are documented as unused. Their database COMMENTs still describe the
  old rule until the next Booking contract migration refreshes them (follow-up, no behaviour).
- Keeping `increase_pct` vs dropping it with the right: it is a plain fact of the change and costs nothing.

## Should know

- No threshold, limit or setting was added; one was retired.
- Agency-visible behaviour change: a cancel after a big rise is no longer free; `fee_basis.free_cancel` and the two
  final quote fields disappear from the answers (the CRM reads them tolerantly and stops using them in the same wave).
- No paid call, no personal data. Fixtures use invented names only.
