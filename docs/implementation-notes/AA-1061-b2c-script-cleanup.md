# AA-1061 — wording after the bk-076 apply (lane b2c-script-cleanup, S298)

bk-076 (`migrations/076_aa1037_retire_b2c.sql`) was applied on Dev on 2026-11-29 (AA-CIS-Infra DB Migrate run
46219265876). The "Clean-up after apply" list of `AA-1061.md` names the CONTEXT wording of this repo.

## Decisions

- CONTEXT "The B2C part is retired": the bullet "The tables go next" becomes "The tables are gone", with the apply date
  and run, and says which tables went without an archive. The `bk-076` migration heading says "applied on Dev
  2026-11-29".
- No code change: this build already read none of the dropped objects (AA-1046 R4b). The B2C-only settings rows and
  `app/ops/money.py` defaults stay for the settings retirement work, as `AA-1061.md` says.

## Changed

- `CONTEXT.md` only. The root DM-7.1 rows and the AA-CIS-Infra scripts are changed in the sibling PRs of this lane.

## Tradeoffs

- The run id is written into CONTEXT so a reader can find the apply log without searching Actions; it is a fact that
  will not change.

## Should know

- Nothing to deploy: docs only.
