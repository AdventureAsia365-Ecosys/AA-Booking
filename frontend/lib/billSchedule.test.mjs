// lib/billSchedule.test.mjs — AA-1362: the bill form's contract due date follows the API rule (schedule.due_for).
// Run: node --test lib/*.test.mjs (Node 22 strips the TypeScript types of billSchedule.ts itself).
import assert from "node:assert/strict";
import { test } from "node:test";
import { contractDue } from "./billSchedule.ts";

const rows = [
  { deposit_due: "2027-01-12", balance_due: "2027-02-17" },
  { deposit_due: "2027-01-09", balance_due: null },
];

test("a deposit bill takes the earliest deposit day", () => {
  assert.equal(contractDue(rows, "deposit"), "2027-01-09");
});

test("a balance bill takes a balance day only; a full bill falls back to the deposit day", () => {
  assert.equal(contractDue(rows, "balance"), "2027-02-17");
  assert.equal(contractDue([rows[1]], "balance"), null);
  assert.equal(contractDue(rows, "full"), "2027-01-09");
});

test("no schedule, no date", () => {
  assert.equal(contractDue([], "deposit"), null);
});
