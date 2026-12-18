# AA-1430: migration bk-100 (the real DMC list fields, old DMCs hidden)

Migration-only PR of the MIG-4 chain (lane l2, S315). The code PR's note is `AA-1430.md`.

## Decisions

- **Columns on `booking.suppliers`**: countries served, lead source (+ note), contact stage, specialties,
  a second contact channel and a document link. `contact_title` already existed (bk-008), so the scope's "contact title"
  needs no column.
- **The codes are data** (`booking.supplier_profile_option`, the bk-067 rule of review S289): two new kinds
  `lead_source` and `contact_stage`, seeded, labels editable by an administrator. The DB checks only the code shape.
- **Hidden is not a status**: `status` (pending / active / inactive) is the approval life cycle; a hidden supplier may
  still be active for the trips it already serves. `hidden_at` / `hidden_by` / `hidden_reason` go together; the
  pickers leave hidden suppliers out (code PR). Never deleted: the FK `merged_into` is ON DELETE RESTRICT and role
  `booking` has no DELETE.
- **Old name -> new name** is `merged_into` on the hidden supplier: one place that step 11 and every picker follow.
- **The CIS supplier list shows hidden suppliers too** (review fix pass): `booking.v_supply_suppliers` (bk-073,
  contract supply.supplier.v1) appends `hidden` (boolean) and `merged_into` (uuid). The seven bk-073 columns stay first
  and unchanged (append-only), so the CIS reader, which selects its columns by name, keeps working. Hidden suppliers
  stay in the view on purpose: the 853 CIS tours already linked to one still resolve their name; the CIS picker filters
  on `hidden` and follows `merged_into` (CIS follow-up).
- **No new row cap**: the import's row cap reuses the pricing policy `rate_sheet_max_rows` (code PR), as the supplier
  pack does.
- **Import batches (tech lead 18/12, second pass)**: every apply of a DMC list is one `supplier_import_batches` row
  (who, when, file sha256, counts) and one `supplier_import_changes` row per supplier change with the stored values
  before and after, so "Undo this batch" reverts field by field, unhides what it hid and hides what it created. Role
  `booking` inserts and reads both; a batch only gains its undo mark (`UPDATE (undone_by, undone_at)`); nothing is
  deleted (FKs ON DELETE RESTRICT). Separate rows rather than `audit_logs`: the undo reads the batch's changes by key,
  and `audit_logs` rows can be erased (`audit_logs_erase_guard`), which would break an undo.
- **Two match settings, never code constants** (settings-lint, tech lead rule S279): `supplier_name_match_pct` (85 %)
  and `supplier_free_mail_domains` (27 shared mail domains), Pricing > Policy section hotels (supplier contracting),
  pricing group, seeded version 1 approved by another actor (the bk-072 pattern; event ids end in 1 / 2, so the two
  policy ids end in 10 / 20).

## Changed

- `migrations/100_supplier_list_fields.sql` (contract class, no `-- migrate:` line),
  `backend/tests/integration/test_aa1430_supplier_list_schema.py`, `docs/context/migrations.md`.
- `backend/tests/integration/conftest.py`: `run_073_dropping_later_view`, the bk-068 pattern for bk-073 (a re-run of
  bk-073 after bk-100 would drop two view columns, which PostgreSQL refuses); `test_bk073_supplier_dmc_cis_view.py`
  re-runs bk-073 through it and checks the seven contract columns as a prefix.

## Tradeoffs

- The change rows copy supplier contact values (`before` / `after`, `pii:contact`); an erasure of a supplier contact
  must also clear them (no erasure path for supplier contacts exists today; follow-up with the DM-7.1 row).

- `countries_served` is a text array, not a join table: about 70 suppliers, read with the supplier, filtered with a
  gin index. A join table would add a DM-7.1 row and a write path for little gain.
- No backfill of `lead_source = 'existing'` for the current suppliers: an UPDATE of every row would make the migration a
  maker of the pending ones (bk-064 `suppliers_writers`). The import sets it on the matched rows instead.

## Should know

- Apply before the AA-1430 code PR deploys (readiness raise in `app/db.py`).
- CIS follow-up (CIS lane, not this PR): `services/content_workspace/suppliers.py` reads `hidden` and `merged_into`
  (picker without hidden suppliers, name match follows the replacement); root `docs/contracts/supply.supplier.v1.md`
  lists the two appended columns.
- Rollback of the view needs DROP VIEW and the bk-073 text again (CREATE OR REPLACE cannot drop columns).
- Number bk-100 is a guess (the Booking migration guard and the integration conftest read the number from the file
  name, so a NEXT placeholder file fails pre-push): `tools/github/mig_number.py` renumbers it at ship if taken.
