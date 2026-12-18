// lib/roleTabs.test.mjs — AA-1432 (owner meeting 17/12/2026): each standard role sees only its tabs, admins see all.
// The tab list is one list in three places (lib/rbac.ts TAB_IDS, the sidebar ui/local/nav.tsx, backend
// app/role_tabs.py TABS); a hidden tab is refused when typed in; the tabs only narrow what the capabilities open.
// Run: node --test lib/roleTabs.test.mjs (`npm run test:unit` runs every lib/*.test.mjs).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const { TAB_IDS, STANDARD_ROLES, ROLE_LABEL, canSeePage, tabOf, tabShown } = await import(
  new URL("./rbac.ts", import.meta.url).href
);
const { setTab, sameTabs, shownCount } = await import(new URL("../ui/booking/roleTabs.ts", import.meta.url).href);
const MATRIX = JSON.parse(readFileSync(new URL("./rbac.permissions.fixture.json", import.meta.url), "utf8"));
const read = (rel) => readFileSync(new URL(rel, import.meta.url), "utf8");

function backendTabs(name) {
  const src = read("../../backend/app/role_tabs.py");
  const block = src.match(new RegExp(`${name}[^=]*= \\(([\\s\\S]*?)\\n\\)`));
  assert.ok(block, `${name} not found in app/role_tabs.py`);
  return [...block[1].matchAll(/"([a-z0-9/-]+)"/g)].map((m) => m[1]);
}

function backendSeed(role) {
  const src = read("../../backend/app/role_tabs.py");
  const block = src.match(new RegExp(`"${role}": \\(([\\s\\S]*?)\\),`));
  assert.ok(block, `SEED ${role} not found`);
  return [...block[1].matchAll(/"([a-z0-9/-]+)"/g)].map((m) => m[1]);
}

test("the tab list is the sidebar's entries and the backend's list (same order as the backend)", () => {
  const nav = read("../ui/local/nav.tsx");
  // Today is the landing page every signed-in person sees, not a tab (the source order differs from the sidebar's for
  // the shared entries declared above navGroups(), so compare the sets).
  const hrefs = [...nav.matchAll(/\{ href: "\/([a-z0-9/-]+)"/g)].map((m) => m[1]).filter((h) => h !== "today");
  assert.deepEqual([...hrefs].sort(), [...TAB_IDS].sort());
  assert.deepEqual(backendTabs("TABS: tuple\\[str, \\.\\.\\.\\]"), [...TAB_IDS]);
});

test("the standard roles are Admin, B2B desk and Product & operations", () => {
  assert.deepEqual([...STANDARD_ROLES], ["admin", "sales", "contracting"]);
  assert.equal(ROLE_LABEL.sales, "B2B desk");
  assert.equal(ROLE_LABEL.contracting, "Product & operations");
});

test("a path belongs to its longest tab; Today, Notifications, Settings and one's own profile are no tab", () => {
  assert.equal(tabOf("/cases/TC-000001"), "cases");
  assert.equal(tabOf("/pricing/agency-tiers/tariff"), "pricing/agency-tiers");
  assert.equal(tabOf("/b2b-desk/manifest/abc"), "b2b-desk");
  assert.equal(tabOf("/catalog/trip-plans/x/commercial"), "catalog/trip-plans");
  assert.equal(tabOf("/suppliers/new"), "suppliers");
  assert.equal(tabOf("/staff"), "staff");
  for (const p of ["/today", "/notifications", "/settings", "/staff/cog:abc", "/"]) assert.equal(tabOf(p), null, p);
});

test("null tabs narrow nothing; a list hides every tab it leaves out, links included", () => {
  const sales = MATRIX.builtin.sales;
  assert.equal(canSeePage(sales, "/cases", null), true);
  assert.equal(canSeePage(sales, "/cases", undefined), true);
  assert.equal(canSeePage(sales, "/cases", ["b2b-desk"]), false);
  assert.equal(canSeePage(sales, "/cases/TC-000001", ["b2b-desk"]), false);
  assert.equal(canSeePage(sales, "/b2b-desk", ["b2b-desk"]), true);
  assert.equal(canSeePage(sales, "/today", []), true);
  assert.equal(canSeePage(sales, "/settings", []), true);
  assert.equal(tabShown([], "/staff/cog:me"), true);
});

test("a ticked tab never opens a page the capabilities do not", () => {
  const sales = MATRIX.builtin.sales;
  assert.equal(canSeePage(sales, "/billing", [...TAB_IDS]), false); // the B2B desk holds no bill.read
  assert.equal(canSeePage(sales, "/staff", [...TAB_IDS]), false);
  assert.equal(canSeePage(MATRIX.builtin.contracting, "/billing", ["billing"]), true);
});

test("the seed: the B2B desk sees its desk and no supplier bills; every seeded tab opens for its role", () => {
  const sales = backendSeed("sales");
  const contracting = backendSeed("contracting");
  assert.ok(sales.includes("b2b-desk") && !sales.includes("billing"));
  assert.ok(contracting.includes("suppliers") && contracting.includes("billing"));
  for (const [role, tabs] of [["sales", sales], ["contracting", contracting]]) {
    for (const tab of tabs) assert.ok(canSeePage(MATRIX.builtin[role], `/${tab}`), `${role} ${tab}`);
    assert.deepEqual(tabs, TAB_IDS.filter((t) => tabs.includes(t)), `${role} seed in sidebar order`);
  }
});

test("admin opens every tab (its tabs are null)", () => {
  for (const tab of TAB_IDS) assert.ok(canSeePage(MATRIX.builtin.admin, `/${tab}`, null), tab);
});

test("the editor helpers keep sidebar order and count only the tabs that open", () => {
  assert.deepEqual(setTab(TAB_IDS, ["cases", "b2b-desk"], "agency-billing", true), ["agency-billing", "b2b-desk", "cases"]);
  assert.deepEqual(setTab(TAB_IDS, ["cases", "b2b-desk"], "cases", false), ["b2b-desk"]);
  assert.deepEqual(setTab(TAB_IDS, ["cases", "nope"], "cases", true), ["cases"]);
  assert.ok(sameTabs(["a", "b"], ["b", "a"]) && !sameTabs(["a"], ["a", "b"]));
  assert.equal(shownCount(["cases", "billing"], (t) => canSeePage(MATRIX.builtin.sales, `/${t}`)), 1);
});
