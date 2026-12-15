# ADR 0003 — An agency cancel cancels every DMC booking and passes the DMC fees on; AA never absorbs them

- **Status:** Accepted (15/12/2026, S313): the tech lead accepted it with the default fee rule
  `max_policy_or_supplier`. The business owner may still switch the rule on Pricing > Policy (owner agenda item below).
- **Implements:** root ADR 0005a decision 4 (the customer-side cancellation fee is a Booking policy, the supplier-side
  terms stay the supplier's) and root ADR 0024 (contract-driven B2B policies: the DMC contract's cancellation tiers).
  Amends the AA-1365 / AA-1412 design of this repo (what a cancel costs AA, the AA-loss watch row).
- **Linear:** AA-1416 (tech lead decision S312, 12/12/2026); amended by AA-1426 (S313, 15/12/2026, below).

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
   `cancellations_contract_mismatch`), to fix the agency or DMC terms. It is never an accepted AA cost. (Amended by
   AA-1426: the fee of the cancel is never rewritten, but a DMC's confirmed fee moves the agency's charge by an
   adjustment.)
4. **The AA-loss framing is gone.** The `aa_loss` audit row, notification and Today row are no longer written (rows
   already written stay as history); the staff card shows the policy fee, the DMC fees passed on, the rule and AA's
   net, and a contract-mismatch flag instead of "AA loses". The window parameter `cancellation_aa_loss_window_days`
   keeps its key (bk-097) and now sizes the mismatch row.
5. **Unchanged:** a departure AA itself cancelled costs the agency nothing (AA's own decision, not an agency cancel);
   a lower fee or waiver stays a two-person decision (`b2b_desk.approve`), a deliberate commercial act recorded on
   the cancellation, never the default flow.

## Amendment (AA-1426, S313): the charge follows the fees the DMCs confirm

The S313 live walk showed the gap decision 3 left open: a DMC whose fee was unknown at the cancel confirmed 150 USD, the
alert was raised, and AA paid it. AA never absorbs a DMC fee, so a confirmation now moves the agency's charge:

1. **Recompute, never a per-DMC difference.** On each confirmation the charge is computed again by the rule stored on the
   cancellation (`fee_rule`), with the confirmed fees in place of their estimates, the other DMCs at their estimate, the
   same conversion and the same cap. Adjustment = that charge less everything already charged for the cancellation. With
   a policy fee of 1000 and a DMC estimate of 800, a confirmed 900 changes nothing: the policy fee already covers it.
2. **The charge of the cancel is history.** Each adjustment is an append-only row (`booking.b2b_cancel_adjustments`,
   bk-099) linked to the cancellation and the DMC cancel request, with an audit row, and is billed as its own
   `cancellation_fee` line on the agency's current settlement draft: a charge when positive, a credit when negative,
   nothing at zero. An invoiced line is reversed only by voiding its invoice.
3. **The upper bound stays.** DMC fees above what is left of the booking's total are not billed; they stay a contract
   mismatch, shown as "not billed". The mismatch row also stays for a fee above the contract, and says what was billed.
4. **One setting**: `b2b_cancel_adjustment_waive_limit_usd` (Pricing > Policy, finance group), an increase not billed up
   to this amount, seeded 0.
5. **An approved lower fee is kept.** It covers the charge of the cancel; what the DMC fees add above it comes on top.
6. **Only the DMC's own answer moves the charge.** A fee the system computes from the contract when staff cancel the
   supplier booking with no fee is AA's estimate (of the agency's cancel day): the line stays asked. A fee staff clear
   means the DMC charges nothing: confirmed as 0, credited.
7. The agency sees a neutral line ("final cancellation costs confirmed"), never a DMC name, net or fee (DM-6.11).

## Owner agenda item (business owner)

Which rule should agency cancellation fees follow: (a) the higher of the agency's schedule fee and the DMC fees
(current default), or (b) the DMC fees plus the agency's schedule fee as AA's own fee? Either is one change on
Pricing > Policy (`b2b_cancel_fee_rule`); prices and terms stay the business owner's decision.

## Consequences

- **Positive:** no agency cancel leaves AA paying a DMC; every DMC hears of the cancel from the same flow; the gaps
  that remain point at the terms to fix, with the case and the DMC named.
- **Negative:** an agency may pay more than its schedule says when the DMC terms are stricter: the agency terms
  should be aligned with the DMC terms (the mismatch row shows where). The charge may still move after the cancel, until
  every DMC confirmed (amendment AA-1426).
- The DMC confirms by replying to the e-mail today; the desk records it. A DMC answer page for cancels (the AA-1411
  link) is a later slice: the table already holds what it would write.

## Alternatives considered

- **Keep the AA-loss warning** (AA-1412): rejected by the tech lead (S312): a loss by design is wrong business logic.
- **Re-price the agency when the DMC confirms a higher fee**: rejected at first, adopted by the amendment (AA-1426) as
  separate adjustment lines: the fee answered at the cancel (contract `CancellationResult`) stays as it was.
- **Bill each DMC's own difference** (confirmed less estimated): rejected (AA-1426): under the rule the agency's policy
  fee may already cover it, so it would over-bill; the whole charge is recomputed instead.
- **A hard-coded rule**: rejected: a business rule is an admin setting (tech lead S279), and the business owner has
  not picked one yet.
