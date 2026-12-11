// ui/booking/supplierRequestPrefill.test.mjs — the confirm box of a supplier booking offers the supplier request's
// ref (requested bookings only), says whether staff kept it, and a booking without a net is flagged before the PO.
// Run: npm run test:unit.
import assert from "node:assert/strict";
import { test } from "node:test";
import { answeredBy, netFlag, prefillRef, refKept } from "./supplierRequestPrefill.ts";

const ANSWER = {
  code: "SR-000042",
  supplier_ref: " DMC-7781 ",
  answered_at: "2026-12-09T07:30:00Z",
  answered_by: { id: "u-7", name: "Desk Seven" },
  status: "confirmed",
  net_amount: "480.00",
  net_currency: "USD",
};

test("a requested booking offers the request's ref, any other status offers nothing", () => {
  assert.equal(prefillRef({ status: "requested", request_answer: ANSWER }), "DMC-7781");
  for (const status of ["pending", "confirmed", "declined", "cancelled"]) {
    assert.equal(prefillRef({ status, request_answer: ANSWER }), "");
  }
  assert.equal(prefillRef({ status: "requested", request_answer: null }), "");
  assert.equal(prefillRef({ status: "requested" }), "");
  assert.equal(prefillRef({ status: "requested", request_answer: { ...ANSWER, supplier_ref: null } }), "");
});

test("the ref counts as kept only when unchanged (spaces aside)", () => {
  const b = { status: "requested", request_answer: ANSWER };
  assert.equal(refKept("DMC-7781", b), true);
  assert.equal(refKept("  DMC-7781 ", b), true);
  assert.equal(refKept("DMC-7781-B", b), false);
  assert.equal(refKept("", b), false);
  assert.equal(refKept("DMC-7781", { status: "requested" }), false);
});

test("the net source names who recorded the answer", () => {
  assert.equal(answeredBy(ANSWER), "Desk Seven");
  assert.equal(answeredBy({ ...ANSWER, answered_by: { id: "u-7", name: null } }), "u-7");
  assert.equal(answeredBy({ ...ANSWER, answered_by: null }), null);
  assert.equal(answeredBy(null), null);
});

test("a live booking without a net is flagged before the PO, never once confirmed", () => {
  assert.equal(netFlag({ status: "pending", net_missing: true }), "Enter the net before the PO");
  assert.equal(netFlag({ status: "requested", net_missing: true }), "Enter the net before the supplier bill");
  assert.equal(netFlag({ status: "confirmed", net_missing: true }), null);
  assert.equal(netFlag({ status: "pending", net_missing: false }), null);
  assert.equal(netFlag({ status: "pending" }), null);
});
