# ADR 0003 — An agency cancel cancels every DMC booking and passes the DMC fees on; AA never absorbs them

- **Status:** Accepted (15/12/2026, S313): the tech lead accepted it with the default fee rule
  `max_policy_or_supplier`. The business owner may still switch the rule on Pricing > Policy (owner agenda item below).
- **Implements:** root ADR 0005a decision 4 (the customer-side cancellation fee is a Booking policy, the supplier-side
  terms stay the supplier's) and root ADR 0024 (contract-driven B2B policies: the DMC contract's cancellation tiers).
  Amends the AA-1365 / AA-1412 design of this repo (what a cancel costs AA, the AA-loss watch row).
- **Linear:** AA-1416 (tech lead decision S312, 12/12/2026).

## Context

Until now, when an agency cancelled a confirmed booking, Booking charged the agency the fee of its own cancellation
schedule, computed what each DMC charges under its contract tiers, and recorded the difference as AA's loss: a
"What this cancel means for AA" card that said "AA loses", an audit row `b2b_cancellation.aa_loss` and a Today watch
row "Cancellations where AA pays supplier fees". A confirmed DMC booking stayed confirmed until the desk cancelled it
by hand. The S312 live check ("AA pays 216 USD") only proved that this design works as built.

The tech lead rejected the design: when the agency cancels, every DMC booking of the case is cancelled at the DMC
too, whatever a DMC charges under its terms is charged on to the agency, and AA never absorbs a supplier fee by
design. Reversing this touches this repo only (the CRM shows the fee Booking returns and names no supplier), so the
ADR lives here.

## Decisions

1. **The cancel cascades to every DMC.** In the cancel's transaction, every DMC exposure of the case (a supplier
   booking asked for or confirmed, or a confirmed supplier request with no booking yet) gets one row in
   `booking.supplier_cancel_requests` (bk-098): its contract fee on the cancel day, the share charged on to the
   agency, how the DMC was told and, later, the DMC's confirmation and fee. The DMC is told by the cancellation e-mail
   of its supplier request (the AA-1383 withdrawn e-mail becomes "Cancellation: please confirm, with your fee" when
   the agency cancelled) or, when that e-mail never reached it, by the desk (one staff notification lists both). The
   desk records each DMC's confirmation and fee on the case (`POST
   /booking/b2b-desk/bookings/{ref}/supplier-cancels/{id}/confirm`, or by cancelling the supplier booking with the
   fee on the Suppliers tab). The case shows the state per DMC.
2. **The DMC fees are the agency's.** The agency's fee is its own schedule fee combined with the DMC fees passed on
   (each DMC fee by its contract tiers, in the agency's currency, rounded up to the currency unit), by the Pricing >
   Policy parameter `b2b_cancel_fee_rule` (section payments, finance group, seeded by bk-098):
   - `max_policy_or_supplier` (**default**): the higher of the agency's schedule fee and the DMC fees passed on;
   - `supplier_plus_policy`: the DMC fees passed on plus the agency's schedule fee as AA's own fee.
   Either way the fee is never above what is left of the booking's total. The dry run and the real cancel charge the
   same; `fee_basis.fee_pct` stays the schedule's % (no contract change: `booking.b2b.v1` is unchanged, the agency
   never sees a supplier name, net or fee).
3. **AA's net on a cancel is never below zero by design.** A gap can only come from terms that do not fit together:
   a DMC fee that cannot be computed (no net, no cancellation tiers on the contract, no exchange rate), DMC fees above
   the booking's total, or a DMC confirming a fee above its contract. Each is a **contract mismatch**: one audit row
   `b2b_cancellation.contract_mismatch` and one notification for the business owner and the tech lead (`audit.read`),
   listed on the Today watch row "Cancellations with a contract mismatch" (registry key
   `cancellations_contract_mismatch`), to fix the agency or DMC terms. It is never an accepted AA cost, and the
   agency's fee is never re-priced after the cancel.
4. **The AA-loss framing is gone.** The `aa_loss` audit row, notification and Today row are no longer written (rows
   already written stay as history); the staff card shows the policy fee, the DMC fees passed on, the rule and AA's
   net, and a contract-mismatch flag instead of "AA loses". The window parameter `cancellation_aa_loss_window_days`
   keeps its key (bk-097) and now sizes the mismatch row.
5. **Unchanged:** a departure AA itself cancelled costs the agency nothing (AA's own decision, not an agency cancel);
   a lower fee or waiver stays a two-person decision (`b2b_desk.approve`), a deliberate commercial act recorded on
   the cancellation, never the default flow.

## Owner agenda item (business owner)

Which rule should agency cancellation fees follow: (a) the higher of the agency's schedule fee and the DMC fees
(current default), or (b) the DMC fees plus the agency's schedule fee as AA's own fee? Either is one change on
Pricing > Policy (`b2b_cancel_fee_rule`); prices and terms stay the business owner's decision.

## Consequences

- **Positive:** no agency cancel leaves AA paying a DMC; every DMC hears of the cancel from the same flow; the gaps
  that remain point at the terms to fix, with the case and the DMC named.
- **Negative:** an agency may pay more than its schedule says when the DMC terms are stricter: the agency terms
  should be aligned with the DMC terms (the mismatch row shows where). A DMC fee confirmed above its contract after
  the cancel is not charged to the agency automatically (the agency's fee is fixed at the cancel).
- The DMC confirms by replying to the e-mail today; the desk records it. A DMC answer page for cancels (the AA-1411
  link) is a later slice: the table already holds what it would write.

## Alternatives considered

- **Keep the AA-loss warning** (AA-1412): rejected by the tech lead (S312): a loss by design is wrong business logic.
- **Re-price the agency when the DMC confirms a higher fee**: rejected for now: the agency was given a fee at the
  cancel (contract `CancellationResult`); a higher DMC fee is a contract question for people, shown as a mismatch.
- **A hard-coded rule**: rejected: a business rule is an admin setting (tech lead S279), and the business owner has
  not picked one yet.
