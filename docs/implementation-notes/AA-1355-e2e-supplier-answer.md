# AA-1355 follow-up — E2E identities record a synthetic supplier's answer (A10e-7, S305)

Booking, a separate risky PR (auth / E2E write allow-list). Lets the full B2B pipeline E2E (quote with supplier
requests → hold → supplier answer at a new net → final quote → agency notice in the CRM → confirm / cancel) run on Dev
without a real DMC. Root ADR 0006a gains the A10e-7 line in the root PR of this lane.

## Decisions

- **Who:** the A10e staff identity (`booking-sales`, the desk role that records supplier answers) and the A10e-2
  pricing maker (`contracting`, the creator of the synthetic supplier). Not the finance pair, not the pricing checker,
  not the custom-role maker (tested). Both roles already hold `b2b_desk.write`, the route gate: no route-scoped grant.
- **Record check (A10e-7):** `RECORD_CHECKED` route, checked in `app/auth/e2e_staff_supply.py` with one query
  (`SUPPLIER_REQUEST_SYNTHETIC_SQL`, by id or `SR-` code): the request's supplier was created by the E2E pricing maker
  and its name still starts with `SYNTHETIC` (the A10e-3 rule), AND the request's agency is synthetic in CIS
  (`catalog.v_tenant_account_v1.is_synthetic IS TRUE`). Anything else (real agency, an agency CIS does not list, a
  marked supplier someone else created, an unmarked supplier of the maker, an unknown or malformed reference, a
  database error) is 403 `e2e_synthetic_only` before the staff row sync (fail closed).
- **Body check:** the route's own fields only (`outcome`, `supplier_ref`, `new_net_amount`, `new_net_currency`,
  `decline_code`); a confirm carries a `supplier_ref` starting `SYNTHETIC` (an E2E answer is told apart in the data);
  a decline carries no reference. Else 403 `e2e_read_only` before any DB access.
- **Audit:** the route runs unchanged, so `supplier_requests.answered_by` and its `audit_logs` row name the identity;
  the guard logs `booking_e2e_write_allowed identity=<name> route=...` for every allowed write (as A10e-1..6).

## Changed

- `app/auth/e2e_staff.py` (`SUPPLIER_REQUEST_ANSWER`, the two identities' allow-lists, `RECORD_CHECKED`,
  `BODY_CHECKS`, module docstring), `app/auth/e2e_staff_supply.py` (`SUPPLIER_REQUEST_SYNTHETIC_SQL`,
  `_answer_synthetic`), `app/auth/e2e_staff_bodies.py` (`answer_body_ok`); `CONTEXT.md` (A10e-7).
- Tests: new `tests/unit/test_aa1355_e2e_supplier_answer.py` (allow-list, body, one query by id / code, fail closed,
  real app: other identities 403, other bodies 403 before DB, real records 403 before the staff sync, a synthetic
  request reaches the route), new `tests/integration/test_aa1355_e2e_supplier_answer.py` (the SQL on PostgreSQL, five
  cases by id, code and lower-case code, unknown request); the reviewed allow-list tests of AA-1087 and AA-1153.

## Tradeoffs

- Two identities vs one: the desk staff identity matches the real job; the pricing maker can then run the whole
  supply side alone. Both stay limited to the maker's synthetic supplier on a synthetic agency.
- Requiring the marked `supplier_ref` costs the E2E script one prefix and makes every E2E answer visible in the data.

## Should know

- TEMPORARY like the whole A10 family: removed at go-live (AA-1054).
- No threshold, no setting, no migration, no paid call. Fixtures use invented names only.
