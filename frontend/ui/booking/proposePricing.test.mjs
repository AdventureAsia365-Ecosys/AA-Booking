// ui/booking/proposePricing.test.mjs — AA-1241 (S300 UI audit P2-08, decision D4): the one maker-checker style of
// Pricing. 1) the pure rules of ui/booking/proposePricing.ts (preview of a proposed rule, pending rows as band items
// with the API's approve / reject / self-approval flags kept apart, the one-live-move rule of the undoable tier move);
// 2) a guard on the pages: every Pricing proposal goes through the ProposeFormDrawer — no "Save as pending" submit, no
// "Submit for approval now" checkbox, a plain FormDrawer only where the write changes no price, no inline confirm
// ("Ask to change") on any Pricing page, no decision button of its own on a row or an editor (S310), and every page that
// calls an approve / decide / reject / withdraw / discard route shows its pending rows in the kit PendingBand.
// Run: node --test ui/booking/proposePricing.test.mjs (`npm run test:unit` runs every ui/booking/*.test.mjs).
import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { REASON_MAX, approvableItems, changeItems, moveTickets, pendingItems, rulePreview, ruleInForce, typedPct } from "./proposePricing.ts";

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

test("pendingItems: pending rows only, who / when / mine, approve and reject apart, a passed day said in the title", () => {
  const base = { created_at: "2026-11-02T08:00:00Z", can_approve: false, can_reject: false, can_withdraw: false, day_passed: false };
  const rows = [
    { ...base, id: "1", status: "pending", created_by: { id: "u1", name: "Ilse Varga" }, can_approve: true, can_reject: true },
    { ...base, id: "2", status: "in_force", created_by: null },
    { ...base, id: "3", status: "pending", created_by: { id: "u2", name: null }, can_withdraw: true },
    { ...base, id: "4", status: "pending", created_by: null, can_reject: true, day_passed: true },
  ];
  const items = pendingItems(rows, (r) => `row ${r.id}`, "its day has passed");
  assert.deepEqual(items.map((i) => i.id), ["1", "3", "4"]);
  assert.deepEqual(items[0], {
    id: "1", title: "row 1", by: "Ilse Varga", at: "2026-11-02T08:00:00Z", mine: false, canApprove: true, canReject: true,
  });
  assert.equal(items[1].by, "u2");
  assert.equal(items[1].mine, true);
  assert.equal(items[2].title, "row 4 (its day has passed)");
  // a day-passed row: the API refuses Approve (409 effective_date_passed) but takes Reject, so the band offers Reject only
  assert.equal(items[2].canApprove, false);
  assert.equal(items[2].canReject, true);
});

test("REASON_MAX is the API's reason limit (backend MAX_REASON, the bk-058 CHECK)", () => {
  const policy = readFileSync(fileURLToPath(new URL("../../../backend/app/pricing/policy.py", import.meta.url)), "utf8");
  assert.equal(Number(policy.match(/^MAX_REASON = (\d+)/m)?.[1]), REASON_MAX);
});

test("approvableItems: approve-only rows; the business owner's own row is a self-approval, anyone else's own row waits", () => {
  const base = { status: "pending", created_at: "2026-11-02T08:00:00Z", can_approve: false, note: null };
  const rows = [
    { ...base, id: "a", created_by: { id: "u1", name: "Ilse Varga" }, can_approve: true },
    { ...base, id: "b", created_by: { id: "me", name: "Tomas Reyes" }, can_approve: true, self_approval: true, note: "Contract" },
    { ...base, id: "c", created_by: { id: "me", name: "Tomas Reyes" } },
    { ...base, id: "d", status: "in_force", created_by: null },
  ];
  const items = approvableItems(rows, (r) => `card ${r.id}`, "me");
  assert.deepEqual(items.map((i) => i.id), ["a", "b", "c"]);
  assert.deepEqual(
    items.map((i) => [i.mine, i.canApprove, i.canReject, i.selfApprove]),
    [[false, true, false, false], [true, true, false, true], [true, false, false, false]],
  );
  assert.equal(items[1].reason, "Contract");
});

test("changeItems: pending and removal requests, flags from the page's changeActions, the maker's reason", () => {
  const p = (id, name) => ({ id, name });
  const rows = [
    { id: "r1", state: "pending", created_by: p("u1", "Ilse Varga"), end_requested_by: null, note: "Lantern week", end_reason: null },
    { id: "r2", state: "pending", created_by: p("me", "Tomas Reyes"), end_requested_by: null, reason: "Owner pick", end_reason: null },
    { id: "r3", state: "ending", created_by: p("u1", "Ilse Varga"), end_requested_by: p("u2", "Mara Lind"), end_reason: "Closed" },
    { id: "r4", state: "approved", created_by: p("u1", "Ilse Varga"), end_requested_by: null, end_reason: null },
  ];
  const acts = { r1: ["approve", "reject"], r2: ["approve", "withdraw"], r3: ["end_approve", "end_reject"], r4: ["end"] };
  const items = changeItems(rows, (r) => `range ${r.id}`, (r) => acts[r.id], (x) => `Remove: ${x}`, "me");
  assert.deepEqual(items.map((i) => i.id), ["r1", "r2", "r3"]);
  assert.deepEqual(items[0], {
    id: "r1", title: "range r1", by: "Ilse Varga", at: null, mine: false, canApprove: true, canReject: true, selfApprove: false,
    reason: "Lantern week",
  });
  // the business owner's own proposal: Approve (self) and Withdraw, never Reject
  assert.deepEqual([items[1].mine, items[1].canApprove, items[1].canReject, items[1].selfApprove], [true, true, false, true]);
  assert.equal(items[1].reason, "Owner pick");
  // a removal request: titled as such, asked by its requester with its reason
  assert.equal(items[2].title, "Remove: range r3");
  assert.equal(items[2].by, "Mara Lind");
  assert.equal(items[2].reason, "Closed");
});

