# AA-1355 — S308 stage 2: desk times in the ops zone, contract payment terms, traveller vouchers (ADR 0024 d13)

Three items of the B2B pipeline epic (root ADR 0024), built on the stage 1 branch (any party size):

1. S307 finding: hold ends showed in the browser's zone with no label. The B2B desk now shows them in the ops time
   zone, labelled.
2. S307 finding: the Contracts tab showed "—" in Payment terms for a DMC added by Quick add.
3. The next unbuilt slice on surcharges and vouchers: **traveller vouchers** (ADR 0024 decision 13, and scope item 1
   of the pre-travel slice). The surcharge part stays open (see "Should know").

## Decisions

- **Staff zone = the ops time zone** (`b2b_ops_timezone`, the zone the Supplier requests tab already uses since S303).
  The supplier-gate list and the desk entries list now return `time_zone`. A new local `ui/booking/ZonedTime.tsx`
  (`OpsZone` context + `ZonedTime`) prints "9 Dec 2026, 10:00 GMT+7". This covers hold ends, a kept price hold,
  a DMC price hold and answer due times on the "Waiting for suppliers" tab, plus "Held until" on Agency bookings.
- **Contracts tab, payment terms.** A Quick add DMC stores structured terms (bk-060) and no free text, so the column
  read "—". The list route now returns each contract's `payment` (the four structured payment fields) and
  `aa_default_payment`. That is the AA default an agency booking priced by the contract takes for each empty value:
  the default agency terms (deposit % and balance days) and `agency_deposit_due_business_days`, the same rule as
  `app.agency_billing.booking_terms`.
  - The cell shows the free text when the contract has some.
  - Otherwise it shows the contract's own values, then the AA default for each empty value, with an "AA default" pill.
  - Credit terms after the service are the supplier's own; the agency balance then stays the AA default, as in
    `booking_terms`.
- **Vouchers are released by rule, not by a staff click.** The agency route answers vouchers only when all of these
  hold:
  - the booking is confirmed and not cancelled;
  - it is paid in full: a paid `full` line, or paid `deposit` and `balance` lines. This is the rule of the supplier
    payout gate, reused through `payout_gate.AGENCY_LINES_SQL` and `agency_paid(…, "balance")`;
  - no supplier booking of the case is `pending` or `requested`;
  - the ops-zone today is on or after (first service day − `b2b_voucher_release_days_before`).

  `release` = `{status: issued|waiting, waiting_for: [cancelled, payment, suppliers, date], from_date, days_before}`.
- **Staff always preview.** The desk route returns the vouchers with the same `release`. The HTML starts with
  "Preview: not yet issued to the agency: …" so staff can check the vouchers before the agency gets them.
- **The place only, never the DMC** (decision 13, DM-6.11):
  - `supplier {name}` (the DMC company) is removed.
  - `place {name, address}` is added: the hotel of a hotel night, null for a service.
  - `confirmation_ref` = the venue's confirmation number (`hotel_confirmation_ref`), else the supplier's ref.
  - AA's booking reference comes first on the printed voucher.
- **First service day** = the earliest live supplier booking's service date, else the booking's start date.
- **Policy value**: `b2b_voucher_release_days_before`, integer days, 0–60, seeded 7 by bk-091 (its own migration PR),
  section operations, approved by the pricing group, with an operator guide in EN and VI. There is no code fallback:
  a missing value answers 503 (`unavailable` on the agency API, `policy_unavailable` on the staff API).

## Changed

- `backend/app/b2b/vouchers.py`: `release_state` (pure), `paid_in_full`, `release`, `load(..., staff=)`, `place`,
  the HTML notice, AA reference first, no supplier name.
