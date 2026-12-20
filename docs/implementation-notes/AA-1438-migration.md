# AA-1438 — migration: bulk confirm cap of the suggested tour DMCs

The migration-only PR of AA-1438 (MIG-4; the code PR carries the full note, `AA-1438.md`). File
`migrations/105_tour_dmc_confirm_cap.sql` (numbered at ship; the code names it bk-105).

## Decisions

- Seeds version 1 of `tour_dmc_confirm_max` (500 trip plans) in `booking.pricing_policy`, made by `seed:bk-105` and
  approved by another actor (the bk-050 pattern), `ON CONFLICT DO NOTHING`; the self-check refuses a key whose
  version 1 is not approved.
- 500: Dev has about 780 linked plans, so the first bulk confirm takes two calls; large enough for daily use, small
  enough that one wrong click is bounded (every change is audited and undoable by batch).

## Changed

- `migrations/105_tour_dmc_confirm_cap.sql` (contract: config rows in an existing table).
- `docs/context/migrations.md`: the bk-105 entry.

## Tradeoffs

- A setting row instead of a code literal costs a migration and a MIG-4 chain, as every Booking policy value does.

## Should know

- Applied on Dev by Infra Migration Apply once every job table is idle; the running code reads no such key.
- No test needed: the code PR's PostgreSQL tests replay this file (the key in force, the cap enforced).
