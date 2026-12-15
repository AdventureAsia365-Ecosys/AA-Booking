# AA-1426: migration bk-099 (the adjustments of an agency's cancellation charge)

Migration-only PR of the MIG-4 chain (lane l19, S313). The code PR's note is `AA-1426.md`.

## Decisions

- **Adjustments are rows of their own** (`booking.b2b_cancel_adjustments`, append-only), linked to the cancellation and
  the DMC cancel request. `b2b_cancellations.fee_amount` stays the charge made at the cancel (only the approved lower fee
  of bk-047 may change it), so every later change is traceable and reversible on its own invoice line.
- **The settlement line keeps the role `cancellation_fee`** with a nullable link `source_cancel_adjustment_id`, not a new
  role: the contract `booking.b2b.v1` and the CRM already know the role, and the line needs no supplier word. The bk-041
  index (one live line per hold and role) is rebuilt to leave linked lines out; a second partial unique index gives one
  live line per adjustment.
- **The fee rule is stored on the cancellation** (`fee_rule`), so a later change of the policy never re-prices an old
  cancel. Older cancellations keep null; the code then reads the rule in force on the cancel day.
- **One setting**: `b2b_cancel_adjustment_waive_limit_usd`, seeded 0 (bill everything).

## Changed

- `migrations/099_cancel_fee_adjustments.sql` (contract class, no `-- migrate:` line),
  `backend/tests/integration/test_bk099_schema.py`, `docs/context/migrations.md`.
- `backend/app/b2b/partner_restore_drill.py`: the new table joins the per-agency restore drill footprint, as bk-098 did.
- `test_aa1075_booking_ops.py`, `test_bk045_schema.py`, `test_bk047_schema.py`: a test that replays bk-045 or bk-047 puts
  bk-099 back right after. Those files hold the older `v_case_profit` and cancellations guard, and the Integration Tests
  share one session database, so a later file would otherwise meet a profit view without the adjustments.

## Tradeoffs

- The file alters two live tables and replaces `v_case_profit` and the cancellations guard, so it is contract class even
  though every change is additive for the running code.

## Should know

- Number bk-099, right after bk-098 (a real number, not the `NEXT_bk` placeholder: the code PR names the key in
  `backend/app/db.py` and `mig_number.py --map` takes numbers only). If it moves: file name, header, guard, policy id
  (`...b990000...`), registration, `backend/app/db.py` of the code PR and the tests that name it.
- DM-7.1: the table's retention row is in a root PR, merged before the Infra bot copy.
