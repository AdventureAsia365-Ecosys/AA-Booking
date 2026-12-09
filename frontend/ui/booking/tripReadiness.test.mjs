// ui/booking/tripReadiness.test.mjs — AA-1323: the /trip-checks view a URL opens and the days to departure.
// Run: node --test ui/booking/tripReadiness.test.mjs (`npm run test:unit` runs every ui/booking/*.test.mjs).
import assert from "node:assert/strict";
import { test } from "node:test";
import { CHECK_LIST_KEYS, daysUntil, tripChecksView } from "./tripReadiness.ts";

const url = (q) => (key) => new URLSearchParams(q).get(key) ?? "";

test("the readiness board is the default view", () => {
  assert.equal(tripChecksView(url("")), "trips");
  assert.equal(tripChecksView(url("q=TC-1&state=ready")), "trips");
});

test("a link with a check-list filter keeps opening the check list (the Today overdue tiles)", () => {
  assert.equal(tripChecksView(url("due=overdue&owner=me")), "checks");
  assert.equal(tripChecksView(url("owner=none&due=overdue")), "checks");
  for (const key of CHECK_LIST_KEYS) assert.equal(tripChecksView(url(`${key}=x`)), "checks", key);
});

test("an explicit view wins", () => {
  assert.equal(tripChecksView(url("view=checks")), "checks");
  assert.equal(tripChecksView(url("view=trips&due=overdue")), "trips");
  assert.equal(tripChecksView(url("view=nonsense")), "trips");
});

test("daysUntil counts calendar days and crosses months", () => {
  assert.equal(daysUntil("2026-12-09", "2026-12-09"), 0);
  assert.equal(daysUntil("2027-01-02", "2026-12-30"), 3);
  assert.equal(daysUntil("2026-12-01", "2026-12-09"), -8);
  assert.equal(daysUntil(null, "2026-12-09"), null);
  assert.equal(daysUntil("not a day", "2026-12-09"), null);
});
