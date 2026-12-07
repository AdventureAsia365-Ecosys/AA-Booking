# AA-1355 — DMC commercial rules per supplier contract (root ADR 0024, first policy-model slice; S306 lane l2-b2b-terms)

Code PR of the MIG-4 chain; the migration PR (bk-087) has its own note, `AA-1355-dmc-commercial-rules-migration.md`.
Source: root ADR 0024 (Accepted S305), the S305 counterparty-policy and approval-UX advisories, contract
`booking.b2b.v1` 1.19, the epic's S305 comment.

## Gap list: ADR 0024 decisions, built or not (06/12/2026, before this slice)

| ADR 0024 | What | State before | This slice |
|---|---|---|---|
| d7a | Final DMC price applies at once, same margin, agency told | built (final quote, bk-083) | - |
| d7b | No free cancel after a final quote | built (S305, `RETIRED` key, bk-083 columns unused) | - |
| d7e | Auto-accept when the DMC confirms every item | built **globally** (desk UX phase 1) | per DMC contract + AA default |
| d13 / DM-6.11 | Data filter both ways, voucher exception (3 fields) | built (`test_b2b_data_filter.py`) | - |
| d1 | Rule registry (owner, homes, range, approver, snapshot, schedule line) | none | built, DMC keys |
| d2 | Pricing > Policy = AA defaults, NULL inherits | none | DMC side |
| d3 | DMC rules: nullable columns on `supplier_contract_terms`, contract publish maker-checker | none | built (bk-087) |
| d4 | One resolver in Booking; lint against direct reads of contractable keys | none | pure merge + DMC loader + lint |
| d5 | A decision keeps its terms (basis on hold, quote, final quote, request, cancellation) | none | supplier request only (`terms_basis`) |
| d8 | Back-to-back warnings | none | DMC side, against agency AA defaults |
| d12 | DMC states its price hold; agency hold ends at the earlier | none | `price_hold_hours` stored + warning; the hold cap **built S307** (`app/terms/price_hold.py`, bk-093; counted from each DMC's answer; a lapsed hold is not passed on and blocks the confirm; extensions after a price change capped at the DMC lapse the final quote was kept on). **Open:** "a DMC that states no hold is asked again before the price is passed on" is flagged to staff only. A block could clear (publish `price_hold_hours` on the DMC contract, withdraw the request, ask again), but every Dev DMC states none today, so it would stop every final quote; tech lead to decide (options in `AA-1355-hold-kept-409.md`) |
| d3 / d6 | Agency rules on `billing_terms`, maker-checked change requests (`counterparty_terms_changes`), guard trigger | none | **not built** |
| d3 | Agency cancellation schedule (`cancellation_policies.partner_id`) | none | **not built** |
| d7c | Hold kept ≥ 48 h after a price change (`hold_kept_until`), capped by the DMC price hold | none | **built S307** (bk-093, `AA-1355-hold-kept-409.md`). **Open:** "set per agency": only the AA default is read (`source=default`) until the per-agency slice (d3/d6) |
| d7d | Confirm after a rise must present the new hash (409 `final_quote_changed`) | none | **built S307** (Booking + CRM, contract 1.20) |
| d7f | Surcharge clause per agency (notice ≥ 20 d, free cancel above X %) | global values, not enforced | DMC values stored; agency side and enforcement **not built** |
| d5 | Hold `terms_snapshot`, basis on quote / final quote / cancellation | none | final quote basis **built S307** (`b2b_final_quotes.terms_basis`, bk-093); the rest **not built** |
| d10 | `GET /terms` of `booking.b2b.v1` 1.19, `hold_kept_until` in payloads, CRM `AaTermsPanel` | contract drafted | `hold_kept_until` + the 409 **built S307** (contract 1.20, CRM shows both); `GET /terms` and `AaTermsPanel` **not built** |
| d11 | Agency Commercial Schedule + DMC schedule templates, renderer, hash | none | registry carries each DMC line text; templates **not built** |
| d13 | Voucher issued only once paid and close to departure (policy, default 7 days) | none | **not built** |
| - | Pricing > Policy "overridden by N contracts", explain page | none | **not built** |

## Decisions

- **First slice = the DMC side.** It is the only side whose maker-checker already exists (the contract's draft ->
  second-person publish -> fixed flow, bk-008 / bk-060), so it ships end to end (migration, resolver, API, staff UI,
  a behaviour that reads it) without the agency change-request table. The agency side (d3 / d6) is the next slice.
- **Five DMC keys**, per the ADR rule inventory: `request_answer_hours`, `auto_accept_full_confirm`,
  `price_hold_hours` (the name of decision 12; the ADR migration list said `confirmed_net_hold_hours`),
  `surcharge_notice_days`, `surcharge_free_cancel_pct`.
- **Resolution: contract > AA default > not stated** (`app/terms/resolve.merge`, pure; layers most specific first, a
  NULL layer value falls through). There is no supplier-level layer: since AA-1362 the contract terms are the only
  supplier terms, and the offer layer of `contract_terms.effective` covers only child % and cancellation tiers. The
  agency side will add agency x tour > tour > agency layers to the same merge.
- **Which contract answers for a supplier**: its newest published contract in force on the first service day asked
  (`newest_contract.NEWEST_CONTRACT_FIRST`, the order the price side uses). A supplier request does not record which
  rates priced it, so the contract in force on its first day is the honest choice; none in force = the AA defaults.
- **Snapshot on the supplier request** (`terms_basis`, d5): `{contract_id, rules: {key: {value, source, ref}}}`,
  written once when the request is made, fixed by the DB guard. Its due time uses the resolved answer hours. A reused
  live request (requote) keeps its basis. The auto-accept reads the basis (never today's contract): a line with any
  live (not cancelled) request sent under `false` stays for staff; a request without a basis (before bk-087) keeps the
  old behaviour.
- **Separate endpoint, not a wider `PUT .../terms`**: `PUT /booking/contracts/{id}/commercial-rules` upserts only the
  five rule columns. The existing terms PUT and the supplier pack import name their own six columns, so neither clears
  the other (an integration test checks both ways).
- **DMC ranges wider than the agency policy ranges** (notice 0-365 days, free cancel above 0 to 100 %; answer hours and
  price hold 1-720): they record what the DMC signed, and a DMC value outside the agency range is exactly what the
  back-to-back warning must show.
- **Warnings against the agency-side AA defaults** (`b2b_hold_hours`, `b2b_hold_after_price_change_hours`,
  `surcharge_notice_days`, `surcharge_free_cancel_pct`), because per-agency values do not exist yet. Direction of the
  surcharge warning: AA is exposed when the DMC's free-cancel threshold is **above** the agency's (a surcharge between
  the two lets the agency cancel free while AA still pays the DMC). The ADR's text reads "the agency surcharge
  free-cancel % is above the DMC's"; the code follows the exposure (see Should know).
- **Two AA defaults** (bk-087 seeds): `b2b_auto_accept_full_confirm` (true, section desk; `used_by` the registry) and
  `b2b_hold_after_price_change_hours` (48, section holds, `stored` + pending: only the warnings read it until the hold
  slice). `supplier_request_answer_hours` now says `used_by app.terms.registry`.
- **Lint guard (d4)**: `test_aa1355_dmc_rules.test_no_contractable_default_is_read_outside_app_terms` refuses a code
  string or a policy-module constant naming a contractable AA default key outside `app/terms` and `app/pricing`
  (docstrings excluded), with a planted-value self test. `supplier_requests.py` no longer names `ANSWER_HOURS`.
- **Staff UI** (kit components only): the contract drawer's "Commercial rules" fields (empty = the AA default, named
  in each hint; auto-accept as AA default / Yes / No), a "Commercial rules" row action on every contract (read only:
  value, source pill Contract / AA default / Not stated, warnings), and the same summary in the publish dialog.
  Warning texts are chosen in the UI by code (EN / VI); the API's `message` is for logs and other clients.

## Changed

- Backend: new `app/terms/{__init__,registry,resolve,dmc}.py`; `app/b2b/supplier_requests.py` (basis + resolved
  answer hours on a new request; `require_timings` asks the DMC defaults), `app/b2b/auto_accept.py`
  (`held_by_rules`), `app/routers/supply_model.py` (two routes, `RulesBody`),
  `app/pricing/policy_params_supplier_requests.py` (the two new parameters as specs, `used_by` of the answer hours),
  `policy_guides_terms.py` (EN / VI guides), `policy_guides.py`, `policy_hints.py` (VI pending text), `app/db.py`
  (readiness bk-087).
- Frontend: `ContractCommercialRules.tsx` (+ messages), `ContractDrawer.tsx`, `SupplierDetailView.tsx` (+ messages),
  `lib/contractCommercialRules.ts` (+ node test), `lib/api/suppliers.ts`, `ui/local/phrases/supply.ts`.
- Tests: unit `test_aa1355_dmc_rules.py` (registry, lint, merge, golden "nothing set = today", warnings, API module,
  request basis, auto-accept), `fakes.POLICY_SEED` (two keys), `test_aa1357_supplier_requests.py` (`used_by`);
  integration `test_aa1355_dmc_rules.py` (HTTP flow, contract in force, auto-accept SQL); node
  `lib/contractCommercialRules.test.mjs`.
- `docs/api/openapi.json` regenerated (fastapi 0.142.2, pydantic 2.13.5); `CONTEXT.md` (supply model, supplier request
  timings, auto-accept, layout).

## Tradeoffs

- Snapshot per supplier request rather than per hold (d5 asks for both): the request is the only DMC-side decision
  today; the hold snapshot comes with the agency slice, which owns the hold rules.
- The surcharge rules are stored and shown but not enforced, like the agency surcharge values (`SURCHARGES_PENDING`).
- `price_hold_hours` has no AA default by decision; a contract without it shows a warning. The pass-through cap
  ("the agency's hold ends at the earlier of 48 h and the DMC price hold") is part of the 48 h hold slice.

## Should know

- **ADR wording vs code (surcharge warning direction)**: ADR 0024 d8 lists "the agency surcharge free-cancel % is
  above the DMC's". AA is exposed in the opposite case (DMC threshold above the agency's); the code warns on that. A
  one-line ADR note (root) is a follow-up for the tech lead to confirm.
