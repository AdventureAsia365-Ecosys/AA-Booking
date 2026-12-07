# AA-1209 (S307) — the agency tariff's matrix read and the ops time zone check (C4.3 W50 finding 7)

Source: root `docs/audits/2026-12-07-S307-session/c43-w50/README.md` (finding 7) and its probe output.

## Decisions

- **`app/b2b/tariff.py` `ROWS_SQL`: one served-tour lookup per tour, not per price row.** The old statement joined a
  `LATERAL` keyed `catalog.v_tour` read (a heavy security-barrier view: ~10 ms a keyed read on Dev) and a correlated
  component count to **every** b2b price row of every sellable plan before `DISTINCT ON` and `LIMIT` (874 calls in the
  W50 week, new-call mean 136 ms, ~9,500 buffers and ~17 rows a call, growing with plans and price rows). The new one
  has three MATERIALIZED steps: `plans` (sellable `cis` plans with a b2b row in force), `tours` (their `v_tour` rows,
  one per tour), `page` (the same `DISTINCT ON` / `ORDER BY` / `LIMIT` over the price rows of plans whose tour is in
  `tours`); the component count and the titles are read for the page only.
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

- The full-catalogue tariff (no tour filter) now looks up every tour that has a b2b row in force once, even those whose
  rows fall after the `LIMIT` (`MAX_ROWS` = 3000 + 1): the old statement looked up every price row (its sort needed
  them all), so it is never more lookups than before.
- A zone added to the server's tz database is refused (falls back to Asia/Ho_Chi_Minh with the warning) until the
  next restart.

## Should know

- Measurement on Dev: `.tmp-session/S307/perf-cis-crm-bk-2/measure_booking_reads.py` in the workspace, run on
  `aa-booking-dev-api` (role `booking`), EXPLAINs the old and new `ROWS_SQL` for the full tariff and the busiest tours,
  and times the zone check.
