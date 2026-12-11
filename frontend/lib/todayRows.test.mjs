// lib/todayRows.test.mjs — AA-1318: the My work v2 summary as the rows of the kit NeedsYouNow on the Today page.
// Run: node --test lib/todayRows.test.mjs (`npm run test:unit` runs every lib/*.test.mjs; TZ=America/Los_Angeles).
import assert from "node:assert/strict";
import { test } from "node:test";

const { kitBand, itemBand, showsItems, tileRows, todayRows, countsTakenAt, dueMs } = await import(
  new URL("./todayRows.ts", import.meta.url).href
);

const NOW = new Date(2026, 11, 8, 10, 0).getTime(); // 10:00 local on 8 Dec
const LABELS = { label: (s) => s.label, itemType: (s) => s.itemType, open: "Open" };
const spec = (key, extra = {}) => ({ key, capability: "x", group: "work", path: "/x", label: `L ${key}`, aria: "", empty: "", ...extra });
const tile = (key, extra = {}) => ({
  key, capability: "x", group: "work", filter: {}, available: true, count: 2, oldest_at: null, earliest_due: null, days: null,
  band: "do", ...extra,
});
const item = (id, due) => ({ id, label: `TC-${id}`, reason: "why", href: `/cases/TC-${id}`, since: "2026-12-01T00:00:00Z", due_at: due });

test("the API bands map to the kit bands; decide and do wait", () => {
  assert.equal(kitBand("late"), "late");
  assert.equal(kitBand("due_today"), "due_today");
  assert.equal(kitBand("watch"), "watch");
  assert.equal(kitBand("decide"), "waiting");
  assert.equal(kitBand("do"), "waiting");
  assert.equal(kitBand(undefined), "waiting");
});

test("an item is late past its due, due today before the day ends, else its queue's band", () => {
  assert.equal(itemBand({ due_at: "2026-12-08T02:00:00.000Z" }, "waiting", NOW + 24 * 3600e3), "late");
  assert.equal(itemBand({ due_at: new Date(2026, 11, 8, 17, 0).toISOString() }, "waiting", NOW), "due_today");
  assert.equal(itemBand({ due_at: "2026-12-08" }, "waiting", NOW), "due_today"); // a day is due at its end
  assert.equal(itemBand({ due_at: "2026-12-07" }, "waiting", NOW), "late");
  assert.equal(itemBand({ due_at: "2026-12-20" }, "late", NOW), "waiting"); // this line is on time
  assert.equal(itemBand({ due_at: null }, "waiting", NOW), "waiting");
  assert.equal(itemBand({ due_at: "2026-12-07" }, "watch", NOW), "watch");
  assert.equal(dueMs("nonsense"), null);
});

test("a queue whose named items are all here is drawn as those items", () => {
  const t = tile("b2b_on_request", { count: 2, band: "late", items: [item("1", "2026-12-07"), item("2", "2026-12-20")] });
  assert.equal(showsItems(t), true);
  const rows = tileRows(spec("b2b_on_request", { itemType: "On-request line" }), t, "/b2b-desk", NOW, LABELS);
  assert.deepEqual(rows.map((r) => [r.kind, r.id, r.band, r.type, r.title, r.action.href]), [
    ["item", "b2b_on_request:1", "late", "On-request line", "TC-1", "/cases/TC-1"],
    ["item", "b2b_on_request:2", "waiting", "On-request line", "TC-2", "/cases/TC-2"],
  ]);
});

test("a larger queue is one row with its count, earliest due and filtered link", () => {
  const t = tile("supplier_bills_overdue", { count: 9, band: "late", due_at: "2026-12-01", items: [item("1", "2026-12-01")] });
  assert.equal(showsItems(t), false);
  const [row] = tileRows(spec("supplier_bills_overdue"), t, "/billing?bill_due=overdue", NOW, LABELS);
  assert.deepEqual(
    { kind: row.kind, id: row.id, band: row.band, count: row.count, dueAt: row.dueAt, href: row.href, label: row.label },
    { kind: "queue", id: "supplier_bills_overdue", band: "late", count: 9, dueAt: "2026-12-01", href: "/billing?bill_due=overdue", label: "L supplier_bills_overdue" },
  );
});

test("an unreadable tile is not available (never 0); a watch tile never counts toward the total", () => {
  const [gone] = tileRows(spec("a"), tile("a", { available: false, count: null }), "/a", NOW, LABELS);
  assert.equal(gone.available, false);
  assert.equal(gone.count, null);
  const [watched] = tileRows(spec("w"), tile("w", { band: "watch", counts_toward_total: false, count: 3 }), "/w", NOW, LABELS);
  assert.equal(watched.band, "watch");
  assert.equal(watched.countsTowardTotal, false);
  // an older API without the v2 fields: a waiting queue with the tile's earliest due
  const [old] = tileRows(spec("o"), { ...tile("o"), band: undefined, earliest_due: "2026-12-10" }, "/o", NOW, LABELS);
  assert.equal(old.band, "waiting");
  assert.equal(old.dueAt, "2026-12-10");
});

