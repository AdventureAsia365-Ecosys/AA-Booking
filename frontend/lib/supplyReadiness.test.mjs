// lib/supplyReadiness.test.mjs — AA-1324 / AA-1325 / AA-1326: the supplier 360 readiness strip and the Sellable column
// of hotels, services and add-ons. Run: npm run test:unit.
import assert from "node:assert/strict";
import { test } from "node:test";

import { offerSellable, recordSellable, supplierReadiness, worstState } from "./supplyReadiness.ts";

const COUNTS = { total: 2, drafts: 0, in_force: 1 };
const FACTS = { rates_in_force: 12, covered_until: "2027-03-31", covered_open: false, bookings_to_send: 0, bank: { approved: true, pending: false } };
const codes = (items) => items.map((i) => `${i.key}:${i.state}:${i.code}`);

test("a supplier ready to sell: four green items in reading order", () => {
  const items = supplierReadiness({ contract_counts: COUNTS, readiness: FACTS }, []);
  assert.deepEqual(codes(items), ["contract:ok:covered_until", "rates:ok:rates_in_force", "bank:ok:bank_approved", "bookings:ok:nothing_to_send"]);
  assert.equal(items[0].date, "2027-03-31");
  assert.equal(items[1].n, 12);
  assert.equal(worstState(items), "ok");
});

test("the contract warns only when its last cover ends inside the policy window (the expiring list)", () => {
  const ready = { contract_counts: COUNTS, readiness: FACTS };
  assert.equal(supplierReadiness(ready, ["2027-03-31"])[0].code, "ends_soon");
  assert.equal(supplierReadiness(ready, ["2027-01-15"])[0].code, "covered_until"); // another contract ends, cover goes on
  assert.equal(supplierReadiness(ready, undefined)[0].code, "covered_until"); // the list is loading: no guess
  const open = { contract_counts: COUNTS, readiness: { ...FACTS, covered_until: null, covered_open: true } };
  assert.equal(supplierReadiness(open, ["2027-03-31"])[0].code, "open_ended");
});

test("no contract, a draft waiting, no rate, nothing approved at the bank, bookings to send", () => {
  const none = supplierReadiness({ contract_counts: { total: 0, drafts: 0, in_force: 0 }, readiness: { ...FACTS, rates_in_force: 0, covered_until: null, bank: { approved: false, pending: false }, bookings_to_send: 3 } }, []);
  assert.deepEqual(codes(none), ["contract:missing:no_contract", "rates:missing:no_rate", "bank:missing:no_bank", "bookings:warn:to_send"]);
  assert.equal(none[3].n, 3);
  assert.equal(worstState(none), "missing");
  const draft = supplierReadiness({ contract_counts: { total: 1, drafts: 1, in_force: 0 }, readiness: FACTS }, []);
  assert.equal(draft[0].code, "draft_waits");
  assert.equal(worstState([draft[0]]), "warn");
});

test("bank: a pending account warns, a hidden bank (AA-1393) leaves the item out", () => {
  const bank = (b) => supplierReadiness({ contract_counts: COUNTS, readiness: { ...FACTS, bank: b } }, []).find((i) => i.key === "bank");
  assert.equal(bank({ approved: false, pending: true }).code, "bank_waits");
  assert.equal(bank({ approved: true, pending: true }).code, "bank_change_waits");
  assert.equal(bank(null), undefined);
});

test("an older API without the readiness block shows the contract item only", () => {
  assert.deepEqual(codes(supplierReadiness({ contract_counts: COUNTS }, [])), ["contract:ok:in_force"]);
});

test("sellable hotel or service: active, a live supplier (services), a room type (hotels), a rate in force", () => {
  assert.deepEqual(recordSellable({ status: "active", supplier_status: "active", rates_in_force: 2 }), { sellable: true, reasons: [] });
  assert.deepEqual(recordSellable({ status: "inactive", supplier_status: "inactive", rates_in_force: 0 }).reasons, ["inactive", "supplier_inactive", "no_rate"]);
  assert.deepEqual(recordSellable({ status: "active", rates_in_force: 0, room_type_count: 0 }).reasons, ["no_room_type", "no_rate"]);
  // a hotel ignores the first-listing supplier's status (several DMCs sell it)
  assert.equal(recordSellable({ status: "active", rates_in_force: 4, room_type_count: 2 }).sellable, true);
});

test("sellable add-on: published with nothing missing", () => {
  assert.deepEqual(offerSellable({ status: "published", missing: [] }), { sellable: true, reasons: [] });
  assert.deepEqual(offerSellable({ status: "draft", missing: ["no_price"] }).reasons, ["draft", "no_price"]);
  assert.deepEqual(offerSellable({ status: "published", missing: ["no_place"] }).reasons, ["no_place"]);
});
