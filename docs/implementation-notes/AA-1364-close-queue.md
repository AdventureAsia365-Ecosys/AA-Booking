# AA-1364: trips waiting to close (scope item 2)

Lane l13 of S321. The close itself (bk-108, the closure row, the rule) is in `AA-1364.md`; the migration in
`AA-1364-migration.md`.

## Decisions

- **One rule.** The queue calls `case_close._evaluate` (the check `POST .../close` runs, without the row locks) for
  every waiting case; it never re-states which bill or invoice blocks. A row's `reasons` are exactly the codes a close
  would refuse with now, and the integration test compares each row with the case's own close preview.
- **Waiting = completed B2B case with no closure row** (`case_close.CASE_SQL` with that filter, so the columns are the
  close's own). A B2B case with no confirmed hold is listed with `not_a_b2b_booking`, so staff see it instead of it
  hiding forever.
- **"Margin not recorded"** (the issue's third reason): before a close the margin is never stored, so the reasons that
  keep the margin from being worked out are the ones listed: `fx_missing` (with the currencies) and
  `case_currency_missing`. A ready row's close records it.
- **Permission = the close's** (`trip_case.approve_close`: admin, finance): the rows show supplier bill amounts, and a
  ready row offers the close.
- **Evaluate all, then filter and page in Python**: the reasons are computed, not stored, so the reason filter and the
  counts need the whole queue. Names (agency, sales) are read for the page only.
- **No new threshold.** The page cap reuses `trip_checks.MAX_PAGE` (the staff boards' cap; the settings lint treats a
  new constant as a policy number). No age window: every waiting trip is listed, oldest end date first.
- **UI = a "To close" tab on `/cases`** (shown with `trip_case.approve_close`), not a new page: no new nav entry or
  route rule. The tab count is `counts.all`; the table filters by reason (with each count), links each trip to its
  Suppliers tab (the "Close and settle" card) and shows "Close trip" on a ready row (same `POST .../close`).

## Changed

- `backend/app/ops/close_queue.py` (new), `backend/app/routers/trip_cases.py` (`GET /booking/trip-cases/close-queue`,
  declared before `/trip-cases/{case_ref}`), `docs/api/openapi.json` regenerated (fastapi 0.142.2, pydantic 2.13.5).
- Tests: `backend/tests/unit/test_aa1364_close_queue.py`, `backend/tests/integration/test_aa1364_close_queue.py`
  (SYNTHETIC trips: one blocked by each reason, one ready that closes and leaves the queue; roles).
- Frontend: `lib/api/caseClose.ts` (`queue`), `app/(staff)/cases/_parts/CloseQueue.tsx` (+ messages, registered in
  `ui/local/phrases/cases.ts`), the tab in `app/(staff)/cases/page.tsx` (+ "To close" in its messages),
  `e2e/layout/fixtures.ts` (`trip-cases/close-queue`, before the case detail route that would match it).
- `docs/context/trip-cases-and-supplier-bookings.md`: the queue.

## Tradeoffs

- A few reads per waiting case on each call (bills, invoice lines, profit row, FX rates, shares). Fine for the
  expected queue (tens of trips); if it grows, a batched read of the same rule is the follow-up, not a stored reason.
- The integration "fx" trip sets a paid bill in a currency with no rate as the owner with the bill guards off (the
  payout flow is tested in its own files).

## Should know

- Found while testing: when a case's currency differs from its quote's, the close takes the quote's locked rate as
  the case currency's rate (`v_case_profit.fx_rate_per_usd` is the quote currency's rate). Real cases share one
  currency; reported as a follow-up, not changed here.
