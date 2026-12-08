# AA-1355 — Any party size, one traveller included (S308, Jira PR-35 item 1)

Slice of the B2B pipeline epic. Business owner request of 07/12/2026: "AA only runs tours that customers book, so there
are no conditions or terms on the number of people in a trip: if only 1 person asks, the trip still goes." It follows
the FIT-only decision of 04/12 and PR-33 rule R1 (AA-1356 retired the group rules). Root record: ADR 0024 Note S308,
contract `booking.b2b.v1` 1.21, legal register row 2026-12-08.

## Inventory (every minimum-party rule found, S308)

| # | Place | What it did | Action |
|---|---|---|---|
| 1 | Booking pricing policy `group_on_request_min_pax`, `foc_one_per_pax`, `group_deposit_pct/_days` | 9+ forced on request, FOC, group deposit | None: retired by AA-1356 (bk-080, `policy_params.RETIRED`), rows kept as history |
| 2 | Booking `app/supply/rates.py` `RATES_MANY_SQL` (the one rate choice) | A party below every pax band of a unit's rates found **no rate**: quote 422 "no rate in force", package 422, tariff band 1 unpriced | **Changed**: second pass `LOWEST_BAND_SQL`; a party below the smallest band is chosen again for that band's first party; the rate carries `min_party` |
| 3 | Booking `app/b2b/package_quote.py` (DMC package) | 1 traveller on a package priced from 2: 422 "no package rate ... for 1 travellers" | **Changed** through #2; single supplement still added (odd party); note `rate_band` |
| 4 | Booking `app/b2b/hand_price.py` `pick` (hand price list versions) | 1 traveller on a version whose rows start at 2: 409 `price_not_published` | **Changed**: smallest band's row of the date; `line_cost` notes `price_version` |
| 5 | Booking `app/supply/addon_rules.py` `line_problem` (add-on offer `min_pax`) | 422 `invalid` `below_min_pax` | **Changed**: never a refusal; `below_min` feeds the note `addon_offer` |
| 6 | Booking `app/catalog/cost_sheet.py`, `package_sheet.py` (computed price matrix, agency tariff) | Band 1 cell incomplete when rates start at 2 | **Changed** through #2 (the 1-traveller row is priced) |
| 7 | Booking `app/finance/departure_costs.py`, staff `rates.rate_in_force` / `default_cost` | Same no-rate gap | **Changed** through #2 (`rate_in_force` keeps `min_party`) |
| 8 | Booking desk decline code `minimum_not_met` (`desk.py`, `ops/supplier_bookings.py`, staff decline pickers) | Staff could decline an agency line "Minimum group size not met" | **Changed**: `NEW_DECLINE_CODES` (no `minimum_not_met`) for new declines; the code stays in the contract enum, DB CHECK and labels for older lines |
| 9 | Booking fixed departures (`min_to_operate`, `bk_departure_watch`, `departure.at_risk`, departure fee "minimum shortfall", staff Departures pages) | A departure short of its minimum is at risk | None: dormant while `b2b_fixed_departures_offered` is off (AA-1356); agencies cannot quote a departure. Retiring the code is a tech lead call |
| 10 | Booking pricing policy `price_pax_bands` | Bands of the computed matrix | None: bands must start at 1 (validated); default `1, 2, 3, 4, 5-7, 8-10, 11+` |
| 11 | Booking single supplement (rooms, package, hand rows) | A traveller alone in a room pays it | Kept: a room cost the supplier states, not a group rule (see Decisions) |
| 12 | Booking supplier rate pax bands (`supplier_rates.pax_min/pax_max`), rate sheet `Pax min`, activity import `Min pax`, package grid | Supplier data | Kept as recorded supplier data; docs say it never blocks. The package grid already has a `Net 1 traveller` column |
| 13 | Booking add-on `max_group_size` | A cap, not a minimum | None (out of scope) |
| 14 | Booking staff Add-ons page "min N pax" | Read like an AA condition | **Relabelled**: "supplier usually from N pax (AA sells any party)" |
| 15 | Booking staff B2B desk | Nothing showed a supplier minimum | **Added** pill "Below the supplier's minimum" from `price_note.party` |
| 16 | CRM builder add-on row "From N travellers" (`BuilderAddonTab.tsx`) | Showed the supplier minimum to the agency as a condition | **Removed** (AA-Partner PR; `min_pax` stays in the API answer) |
| 17 | CRM AA tariff / terms `group_on_request_min_pax` | 9+ on request | None: null since contract 1.14, no note shown (AA-1356) |
| 18 | CRM retail price rule `group_size` (Settings > Pricing) | The agency's own markup/discount for N+ of its own customers | None: the agency's own retail rule, not an AA condition |
| 19 | CRM agency service catalogue tiers (`crm.agency_service_tier`) | The agency's own supplier tiers; a party below every tier falls back to the service's own net | None: agency-owned data, already never blocks |
| 20 | CRM travel "Minimum {n} travellers" on an AA departure | Fixed departure minimum | None: dormant with #9 |
| 21 | CIS `raw_tours.group_size` (source Excel text) → `catalog.v_tour.group_size`, `catalog.tour.v1.3`, tenant projection, admin "Group Size", content workspace "Group size from" | Tour content such as "Min 2" shown to agencies and travellers | **Reported, not changed** (CIS read-only in this lane): a CIS content decision; count from the live script (step in the result). Proposed follow-up: render "Private tour, from 1 traveller" when the text states a minimum |
| 22 | TripPlanner tour page "Group size" (`TourBody.tsx`), day add-on cards `minPax` (`DayAddons.tsx`) | Shows #21 and #5's minimum to travellers | **Reported** (read only): follow-up in TripPlanner |
| 23 | Root docs: contract `booking.b2b.v1` (`/add-ons` text, `AddonItem.min_pax`, `decline_code`), `supply.place_addons.v1` | Said a quote refuses below the minimum | **Changed**: 1.21 (behaviour only) |
| 24 | Root ADR 0024, guides (business owner EN + VI, price setup EN + VI), legal register | "On request for the group bands", "a group size the version has no row for cannot be quoted" | **Changed**: Note S308, any-party paragraph, register row 2026-12-08 |
| 25 | Root ADR 0005b Q8/Q9 | Group rules | None: retired by its Note 03/12 |

