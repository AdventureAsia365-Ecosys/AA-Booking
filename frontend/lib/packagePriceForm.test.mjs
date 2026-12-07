// lib/packagePriceForm.test.mjs — AA-1381: the one-tour DMC package price drawer's pure logic: the first state from the
// GET answer, the POST body (one net per band in force, the currency only for a new draft) and the 422 problems by cell.
// Run: node --test lib/packagePriceForm.test.mjs (`npm run test:unit` runs every lib/*.test.mjs).
import assert from "node:assert/strict";
import { test } from "node:test";

const { bandField, initialState, splitProblems, toBody } = await import(new URL("./packagePriceForm.ts", import.meta.url).href);

const bands = [
  { pax_min: 1, pax_max: 1, field: "net:1-1", column: "Net 1 traveller" },
  { pax_min: 5, pax_max: 7, field: "net:5-7", column: "Net 5-7 travellers" },
  { pax_min: 11, pax_max: null, field: "net:11-", column: "Net 11+ travellers" },
];

const form = (over = {}) => ({
  supplier: { id: "s", code: "SUP-900001", company_name: "Invented DMC", status: "active" },
  tour: { tour_key: "inv-tour", title: "Invented tour", package_status: null },
  bands,
  currencies: ["USD", "THB"],
  default_currency: "THB",
  draft: null,
  new_draft: { title: "Package prices 2027", valid_from: "2027-01-01" },
  source: null,
  source_contract: null,
  values: null,
  ...over,
});

test("band fields match the backend's names", () => {
  assert.equal(bandField(5, 7), "net:5-7");
  assert.equal(bandField(11, null), "net:11-");
});

test("an empty form takes the default currency; a draft's currency wins", () => {
  assert.equal(initialState(form()).currency, "THB");
  const draft = { id: "d", title: "Package prices 2027", valid_from: "2027-01-01", valid_to: null, currency: "USD", status: "draft" };
  assert.equal(initialState(form({ draft })).currency, "USD");
});

test("the prefill puts each net on its band cell", () => {
  const values = {
    nets: [{ pax_min: 5, pax_max: 7, net: "650.00" }, { pax_min: 11, pax_max: null, net: "550.00" }],
    single_supplement: "250.00",
    child_net: null,
    child_age_min: 2,
    child_age_max: null,
    valid_from: null,
    valid_to: "2027-04-30",
    notes: null,
    periods: 2,
  };
  const s = initialState(form({ values }));
  assert.deepEqual(s.nets, { "net:5-7": "650.00", "net:11-": "550.00" });
  assert.equal(s.single_supplement, "250.00");
  assert.equal(s.child_age_min, "2");
  assert.equal(s.valid_to, "2027-04-30");
});

test("the body sends every band in force and the currency only for a new draft", () => {
  const s = { ...initialState(form()), nets: { "net:1-1": " 1500 ", "net:5-7": "" }, child_net: "400" };
  const body = toBody("inv-tour", s, bands, false);
  assert.deepEqual(body.nets, [
    { pax_min: 1, pax_max: 1, net: "1500" },
    { pax_min: 5, pax_max: 7, net: null },
    { pax_min: 11, pax_max: null, net: null },
  ]);
  assert.equal(body.currency, "THB");
  assert.equal(body.child_net, "400");
  assert.equal(body.valid_from, null);
  assert.equal(toBody("inv-tour", s, bands, true).currency, null);
});

test("problems split by cell and for the whole form", () => {
  const out = splitProblems([
    { sheet: "Package grid", row: 2, column: "Net 5-7 travellers", code: "invalid_value", message: "a number is expected", field: "net:5-7" },
    { sheet: "Package grid", row: 2, column: "Net 5-7 travellers", code: "x", message: "second", field: "net:5-7" },
    { sheet: "Contract", row: null, column: null, code: "y", message: "whole form", field: null },
  ]);
  assert.deepEqual(out.byField, { "net:5-7": ["a number is expected", "second"] });
  assert.deepEqual(out.general, ["whole form"]);
});