test("todayRows keeps the API's order and drops unknown keys; the clock is the summary's", () => {
  const rows = todayRows(
    { tiles: [tile("known"), tile("unknown")] },
    (k) => (k === "known" ? spec("known") : undefined),
    (s) => s.path,
    NOW,
    LABELS,
  );
  assert.deepEqual(rows.map((r) => r.id), ["known"]);
  assert.equal(countsTakenAt({ as_of: "2026-12-08T01:00:00Z", generated_at: "x" }, 0), Date.parse("2026-12-08T01:00:00Z"));
  assert.equal(countsTakenAt({ generated_at: "2026-12-08T02:00:00Z" }, 0), Date.parse("2026-12-08T02:00:00Z"));
  assert.equal(countsTakenAt(undefined, 42), 42);
});

test("the old Dashboard address lands on Today, and Today opens for every signed-in staff member", async () => {
  const { readFileSync } = await import("node:fs");
  const proxy = readFileSync(new URL("../proxy.ts", import.meta.url), "utf8");
  assert.ok(proxy.includes('export const LANDING_PATH = "/today";'));
  const gate = proxy.slice(proxy.indexOf("function gate("));
  // the redirect comes first (signed in or not), so it carries the proxy's nonce CSP
  assert.ok(gate.indexOf('pathname === "/"') < gate.indexOf("request.cookies.get"));
  const { canSeePage } = await import(new URL("./rbac.ts", import.meta.url).href);
  assert.equal(canSeePage([], "/today"), true);
});

test("S309 UAT: a bill in two queues shows twice, each row naming its own queue's step", async () => {
  const { MY_WORK_TILES } = await import(new URL("./myWork.ts", import.meta.url).href);
  const specOf = (key) => MY_WORK_TILES.find((s) => s.key === key);
  const bill = { id: "bill:BIL-INVENTED-1", label: "BIL-INVENTED-1", reason: "Invented Lagoon Supplies", href: "/billing?bill=BIL-INVENTED-1", since: "2026-11-25T00:00:00Z", due_at: "2026-12-07" };
  const summary = {
    tiles: [
      tile("supplier_bills_overdue", { count: 1, band: "late", items: [bill] }),
      tile("supplier_bills_to_pay", { count: 1, band: "decide", items: [bill] }),
    ],
  };
  const rows = todayRows(summary, specOf, () => "/billing", NOW, LABELS);
  assert.equal(rows.length, 2); // the API counts both queues; the page never drops a counted row
  const [overdue, toPay] = rows;
  assert.equal(overdue.type, "Overdue supplier bill");
  assert.equal(toPay.type, "Supplier bill to pay");
  assert.notEqual(overdue.id, toPay.id);
});

test("S309 UAT: the supplier bill queues each name their own item type", async () => {
  const { MY_WORK_TILES } = await import(new URL("./myWork.ts", import.meta.url).href);
  const bills = MY_WORK_TILES.filter((s) => s.key.startsWith("supplier_bills_"));
  assert.equal(bills.length, 4);
  assert.equal(new Set(bills.map((s) => s.itemType)).size, bills.length);
  assert.ok(bills.every((s) => s.itemType && s.itemType !== "Supplier bill"));
});

test("AA-1405: a hideWhenEmpty watch row is left out at 0, shown when it has decisions, not available stays", () => {
  const rules = spec("rule_decisions", { hideWhenEmpty: true });
  assert.deepEqual(tileRows(rules, tile("rule_decisions", { count: 0, band: "watch" }), "/audit-log", NOW, LABELS), []);
  const [two] = tileRows(rules, tile("rule_decisions", { count: 2, band: "watch", counts_toward_total: false }), "/audit-log", NOW, LABELS);
  assert.deepEqual([two.kind, two.band, two.count, two.countsTowardTotal], ["queue", "watch", 2, false]);
  const [gone] = tileRows(rules, tile("rule_decisions", { available: false, count: null, band: "watch" }), "/audit-log", NOW, LABELS);
  assert.deepEqual([gone.kind, gone.available, gone.count], ["queue", false, null]);
  // a tile without the flag still folds its 0 into the "nothing waiting" line (owner self-approvals)
  const [folded] = tileRows(spec("owner_self_approvals"), tile("owner_self_approvals", { count: 0, band: "watch" }), "/audit-log", NOW, LABELS);
  assert.deepEqual([folded.kind, folded.count], ["queue", 0]);
});

test("AA-1405: the queue label is built with the tile (a label that names its window)", () => {
  const withTile = { ...LABELS, label: (s, t) => `${s.label} ${t.filter.from}` };
  const [row] = tileRows(spec("rule_decisions"), tile("rule_decisions", { filter: { from: "2026-12-06" }, count: 9 }), "/x", NOW, withTile);
  assert.equal(row.label, "L rule_decisions 2026-12-06");
});
