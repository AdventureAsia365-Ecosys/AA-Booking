# AA-1475 — migration bk-112 (retention windows and the guards' retention path), Booking

## Decisions

- Windows approved by the tech lead on 28/12/2026: notifications 90 days read / 180 unread, trip case text 365, audit
  values 730. Each is a pricing policy parameter with one dry-run switch per kind, seeded on. The approval does not
  cover a live run: the first live run of each kind needs its own.
- The guards read the window from the policy in force, so a job with a wrong cutoff is refused by the database.
- A run is opened by naming a running `booking.job` of the right kind; with the kind's switch on the guard refuses too.
- The rules (settled case, last change, audit scope) are SQL functions the job calls as well: one definition.
- "Last change" of a case = the later of the case, its versions and its supplier bookings, because staff edit those
  without touching the case row.
- An unpaid invoice counts through its own hold or through a line of the hold; an unpaid bill through its trip case or
  through a line on a booking of the case.
- Audit scope is a closed list of actions (trip case created / updated / status / assigned, trip check edits). Money and
  approval rows (cancellations, amendments, supplier answers, case close, self-approvals, rule decisions) keep their
  values. A new action keeps its values until a migration adds it.

## Changed

- `migrations/112_retention_windows.sql`, `docs/context/migrations.md`.
- `tests/integration/test_bk112_schema.py` (new); `test_bk057_schema.py` replays bk-109 and bk-112 after bk-057, so its
  re-run no longer leaves the older guard bodies behind for the tests after it.

## Tradeoffs

- Contract, not expand: config rows and replaced guard functions. MIG-4: this PR alone first, then the code PR.
- No manual override for these kinds: the guards accept only rows past the window. The live proof on Dev needs
  back-dated synthetic rows.

## Should know

- The running code ignores the new keys and never sets the GUC: nothing changes until the code PR.
- Numbered 112, not `NEXT_bk`: the integration conftest and the migration guard test read the first three characters as
  a number. `mig_number.py` renumbers it at ship if 112 is taken (code PR: `--map 112:<new>`).