## Decisions

- **Smallest band, never an invented price.** A party below every band takes the supplier's smallest band: per person
  for a per-person rate, the whole unit for a group / vehicle / day rate, the room rate per room. Chosen over (a)
  charging the band's minimum party (pax_min x per person: a group surcharge in disguise, against the request) and
  (b) refusing (against the request). It reuses the full rate choice (board, pinned DMC, newest contract, USD net) by
  asking again for the band's first party, so one rule serves the quote, tariff, package, departure cost and staff case.
- **Only below the minimum.** A gap between bands or a party above the largest band is not this rule ("no rate" as
  before): a different question, not in the request.
- **Single supplement kept.** A traveller alone in a room pays the room the supplier states (the package's single
  supplement, a hand row's, or the room rate itself). It is a room cost, not a party-size rule. If the business owner
  wants solo travellers to pay twin share, that is a pricing decision (open question in ADR 0024 Note S308).
- **Staff note, not an agency field.** `price_note.party` (`app/b2b/party_note.py`): `{code below_supplier_min_party,
  min_party, basis[]}`, bases `rate_band`, `price_version`, `addon_offer`; the largest minimum wins. Not hashed, not in
  any agency answer (no supplier term crosses the B2B data filter). The agency's price is the price; a different DMC
  answer reaches it as a final quote (contract 1.18). Contract 1.21 is behaviour only: no new field, no enum value.
- **`minimum_not_met`** stays readable (contract enum, DB CHECK, history) and is refused for a new decline
  (`invalid_decline_code`): no migration needed.
- **No migration.** The assigned numbers bk-090 / crm-096 are unused.

## Changed

- Backend: `app/supply/rates.py` (shared `RATE_MATCH` / `RATE_CANDIDATES`, `LOWEST_BAND_SQL`, `_choose`,
  `_ask_arrays`, `min_party`), `app/b2b/party_note.py` (new), `components.py` (`LineCost.party`), `package_quote.py`,
  `hand_price.py` (`pick`, `line_cost`), `quotes.py` (`check_addon_rules` returns minima; notes applied after costs),
  `addon_rules.py` (`below_min`; `line_problem` no party check), `desk.py` (`NEW_DECLINE_CODES`, `party_note` on desk
  rows), `ops/supplier_bookings.py`, docs of `addons.py`, `addon_list.py`, `activity_import.py`.
- Frontend: B2B desk pill + messages EN/VI, decline pickers (desk, case Suppliers tab) use `NEW_DECLINE_CODES`,
  Add-ons page label EN/VI, `lib/api/b2bDesk.ts` type.
- Tests: `tests/unit/test_aa1355_one_traveller.py` (new), `tests/integration/test_aa1355_one_traveller.py` (new, 1-pax
  package quote end to end + tariff row), `test_aa1151_addons*.py` (below minimum now quoted and noted),
  `tests/unit/fakes.py` (answers `LOWEST_BAND_SQL` apart, "no smaller band" by default).
- `CONTEXT.md`: pricing policy section, desk decline codes, add-on quotes.

## Tradeoffs

- The provisional price of one traveller can be lower than the supplier's real solo cost (per person of a 2-traveller
  band). Accepted: every quote is provisional (ADR 0023); the supplier request asks the real price and the final quote
  passes it on with the same margin. The staff pill tells the desk to ask.
- One extra query only when an ask with a party found no rate (rare); no cost for a normal quote.
- `quotes.py` sits at 799 lines (ratchet 800): the policy paragraph of its docstring was shortened to make room.

## Should know

- Ship: Booking PR and Partner PR are independent (no contract field change); root PR carries contract 1.21, ADR 0024
  Note S308, guides and the register. No migration, no DB Migrate.
- Verified locally: ruff, format, code-health (python, files), targeted unit tests (34 files, all green), integration tests on a
  throwaway PostgreSQL 16 (`test_aa1355_one_traveller`, `test_aa1151_addons_api`, `test_aa1360_package_rates` and 17
  more pricing / tariff / desk files, 58 passed), frontend `tsc` (only the known missing `@axe-core/playwright` type
  in e2e), eslint on touched files, `npm run test:unit` (325 passed).
- Live proof needs a DMC package priced from 2 on Dev (the integration test builds one) or an add-on with `min_pax`
  2 (Dev has published offers; the live script counts them).
