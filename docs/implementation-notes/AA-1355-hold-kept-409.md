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
  2. never later than the earliest lapse of the DMC price holds behind the price (decision 12: AA carries no gap).
     **Review fix (round 1): each DMC's hold counts from its answer** (`supplier_requests.answered_at + hours`), not
     from the time the final quote is made, and over **every** new-net request the hold's quote carries (an earlier
     final quote's included: its net is still inside the total), a hand-priced tour's first net left out (never passed
     on). Only a new net needs a held price: a request confirmed at an unchanged net adds no limit. This rule may
     shorten the hold. A DMC that stated none adds no limit (counted in the basis, `dmc_not_stated`);
  3. a hold's growth never passes the first departure start (like placing and extending a hold).
- **A lapsed DMC price hold** (review fix): when the earliest DMC lapse is already past (`answered_at + hours <= now`),
  the price is not passed on. `final_quote.ready` treats the hold as not ready (no final quote; `kept_until` also
  raises `PriceHoldLapsed` as a last guard), and the supplier gate blocks the confirm on that DMC's lines
  (`confirm_gate.mark_lapsed`, used by the confirm, the final quote's readiness and the staff tab; the time-free
  callers, auto-accept after a confirm and the on-request desk, keep `verdicts` alone). The agency reads the line as
  `waiting` with no due time (no new contract state: the CRM's `aa_supplier_state` CHECK and its enum stay as they
  are); the refusal message says the supplier's price hold lapsed and AA is asking again. Staff see "Supplier's price
  hold lapsed" on the line and "price hold lapsed: withdraw the request and ask again" on the request; the existing
  withdraw then "Ask suppliers" path asks the DMC again, and the withdraw already prices the hold from the remaining
  answers.
- **Extensions never outlast the DMC** (review fix, ADR 0024 consequences): `extend_hold` caps the new expiry at the
  earliest DMC lapse behind the hold's current price (`price_hold.capped_extension`, the same rule as the final
  quote, read live from the quote's new-net requests rather than from the stored basis, so it also covers a hold whose
  final quote was not made yet); when the hold already runs until then it is 409 `extend_limit` (existing code). A
  hold with no new net (or none stated) extends as before.
- **"DMC stated no price hold"** (spec gap, ADR 0024 decision 12 "asked again before the price is passed on"): shown,
  not blocking. Staff see "DMC stated no price hold: ask it how long it holds this price" on the request and "N DMCs
  stated no price hold: ask them before the agency confirms" under the hold's final price. Blocking would never clear:
  a supplier answer has no field for the hours, and the contract simply has none. Tech lead to decide whether the
  answer form should gain a "price held for N hours" field (then the gate can block on it).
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
  the contract for no gain, so the clear machine code is kept as it is. Decision recorded here and in the contract;
  the tech lead should acknowledge the deviation. **Review fix:** `confirm_in` now checks the hold's status before the
  unseen-rise check, so an expired or released hold presenting a hash from before a rise is 410, never 409 (it used
  to answer 409 and make the CRM queue refresh requests for a dead hold).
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
- Review round 1: `app/terms/price_hold.py` (answer-based lapse, `quote_holds`, `lapsed_lines`, `extend_ceiling`,
  `capped_extension`, `PriceHoldLapsed`, hours ≥ the registry minimum), `app/b2b/confirm_gate.py` (`Verdict.lapsed`,
  `mark_lapsed`), `app/b2b/final_quote.py` (`ready` with the lapse, `for_final_quote` over the quote, `staff_part`
  `dmc_not_stated`), `app/b2b/holds.py` (410 before 409, extension cap), `app/b2b/gate_desk.py` +
  `app/routers/supplier_gate.py` (`GateLine.price_hold_lapsed`, `GateRequest.price_hold` / `price_hold_until`,
  `GateFinalQuote.dmc_not_stated`), staff tab texts (EN + VI; the VI policy page name now matches the nav, "Chính
  sách giá").
- Tests: unit `test_aa1355_hold_kept.py` (rule, basis, answer-based lapse, lapsed refused, hours ≥ 1, quote holds,
  lapsed lines, extend ceiling, the gate marking a lapsed line, policy read, stale rise, code); integration
  `test_aa1355_hold_kept.py` (48 h after a rise, DMC ceiling and no extension past it, two DMCs answered 10 h apart,
  a lapsed DMC hold refused then recovered by a withdraw, an expired hold with a pre-rise hash is 410, the 409 body,
  fall still books);
  `test_aa1359_final_quote.py` updated (a rise now needs the final hash), fixtures in two unit tests.
- Docs: `CONTEXT.md` (final quote section), `docs/api/openapi.json`, the gap table in `AA-1355-dmc-commercial-rules.md`.

## Tradeoffs

- Shortening a hold to the DMC's price hold (rule 2) vs only flagging it: decision 12 says AA never absorbs a
  difference; the agency sees the shorter time in the CRM and on the hold, and can extend once.
- One code for "rose while you looked" vs reusing `price_changed`: the CRM must not re-quote here (re-quoting asks the
  suppliers again); it only re-reads the hold. A distinct code keeps those paths apart.
- The 409 compares totals, not lines: a total that went down with one line up is a fall for the agency's decision
  (ADR 0024 7d speaks of the price, the CRM shows every line's change anyway). Said in the contract text too (1.20),
  so the CRM knows a line-level rise can be confirmed unseen.
- Lapsed DMC hold: block and ask again vs pass the price on with an immediate expiry. An immediate expiry would end
  the agency's hold (and withdraw its supplier requests, AA-1383), punishing the agency for AA's slow answer; blocking
  keeps the hold and its space while staff ask again.
- Agency-facing state of a lapsed line: `waiting` (existing value) vs a new `price_hold_lapsed` state. A new value
  would need a contract minor, the CRM enum and its `aa_supplier_state` CHECK; `waiting` is true from the agency's side
  (AA is asking the supplier again) and staff see the precise reason.
- Extension cap read live (from the quote's requests) vs from the newest final quote's stored basis: the same rule,
  and it also covers a hold whose final quote is not made yet (some suppliers still open).

## Should know

- Order: bk-093 migration-only PR → DB Migrate apply on Dev (job tables idle) → this PR (readiness bk-093). The root
  contract 1.20 and the AA-Partner PR ship in the same wave (ADR 0024 consequence: the 409 is new for the CRM; an old
  CRM reads it as a refused confirm and opens its "confirm failed" task, nothing is booked twice).
- This branch is built on `s307/b2b-1-supplier-split` (stage 1 of the lane: CONTEXT.md and openapi.json overlap);
  merge that PR first.
- Rows made before bk-093 have no kept time: `hold_kept_until` null in both views.
- Open for the tech lead (also in the gap table of `AA-1355-dmc-commercial-rules.md`): (1) "per agency" value of 7c
  (AA default only today); (2) a DMC that stated no price hold is flagged, not blocked; (3) the brief's "409 when the
  hold expired" is kept as the existing 410 `hold_expired`.
- The supplier gate now reads one more query per check (`price_hold.QUOTE_REQUESTS_SQL`, one indexed join per quote);
  the staff tab runs it per listed hold (at most 100).
