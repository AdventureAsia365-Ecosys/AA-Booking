// lib/seasonTimeline.test.mjs — AA-1320: a range sits on its own days of the year bar, and no calendar that waits for a
// person leaves the open list. Run: npm run test:unit (TZ=America/Los_Angeles: a local Date would shift the days).
import assert from "node:assert/strict";
import { test } from "node:test";
import { barOf, groupRows, joinSpans, monthStarts, splitCalendars, yearOf } from "./seasonTimeline.ts";

const near = (actual, expected) => assert.ok(Math.abs(actual - expected) < 1e-9, `${actual} is not ${expected}`);
const bar = (year, from, to, left, width) => {
  const b = barOf(year, { from, to });
  near(b.left, (left / (year % 4 ? 365 : 366)) * 100);
  near(b.width, (width / (year % 4 ? 365 : 366)) * 100);
};
const row = (more = {}) => ({
  name: "Invented bay", owner_kind: "destination", country_iso2: "VN", country_name: "Vietnam", segments: [], festive: [], ...more,
});

test("a range sits on its days: 1 Jan, 31 Dec, one day, the whole year, a leap year", () => {
  bar(2027, "2027-01-01", "2027-01-01", 0, 1);
  bar(2027, "2027-12-31", "2027-12-31", 364, 1);
  bar(2027, "2027-01-01", "2027-12-31", 0, 365);
  bar(2028, "2028-01-01", "2028-12-31", 0, 366);
  bar(2027, "2027-03-01", "2027-03-31", 59, 31);
  bar(2028, "2028-03-01", "2028-03-31", 60, 31);
  bar(2028, "2028-02-29", "2028-02-29", 59, 1);
});

test("days outside the year are cut", () => {
  bar(2027, "2026-12-20", "2027-01-05", 0, 5);
  bar(2027, "2027-12-30", "2028-01-02", 363, 2);
});

test("twelve months, March one day later in a leap year", () => {
  const [plain, leap] = [monthStarts(2027), monthStarts(2028)];
  assert.deepEqual(plain.map((m) => m.month), [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]);
  near(plain[0].left, 0);
  near(plain[2].left, (59 / 365) * 100);
  near(leap[2].left, (60 / 366) * 100);
});

test("stop-sale ranges that touch or overlap become one; the answer of the API is not changed", () => {
  const spans = [
    { from: "2027-05-10", to: "2027-05-12" }, { from: "2027-02-28", to: "2027-02-28" },
    { from: "2027-03-01", to: "2027-03-09" }, { from: "2027-03-02", to: "2027-03-03" },
  ];
  const before = structuredClone(spans);
  assert.deepEqual(joinSpans(spans), [{ from: "2027-02-28", to: "2027-03-09" }, { from: "2027-05-10", to: "2027-05-12" }]);
  assert.deepEqual(spans, before);
  assert.deepEqual(joinSpans([]), []);
});

test("a year in words: the ranges that are not low, the events behind a festive one, and the rest", () => {
  const low = { from: "2027-01-01", to: "2027-12-31", season: "low" };
  assert.deepEqual(yearOf(row({ segments: [low] })), { ranges: [], low: "all" });
  assert.deepEqual(yearOf(row({ segments: [{ ...low, season: "high" }] })).low, "none");
  const year = yearOf(row({
    segments: [
      { from: "2027-01-01", to: "2027-02-05", season: "low" },
      { from: "2027-02-06", to: "2027-02-20", season: "festive" },
      { from: "2027-02-21", to: "2027-03-01", season: "peak" },
      { from: "2027-03-02", to: "2027-12-31", season: "low" },
    ],
    festive: [
      { from: "2027-02-06", to: "2027-02-12", country: "VN", code: "lantern", name: "Lantern days" },
      { from: "2027-02-13", to: "2027-02-20", country: "VN", code: "boat", name: "Boat days" },
      { from: "2027-06-01", to: "2027-06-02", country: "VN", code: "other", name: "Other days" },
    ],
  }));
  assert.equal(year.low, "some");
  assert.deepEqual(year.ranges.map((r) => [r.season, r.events]), [["festive", ["Lantern days", "Boat days"]], ["peak", []]]);
});

test("countries by name, then supplier contracts, then not known; a country without a code stays under its name", () => {
  const groups = groupRows([
    row({ name: "Z lake" }),
    row({ name: "A contract", owner_kind: "supplier_contract", country_iso2: null, country_name: null }),
    row({ name: "Nowhere", country_iso2: null, country_name: null }),
    row({ name: "Atoll", country_iso2: null, country_name: "Invented isles" }),
    row({ name: "B lake", country_iso2: null }),
    row({ name: "Code only", country_iso2: "KH", country_name: null }),
  ]);
  assert.deepEqual(groups.map((g) => [g.kind, g.country, g.rows.map((r) => r.name)]), [
    ["country", "Invented isles", ["Atoll"]],
    ["country", "KH", ["Code only"]],
    ["country", "Vietnam", ["B lake", "Z lake"]],
    ["contract", "", ["A contract"]],
    ["unknown", "", ["Nowhere"]],
  ]);
  assert.deepEqual(groupRows([]), []);
});

test("a calendar that only waits stays in the open list; the empty ones follow, most tours first", () => {
  const cal = (id, more = {}) => ({ id, ranges: 0, waiting: 0, default_season: "low", pending_default_season: null, plans: 0, ...more });
  const { used, empty } = splitCalendars([
    cal("few", { plans: 2 }), cal("range", { ranges: 1 }), cal("waits", { waiting: 1 }), cal("many", { plans: 9 }),
    cal("asked", { pending_default_season: "high" }), cal("high", { default_season: "high" }),
  ]);
  assert.deepEqual(used.map((c) => c.id), ["range", "waits", "asked", "high"]);
  assert.deepEqual(empty.map((c) => c.id), ["many", "few"]);
});
