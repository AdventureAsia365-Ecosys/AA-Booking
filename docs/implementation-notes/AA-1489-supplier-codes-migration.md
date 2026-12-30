# AA-1489: supplier code series (migration bk-115)

Refs AA-1489. The code half is in `AA-1489-supplier-codes.md`.

## Decisions

- **The code is the mark.** The name rule (starts with SYNTHETIC or ZZ) is read once, at the insert. No flag column to
  keep in step, and renaming a real supplier can never hide it.
- **A trigger, not a default**: a default cannot read the name, and would use up a SUP- number for each test supplier.
- **Test suppliers keep their digits**, so a run book, a saved test default or an address made from the number still
  reads. Real ones are numbered without gaps in their old order.
- **Old codes in a column** (`former_code`), not in a new table: one row per supplier, no retention rule of its own.
- **No audit row per supplier.** The undo of an import refuses a supplier with a later `supplier.%` audit row or
  another `updated_at`; the renumbering is no edit of the supplier. `former_code` and the applied file are the record.

## Changed

- `migrations/115_supplier_code_series.sql`, `tests/integration/test_aa1489_supplier_code_series_schema.py`,
  `docs/context/migrations.md`.

## Tradeoffs

- The file has a guessed number, not a placeholder: the tests order migrations by number. The renumber step of the
  merge tool handles both.
- Audit rows, import changes, notifications and order snapshots keep the old code. Search `former_code` to read them.

## Should know

- **Merge the code half first.** The runs' record check of the older code knows SUP- codes only, so after the apply it
  would refuse the runs' own supplier; two integration tests of this branch fail until the code half is on main.
- An old SUP- code may now name another supplier. Export price workbooks and DMC lists again before importing: a file
  exported before the apply holds the old codes.
- Do not apply while a nightly run works with its supplier.
- The undo is described in the file header.
