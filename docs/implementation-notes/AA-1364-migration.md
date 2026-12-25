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
- **A bill without a trip case is guarded through its lines** (review round 1): one supplier bill may cover bookings
  of several cases (the bill's case is optional and bk-030's line guard checks a line's case only when the bill has
  one). The close counts such a bill by its lines on the case, so the bill guard also refuses a change of a bill with
  a line on a booking of a closed case, and a new trigger `supplier_bill_items_closed_case_guard` refuses a new line on
  a booking of a closed case. It locks the case row (KEY SHARE) before it reads the closures, so a line racing a close
  waits for it (then sees the closure) or commits first (the close then sees the open bill and is refused). A separate
  trigger rather than a replaced bk-045 `supplier_bill_items_guard`: the old function stays as it is.

## Changed

- `migrations/108_trip_case_closures.sql` (contract class: a REVOKE and triggers on existing tables; no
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

# AA-1364: migration bk-110 (a supplier's cancellation fee can be billed)

Migration-only PR of a second MIG-4 chain (S322). The code PR's note is `AA-1364.md`.

## Decisions

- **The bk-045 line guard takes a cancelled booking with a fee above 0.** The close waits for a bill of every supplier
  booking AA owes for, a cancellation fee included, but the guard took confirmed bookings only and a supplier bills its
  fee after the cancel: such a trip could never close.
- **One condition changed, the function replaced as a whole**: every other rule keeps the bk-045 text. A cancelled
  booking without a fee (NULL or 0) stays refused: record the fee first, so a bill never brings a cost nobody recorded.
- **The line amount is not compared with the fee**, as it is not compared with the net of a confirmed booking.

## Changed

- `migrations/110_supplier_cancel_fee_billable.sql` (contract class: it replaces the guard of an existing table),
  `backend/tests/integration/test_bk110_schema.py`, `docs/context/migrations.md`; `test_bk045_schema.py` puts bk-110
  back after it replays bk-045.

## Tradeoffs

- A fee set back to 0 after its bill was entered leaves the line in place (the guard fires on a line change only); the
  bill is then approved or cancelled by a person as any other.

## Should know

- Number bk-110, right after bk-109 (a real number: the code PR names the key in `backend/app/db.py`). If it moves:
  file name, header, guard, registration, `backend/app/db.py` of the code PR and the tests that name it.
