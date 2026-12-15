// lib/myWork.test.mjs — AA-1159: the My work tile table of the staff dashboard.
// Every tile opens a page the shell knows, its link carries the API's filter as the query string, and a role sees the
// band only when it holds a tile capability (shown by capability, never by person).
// Run: node --test lib/myWork.test.mjs (`npm run test:unit` runs every lib/*.test.mjs).
import assert from "node:assert/strict";
import { test } from "node:test";

const { MY_WORK_TILES, MY_WORK_CAPABILITIES, hasMyWork, tileHref, tileLabel, tileSpec } = await import(
  new URL("./myWork.ts", import.meta.url).href
);
const { pageRule } = await import(new URL("./rbac.ts", import.meta.url).href);

test("each tile has a unique key, a known group and a page the shell routes", () => {
  const keys = MY_WORK_TILES.map((t) => t.key);
  assert.equal(new Set(keys).size, keys.length);
  for (const t of MY_WORK_TILES) {
    assert.ok(["work", "approve"].includes(t.group), t.key);
    assert.ok(pageRule(t.path), `${t.key}: ${t.path} has no page rule`);
    assert.ok(t.label && t.aria && t.empty, t.key);
    assert.equal(tileSpec(t.key), t);
  }
  assert.equal(tileSpec("no_such_tile"), undefined);
});

test("the link is the page path plus the API's filter", () => {
  assert.equal(tileHref("/billing", { bill_status: "open", bill_due: "soon" }), "/billing?bill_status=open&bill_due=soon");
  assert.equal(tileHref("/b2b-desk", {}), "/b2b-desk");
  assert.equal(
    tileHref("/cases", { tab: "mine", status: "discovery,building" }),
    "/cases?tab=mine&status=discovery%2Cbuilding",
  );
  assert.equal(tileHref("/trip-checks", { due: "overdue", empty: "" }), "/trip-checks?due=overdue");
});

test("the band shows for a holder of any tile capability, never for a role with none", () => {
  assert.ok(MY_WORK_CAPABILITIES.includes("bill.approve"));
  assert.equal(hasMyWork(["catalog.read"]), false);
  assert.equal(hasMyWork([]), false);
  assert.equal(hasMyWork(["catalog.read", "ops.read"]), true);
  assert.equal(hasMyWork(["agency_payment.approve"]), true);
});

// AA-1190 — the price setup card. (The fold of empty queues moved to the kit NeedsYouNow with AA-1318.)
const { hasPriceSetup, PRICE_SETUP_STEPS, workbenchStepHref } = await import(new URL("./myWork.ts", import.meta.url).href);

test("the price setup card: makers who read prices, each step opens the workbench filtered on it", () => {
  assert.equal(hasPriceSetup(["price_version.write", "pricing.read"]), true);
  assert.equal(hasPriceSetup(["price_version.write"]), false);
  assert.equal(hasPriceSetup(["pricing.read"]), false);
  assert.equal(workbenchStepHref("load_rates"), "/pricing/workbench?next_step=load_rates");
  const steps = PRICE_SETUP_STEPS.map((s) => s.step);
  assert.equal(new Set(steps).size, steps.length);
  assert.ok(!steps.includes("done") && !steps.includes("not_served"));
  assert.ok(pageRule("/pricing/workbench"));
  // AA-1318: one vocabulary with the price setup page ("Sellable" is done; this step is the switch left to flip)
  assert.equal(PRICE_SETUP_STEPS.find((s) => s.step === "make_sellable").label, "Ready to make sellable");
  assert.ok(!PRICE_SETUP_STEPS.some((s) => s.label === "Ready to sell"));
});

test("AA-1405: Decided by rules is an audit.read watch row hidden at 0, labelled with its window start", () => {
  const spec = tileSpec("rule_decisions");
  assert.equal(spec.capability, "audit.read");
  assert.equal(spec.path, "/audit-log");
  assert.equal(spec.hideWhenEmpty, true);
  assert.equal(tileLabel(spec, { filter: { from: "2026-12-12" } }), "Decided by rules since 2026-12-12");
  assert.equal(tileLabel(spec, { filter: {} }), "Decided by rules");
  assert.equal(tileLabel(tileSpec("owner_self_approvals"), { filter: { from: "2026-12-01" } }), "Business-owner self-approvals");
  assert.equal(
    tileHref(spec.path, { auto_decided: "true", from: "2026-12-12", ops_days: "true" }),
    "/audit-log?auto_decided=true&from=2026-12-12&ops_days=true",
  );
});

test("AA-1416: the contract-mismatch cancellations are an audit.read watch row labelled with its window in days", () => {
  const spec = tileSpec("cancellations_contract_mismatch");
  assert.equal(spec.capability, "audit.read");
  assert.equal(spec.hideWhenEmpty, undefined); // a 0 folds into "nothing waiting", like the other watch rows
  assert.equal(tileLabel(spec, { days: 30 }), "Cancellations with a contract mismatch (last 30 days)");
  assert.equal(tileLabel(spec, { days: null }), "Cancellations with a contract mismatch");
  assert.equal(
    tileHref(spec.path, { action: "b2b_cancellation.contract_mismatch", from: "2026-11-12", ops_days: "true" }),
    "/audit-log?action=b2b_cancellation.contract_mismatch&from=2026-11-12&ops_days=true",
  );
});
