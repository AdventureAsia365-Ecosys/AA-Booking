# AA-1489 (migration): the United Arab Emirates and the Maldives in the country list

## Decisions

- Two rows in `booking.countries`, as bk-031 did for four others: names from CIS migration 279, active, existing rows
  untouched.
- Shipped alone. The code of the list import reads the table, so it needs no readiness raise: before the file is applied
  a row of these countries is "not in the Booking country list", after it the row is read.

## Changed

- `migrations/114_countries_ae_mv.sql`, `docs/context/migrations.md`, `test_aa1489_countries_schema.py`.

## Tradeoffs

- Active rows also show in the other country pickers (hotels, services, trip cases). An inactive row could not be used
  for a supplier.

## Should know

- The import matches the ISO code or the stored name, not a short form such as "UAE".
