# AA-1355 — the agency hold kept after a price change, and the stale-hash 409 (S307, lane b2b stage 2)

Slice of the B2B pipeline epic (root ADR 0024 decisions 5, 7c, 7d and 12; ADR 0024 slice table S3 + part of S6). The
migration-only PR before this one adds `b2b_final_quotes.hold_kept_until` and `terms_basis`
(`AA-1355-hold-kept-migration.md`, bk-093); this code PR raises readiness to bk-093. The CRM half is AA-Partner
(`docs/implementation-notes/AA-1355-hold-kept-409.md` there); the contract minor 1.20 is in the root repo.

## Decisions

- **Which hold.** The "quote / final price held 48 h" of the brief is two policy values, both editable in Pricing >
  Policy, both seeded 48: `b2b_hold_hours` (the hold placed on a provisional quote, since bk-056) and
  `b2b_hold_after_price_change_hours` (the hold kept after a final quote, seeded by bk-087, read by code from this
  slice: `used_by` moves from "stored" to `app.terms.price_hold`, the "not enforced yet" text is gone).
- **The hold's own expiry moves** (ADR 0024 7c): `expires_at` becomes the kept time; the extension fields are never
  touched (`b2b_holds_extend_chk`), so the agency may still extend once afterwards. No new hold column.
- **Rule** (`app/terms/price_hold.kept_until`, pure):
  1. at least the agency hours from now; a later expiry the agency already had stays (7c's `max`);
  2. never later than the shortest price hold stated by the DMCs whose new net made the final quote (decision 12: AA
     carries no gap). This one may shorten the hold. A DMC that stated none adds no limit (its request is counted in
     the basis; the contract drawer already warns `price_hold_not_stated`); ADR 0024's "asked again before the price is
     passed on" stays a staff step;
  3. a hold's growth never passes the first departure start (like placing and extending a hold).
- **Where the DMC hold comes from**: the request's frozen `terms_basis` (decision 5), never today's contract.
- **Basis** (decision 5) on the final quote row: agency key / value / source (`default` until per-agency terms exist),
  the binding DMC hold (value, source, contract, request), how many requests stated none, the previous expiry and
  `limited_by` (agency / hold / dmc / departure). Staff only; the agency gets the time.
- **409 `final_quote_changed`** (7d): a confirm presenting the hash of a quote a final quote of the hold replaced is
  refused when the hold's current total is higher than that quote's total (`final_quote.stale_rise`). The body carries
  `price_hash` (the current one) and `final_quote` (the same object as `Hold.final_quote`). After a fall or no change
  the old hash still books at the final quote (unchanged). Nothing is written by the refusal; a final quote the confirm
  backstop made just before stays (its own transaction, as before).
- **An expired hold stays 410 `hold_expired`** (contract since 1.0, the CRM already maps it to "expired" and offers a
  new hold / re-quote). The brief said "409 when the hold expired"; changing the status of an existing code would break
  the contract for no gain, so the clear machine code is kept as it is. Decision recorded here and in the contract.
- **Dates in the 409 body** are formatted like the routers' (`Z`), so the 409's `final_quote` equals the hold answer's.
- **No policy value in force** while making a final quote: 503 `unavailable` on the staff answer (like a missing FX
  rate); the seed makes this a data error only.

## Changed

- New `backend/app/terms/price_hold.py`; `app/b2b/final_quote.py` (kept time at `_store`, the repoint moves
  `expires_at`, `hold_part.hold_kept_until`, `staff_part.hold_kept_until` / `hold_kept_by`, `stale_rise`);
  `app/b2b/holds.py` (`confirm_in` 409); `app/b2b/errors.py` (code); `app/routers/b2b_types.py` (`FinalQuote`),
  `app/routers/supplier_gate.py` (`GateFinalQuote`); `app/db.py` (readiness bk-093); policy registry
  (`policy_params_supplier_requests.py`, `policy_hints.py`), `app/terms/registry.py` (`price_hold_hours` enforced).
- Staff UI: B2B desk → "Waiting for suppliers" shows "Agency holds this price until <time> · <rule>"
  (`SupplierGateTab.tsx`, EN + VI, `lib/api/supplierGate.ts`).
- Tests: unit `test_aa1355_hold_kept.py` (rule, basis, policy read, stale rise, code); integration
  `test_aa1355_hold_kept.py` (48 h after a rise, DMC ceiling, extension still allowed, the 409 body, fall still books);
  `test_aa1359_final_quote.py` updated (a rise now needs the final hash), fixtures in two unit tests.
- Docs: `CONTEXT.md` (final quote section), `docs/api/openapi.json`, the gap table in `AA-1355-dmc-commercial-rules.md`.

## Tradeoffs

- Shortening a hold to the DMC's price hold (rule 2) vs only flagging it: decision 12 says AA never absorbs a
  difference; the agency sees the shorter time in the CRM and on the hold, and can extend once.
- One code for "rose while you looked" vs reusing `price_changed`: the CRM must not re-quote here (re-quoting asks the
  suppliers again); it only re-reads the hold. A distinct code keeps those paths apart.
- The 409 compares totals, not lines: a total that went down with one line up is a fall for the agency's decision
  (ADR 0024 7d speaks of the price, the CRM shows every line's change anyway).

## Should know

- Order: bk-093 migration-only PR → DB Migrate apply on Dev (job tables idle) → this PR (readiness bk-093). The root
  contract 1.20 and the AA-Partner PR ship in the same wave (ADR 0024 consequence: the 409 is new for the CRM; an old
  CRM reads it as a refused confirm and opens its "confirm failed" task, nothing is booked twice).
- This branch is built on `s307/b2b-1-supplier-split` (stage 1 of the lane: CONTEXT.md and openapi.json overlap);
  merge that PR first.
- Rows made before bk-093 have no kept time: `hold_kept_until` null in both views.
