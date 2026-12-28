// lib/agencyInvoices.test.mjs — AA-1321: naming a staff member, the bulk issue plan and its one-at-a-time run.
// Run: npm run test:unit.
import assert from "node:assert/strict";
import { test } from "node:test";

import { issueInOrder, issuePlan, staffLabel } from "./agencyInvoices.ts";

const err = (status, message) => Object.assign(new Error(message), { status });
const draft = (id, over = {}) => ({ id, status: "draft", invoice_kind: "saas", currency: "USD", total: "10.00", ...over });

/** An `issue` that answers from `answers` (an Error is thrown) and records what was sent, one at a time. */
function fakeIssue(answers) {
  const sent = [];
  let open = 0;
  const issue = async (row) => {
    open += 1;
    assert.equal(open, 1, "one request at a time");
    sent.push(row.id);
    await new Promise((r) => setImmediate(r));
    open -= 1;
    const a = answers[row.id];
    if (a instanceof Error) throw a;
    return { number: a };
  };
  return { sent, issue };
}

test("staffLabel: the name, never a raw sign-in subject", () => {
  assert.equal(staffLabel("cog:invented-sub", " Invented Clerk "), "Invented Clerk");
  assert.equal(staffLabel("cog:invented-sub", null), "A staff member");
  assert.equal(staffLabel("cog:invented-sub", "  "), "A staff member");
  assert.equal(staffLabel("u-002", undefined), "u-002");
  assert.equal(staffLabel(null, null), "—");
});

test("issuePlan: keeps the order, leaves out closed currencies, counts per series and sums per currency", () => {
  const rows = [
    draft("a", { total: "0.10" }),
    draft("b", { invoice_kind: "settlement", total: "0.20" }),
    draft("c", { currency: "VND", invoice_kind: "settlement", total: "1284500000" }),
    draft("d", { status: "issued" }),
    draft("e", { total: "-0.05" }),
  ];
  const plan = issuePlan(rows, (c) => c === "USD");
  assert.deepEqual(plan.issue.map((r) => r.id), ["a", "b", "e"]);
  assert.deepEqual(plan.leftOut.map((r) => r.id), ["c"]);
  assert.deepEqual(plan.bySeries, [{ series: "AAS", count: 2 }, { series: "AAT", count: 1 }]);
  assert.deepEqual(plan.byCurrency, [{ currency: "USD", total: "0.25" }]);
});

test("issueInOrder: in order, one at a time; a 409, 422 or 404 on one draft does not stop the others", async () => {
  const { sent, issue } = fakeIssue({ a: "AAS-1", b: err(409, "no lines"), c: err(422, "currency"), d: err(404, "gone"), e: "AAS-2" });
  const steps = [];
  const out = await issueInOrder(["a", "b", "c", "d", "e"].map((id) => draft(id)), issue, (n) => steps.push(n));
  assert.deepEqual(sent, ["a", "b", "c", "d", "e"]);
  assert.deepEqual(out.map((o) => [o.row.id, o.result, o.number ?? o.reason]), [
    ["a", "issued", "AAS-1"], ["b", "refused", "no lines"], ["c", "refused", "currency"], ["d", "refused", "gone"], ["e", "issued", "AAS-2"],
  ]);
  assert.deepEqual(steps, [1, 2, 3, 4, 5]);
});

for (const [name, error, result] of [
  ["401", err(401, "signed out"), "refused"],
  ["403", err(403, "not allowed"), "refused"],
  ["502", err(502, "no answer"), "unknown"],
  ["network", new TypeError("fetch failed"), "unknown"],
]) {
  test(`issueInOrder: ${name} stops the run; the rest is reported as not tried`, async () => {
    const { sent, issue } = fakeIssue({ a: "AAS-1", b: error, c: "AAS-2", d: "AAS-3" });
    const out = await issueInOrder(["a", "b", "c", "d"].map((id) => draft(id)), issue);
    assert.deepEqual(sent, ["a", "b"]);
    assert.deepEqual(out.map((o) => o.result), ["issued", result, "not_tried", "not_tried"]);
    assert.deepEqual(out.map((o) => o.row.id), ["a", "b", "c", "d"]);
  });
}
