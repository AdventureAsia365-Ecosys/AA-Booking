# AA-1411 — migration bk-096 (the DMC's answer link)

Migration-only PR (MIG-4). The code PR (`docs/implementation-notes/AA-1411.md`) raises readiness to bk-096 after this
file is applied on Dev.

## Decisions

- **Class contract**: a new table, two columns, a CHECK and a replaced trigger function on
  `booking.supplier_requests`, and three config rows. No `-- migrate:` directive line; Infra Migration Apply applies it
  once every job table is idle (root ADR 0017a).
- **`booking.supplier_request_links`**: one row per supplier request e-mail (`mail_no` 0 = the request, n = reminder
  n; unique with the request), the token's SHA-256 only (`token_hash`, unique, 64 hex), `expires_at` after
  `created_at`, `opened_at`, `answered_at` + `answer_count` (together). `ON DELETE CASCADE` from the request: the app
  never deletes a request, but the test purges and any future retention delete take the links with it. Role `booking`:
  SELECT, INSERT, UPDATE of the token and use columns only, never DELETE.
- **`answer_price_hold_hours`** (1-720, only on `confirmed_new_net`, or a request cancelled after one) and
  **`answer_note`** (1-500, never on an open request): CHECK `supplier_requests_answer_extra_chk`.
- **Guard**: an answered request (confirmed, confirmed_new_net, declined) may be answered again with a later
  `answered_at` (any of the three); never back to open; a cancelled request's answer stays fixed; every other bk-081
  rule unchanged. The app narrows it further (no change once a confirmed booking holds the request).
- **Parameters** (admin approver group, section operations): `supplier_request_link_answers` true,
  `supplier_request_link_valid_days` 14, `supplier_request_link_per_minute` 20; version 1 by `seed:bk-096`, approved
  by another actor.

## Changed

- `migrations/096_supplier_request_links.sql`; `backend/tests/integration/test_bk096_schema.py`.
- `backend/app/b2b/partner_restore_drill.py`: the new table has `supplier_request_id`, a partner key of the drill, so
  it joins the agency footprint (the drill's integration test fails on a keyed table left out).
- `backend/tests/integration/test_bk087_schema.py`: the in-place answer change is refused by the bk-087 guard
  ("fixed", restored by that module's own re-run) or the bk-096 one ("later than the one it replaces").

## Tradeoffs

- The running code before the code PR still refuses a second answer itself (409), so the looser guard changes nothing
  it does; the new table, columns and parameters are unread until the code PR.

## Should know

- DM-7.1: the retention row of `booking.supplier_request_links` is in the root PR of this lane (kept with its
  supplier request); it must merge before the Infra bot copy ("Retention rows" check).
- Rollback: in the file header.
