// ui/booking/caseNextStep.test.mjs — AA-1319: every step and permission of the B2B case header, and the Generate reason.
// Run: node --test ui/booking/caseNextStep.test.mjs (`npm run test:unit` runs every ui/booking/*.test.mjs).
import assert from "node:assert/strict";
import { test } from "node:test";
import { caseNextStep, generateBlockedReason, nextStepReads } from "./caseNextStep.ts";

const ALL = ["ops.read", "ops.write", "b2b_desk.write", "trip_case.approve_close", "profit.read"];
const can = (list) => (p) => list.includes(p);
const without = (...gone) => can(ALL.filter((p) => !gone.includes(p)));
const item = (bookable, skip_reason = null) => ({ bookable, skip_reason });
const blocker = (kind) => ({ kind });

function input({ statuses = [], unbooked = [], blockers = [], open = false, missing = 0, ...rest } = {}) {
  return {
    channel: "b2b",
    status: "supplier_confirming",
    supply: { items: statuses.map((status) => ({ status })), unbooked_items: unbooked },
    readiness: { blockers: blockers.map(blocker), reconfirm: { open, missing: Array(missing).fill({}) } },
    close: null,
    can: can(ALL),
    ...rest,
  };
}
const short = (o) => {
  const s = caseNextStep(input(o));
  return s && [s.kind, s.count, s.target, s.allowed];
};

// Everything waits at once; each case below removes the first one.
const EVERYTHING = {
  unbooked: [item(true), item(true), item(false, "line_not_confirmed"), item(false, "booked")],
  statuses: ["pending", "pending", "pending", "requested", "confirmed", "cancelled"],
  blockers: ["desk_open", "booking_waiting", "part_not_booked"],
  open: true,
  missing: 2,
};

test("the first matching step wins, in order", () => {
  const o = { ...EVERYTHING };
  assert.deepEqual(short(o), ["create", 2, "suppliers", true]);
  o.unbooked = [item(false, "line_not_confirmed")];
  assert.deepEqual(short(o), ["request", 3, "suppliers", true]);
  o.statuses = ["requested", "requested", "confirmed"];
  assert.deepEqual(short(o), ["desk", 1, "desk", true]);
  o.unbooked = [];
  assert.deepEqual(short(o), ["desk", 1, "desk", true], "a desk_open blocker alone");
  o.blockers = ["booking_waiting", "part_not_booked"];
  assert.deepEqual(short(o), ["answers", 2, "suppliers", true]);
  o.statuses = ["confirmed"];
  assert.deepEqual(short(o), ["blockers", 2, "suppliers", true]);
  o.blockers = [];
  assert.deepEqual(short(o), ["reconfirm", 2, "suppliers", true]);
  o.open = false;
  assert.deepEqual(short(o), ["none", 0, null, false]);
});

test("a component whose line is not confirmed is a desk step without a blocker too", () => {
  assert.deepEqual(short({ unbooked: [item(false, "line_not_confirmed"), item(false, "line_not_confirmed")] }), ["desk", 1, "desk", true]);
});

test("every sold status has a step; other statuses and B2C have none", () => {
  for (const status of ["confirmed", "supplier_confirming", "pre_departure", "on_trip"]) {
    assert.equal(short({ status, statuses: ["pending"] })[0], "request", status);
  }
  for (const status of ["new_inquiry", "proposal_sent", "paid", "cancelled"]) assert.equal(short({ status, ...EVERYTHING }), null, status);
  assert.equal(short({ channel: "b2c", ...EVERYTHING }), null);
});

test("without the write permission the step stays, without a button", () => {
  const steps = [
    ["create", { unbooked: [item(true)] }, "ops.write"],
    ["request", { statuses: ["pending"] }, "ops.write"],
    ["desk", { blockers: ["desk_open"] }, "b2b_desk.write"],
    ["answers", { statuses: ["requested"] }, "ops.write"],
    ["blockers", { blockers: ["tour_no_parts"] }, "ops.write"],
    ["reconfirm", { open: true, missing: 1 }, "ops.write"],
  ];
  for (const [kind, o, permission] of steps) {
    for (const p of ["ops.write", "b2b_desk.write"]) {
      const s = caseNextStep(input({ ...o, can: without(p) }));
      assert.equal(s.kind, kind);
      assert.equal(s.allowed, p !== permission, `${kind} without ${p}`);
    }
  }
});

test("without ops.read nothing is read and nothing is shown", () => {
  for (const status of ["confirmed", "completed"]) {
    const o = { status, close: { closed: false }, can: without("ops.read"), ...EVERYTHING };
    assert.equal(nextStepReads(input(o)), null);
    assert.equal(short(o), null);
  }
});

test("loading or a failed read shows no step, never 'nothing waits'", () => {
  assert.equal(short({ supply: null }), null);
  assert.equal(short({ readiness: null }), null);
  assert.equal(short({ readiness: null, statuses: ["pending"] }), null);
  assert.equal(short({ status: "completed", close: null }), null);
});

test("a completed trip is closed by who may, once", () => {
  const o = { status: "completed", close: { closed: false } };
  assert.equal(nextStepReads(input(o)), "close");
  assert.deepEqual(short(o), ["close", 1, "suppliers", true]);
  assert.equal(short({ ...o, close: { closed: true } }), null);
  for (const p of ["trip_case.approve_close", "profit.read"]) {
    assert.equal(nextStepReads(input({ ...o, can: without(p) })), null, p);
    assert.equal(short({ ...o, can: without(p) }), null, p);
  }
});

test("why Generate cannot run", () => {
  assert.equal(generateBlockedReason(undefined), null);
  assert.equal(generateBlockedReason([item(true), item(false, "no_supplier")]), null);
  assert.equal(generateBlockedReason([]), "all_booked");
  assert.equal(generateBlockedReason([item(false, "booked"), item(false, "waived"), item(false, "b2b_line_closed")]), "all_booked");
  for (const r of ["no_supplier", "line_not_confirmed", "supplier_not_active", "item_not_active", "sold_before_split", "no_operating_dmc", null]) {
    assert.equal(generateBlockedReason([item(false, "booked"), item(false, r)]), "see_reasons", String(r));
  }
});
