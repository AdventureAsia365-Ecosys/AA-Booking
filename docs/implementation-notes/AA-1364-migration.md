# AA-1364: migration bk-108 (the closure of a trip case)

Migration-only PR of the MIG-4 chain (lane l2, S321). The code PR's note is `AA-1364.md`.

## Decisions

- **A closure is a row of its own** (`booking.trip_case_closures`, one per case), not a new value of
  `trip_cases.status`. A new status would touch the status CHECKs of four tables, the transition table, the post-sale
  guard and about twenty readers (staff pages, the stepper, the B2B contract and the CRM) for a state that only adds
  "settled" to `completed`. The case stays `completed` (writes on it are already refused: 409 `case_closed`); its
  closure row says it is closed and keeps the money.
- **The margin is stored, not derived**: `received`, `supplier_cost`, `shared_cost` and `margin` (a CHECK ties them) in
  the case currency, with the FX basis as a jsonb object, so a later rate or bill never moves a closed case.
- **Final**: role `booking` has SELECT and INSERT only, and a guard trigger on `booking.supplier_bills` refuses a new
  bill on a closed case or a change of a bill's status, amount, currency or case (a voided payout would step a paid
  bill back). Notes stay editable (erasure redacts them).

## Changed

- `migrations/108_trip_case_closures.sql` (contract class: a REVOKE and a trigger on an existing table; no
  `-- migrate:` line), `backend/tests/integration/test_bk108_schema.py`, `docs/context/migrations.md`.
- `backend/app/b2b/partner_restore_drill.py`: the new table joins the per-agency restore drill footprint (the test
  "every booking table with a partner key is drilled or excluded").
- `backend/tests/integration/ops.py`: `purge_ops` deletes closures first (FK to the test cases; the guard of a closed
  case).

## Tradeoffs

- Contract class for a new table: the REVOKE (the bk-014 default privileges give role `booking` every DML right) and
  the bill guard need it. It waits for idle job tables like every contract file.

## Should know

- Number bk-108, right after bk-107 (a real number, not the `NEXT_bk` placeholder: the code PR names the key in
  `backend/app/db.py` and `mig_number.py --map` takes numbers only). If it moves: file name, header, guard,
  registration, `backend/app/db.py` of the code PR and the tests that name it (`git grep '108_'`, `'bk-108'`).
- DM-7.1: the table's retention row is in a root PR, merged before the Infra bot copy.