test("moveTickets: only an agency's latest choice is written; going back to the stored tier cancels the pending move", () => {
  const t = moveTickets();
  // A -> B, then back to A before the toast closes: B's commit must not write
  const b = t.begin("p1");
  t.cancel("p1");
  assert.equal(t.live("p1", b), false);
  // A -> B -> C: only C is live; B's later commit and undo do nothing
  const b2 = t.begin("p1");
  const c = t.begin("p1");
  assert.equal(t.live("p1", b2), false);
  assert.equal(t.settle("p1", b2), false);
  assert.equal(t.live("p1", c), true);
  assert.equal(t.settle("p1", c), true);
  assert.equal(t.live("p1", c), false);
  // agencies are independent
  const x = t.begin("p1");
  const y = t.begin("p2");
  assert.equal(t.live("p1", x) && t.live("p2", y), true);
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

// AA-1241 (S310): no Pricing page draws its own confirm any more. The last two, Price setup > price list versions (its
// Decisions block and the draft's Withdraw) and Policy parameters (another maker's draft discarded), now decide in a
// band: a pending version in the kit PendingBand on top of its diff, a draft in a draft band (PendingBand rows).
// The routes that approve, decide, reject, withdraw or discard a pricing proposal or draft (lib/api clients).
const DECIDE_CALL = /\.(approve[A-Za-z]*|decide[A-Z][A-Za-z]*|reject[A-Za-z]*|withdraw[A-Za-z]*|discard[A-Za-z]*)\(/;
const BAND = /<(PendingBand|PolicyPendingBand|ChangePendingBand|AgencyPendingBand|ParamPendingBand|ParamDraftBand)\b/;

// AA-1400 (S312): the one batch decision. The review sheet approves several server-checked clean price versions in one
// action (each still its own approval and audit row) behind one kit confirm; the kit PendingBand decides one row at a
// time and has no batch mode yet. Every other decision on that sheet opens the version, where its PendingBand decides.
const BATCH_DECISION_OK = new Set(["workbench/_parts/ReviewSheet.tsx"]);

test("no inline 'Ask to change' confirm on a Pricing page, and every page that decides a proposal uses the PendingBand", () => {
  const offenders = [];
  for (const [rel, full] of files(PRICING)) {
    if (BATCH_DECISION_OK.has(rel)) continue;
    const src = readFileSync(full, "utf8");
    if (/<ConfirmDialog\b/.test(src)) offenders.push(`${rel}: an inline ConfirmDialog`);
    if (DECIDE_CALL.test(src) && !BAND.test(src)) offenders.push(`${rel}: decides a proposal outside a PendingBand`);
  }
  assert.deepEqual(offenders, []);
});

// A button labelled with a decision ("Approve", "Reject", "Withdraw", "Discard") outside a band: a table row or an
// editor deciding on its own. The band draws these buttons itself (kit core), so a Pricing page never does.
const DECISION_BUTTON = /<Button\b[^\n]*(?:\n[^\n]*)?\{t\("(approve|reject|withdraw|discard)"\)\}/;

test("no table row or editor on a Pricing page draws its own Approve / Reject / Withdraw / Discard button", () => {
  const offenders = [];
  for (const [rel, full] of files(PRICING)) {
    const m = readFileSync(full, "utf8").match(DECISION_BUTTON);
    if (m) offenders.push(`${rel}: a "${m[1]}" button`);
  }
  assert.deepEqual(offenders, []);
});

test("the decision-button guard catches the shapes it replaced", () => {
  // The old policy draft row (one line) and the old price version Decisions block (label on the next line).
  assert.match(`<Button size="sm" variant="ghost" onClick={() => onStep("withdraw", p, open)}>{t("withdraw")}</Button>`, DECISION_BUTTON);
  assert.match(`<Button variant="primary" onClick={() => setOpen("approve")}>\n          {t("approve")}\n</Button>`, DECISION_BUTTON);
  // A drawer opener named after its drawer is not a decision button.
  assert.doesNotMatch(`<Button size="sm" variant="secondary" onClick={() => setOpen(true)}>\n  {t("withdrawPublished")}`, DECISION_BUTTON);
});

test("the allowed plain forms still exist (the list does not rot)", () => {
  const all = new Set(files(PRICING).map(([rel]) => rel));
  for (const rel of PLAIN_FORM_OK) assert.ok(all.has(rel), rel);
  for (const rel of BATCH_DECISION_OK) assert.ok(all.has(rel), rel);
});
