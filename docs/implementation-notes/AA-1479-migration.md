# AA-1479 — agency row level security: the migration (bk-111)

Lane l2 of S323. The code part (scope binding, counts through the functions, readiness) is `AA-1479.md`.

## Decisions

- **A second setting, `app.agency_scope`, next to `app.tenant_id`.** The bk-049 pattern reads "no tenant" as the back
  office, so a binding that lost its tenant would read everything. With the scope, "acts for an agency" and "which one"
  are separate: scope without tenant reads nothing (fail closed). It also removes the deploy window: the running code
  sets only `app.tenant_id`, so every new policy answers "back office" until the code PR is live, and again after a
  rollback. With the tenant alone, the old code would have oversold departures between the two PRs (next point).
- **Five counting functions.** Seats of a departure and rooms of a supplier allotment are shared by all agencies. Under
  the policies an agency session would count only its own holds and sell seats that are gone. The functions lift the
  scope for one query and answer totals; another agency's allotment has a NULL `partner_id`. `SECURITY INVOKER` with a
  scope switch, because Booking migrations may not create a `SECURITY DEFINER` function (`migration_guard.py`).
- **FORCE on every table.** A view reads with its owner's row level security. Without FORCE, the views an agency session
  reads (`v_trip_case_supply_blockers`, `v_supplier_request_lines`, `v_tenant_billing_status`) would skip the policies.
  The owner needs nothing else: with no scope (`cis_app`, `tripplanner`, migrations) it sees every row.
- **Children follow the parent's policy** (`EXISTS` on the parent) instead of a copied agency key: no new column, no
  backfill, and one definition of "whose row is it".
- **Read only where an agency never writes** (payments, prices, allotments): an insert is refused, and an update or
  delete touches no row **without an error**. So every write a B2B request reaches needs its policy.
- **Invoices: read, plus the cancel's own write.** An agency's cancel voids the booking's unpaid invoice in the same
  transaction (AA-1361), on the agency connection. Three narrow policies allow exactly that (own tenant, per-booking
  invoice, issued to void, draft deleted, lines marked voided). A job on the plain pool was the other option: it would
  leave the invoice open between the commit and the run, and lose the all-or-nothing cancel.

## Changed

- `migrations/111_agency_row_level_security.sql`, `backend/tests/integration/test_bk111_schema.py`,
  `docs/context/migrations.md`. The bk-049 and bk-057 replay tests replay bk-111 after their file (it amends their policy).

- `backend/tests/migration_guard.py`: `FOR UPDATE TO <role>` in a policy is no longer read as an `UPDATE` of a table named
  `to` (a reserved word, like the `of` / `on` / `or` it already skips). An `UPDATE` of a real table is checked as before.

## Tradeoffs

- The scope is set by the application role itself: this stops a forgotten filter, not a person who can run SQL as
  `booking`.
- **Performance** (local PostgreSQL 16, synthetic 60,000 quotes, 20,000 holds, 60,000 events; best of six runs): the
  settings are read once per statement and the back office never runs the parent lookups.

  | Read | No RLS | Agency | Back office |
  |---|---|---|---|
  | Event feed, 200 rows | 0.84 ms | 0.74 ms | 0.85 ms |
  | Hold by id with its quote | 0.01 ms | 0.06 ms | 0.03 ms |
  | Lines of one hold / quote | 0.01 ms | 0.05 ms | 0.03 ms |
  | Supply blockers view, one case | 2.9 ms | 0.5 ms | 0.4 ms |
  | Seats of two departures | 1.3 ms | 1.6 ms | 1.8 ms |
  | Staff: 50 newest confirmed holds | 4.4 ms | | 4.7 ms |
  | Staff: join of all 60,000 quote lines | 21 ms | | 83 ms |

  Keyed reads keep their index. The full-table staff join is the one that costs more: the planner prices the parent
  lookup it never runs and picks a nested loop. Dev has about 1,200 quote lines.

## Should know

- A new table with an agency key, or a foreign key that leads to one, fails `test_bk111_schema.py` until it has its
  policies or a written reason.
- A migration or script that sets `app.agency_scope` is fenced too; leave it unset for back office work.
- The apply takes ACCESS EXCLUSIVE on 49 tables until its commit (catalog changes only, `lock_timeout` 5 s). If it fails
  on a lock, nothing is applied: run it again.