- `backend/app/routers/b2b.py`: 503 on a missing policy value. The voucher models (`OpsContact`, `VoucherPlace`,
  `VoucherRelease`, `Voucher`, `BookingVouchers`) moved to the new `backend/app/routers/b2b_voucher_types.py` and
  `Travellers` to `b2b_types.py`, so `b2b.py` stays under its code-health baseline (933 lines); the OpenAPI component
  names are unchanged. `Voucher.place`, `VoucherRelease`, `BookingVouchers.release` added; `supplier` removed.
- `backend/app/routers/b2b_desk.py`: the staff voucher route passes `staff=True`; the entries list returns `time_zone`.
- `backend/app/routers/supplier_gate.py`: `GateList.time_zone`.
- `backend/app/routers/suppliers.py` + `backend/app/agency_billing/booking_terms.py` (`aa_default`): the contracts list
  returns `payment` and `aa_default_payment`.
- `backend/app/pricing/policy_params_supplier_requests.py`, `policy_guides_terms.py`: the new parameter and its guide.
- `backend/app/db.py`: readiness raised to bk-091.
- Frontend:
  - `ui/booking/ZonedTime.tsx` (new);
  - `SupplierGateTab.tsx`, `AgencyBookingsTab.tsx`;
  - `ContractPaymentCell.tsx` + messages (new), `SupplierDetailView.tsx`;
  - `lib/contractPaymentTerms.ts` `paymentParts` (split into `depositPart` + `balanceParts`, complexity limit 10; node tests);
  - API types; the phrasebook registry.
- Tests:
  - new `test_aa1355_vouchers.py`;
  - the contracts list test in `test_suppliers.py`;
  - `test_b2b_data_filter.py`: the `("Voucher", "supplier")` exception removed;
  - gate route `time_zone`;
  - integration voucher assertions now go through the staff preview.
- `docs/api/openapi.json`, `CONTEXT.md` (vouchers, data filter exception, bk-091).

## Tradeoffs

- **Breaking for oasdiff.** Removing the required `Voucher.supplier` from a public `/booking/b2b/` response fails the
  "OpenAPI breaking changes" job unless the PR carries the `api-breaking` label. The removal is what decision 13
  requires. No client reads this route: the CRM builds its own traveller vouchers (`app.travel_ops.vouchers`) and
  never calls Booking's. Contract 1.22 (root branch `s308/b2b-2-voucher-contract`) records it, with data standards DM-6.11 v1.21 and the field policy that no longer exempts `supplier` on `BookingVouchers`.
- **200 with an empty list, not 409, while waiting.** The answer keeps its shape. `release` says why the list is empty
  and from when the vouchers come. The HTML download shows the same sentence. This meets "voucher download refused
  while unpaid" without a new error code the CRM would have to learn.
- The staff preview shows the place and the venue's number, as the agency will see them later. Staff already see the
  supplier on the case's Suppliers tab, so the preview drops nothing staff need.

## Should know

- **Surcharges are not built in this slice.** ADR 0024 7f and open question 5 say the post-confirmation surcharge
  stays "stored, not enforced" until a later slice. No ADR, contract or Linear text specifies "supplier surcharge lines
  on the final quote": their shape, who adds them, whether they change `price_hash`, how they reach the agency, or
  the notice and free-cancel check. They are listed as open questions for the tech lead in the lane report.
- The rest of the pre-travel slice (reconfirmed state, T-7 gate on `on_trip`, the 14-day alert, supply state counting
  part-less lines) is not in this change.
- Migration bk-091 is its own PR (`s308/b2b-2-bk091-voucher-policy`, from origin/main). Apply it before this code PR
  merges; the code reads the key at every voucher request.
- The CRM prints its own voucher of an AA line ("Adventure Asia", released by the agency's trip stage) and does not
  read this route. Whether it should follow AA's release rule is an open question in root ADR 0024 Note S308 (b).
- This slice also covers scope item 1 of the pre-travel gates issue ("vouchers only when paid in full and every line is
  confirmed"); its "voucher download refused while unpaid" check is live step: the agency route answers an empty list
  with `release.waiting_for` containing `payment`.
