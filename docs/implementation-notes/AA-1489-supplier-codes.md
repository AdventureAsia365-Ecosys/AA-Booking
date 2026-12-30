# AA-1489: test suppliers leave the staff lists

Refs AA-1489. The migration half (bk-115) is in `AA-1489-supplier-codes-migration.md`.

## Decisions

- **The code prefix is the mark**, the E2E identity (`pilot_fence.is_e2e_identity`) is the reader who sees it. No
  switch on the page: staff never need a test supplier, the runs always do.
- **`include_test` defaults to False** in every service, so a caller that forgets it hides rather than shows.
- **Asked by name, it is shown**: the page of one supplier, its contracts that end soon, its records in a picker.
- **An import never trusts an old code** (review). After bk-115 an old `SUP-` code can be another real company's.
  - Price workbook: each file says its code series on a hidden sheet; after the apply, a code set by a file of the old
    series (or without the sheet) is `supplier_code_outdated`. A cell left as exported still changes nothing. The dry
    run shows code and company name. The series is read from the database (is bk-115's sequence there), so no switch.
  - DMC list: a code whose company has a clearly different name (`supplier_name_match_pct`) leaves the row waiting for a
    person, with the right candidates (also when the code names a hidden supplier); nothing is written on its own.
  - DMC list, Replaces: the template carries the series on the same hidden sheet. In a file of another series (or
    without the sheet) a code there is a row problem; exact company names work in every file.
  - DMC list, count then apply: `expect.hides` holds supplier ids (`hide_ids` of the counted row), so a count made
    before bk-115 and applied after it is the existing 409, not another company hidden.
  - Sister companies (one name, two countries): the code is another company's when both countries are known, they
    differ, and another supplier has the name in the row's country. Nobody there: the country is an ordinary change.
  - Supplier pack: the same check refuses the file (`supplier_name_mismatch`); before, it would have renamed and
    filled a pending supplier of another company.
- Works before bk-115 too: no code starts with TEST- then, nothing is left out.

## Changed

Reads that leave test suppliers out: the supplier list, summary and activation queue; the bank account queue and the
owner page's bank decisions; expiring contracts (list, tile, My work, announcement and e-mail); contracts
without cancellation tiers; supply options; add-on
services; the departure guide / driver picker; alternatives after a decline; component suggestions; DMC suggestions
(`skip_reason: test_supplier`), their confirm and the price file prefill; the price workbook's supplier codes; supplier
counts per place; the duplicate check of the DMC list import (a row that names a TEST- code still finds it).

Also: the runs' record check accepts both series (`app/auth/e2e_staff_sql.py`), and the one-off fence script names its
supplier by the new code.

## Tradeoffs

Left as they were, because they start from a record or a code, not from a choice of supplier: orders, bills, bookings,
cases and requests that name a supplier; a price file row resolved by its code; the hotel and activity record lists,
which still show a test supplier's records; the view `v_supply_suppliers` CIS reads.

- A pack can no longer rename a pending supplier it names by code to a very different name: rename it on its page first.

## Should know

- A DMC list drawer opened before this deploy sends codes in `expect.hides`: a row that hides a supplier answers 409
  until the page is reloaded.
- A hand-made price file without the hidden sheet cannot set a Supplier code after bk-115: copy the rows into the
  downloaded blank file.
- **Order: this PR first, deployed, then the migration PR.** Afterwards the UAT defaults in the root repo.
- A staff member who names a supplier SYNTHETIC ... or ZZ ... no longer finds it in the list.
- A new read that lists or offers suppliers must pass `code_series.sees(staff)`.
