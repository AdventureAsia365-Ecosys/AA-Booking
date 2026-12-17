# AA-1430: migration bk-NEXT_bk (the real DMC list fields, old DMCs hidden)

Migration-only PR of the MIG-4 chain (lane l2, S315). The code PR's note is `AA-1430.md`.

## Decisions

- **Columns on `booking.suppliers`, no new table**: countries served, lead source (+ note), contact stage, specialties,
  a second contact channel and a document link. `contact_title` already existed (bk-008), so the scope's "contact title"
  needs no column.
- **The codes are data** (`booking.supplier_profile_option`, the bk-067 rule of review S289): two new kinds
  `lead_source` and `contact_stage`, seeded, labels editable by an administrator. The DB checks only the code shape.
- **Hidden is not a status**: `status` (pending / active / inactive) is the approval life cycle; a hidden supplier may
  still be active for the trips it already serves. `hidden_at` / `hidden_by` / `hidden_reason` go together; the
  pickers leave hidden suppliers out (code PR). Never deleted: the FK `merged_into` is ON DELETE RESTRICT and role
  `booking` has no DELETE.
- **Old name -> new name** is `merged_into` on the hidden supplier: one place that step 11 and every picker follow.
- **No new threshold**: the import's row cap reuses the pricing policy `rate_sheet_max_rows` (code PR), as the supplier
  pack does, so this file seeds no parameter.

## Changed

- `migrations/NEXT_bk_supplier_list_fields.sql` (contract class, no `-- migrate:` line; numbered at ship),
  `backend/tests/integration/test_aa1430_supplier_list_schema.py`, `docs/context/migrations.md`.

## Tradeoffs

- `countries_served` is a text array, not a join table: about 70 suppliers, read with the supplier, filtered with a
  gin index. A join table would add a DM-7.1 row and a write path for little gain.
- No backfill of `lead_source = 'existing'` for the current suppliers: an UPDATE of every row would make the migration a
  maker of the pending ones (bk-064 `suppliers_writers`). The import sets it on the matched rows instead.

## Should know

- Apply before the AA-1430 code PR deploys (readiness raise in `app/db.py`).
- The local Integration Tests read the number from the file name (`int(path.name[:3])`): run them after the ship
  renumber, or on a scratch copy numbered by `tools/github/mig_number.py --apply --offline`.
