# AA-1355 — migration bk-089 (the agency hold kept after a price change)

Migration-only PR of the MIG-4 chain (lane b2b stage 2, S307; root ADR 0024 decisions 5, 7c, 7d and 12). The code
PR's note is `AA-1355-hold-kept-409.md` (the hold moved at a final quote, the stale-hash 409, the CRM and desk views).

## Decisions

- **Two nullable columns on `booking.b2b_final_quotes`**, written once at the INSERT (the table stays append-only for
  role `booking`): `hold_kept_until` (the hold's expiry after the final quote: what the agency is told it keeps) and
  `terms_basis` (decision 5: the values it was set on, value + source + ref). The ADR migration list named
  `b2b_final_quotes.terms_basis` and `hold_kept_until`; this file adds exactly those.
- **No column on `b2b_holds`**: the hold's own `expires_at` is moved (decision 7c), never the extension fields
  (`b2b_holds_extend_chk` allows only `payment_claimed` / `client_recheck`; the judge's fix in ADR 0024).
- **CHECK `b2b_final_quotes_hold_kept_chk`**: both columns or neither (rows made before bk-089 have neither), the basis
  a JSON object of at most 4000 bytes, and the time never before the row was made (a minute of clock slack).
- **No policy seed**: `b2b_hold_after_price_change_hours` (48) was seeded by bk-087 and is already editable in
  Pricing > Policy; the DMC price hold is bk-087's `supplier_contract_terms.price_hold_hours`.

## Changed

- `migrations/089_final_quote_hold_kept.sql` (contract class), `backend/tests/integration/test_bk089_schema.py`,
  `CONTEXT.md` (the bk-089 entry).

## Tradeoffs

- A column for the time vs reading it from the hold: the hold's `expires_at` moves again on the next final quote or an
  extension; the final quote row keeps what that change granted, which a dispute needs.
- One CHECK for both columns: one name to replace if a bound moves.

## Should know

- Number: bk-089, the next Booking key after bk-088. The S307 coordinator first reserved a later key for this lane
  (the keys between for other lanes); those lanes needed no migration, so the file was renumbered to bk-089 before any copy to
  AA-CIS-Infra or apply, and the owner's sequence has no gap. If it moves again, renumber this file (header, guard,
  post-check, registration, test, CONTEXT.md) and the code PR's readiness key.
- Nothing changes at apply: the running code names neither column.
- Local proof: `test_bk089_schema.py` and `test_bk083_schema.py` pass on PostgreSQL 16 (role shape from
  `bootstrap_roles`).
