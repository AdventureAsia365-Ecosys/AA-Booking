// lib/contractCommercialRules.test.mjs — AA-1355 (root ADR 0024, bk-087): the DMC commercial rules form of a supplier
// contract reads the stored rules, refuses what the API refuses (out of range hours, days, %), sends an empty field as
// null (the AA default) and shows resolved values. Run: npm run test:unit.
import assert from "node:assert/strict";
import { test } from "node:test";

import {
  EMPTY_RULES,
  agencyHoldAfterChange,
  rulesBody,
  rulesChanged,
  rulesForm,
  rulesProblem,
  valueText,
} from "./contractCommercialRules.ts";

const STORED = {
  request_answer_hours: 48,
  auto_accept_full_confirm: false,
  price_hold_hours: 72,
  surcharge_notice_days: null,
  surcharge_free_cancel_pct: "10.00",
};

test("the stored rules read into text fields, nothing stored reads empty", () => {
  assert.deepEqual(rulesForm(STORED), {
    request_answer_hours: "48",
    auto_accept_full_confirm: "no",
    price_hold_hours: "72",
    surcharge_notice_days: "",
    surcharge_free_cancel_pct: "10.00",
  });
  assert.equal(rulesForm(null).auto_accept_full_confirm, "");
  assert.equal(rulesForm({ ...STORED, auto_accept_full_confirm: true }).auto_accept_full_confirm, "yes");
  assert.equal(rulesChanged({ ...rulesForm(STORED), price_hold_hours: " 72 " }, rulesForm(STORED)), false);
  assert.equal(rulesChanged({ ...rulesForm(STORED), auto_accept_full_confirm: "" }, rulesForm(STORED)), true);
});

test("the checks answer like the API", () => {
  const ok = rulesForm(STORED);
  assert.equal(rulesProblem(ok), null);
  assert.equal(rulesProblem(rulesForm(null)), null);
  assert.equal(rulesProblem({ ...ok, request_answer_hours: "0" }), "Hours are whole numbers from 1 to 720.");
  assert.equal(rulesProblem({ ...ok, price_hold_hours: "721" }), "Hours are whole numbers from 1 to 720.");
  assert.equal(rulesProblem({ ...ok, price_hold_hours: "1.5" }), "Hours are whole numbers from 1 to 720.");
  assert.equal(rulesProblem({ ...ok, surcharge_notice_days: "0" }), null);
  assert.equal(rulesProblem({ ...ok, surcharge_notice_days: "366" }), "Notice days are whole numbers from 0 to 365.");
  assert.equal(rulesProblem({ ...ok, surcharge_free_cancel_pct: "0" }), "The surcharge % is above 0, at most 100, with at most 2 decimals.");
  assert.equal(rulesProblem({ ...ok, surcharge_free_cancel_pct: "5.555" }), "The surcharge % is above 0, at most 100, with at most 2 decimals.");
});

test("the PUT body sends every rule, an empty field as the AA default", () => {
  assert.deepEqual(rulesBody(rulesForm(STORED)), { ...STORED, surcharge_free_cancel_pct: "10.00" });
  assert.deepEqual(rulesBody(rulesForm(null)), EMPTY_RULES);
  assert.equal(rulesBody({ ...rulesForm(null), auto_accept_full_confirm: "yes" }).auto_accept_full_confirm, true);
});

test("a resolved value reads plainly", () => {
  assert.equal(valueText("auto_accept_full_confirm", true), "yes");
  assert.equal(valueText("surcharge_free_cancel_pct", "8.00"), "8");
  assert.equal(valueText("price_hold_hours", null), "");
  assert.equal(valueText("request_answer_hours", 24), "24");
});

test("the price-hold hint names the policy's agency hold after a price change, or no number at all", () => {
  const defaults = { b2b_hold_hours: 48, b2b_hold_after_price_change_hours: 72, surcharge_notice_days: 20, surcharge_free_cancel_pct: "8" };
  assert.equal(agencyHoldAfterChange({ agency_defaults: defaults }), "72"); // an administrator's 72 h, not a literal 48
  assert.equal(agencyHoldAfterChange({ agency_defaults: { ...defaults, b2b_hold_after_price_change_hours: null } }), "");
  assert.equal(agencyHoldAfterChange(undefined), "");
});
