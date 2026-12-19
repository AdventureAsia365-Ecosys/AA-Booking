# AA-1448 — migration: hotels like DMCs (AA's independent hotels, the tour's choice, agency overrides)

The migration-only PR of AA-1448 (MIG-4; the code PR carries the full note, `AA-1448.md`). File
`migrations/NEXT_bk_tour_hotel_sources.sql` (numbered at ship by `tools/github/mig_number.py`; the code names it
`bk-NEXT_bk` until then).

## Decisions

- `booking.trip_plans.hotel_display` (`dmc` | `aa` | `both`, NOT NULL DEFAULT `dmc`): the tour's choice. `dmc` keeps
  today's behaviour for every tour.
- `booking.trip_plan_hotel_assignments`: one independent hotel per tour night (unique per tour and night), with the
  room type that prices it. `night_no` uses the numbering of `trip_plan_components.day_no` (a hotel component on day N
  is the night after day N), so a night is in the itinerary while `night_no < catalog.v_tour.duration_days`, the
  same rule as the tour sync check of the "no hotel" marks.
- The fit (destination, class, a separate DMC hotel part) is checked by the code, not by a constraint: it reads the
  CIS catalog (the night's destination) and the tour's components, which change after the assignment; the tour sync
  drops a row whose night left the itinerary.
- `booking.partner_hotel_display`: one agency's override, for one tour or every tour (`trip_plan_id` NULL), the same
  shape as `partner_dmc_display` (AA-1447). A separate table, not a column of `partner_dmc_display`, because the
  hotel choice applies to tours priced by components and the DMC choice to tours priced by DMC packages.
- Current state, not append-only: every change is audited by the code in `booking.audit_logs` (before / after); no
  maker-checker (the choice changes which hotel source is offered; prices and margins keep their own approvals).

## Changed

- `migrations/NEXT_bk_tour_hotel_sources.sql` (contract: a column on an existing table and two new tables).
- `docs/context/migrations.md`: the file's entry.
- `backend/app/b2b/partner_restore_drill.py`: `booking.partner_hotel_display` (it carries `partner_id`) joins the
  per-agency restore drill footprint (`EXTRA`, no personal data), as `partner_dmc_display` did.

## Tradeoffs

- No row level security on the new tables: like `partner_dmc_display`, every agency read filters by the partner the
  token acts for; the tables hold no agency data beyond the choice.
- No foreign key ties `room_type_id` to `hotel_id`: the code checks the room type belongs to the hotel (a composite
  key would need a new unique index on `hotel_room_types`).

## Should know

- Applied on Dev by Infra Migration Apply once every job table is idle; the running code reads none of it.
- DM-7.1: the retention rows of both new tables are in the root PR of the same wave.
- No test needed: the PostgreSQL tests replay this file, and `tests/integration/test_aa1117_partner_restore_drill.py`
  fails while a table with a partner key is in neither drill list (it guards the drill entry). The code PR's
  integration test exercises every column.
