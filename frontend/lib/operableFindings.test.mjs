// lib/operableFindings.test.mjs — AA-1258 (S300 audit J-04): the can-operate check in the Price setup drawer shows
// nights without a hotel that follow each other as one line, not one line per night with its rule code.
// Run: node --test lib/operableFindings.test.mjs (`npm run test:unit` runs every lib/*.test.mjs).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { groupFindings, nightRanges } from "../app/(staff)/pricing/workbench/_parts/operableText.ts";

const read = (path) => readFileSync(new URL(`../${path}`, import.meta.url), "utf8");

const night = (n, extra = {}) => ({
  rule: "N1", level: "block", key: `N1:night:${n}`, detail: `night ${n} has no hotel`, overridable: true, covered: false, ...extra,
});
const other = (key, rule, level = "block") => ({ rule, level, key, detail: key, overridable: false, covered: false });

test("night numbers become ranges of consecutive nights, sorted and without duplicates", () => {
  assert.deepEqual(nightRanges([]), []);
  assert.deepEqual(nightRanges([4]), [[4, 4]]);
  assert.deepEqual(nightRanges([5, 1, 2, 3, 3]), [[1, 3], [5, 5]]);
  assert.deepEqual(nightRanges([1, 3, 5]), [[1, 1], [3, 3], [5, 5]]);
});

test("fourteen nights without a hotel are one line", () => {
  const lines = groupFindings(Array.from({ length: 14 }, (_, i) => night(i + 1)));
  assert.equal(lines.length, 1);
  assert.deepEqual(
    { kind: lines[0].kind, from: lines[0].from, to: lines[0].to, level: lines[0].level, covered: lines[0].covered },
    { kind: "nights", from: 1, to: 14, level: "block", covered: false },
  );
});

test("a gap splits the range; other findings keep their place and their own line", () => {
  const lines = groupFindings([
    other("N3:supplier:SUP-000045", "N3"),
    night(2),
    night(3),
    other("N4:day:5", "N4", "warn"),
    night(7),
  ]);
  assert.deepEqual(
    lines.map((l) => (l.kind === "nights" ? `nights ${l.from}-${l.to}` : l.finding.key)),
    ["N3:supplier:SUP-000045", "nights 2-3", "nights 7-7", "N4:day:5"],
  );
  assert.equal(new Set(lines.map((l) => l.key)).size, lines.length, "every line has its own React key");
});

test("a covered night never joins an open one", () => {
  const lines = groupFindings([night(1), night(2, { covered: true }), night(3)]);
  assert.deepEqual(
    lines.map((l) => [l.from, l.to, l.covered]),
    [[1, 1, false], [3, 3, false], [2, 2, true]],
  );
});

test("the drawer shows no rule codes and keeps the night boxes behind a toggle", () => {
  const src = read("app/(staff)/pricing/workbench/_parts/NoHotelNights.tsx");
  assert.doesNotMatch(src, /\(\{f\.rule\}\)|\{f\.rule\}/, "no rule code such as (N1) next to a finding");
  assert.match(src, /groupFindings\(data\.findings\)/);
  assert.match(src, /aria-expanded=\{shown\}/);
});
