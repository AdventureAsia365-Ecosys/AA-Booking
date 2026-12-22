# AA-1466 — migration bk-107 (the quote line keeps its operating DMC)

Migration-only PR of the MIG-4 chain (S320 lane l0; S318 system audit BK-06). The code PR's note is `AA-1466.md`
(the DMC change refused while a hold exists, N1-N3 again at hold and confirm, the withdrawn price option).

## Decisions

- **One nullable column on `booking.b2b_quote_lines`**, `operating_supplier_id`, written once at the INSERT (the table
  stays append-only for role `booking`): the DMC of the price option the agency picked (AA-1447 packages), else the
  tour's operating DMC (`trip_plans.supplier_id`) at the quote. So the sale names its DMC from the quote on, and a
  later change of the tour's DMC cannot move it.
- **FK to `booking.suppliers`** (suppliers are hidden or merged, never deleted by the app) and a CHECK that only a
  `trip_plan` line carries one (a room or service line's supplier is on its parts).
- **NULL is legal**: a tour with no operating DMC, and every line quoted before bk-107. Readers use
  `coalesce(operating_supplier_id, trip_plans.supplier_id)`.
- **A partial index**: the FK's index and the staff read "which live sales does this DMC operate".

## Changed

- `migrations/107_quote_line_operating_dmc.sql` (contract class), `backend/tests/integration/test_bk107_schema.py`,
  `docs/context/migrations.md` (the bk-107 entry).

## Tradeoffs

- A column instead of reading the DMC from the quote parts: a tour priced by hand has no parts, and a package line's
  part names the package service, not the option the agency picked.

## Should know

- The running code names its quote line columns, so applying the file before the code PR changes nothing.
- No retention row: no new table.
