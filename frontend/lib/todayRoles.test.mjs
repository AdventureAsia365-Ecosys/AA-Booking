// lib/todayRoles.test.mjs — AA-1434 (standard roles, tech lead S314: a role sees only the tiles and tabs it needs,
// administrators see all): the Booking Today page per role. Checks:
//   1. per built-in role, the queues and KPI tiles Today draws with the seeded tabs (backend app/role_tabs.py SEED,
//      bk-101), each opening a page that role can open (lib/rbac.ts canSeePage with its tabs);
//   2. the tabs only narrow: a tab taken away takes its queues and tiles off Today; an administrator keeps all of them;
//   3. the case writer's own cases are their own list, first, and are not repeated in the main list;
//   4. a large queue is one row with its count (55 suppliers waiting for activation: one row, never 55).
// Run: node --test lib/todayRoles.test.mjs (`npm run test:unit` runs every lib/*.test.mjs).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const { MY_WORK_TILES, tileSpec } = await import(new URL("./myWork.ts", import.meta.url).href);
const { canSeePage } = await import(new URL("./rbac.ts", import.meta.url).href);
const { kpiKeys } = await import(new URL("./todayKpis.ts", import.meta.url).href);
const { SUPPLIER_ANSWERS_PERMS } = await import(new URL("./supplierAnswers.ts", import.meta.url).href);
const { OWN_CASES_TILE, hasOwnCases, pickTiles, todayRows } = await import(new URL("./todayRows.ts", import.meta.url).href);

const MATRIX = JSON.parse(readFileSync(new URL("./rbac.permissions.fixture.json", import.meta.url), "utf8"));
const ROLE_TABS_SRC = readFileSync(new URL("../../backend/app/role_tabs.py", import.meta.url), "utf8");

/** The KPI tiles of the page (app/(staff)/today/_parts/TodayKpis.tsx ORDER), read from its source. */
function kpiOrder() {
  const src = readFileSync(new URL("../app/(staff)/today/_parts/TodayKpis.tsx", import.meta.url), "utf8");
  const block = src.match(/const ORDER[^=]*= \[([\s\S]*?)\n\];/);
  assert.ok(block, "ORDER not found in TodayKpis.tsx");
  return [...block[1].matchAll(/\{ key: "([a-z_]+)", perms: (\[[^\]]*\]|SUPPLIER_ANSWERS_PERMS), page: "([^"]+)" \}/g)]
    .map(([, key, perms, page]) => ({
      key, page, perms: perms === "SUPPLIER_ANSWERS_PERMS" ? SUPPLIER_ANSWERS_PERMS : JSON.parse(perms),
    }));
}
const KPI_ORDER = kpiOrder();

/** The seeded tabs of a role (null = not narrowed: admin and the roles the seed does not list). */
function seed(role) {
  const block = ROLE_TABS_SRC.match(new RegExp(`"${role}": \\(([\\s\\S]*?)\\),`));
  return block ? [...block[1].matchAll(/"([a-z0-9/-]+)"/g)].map((m) => m[1]) : null;
}

const AT = "2026-12-20T03:00:00Z";
const LABELS = { label: (spec) => spec.label, itemType: () => undefined, open: "Open" };

/** A summary with every queue the permissions hold (the API answers by capability), each with 7 waiting. */
function summaryFor(perms, counts = {}) {
  const tiles = MY_WORK_TILES.filter((t) => perms.includes(t.capability)).map((t) => ({
    key: t.key, capability: t.capability, group: t.group, filter: {}, available: true, count: counts[t.key] ?? 7,
    oldest_at: AT, band: "do", items: [],
  }));
  return { tiles, generated_at: AT, as_of: AT };
}

function drawn(perms, tabs, pick = {}) {
  const canOpen = (p) => canSeePage(perms, p, tabs);
  const s = pickTiles(summaryFor(perms), tileSpec, { canOpen, ...pick });
  return todayRows(s, tileSpec, (spec) => spec.path, Date.parse(AT), LABELS);
}

// Per built-in role with the seeded tabs: the queues Today draws and the KPI tiles.
const EXPECTED = {
  admin: {
    queues: MY_WORK_TILES.map((t) => t.key),
    kpis: ["profit", "in_progress", "proposals", "supplier_answers"],
  },
  sales: {
    queues: ["my_open_cases", "trip_checks_overdue", "trip_checks_unassigned", "b2b_on_request"],
    kpis: ["in_progress", "proposals"],
  },
  contracting: {
    queues: ["trip_checks_overdue", "trip_checks_unassigned", "supplier_bills_overdue", "supplier_bills_due_soon",
      "contracts_ending_soon", "price_versions_ending"],
    kpis: ["supplier_answers"],
  },
  content_creator: { queues: [], kpis: [] },
  finance: {
    queues: ["trip_checks_overdue", "supplier_bills_overdue", "supplier_bills_due_soon", "agency_invoices_overdue",
      "agency_payments_to_approve", "billing_changes_to_approve"],
    kpis: ["profit", "in_progress", "proposals", "supplier_answers"],
  },
};

