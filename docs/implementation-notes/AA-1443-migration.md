# AA-1443 — migration bk-NEXT_bk (subject erasure), Booking

## Decisions

- Contract file, MIG-4: the code PR (`app.retention.subject_erase`, notes in `AA-1443.md`) raises readiness after
  this file is applied on Dev.
- A subject erasure opens like a tenant erasure (bk-057): the GUC `booking.subject_erase` must name a
  `subject.erase_dry_run` audit row of `system:bk_subject_erase`; the replaced guards keep the bk-057 tenant path
  byte-for-byte in behaviour and add the subject path (rows of the opened scope only, redaction only).
- `booking.retired_b2c_record` stays owner-only; `subject_erase_retired` is SECURITY DEFINER (search_path pinned,
  EXECUTE to `booking` only) and writes only inside an opened subject erasure for the given cases.

## Changed

- `migrations/NEXT_bk_subject_erasure.sql`, `docs/context/migrations.md`.

## Tradeoffs

- No new table, so no DM-7.1 row: the run record is the audit row.

## Should know

- No test needed here: the integration test `tests/integration/test_aa1443_subject_erase.py` ships in the code PR and
  replays this file; the bk-057 schema test passes on it (tenant path unchanged).
