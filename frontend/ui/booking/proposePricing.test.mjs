// ui/booking/proposePricing.test.mjs — AA-1241 (S300 UI audit P2-08, decision D4): the one maker-checker style of
// Pricing. 1) the pure rules of ui/booking/proposePricing.ts (preview of a proposed rule, pending rows as band items);
// 2) a guard on the pages: every Pricing proposal goes through the ProposeFormDrawer — no "Save as pending" submit, no
// "Submit for approval now" checkbox, and a plain FormDrawer only where the write changes no price.
// Run: node --test ui/booking/proposePricing.test.mjs (`npm run test:unit` runs every ui/booking/*.test.mjs).
import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { pendingItems, rulePreview, ruleInForce, typedPct } from "./proposePricing.ts";

const pct = (f) => `${Number((Number(f) * 100).toFixed(2))}%`;

test("typedPct: a number gets its % sign, anything else stays as typed", () => {
  assert.equal(typedPct("18"), "18%");
  assert.equal(typedPct(" 2.5 "), "2.5%");
  assert.equal(typedPct(""), "");
  assert.equal(typedPct("1o"), "1o");
});

test("ruleInForce picks the channel's in_force row only", () => {
  const rows = [
    { id: "a", channel: "b2b", status: "superseded" },
    { id: "b", channel: "b2b", status: "in_force" },
    { id: "c", channel: "fixed_departure", status: "in_force" },
    { id: "d", channel: "b2b", status: "pending" },
  ];
  assert.equal(ruleInForce(rows, "b2b")?.id, "b");
  assert.equal(ruleInForce(rows, "b2c_tailor_made"), undefined);
});

test("rulePreview: the rule in force as percentages before, the form after; no rule in force = a first rule", () => {
  const form = { target: "18", floor: "12", peak: "3", card: "3", valid_from: "2027-01-01" };
  const inForce = { target_margin: "0.1600", floor_margin: "0.1000", peak_uplift_pts: "0.0300", card_fee_pct: "0.0300", valid_from: "2026-01-01" };
  const { before, after } = rulePreview(inForce, form, pct);
  assert.deepEqual(before, { target_margin: "16%", floor_margin: "10%", peak_uplift_pts: "3%", card_fee_pct: "3%", valid_from: "2026-01-01" });
  assert.deepEqual(after, { target_margin: "18%", floor_margin: "12%", peak_uplift_pts: "3%", card_fee_pct: "3%", valid_from: "2027-01-01" });
  assert.equal(rulePreview(undefined, form, pct).before, null);
});

test("pendingItems: pending rows only, who / when / mine / may decide, and a passed day said in the title", () => {
  const base = { created_at: "2026-11-02T08:00:00Z", can_approve: false, can_reject: false, can_withdraw: false, day_passed: false };
  const rows = [
    { ...base, id: "1", status: "pending", created_by: { id: "u1", name: "Ilse Varga" }, can_approve: true, can_reject: true },
    { ...base, id: "2", status: "in_force", created_by: null },
    { ...base, id: "3", status: "pending", created_by: { id: "u2", name: null }, can_withdraw: true },
    { ...base, id: "4", status: "pending", created_by: null, can_reject: true, day_passed: true },
  ];
  const items = pendingItems(rows, (r) => `row ${r.id}`, "its day has passed");
  assert.deepEqual(items.map((i) => i.id), ["1", "3", "4"]);
  assert.deepEqual(items[0], { id: "1", title: "row 1", by: "Ilse Varga", at: "2026-11-02T08:00:00Z", mine: false, canApprove: true });
  assert.equal(items[1].by, "u2");
  assert.equal(items[1].mine, true);
  assert.equal(items[2].title, "row 4 (its day has passed)");
  assert.equal(items[2].canApprove, true);
});

// ── guard: one maker-checker style on every Pricing page ───────────────────────────────────────────────────────────
const PRICING = fileURLToPath(new URL("../../app/(staff)/pricing", import.meta.url));
// A plain FormDrawer is right only where the write is not a pricing proposal to a second person.
const PLAIN_FORM_OK = new Set([
  "agency-tiers/_parts/AgencyDrawers.tsx", // "New tier": a tier with no approved discount gives 0 %
  "seasons/_parts/SeasonsView.tsx", // "New calendar": an empty calendar changes no price (direct, audited write)
  // Price setup: supplier cost drafts (published by a second person under Suppliers, the contract maker-checker) and
  // the administrator's sale exception (a read-out drawer with a Close button).
  "workbench/_parts/PackagePriceDrawer.tsx",
  "workbench/_parts/PackageGridDrawer.tsx",
  "workbench/_parts/SellExceptionDrawer.tsx",
]);

function files(dir, rel = "") {
  return readdirSync(dir).flatMap((name) => {
    const full = join(dir, name);
    const r = rel ? `${rel}/${name}` : name;
    return statSync(full).isDirectory() ? files(full, r) : /\.tsx?$/.test(name) ? [[r, full]] : [];
  });
}

test("every Pricing proposal uses the ProposeFormDrawer (no 'Save as pending', no 'submit now' checkbox)", () => {
  const offenders = [];
  for (const [rel, full] of files(PRICING)) {
    const src = readFileSync(full, "utf8");
    if (/Save as pending|Submit for approval now|saveAsPending/.test(src)) offenders.push(`${rel}: an old pending label`);
    if (/<FormDrawer\b/.test(src) && !PLAIN_FORM_OK.has(rel)) offenders.push(`${rel}: a plain FormDrawer`);
  }
  assert.deepEqual(offenders, []);
});

test("the allowed plain forms still exist (the list does not rot)", () => {
  const all = new Set(files(PRICING).map(([rel]) => rel));
  for (const rel of PLAIN_FORM_OK) assert.ok(all.has(rel), rel);
});
