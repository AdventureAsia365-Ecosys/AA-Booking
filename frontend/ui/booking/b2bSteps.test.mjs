// ui/booking/b2bSteps.test.mjs — AA-1319: the five progress steps of a sold B2B case.
// Run: node --test ui/booking/b2bSteps.test.mjs (`npm run test:unit` runs every ui/booking/*.test.mjs).
import assert from "node:assert/strict";
import { test } from "node:test";
import { b2bSteps, supplierCount } from "./b2bSteps.ts";

const supply = (state, booked = 3, toBook = 8, live = 8) => ({ state, items_booked: booked, items_to_book: toBook, live });
const states = (status, s) => b2bSteps("b2b", status, s).map((x) => x.state).join(" ");

test("the steps follow the status and the supply", () => {
  for (const status of ["confirmed", "supplier_confirming"]) {
    assert.equal(states(status, supply("confirming")), "done current future future future");
    assert.equal(states(status, supply("booked")), "done done current future future");
    assert.equal(states(status, supply("none")), "done done current future future");
  }
  assert.equal(states("pre_departure", supply("booked")), "done done current future future");
  assert.equal(states("on_trip", supply("booked")), "done done done current future");
  assert.equal(states("completed", supply("booked")), "done done done done done");
});

test("supply that reopened later is shown open, never done", () => {
  assert.equal(states("pre_departure", supply("confirming")), "done open current future future");
  assert.equal(states("on_trip", supply("confirming")), "done open done current future");
  assert.equal(states("on_trip", undefined), "done open done current future");
});

test("the supplier step counts booked of the items to book", () => {
  const count = (s) => b2bSteps("b2b", "confirmed", s)[1].count;
  assert.deepEqual(count(supply("confirming")), { booked: 3, total: 8 });
  assert.deepEqual(count(supply("confirming", 1, 2, 5)), { booked: 1, total: 5 });
  assert.equal(count(supply("none", 0, 0, 0)), undefined);
  assert.equal(count(null), undefined);
});

test("a done supplier step never counts less than its total", () => {
  // A hand-priced tour: its one DMC booking has no item behind it. Then a full case with one extra booking.
  for (const [s, total] of [[supply("booked", 0, 0, 1), 1], [supply("booked", 7, 7, 8), 8]]) {
    const step = b2bSteps("b2b", "confirmed", s)[1];
    assert.equal(step.state, "done");
    assert.deepEqual(step.count, { booked: total, total });
    assert.deepEqual(supplierCount(s), step.count);
  }
  assert.deepEqual(supplierCount(supply("confirming", 3, 2, 2)), { booked: 2, total: 2 });
});

test("B2C history and other statuses keep the shared Stepper", () => {
  assert.equal(b2bSteps("b2c", "confirmed", supply("booked")), null);
  for (const s of ["new_inquiry", "proposal_sent", "paid", "cancelled"]) assert.equal(b2bSteps("b2b", s, supply("booked")), null, s);
});
