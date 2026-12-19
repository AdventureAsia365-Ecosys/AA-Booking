# AA-1447 — migration: several DMCs per tour (the tour's choice, agency overrides)

The migration-only PR of AA-1447 (MIG-4; the code PR carries the full note, `AA-1447.md`). File
`migrations/NEXT_bk_tour_dmc_display.sql` (numbered at ship by `tools/github/mig_number.py`; the code names it
`bk-NEXT_bk` until then).

## Decisions

- `booking.trip_plans.dmc_display` (`one` | `all`, NOT NULL DEFAULT `one`): the tour's choice. `one` keeps today's
  behaviour for every tour (agencies see the DMC whose package prices the tour).
- `booking.partner_dmc_display`: one agency's override, for one tour or every tour (`trip_plan_id` NULL), unique per
  agency and tour (NULLS NOT DISTINCT). Current state, not append-only: the issue asks for an audit of who, when,
  before / after, which the code writes to `booking.audit_logs`; no maker-checker (the choice changes which DMC is
  offered, never a price or a margin).
- `supplier_id` only on a one-tour row in mode `one` (CHECK): an agency-wide row cannot name a DMC (DMCs are per tour).
- No "show the DMC name to agencies" setting: root ADR 0024 d13 and the `booking.b2b.v1` field policy keep every DMC
  identity out of the agency API; showing names needs that decision changed first (follow-up for the tech lead).

## Changed

- `migrations/NEXT_bk_tour_dmc_display.sql` (contract: a column on an existing table and a new table).
- `docs/context/migrations.md`: the file's entry.
- `backend/app/b2b/partner_restore_drill.py`: the new table (it carries `partner_id`) joins the per-agency restore
  drill footprint (`EXTRA`, no personal data, so not in the erasure census), as bk-098 and bk-099 did.

## Tradeoffs

- No row level security on the new table: like `partner_assortment_rules`, every read filters by the partner the
  token was proven to act for; the table holds no agency data beyond the choice.

## Should know

- Applied on Dev by Infra Migration Apply once every job table is idle; the running code reads none of it.
- DM-7.1: the retention row of `booking.partner_dmc_display` is in the root PR of the same wave.
- No test needed: the PostgreSQL tests replay this file, and `tests/integration/test_aa1117_partner_restore_drill.py`
  already fails while a table with a partner key is in neither drill list (it guards the drill entry).
