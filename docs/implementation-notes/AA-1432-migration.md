# AA-1432: migration (staff admin tabs per standard role)

Migration-only PR of the MIG-4 chain (lane l4, S315). The code PR's note is `AA-1432.md`.

## Decisions

- **One `booking.settings` row, `role_tabs`**, the bk-093 pattern (a dedicated settings row, one administrator action,
  audited by the app), not the maker-checker pricing policy: which tabs a role sees is display, not money, and the
  administrator must be able to change it at once.
- **The row only narrows**: the capabilities in code still decide what a role may do and which pages it may open; a
  tab in the row that the role's capabilities do not open stays hidden. So the row can never grant access.
- **Admin is never in the row** (a post-check refuses it): an administrator sees every tab and cannot lock himself out.
- **Seeded for the two standard roles below admin** (`sales` shown as "B2B desk", `contracting` shown as "Product &
  operations"). The legacy built-in roles (`content_creator`, `finance`) may be added by the editor (the CHECK accepts
  their keys) but are not seeded: until listed they follow their capabilities only.
- **Tab ids are page paths without the leading slash** (`b2b-desk`, `pricing/rules`): the CHECK holds the shape, the
  app holds the list of known tabs and drops an unknown id (a later page never needs a migration).
- No new threshold, count or window.

## Changed

- `migrations/101_role_tabs_settings.sql` (contract class, no `-- migrate:` line).
- `backend/tests/integration/test_aa1432_role_tabs_schema.py`, `docs/context/migrations.md`.
- `backend/tests/integration/test_bk005_w1.py`: the settings list now holds the `role_tabs` row (it lists every row),
  in this PR so main stays green between the migration and the code PR.

## Tradeoffs

- The trigger function body is replaced (the bk-093 body plus one key). Undo restores the bk-093 body.

## Should know

- Number bk-101 (main max + 1 on 18/12; a real number: the migration guard and the test conftest read it from the
  file name). If it moves: file name, header, guard, registration and `backend/app/db.py` of the code PR.
