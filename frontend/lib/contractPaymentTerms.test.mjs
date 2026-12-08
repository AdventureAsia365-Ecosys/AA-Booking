// lib/contractPaymentTerms.test.mjs — AA-1361 (decision D4c): the payment terms form of a supplier contract reads the
// stored terms, refuses what the API refuses (a deposit without its due days, balance and credit together, out of
// range), and its PUT body keeps the cancellation tiers and child % it did not edit. Run: npm run test:unit.
import assert from "node:assert/strict";
import { test } from "node:test";

import { EMPTY_TERMS, payChanged, payForm, paymentParts, payProblem, termsBody } from "./contractPaymentTerms.ts";

const STORED = {
  cancellation_tiers: [{ min_days: 0, fee_pct: "100" }],
  deposit_pct: "30.00",
  deposit_due_days: 7,
  balance_due_days_before: 21,
  credit_days_after: null,
  child_pct: "50.00",
};

test("the stored terms read into text fields, nothing stored reads empty", () => {
  assert.deepEqual(payForm(STORED), { deposit_pct: "30.00", deposit_due_days: "7", balance_due_days_before: "21", credit_days_after: "" });
  assert.deepEqual(payForm(null), { deposit_pct: "", deposit_due_days: "", balance_due_days_before: "", credit_days_after: "" });
  assert.equal(payChanged({ ...payForm(STORED), deposit_due_days: " 7 " }, payForm(STORED)), false);
  assert.equal(payChanged({ ...payForm(STORED), deposit_due_days: "5" }, payForm(STORED)), true);
});

test("the checks answer like the API", () => {
  const ok = payForm(STORED);
  assert.equal(payProblem(ok), null);
  assert.equal(payProblem(payForm(null)), null);
  assert.equal(payProblem({ ...ok, deposit_due_days: "" }), "A deposit needs both its % and the days after confirmation it is due.");
  assert.equal(payProblem({ ...ok, deposit_pct: "0" }), "The deposit is a % above 0, at most 100.");
  assert.equal(payProblem({ ...ok, deposit_pct: "100.5" }), "The deposit is a % above 0, at most 100.");
  assert.equal(payProblem({ ...ok, deposit_due_days: "400" }), "Days are whole numbers from 0 to 365.");
  assert.equal(payProblem({ ...ok, credit_days_after: "1.5" }), "Days are whole numbers from 0 to 365.");
  assert.equal(payProblem({ ...ok, credit_days_after: "30" }), "Fill either the balance before the service or the credit after it, not both.");
});

test("the PUT body keeps the fields the form does not edit", () => {
  const body = termsBody(STORED, { deposit_pct: "40", deposit_due_days: "5", balance_due_days_before: "", credit_days_after: "30" });
  assert.deepEqual(body, { ...STORED, deposit_pct: "40", deposit_due_days: 5, balance_due_days_before: null, credit_days_after: 30 });
  assert.deepEqual(termsBody(null, payForm(null)), EMPTY_TERMS);
});

// AA-1355 (S307 finding): the Contracts tab shows the contract's structured terms, and the AA default for what it
// leaves empty, instead of "—" when the free-text payment terms are empty (a DMC added by Quick add).
const DEFAULT = { deposit_pct: "30", deposit_due_business_days: 3, balance_days_before_departure: 30 };
const NONE = { deposit_pct: null, deposit_due_days: null, balance_due_days_before: null, credit_days_after: null };

test("a contract's own payment values come first, the AA default fills what it leaves empty", () => {
  assert.deepEqual(paymentParts({ ...NONE, deposit_pct: "25.00", deposit_due_days: 0, balance_due_days_before: 14 }, DEFAULT), [
    { kind: "deposit", pct: "25", days: 0, source: "contract" },
    { kind: "balance", days: 14, source: "contract" },
  ]);
  assert.deepEqual(paymentParts(NONE, DEFAULT), [
    { kind: "deposit", pct: "30", days: 3, source: "aa_default" },
    { kind: "balance", days: 30, source: "aa_default" },
  ]);
  assert.deepEqual(paymentParts(undefined, DEFAULT).map((p) => p.source), ["aa_default", "aa_default"]);
});

test("credit after the service is the supplier's; the agency balance stays the AA default", () => {
  assert.deepEqual(paymentParts({ ...NONE, credit_days_after: 30 }, DEFAULT), [
    { kind: "deposit", pct: "30", days: 3, source: "aa_default" },
    { kind: "credit", days: 30, source: "contract" },
    { kind: "balance", days: 30, source: "aa_default" },
  ]);
  assert.deepEqual(paymentParts(NONE, null), []);
});
