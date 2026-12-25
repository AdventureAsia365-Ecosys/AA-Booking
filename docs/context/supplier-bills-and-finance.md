# Supplier bills, payouts and finance

> Detail page of [CONTEXT.md](../../CONTEXT.md): supplier bills and payouts, FX-normalised costs, departure shared costs, purchase orders and profit.
> Moved from CONTEXT.md on 15/12/2026 (AA-1353), unchanged except that relative links now start from this
> folder; edit it here and keep CONTEXT.md short.

## Supplier bills and payouts (AA-682 S4, bk-030; S252 design §3.4, §4, §5, critic B4, B6)

- A **supplier bill** (`booking.supplier_bills`, `BIL-000123`) is what a supplier asks AA to pay: its own bill number
  (unique per supplier among bills not cancelled), currency, amount, issue / due date, optionally one trip case (a
  statement bill spans several), the supplier's document (`POST /booking/ops-files` kind `supplier_bill`, entity the
  bill, while received; never on a bill that touches a B2B case, DM-6.8), and **lines**
  (`supplier_bill_items`, one per CONFIRMED supplier booking of that supplier, or a
  cancelled one with a cancellation fee above 0 (bk-110), and of the bill's case when it has one).
- Life: `received` (working draft: facts, lines and document change freely) → `approved` by **another person** than
  the creator and than `facts_edited_by` (the last person who changed the money facts or the lines; set by the guard,
  checked on every line insert, CHECK + guard at approval) (≥ 1 line, lines = amount; checked at once by `supplier_bills_guard`, no deferred trigger) → `paid`, **derived by the
  database** from the live payouts (`supplier_bill_settle`, locks the bill first); `received` / `approved` →
  `cancelled` (reason, final; an approved bill only with no live payout: 409 `bill_has_payouts`). No case status moves.
- A **payout** (`booking.supplier_payouts`, `SPO-000123`) records money AA sent against an approved bill: amount in the
  bill currency, never above the balance (409 `payout_exceeds_balance`), method, `paid_on`, bank reference (no card
  numbers), note, bank slip (`payout_evidence`, replaced but never removed while the payout is live). It counts at once
  (no verify step); the recorder is never the bill's creator nor its `facts_edited_by`; a mistake is voided (reason, final) and the bill steps
  back to `approved`. `Idempotency-Key` on `POST /booking/supplier-bills` (unique) and `…/payouts` (unique per bill).
- **Cost vs billed** (`GET /booking/trip-cases/{ref}/supplier-costs`): per supplier booking the expected net next to
  the bill lines (bills not cancelled) and the variance once the booking is billed (no FX conversion; another currency
  is flagged; per currency the sum of the line variances, so unbilled nets stay out of it). The panel links to the
  bills of the case (`/billing?tab=supplier-bills&case=TC-…`) and enters a bill for it (`bill.write`).
- **Kind, schedule and payout gate** (AA-1362, bk-086; Jira PR-33 steps 6 and 8): a bill names its `bill_kind`
  (`deposit` / `balance` / `full`, default and every older bill `full`; a fact of the received bill like its amount).
  The supplier's schedule comes from its contract terms (`app/ops/supplier_schedule.py`): the contracts of that
  supplier whose rates priced the agency booking's quote, else its published contract in force on the first service
  day; deposit due = the earliest supplier confirmation + `deposit_due_days`, balance due = the first service day -
  `balance_due_days_before` (or the last check-out + `credit_days_after`); the strictest value per field. `GET
  /booking/supplier-bills/schedule?supplier_id=&case=|bookings=` and the bill detail (`schedule`) show it (amounts
  with `pricing.read`, contract titles with `supply.read`); a bill entered without `due_date` takes the contract's day
  for its kind (422 `due_date_required` when none). **Payout gate** (`app/ops/payout_gate.py`): a payout of a deposit
  bill waits for the agency's deposit, of a balance or full bill for the agency's whole payment: the agency's own
  settlement invoice line of the booking (`agency_invoice_line.source_hold_id` + role, bk-084 per-booking invoices or
  an older monthly line) in status `paid` (approved payments; a payment waiting for its checker or a part payment does
  not count). A **cancelled** agency booking (`b2b_cancellations`) is settled by its cancellation fee whatever the
  bill's kind: no live line of it above 0 unpaid, and its monthly `cancellation_fee` line exists or the paid lines
  cover the fee (cancellation fee with its adjustments + partial cancellation fees; AA-1426: an adjustment not invoiced
  yet counts as an unpaid line, an adjustment's line never as the fee line). Refused with 409 `agency_deposit_unpaid` /
  `agency_balance_unpaid` / `agency_cancellation_fee_unpaid` (every unpaid booking cancelled) (message naming the cases and invoices,
  `payout_gate` in the body); the bill detail carries `payout_gate` (`open` / `blocked` / `released` /
  `not_applicable`: a bill with no line on an agency booking, such as a departure's shared costs, is never held) and
  turns `pay` off with `pay_blocker`. **Early payout** (`app/ops/early_payout.py`, `payout.write`): the business owner
  may pay a DMC early on purpose: one admin asks with a reason (`POST …/{bill}/early-payout`, only while the gate
  blocks), another approves (`…/early-payout/approve`; the requester gets 403 `maker_checker`, except the business
  owner under `owner_self_approval_allowed`, flagged `early_payout_owner_self`), or it is withdrawn before
  (`…/early-payout/withdraw`); fixed once approved (bk-086 CHECKs and trigger); from the ask on the bill's kind,
  amount, currency and lines are fixed (409 `early_payout_asked` on an edit, bk-086 triggers on the bill and its
  lines): withdraw a pending request to correct the bill, an approved one stays; each step audited, the ask notifies
  staff (`supplier_bill.early_payout_requested`); the payout it lets through is flagged `early_payout` in its audit row.
  No new policy value: the rule has no threshold (paid or not), the override is the reviewed escape hatch.
- Notifications `supplier_bill.due` / `supplier_bill.approved` / `supplier_bill.early_payout_requested` open the bill
  drawer (`/billing?tab=supplier-bills&bill=BIL-…`).
- `bk_ops_reminders` writes `supplier_bill.due` (to approve / to pay, due within `supplier_bill_due_soon_days`, then
  once more when overdue) to the shared staff queue. Staff UI: `/billing?tab=supplier-bills`, the supplier Bills tab,
  the bill drawer and payout modal, the case Suppliers tab's cost vs billed panel.

## Finance: FX-normalised costs, departure shared costs, purchase orders, profit (AA-1074, bk-045)

S275 study items bk-05 / bk-06 / bk-07 / bk-08 / bk-10 (root `docs/research/2026-11-10-odoo-tour-travel-plugin-comparison.md`;
our own code). Staff page `/finance` "Costs & profit" (tabs by permission), the case Suppliers tab's cost panel.

- **FX** (`app/pricing/fx.py`, SQL twin `booking.fx_plain_rate`): every native amount converted to USD at the plain
  APPROVED rate in force (no buffer; USD 1), **per line, half up to the cent**; totals are sums of cents. Snapshots:
  a supplier booking takes the rate of its net currency when **confirmed** (cleared by a re-request), a supplier bill
  when **approved** (set once). No approved rate: the snapshot stays empty and the views flag `fx_missing`.
  `fx_difference_usd` = the billed native amount at the bill's rate minus at the booking's rate.
- **Departure shared costs** (`app/finance/departure_costs.py`, `booking.departure_costs`): a coach / guide / group
  entrance of the whole departure; `rate` = the supplier rate band for the departure's **sold seats** (confirmed holds,
  line not declined / cancelled), basis = the rate unit (group / vehicle / day / person; person x seats), or `manual`.
  `bk_departure_cost_recompute` re-prices the unfrozen rate costs when the sold seats or a rate move (worker hook, a
  watermark like `bk_price_recompute`; it carries each departure's newest hold change, so seats that go back to an
  earlier count still re-price). *Order* makes one **departure-level supplier booking** (`departure_id`, no trip
  case; it moves no case status); the cost **freezes** when that booking is requested. Split to cases by seats
  (`v_departure_cost_share`, the remainder stays with the departure). A bill can name a departure (`departure_id`).
- **Purchase orders** (`app/finance/supplier_orders.py`, `PO-000123`): *Create orders* puts the pending bookings of
  the named B2B cases / departures on one draft per supplier + currency + service month; *Send* fixes the snapshot,
  total and the supplier's `contact_email`, then `bk_supplier_order_send` e-mails it (outside prod to
  `STAFF_NOTIFY_EMAIL`, `redirected`) and requests its pending lines (cases advance as for a hand request); a refused
  e-mail puts it back to draft with `send_error`. Confirmed / partly confirmed come from the lines' answers. The order
  names services, dates, pax, nets and AA references only (DM-6.8). Printable: `GET /supplier-orders/{ref}/document`.
- **Planned vs actual** (`v_cost_variance`): per booking, planned (net at the snapshot) against billed (approved / paid
  bill lines), variance only once billed. `GET /departures/{id}/costs`: shared costs, the sold cases with their share,
  the departure's bills, profit (revenue, profit and margin there and in `GET /finance/departures` are `null` without
  `profit.read`: sales and contracting see the costs only). The case cost panel adds USD per line, totals and the departure share;
  with the USD summary it keeps a per-currency line only for currencies other than USD. Every finance departure read
  (`GET /finance/departures`, `GET /departures/{id}/costs`, `GET /finance/profit/departures`) carries `tour_title`
  (`catalog.v_tour` by `source_id`, one read per page, the B2B desk lookup; `null` when the catalog has none or
  cannot be read); the UI shows it, else `Tour <key prefix>`, never the raw key.
- **Profit** (`v_case_profit`, `v_departure_profit`, `v_agency_profit_month`; `GET /finance/profit/cases | departures |
  agencies`, permission **`profit.read`** = admin, finance; proposed default): revenue = the confirmed quote total (or
  the cancellation fee with its adjustments, AA-1426), costs = billed, else planned, else the quote while nothing is booked; margin = profit /
  revenue. Never in `booking.b2b.v1`. AA-1318: the case totals add `costed` / `uncosted` (a case is costed when it is
  cancelled or its cost is above zero) and `margin_costed_only` (the margin of the costed cases alone); the Costs &
  profit Margin tile and the Today profit tile say "N with no cost yet" with that margin.
- Permissions: costs read `bill.read`, orders read `ops.read`, writes `ops.write`; both also need `pricing.read`.