- Behaviour change at deploy: none for existing data. Every contract sets nothing, so every request resolves to the
  same defaults as before (golden test); new requests carry `terms_basis`.
- The two new parameters are specs in `policy_params_supplier_requests.py` (not `Param(...)` in `policy_params.py`,
  which is at the 800-line code-health limit). Like the other spec-module keys, the root catalogue scanner
  (`tools/catalogue/surface.py`, `Param("key"` in `policy_params.py` only) does not list them: a root follow-up.
- No new setting beyond the two seeded policy values; no new job kind, no new permission (`supply.read` /
  `supply.write`), no agency-visible field (the CRM half is a follow-up of the agency slice).
- No paid call, no personal data; fixtures use invented names.
- **Review fix (S306, settings lens)**: the price-hold hint in the contract drawer no longer says "48 h" of its own.
  `GET /booking/contracts/{id}/commercial-rules` answers `agency_defaults` (the four Pricing > Policy values the
  warnings compare with, `dmc.WARNING_KEYS`; null = none in force) and the hint reads "agencies keep a hold {0} h
  after a price change" from `b2b_hold_after_price_change_hours`, or names no number when that value is missing. An
  administrator who changes the policy sees the hint and the `price_hold_short` warning agree. The response model is
  `dict[str, Any]`, so `docs/api/openapi.json` does not change.
