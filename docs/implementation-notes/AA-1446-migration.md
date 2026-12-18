# AA-1446 — migration: settings for price version spans and end reminders

The migration-only PR of AA-1446 (MIG-4; the code PR carries the full note, `AA-1446.md`). File
`migrations/NEXT_bk_price_version_spans.sql` (numbered at ship; the code names it bk-102).

## Decisions

- Seeds version 1 of `price_version_max_years` (2), `price_range_max_years` (1), `price_version_reminder_days`
  ([7, 30, 60]) and `price_version_reminder_mail_roles` (["admin", "contracting"], codes; added after review: who
  gets the end e-mail is a business option list, like `contract_expiry_mail_roles` of bk-074) in `booking.pricing_policy`, made by `seed:bk-…` and approved by another actor (the bk-050 pattern),
  `ON CONFLICT DO NOTHING`; the self-check refuses a key whose version 1 is someone else's.
- Replaces `season_ranges_dates_chk` with the same CHECK and a ten-year technical bound (3660 days) instead of 366, so
  the setting, not the table, decides the longest season range. Every existing row passes.

## Changed

- `migrations/NEXT_bk_price_version_spans.sql` (contract: config rows and a replaced CHECK on an existing table).

## Tradeoffs

- No CHECK on `price_list_versions` windows: Dev's migrated versions may be long and a NOT VALID CHECK would still
  refuse their state updates; the code enforces the setting.

## Should know

- Applied on Dev by Infra Migration Apply once every job table is idle; the running code reads none of the keys.
- No test needed: the code PR's PostgreSQL tests replay this file (every key in force, a long season range accepted).
