// ui/booking/caseNotes.test.mjs — AA-1319: status notes without actor ids and hold ids; the reason and the fee stay.
// Run: node --test ui/booking/caseNotes.test.mjs (`npm run test:unit` runs every ui/booking/*.test.mjs).
import assert from "node:assert/strict";
import { test } from "node:test";
import { nameStaff, parseCaseNote, staffNames, statusMove } from "./caseNotes.ts";

const ID = "0a1b2c3d-1111-4222-8333-444455556666";

test("a confirm note holds only ids: nothing is left", () => {
  assert.equal(parseCaseNote(`B2B confirm by cog:${ID} of hold ${ID}`), null);
  assert.equal(parseCaseNote(`B2B confirm by system:bk_b2b of hold ${ID}`), null);
  assert.equal(parseCaseNote(null), null);
  assert.equal(parseCaseNote("  "), null);
});

test("a cancel note keeps the reason and the fee", () => {
  assert.deepEqual(parseCaseNote(`B2B cancel by cog:${ID} (agency_cancelled); fee 25% = 310.50 USD`), {
    cancelReason: "agency_cancelled",
    fee: { pct: "25", amount: "310.50", currency: "USD", passed: null },
    text: "",
  });
  assert.deepEqual(parseCaseNote(`B2B cancel by ${ID} (other); fee 420.00 USD (schedule 25% = 310.50, supplier fees passed on 109.50)`), {
    cancelReason: "other",
    fee: { pct: "25", amount: "420.00", currency: "USD", passed: { policy: "310.50", suppliers: "109.50" } },
    text: "",
  });
  assert.deepEqual(parseCaseNote("B2B cancel by a client (other)"), { cancelReason: "other", fee: null, text: "" });
  assert.deepEqual(parseCaseNote("B2B cancel by x (other); fee waived"), { cancelReason: "other", fee: null, text: "fee waived" });
});

test("what staff wrote stays as written, with names for staff ids", () => {
  assert.equal(parseCaseNote("The group asked for later dates").text, "The group asked for later dates");
  const names = staffNames([{ id: `cog:${ID.toUpperCase()}`, name: "Mai Example" }, { id: "cog:zz", name: null }]);
  assert.equal(nameStaff(`Moved by cog:${ID}, then staff:cog:zz.`, names, "a staff member"), "Moved by Mai Example, then a staff member.");
});

test("a status row gives its statuses and the note behind the arrow", () => {
  const row = (from, to, summary) => statusMove({ before: { status: from }, after: { status: to }, summary });
  assert.deepEqual(row(null, "confirmed", "opened -> confirmed: Agency booking"), { from: null, to: "confirmed", note: "Agency booking" });
  assert.deepEqual(row("confirmed", "supplier_confirming", "confirmed -> supplier_confirming"), { from: "confirmed", to: "supplier_confirming", note: "" });
  assert.equal(statusMove({ before: null, after: null, summary: "x" }), null);
});
