# AA-1471 follow-up — A price without an end date broke the agency tariff

Lane l5-open-ended-price-dates of S319. Found by the live verification on Dev: a computed price from a rate without an
end date is stored with `valid_to = 9999-12-31`, and the tariff added one day to it (`OverflowError`). The tariff walks
every offered tour, so one such tour answered 500 to every agency.

## Decisions

- **One module, two functions** (`backend/app/dates.py`): `day_after(end)` stays at `FOREVER`, and `follows(end, start)`
  says whether two ranges are adjacent. A join must use `follows`: a saturated `day_after(FOREVER)` equals `FOREVER`, so
  comparing it with a start of 9999-12-31 would call two ranges neighbours.
- **`9999-12-31` stays on the wire.** `booking.b2b.v1` defines `valid_to` as a required date, "Last departure date of
  the row", with no open end. A null is a contract change and is not made here.
- **No catch-all around one plan.** The tariff has no reason that honestly describes a programming error, the agency
  view drops `unpriced` rows (the tour would vanish without a word), and a failed database read cannot be isolated
  inside the request. The class of error is removed instead.

## Changed

Each place that adds a day to an end date:

| Place | Can it see FOREVER? | Now |
|---|---|---|
| `b2b/tariff.py` `build` (season cuts) | yes, the live failure | `day_after` |
| `b2b/tariff.py` `_joined` | yes, two DMC options of one matrix row | `follows` |
| `catalog/cost_sheet.py` `windows` | yes, saturated by hand before | `day_after` |
| `catalog/cost_sheet.py` `rate_cuts` | no, guarded: an open end is no cut | `day_after`, guard kept |
| `catalog/cost_sheet.py` `net_rows` | no, the open window is the last one | `follows` |
| `catalog/cost_sheet.py` `fit` | no, only a hand row that ended before today | `day_after` |
| `catalog/package_sheet.py` `Entry.same` | no, the open window is the last one | `follows` |
| `catalog/price_versions.py` `_window` | yes, a typed last travel or sale date | `day_after`; the policy limit then refuses the travel dates |
| `catalog/price_versions.py` `_merge_pieces` | no, version ends are stored half-open (9999-12-30 at most) | `follows` |
| `catalog/price_versions.py` `_write_rows` | yes, from a workbook import | `day_after` |
| `pricing/seasons_admin.py` ranges and events | yes, a typed last day | `day_after`; a range is then refused as too long |
| `supply/rate_checks.py` `season_findings` | yes, a contract season up to 9999-12-31 | stops once a season reaches the end |

Left as they are: `price_version_spans.gaps` and `next_year` (rows and travel dates of a stored version, half-open, so
9999-12-30 at most), `version_diff`, `version_matrix`, `price_version_repeat` and `seasons` (they only subtract a day
or compare), the `max(valid_to) + 1` of `b2b/reads.py` (SQL, only for matrices that ended before today).

Tests: `tests/unit/test_open_end_dates.py`, `tests/integration/test_open_end_tariff.py`. `FOREVER` moved from
`cost_sheet.py` (still importable there), so its row left the policy guard's list.

## Tradeoffs

- A sale window typed as "until 9999-12-31" is stored half-open and reads back as 9999-12-30. Before, it was a 500.

## Should know

- Agencies and the staff tariff show `9999-12-31` as the last date of such a row, in JSON and CSV.
- Log and list filters (`audit.py`, `b2b/funnel_lists.py`, `trip_cases`) also add a day to a typed "to" date. They are
  not price dates and are unchanged: a filter of 9999-12-31 still fails.