test("1. per role: the queues and KPI tiles with the seeded tabs, each opening a page the role can open", () => {
  assert.deepEqual(Object.keys(EXPECTED).sort(), Object.keys(MATRIX.builtin).sort(), "every built-in role is listed");
  for (const [role, want] of Object.entries(EXPECTED)) {
    const perms = MATRIX.builtin[role];
    const tabs = role === "admin" ? null : seed(role);
    const rows = drawn(perms, tabs);
    assert.deepEqual(rows.map((r) => r.id), want.queues, `${role}: queues`);
    for (const r of rows) assert.ok(canSeePage(perms, r.href, tabs), `${role}: ${r.href} opens`);
    const kpis = kpiKeys(KPI_ORDER, perms, (p) => canSeePage(perms, p, tabs));
    assert.deepEqual(kpis, want.kpis, `${role}: KPI tiles`);
    for (const k of kpis) {
      const page = KPI_ORDER.find((o) => o.key === k).page;
      assert.ok(canSeePage(perms, page, tabs), `${role}: KPI ${k} opens ${page}`);
    }
  }
});

test("2. the tabs only narrow; an administrator keeps every queue and tile", () => {
  const perms = MATRIX.builtin.sales;
  const narrowed = seed("sales").filter((t) => t !== "b2b-desk" && t !== "cases");
  const ids = drawn(perms, narrowed).map((r) => r.id);
  assert.ok(!ids.includes("b2b_on_request") && !ids.includes(OWN_CASES_TILE), "the hidden tabs' queues are gone");
  assert.ok(ids.includes("trip_checks_overdue"));
  assert.deepEqual(kpiKeys(KPI_ORDER, perms, (p) => canSeePage(perms, p, narrowed)), []);
  // a tab the capabilities do not open does not widen anything
  const widened = [...seed("sales"), "billing", "finance"];
  assert.deepEqual(drawn(perms, widened).map((r) => r.id), EXPECTED.sales.queues);
  assert.equal(drawn(MATRIX.builtin.admin, null).length, MY_WORK_TILES.length);
  assert.equal(KPI_ORDER.length, 5, "every KPI tile of TodayKpis.tsx was read");
});

test("3. the case writer's own cases are their own list, first, and not repeated below", () => {
  const perms = MATRIX.builtin.sales;
  const tabs = seed("sales");
  const canOpen = (p) => canSeePage(perms, p, tabs);
  assert.equal(hasOwnCases(perms, tileSpec, canOpen), true);
  const OWN = new Set([OWN_CASES_TILE]);
  const own = drawn(perms, tabs, { only: OWN }).map((r) => r.id);
  const rest = drawn(perms, tabs, { exclude: OWN }).map((r) => r.id);
  assert.deepEqual(own, [OWN_CASES_TILE]);
  assert.ok(!rest.includes(OWN_CASES_TILE));
  assert.equal(own.length + rest.length, drawn(perms, tabs).length);
  // no case writing, or the Trip cases tab hidden: no own list
  assert.equal(hasOwnCases(MATRIX.builtin.contracting, tileSpec, () => true), false);
  assert.equal(hasOwnCases(perms, tileSpec, (p) => canSeePage(perms, p, tabs.filter((t) => t !== "cases"))), false);
});

test("4. 55 suppliers waiting for activation are one row with the count", () => {
  const perms = MATRIX.builtin.admin;
  const s = summaryFor(perms, { suppliers_to_activate: 55 });
  s.tiles.find((t) => t.key === "suppliers_to_activate").items = [1, 2, 3, 4, 5].map((i) => ({
    id: `s${i}`, label: `Supplier ${i}`, href: `/suppliers/s${i}`, since: AT, due_at: null,
  }));
  const rows = todayRows(s, tileSpec, (spec) => spec.path, Date.parse(AT), LABELS)
    .filter((r) => r.id.startsWith("suppliers_to_activate"));
  assert.equal(rows.length, 1);
  assert.equal(rows[0].kind, "queue");
  assert.equal(rows[0].count, 55);
});
