# AA-1209 (S307) — the agency tariff's matrix read and the ops time zone check (C4.3 W50 finding 7)

Source: root `docs/audits/2026-12-07-S307-session/c43-w50/README.md` (finding 7) and its probe output.

## Decisions

- **`app/b2b/tariff.py` `ROWS_SQL`: one served-tour lookup per priced plan, not per price row.** The old statement
  joined a `LATERAL` keyed `catalog.v_tour` read (a heavy security-barrier view) and a correlated component count to
  the b2b price rows before `DISTINCT ON` and `LIMIT` (874 calls in the W50 week, new-call mean 136 ms, ~9,500 buffers
  and ~17 rows a call). Where the planner put the lookup depends on the statistics: on the Dev shape (few priced plans)
  it ran once per **price row**, on a large priced catalogue once per **sellable plan** in `source_id` order, priced or
  not. The new one has three MATERIALIZED steps: `plans` (sellable `cis` plans with a b2b row in force), `tours` (for
  each of them a keyed `LATERAL` `catalog.v_tour` read, `t.source_id = k.source_id ... LIMIT 1`), `page` (the same
  `DISTINCT ON` / `ORDER BY` / `LIMIT` over the price rows of those plans); the component count runs for the page only.
- **Fix round 1 (S307 review): the lookup must stay a keyed LATERAL.** Round 1 read `tours` as
  `catalog.v_tour WHERE t.source_id IN (SELECT ... FROM plans)`. `catalog.v_tour` is a security-barrier view over a
  CTE (CIS 359), so PostgreSQL never pulls it up and cannot push a join or semi-join clause into it: that read every
  live tour (photo counts and the duration regexp included) on every call, ~150 ms for one tour on a 3,000-tour
  structural copy. Only a restriction on the view's own columns reaches its index, which the `LATERAL` gives (the
  view parameterised by `k.source_id`). The integration test now puts a security-barrier view over the stub table and
  checks every scan of the tour rows has a `source_id` condition; it also runs the round-1 `IN` form to show the check
  fails on it (the stub alone is a plain table, which is why round 1 passed its parity test).
- **The page carries the titles** (`tours` -> `page`): no join back to `tours` after the `LIMIT`. Besides being one
  join fewer, this keeps the estimated cost under `jit_above_cost`: with the join back, the planner's row estimate for
  the CTE join times the per-row component count pushed the full-tariff estimate past 100,000 and the local run paid
  ~30 ms of JIT compilation.
- **Same rows, same order.** A plan's tour must still be in `catalog.v_tour` **before** the `LIMIT` (as the old inner
  join did), so a plan without one never takes a slot; the `DISTINCT ON` key, its USD-first tie-break and the `LIMIT`
  are unchanged; the outer `ORDER BY` is the `DISTINCT ON` key, unique per row. The integration test
  `tests/integration/test_s307_tariff_rows.py` compares the old and new statements on every source filter and on
  LIMITs that cut inside the rows.
- **Ops time zone check, once per process** (`app/ops/lifecycle.py` `known_zone`): `SELECT name FROM
  pg_timezone_names` into a frozenset on first use, then a membership test (exact match, as `WHERE name = $1`). The
  old `EXISTS` read the zone files on each call (403 calls, mean 57 ms, max 495 ms). No TTL and no setting: the list
  changes only with the server's tz database (a PostgreSQL upgrade) and the process restarts on every deploy; an empty
  answer is never kept.
- No migration.

## Changed

- `backend/app/b2b/tariff_rows.py` (new: `ROWS_SQL`, moved out of `tariff.py`, which imports it, so `tariff.py`
  stays within the 800-line code-health limit), `backend/app/ops/lifecycle.py` (`ZONES_SQL`, `known_zone`,
  `ops_timezone`).
- Tests: `tests/integration/test_s307_tariff_rows.py` (new), `tests/unit/test_s303_supplier_requests_zone.py` (the
  zone list is now a `fetch`; cache read once, exact match, empty answer not kept).

## Tradeoffs

- **Full tariff (no tour filter) when the price rows run past the `LIMIT`** (`MAX_ROWS` = 3000 + 1, a truncated
  tariff): the new statement looks up every priced plan's tour, while the old plan, when the planner chose the
  `trip_plans_sellable_idx` order with an incremental sort, stopped at the `LIMIT` and looked up only the plans before
  it. On a local structural copy with 900 priced tours and 8,100 rows in force: old ~21 ms, new ~37-40 ms (same rows).
  When the rows fit under the `LIMIT` (Dev today: ~88 b2b rows on a handful of plans), the old one looked up a tour
  per price row or per sellable plan and the new one only per priced plan: on a copy of the Dev shape the full tariff
  goes 2.1 -> 0.45 ms (590 -> 119 buffers) and a 15-row tour 0.70 -> 0.14 ms (125 -> 28 buffers). One statement for
  both paths was kept over a second, old-form statement for the full tariff: the old form is the slow one on today's
  data, and its good case depends on a plan choice. A truncated tariff already says so on the page; if the priced
  catalogue grows past the `LIMIT`, the measurement script below shows it (`full tariff` row).
- Lookups for plans whose tour is gone from the catalogue still happen (they must, to keep such a plan out of the
  slots before the `LIMIT`, as the old inner join did).
- A zone added to the server's tz database is refused (falls back to Asia/Ho_Chi_Minh with the warning) until the
  next restart.

## Should know

- Measurement on Dev: `.tmp-session/S307/perf-cis-crm-bk-2/measure_booking_reads.py` in the workspace, run on
  `aa-booking-dev-api` (role `booking`), EXPLAINs the old and new `ROWS_SQL` (custom and generic plans) for the full
  tariff and the five tours with the most b2b rows in force, compares their rows, counts whole-table scans under
  `catalog._live_tour` and flags JIT, and times the zone check. Expected: rows `eq` everywhere, new <= old on every
  row, 0 whole-table scans for the new statement.
- The tests' `catalog.v_tour` is a plain stub table: a parity test alone cannot see how the real view is planned. A
  statement that reads a CIS security-barrier view must filter it by its own key columns (a `LATERAL` or a constant),
  never by `IN` / join against a CTE.
