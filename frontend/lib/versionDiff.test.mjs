// lib/versionDiff.test.mjs — AA-1189 (S299 live check): the Versions drawer crashed on a version bk-054 migrated from
// the price history (its frozen diff is {"rows": [], "migrated": true}, no `removed`). safeDiff / safeImpact give every
// field a value. Run: npm run test:unit.
import assert from "node:assert/strict";
import { test } from "node:test";

import { safeDiff, safeImpact } from "./versionDiff.ts";

test("a migrated diff has empty lists and says it is migrated", () => {
  const diff = safeDiff({ rows: [], migrated: true });
  assert.deepEqual(diff, {
    migrated: true,
    rows: [],
    removed: [],
    summary: null,
    highlightPct: null,
    componentBasis: undefined,
  });
  assert.equal(safeImpact({ migrated: true }), null);
});

test("a full diff passes through; a draft has none", () => {
  const row = { position: 1, new_amount: "500.00" };
  const full = safeDiff({
    rows: [row],
    removed: [{ channel: "b2b" }],
    summary: { up: 1, down: 0, added: 0, removed: 1 },
    highlight_pct: "10",
    component_basis: false,
  });
  assert.equal(full.migrated, false);
  assert.deepEqual(full.rows, [row]);
  assert.equal(full.removed.length, 1);
  assert.deepEqual(full.summary, { up: 1, down: 0, added: 0, removed: 1 });
  assert.equal(full.highlightPct, "10");
  assert.equal(full.componentBasis, false);
  assert.equal(safeDiff(null), null);
  assert.equal(safeDiff(undefined), null);
});

test("missing or partial fields never throw", () => {
  const partial = safeDiff({ rows: null, summary: { up: 1 } });
  assert.deepEqual([partial.rows, partial.removed, partial.summary], [[], [], null]);
  assert.deepEqual(safeImpact({ open_quotes: 2, departures: 1, b2b_rows_changed: 3 }), { quotes: 2, departures: 1, b2b: 3 });
  assert.equal(safeImpact({ open_quotes: 2 }), null);
  assert.equal(safeImpact(null), null);
});
