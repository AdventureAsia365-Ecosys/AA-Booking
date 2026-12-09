// ui/booking/departureBoard.test.mjs — AA-1073 rest: the departure board calendar weeks, month moves and labels.
// Run: node --test ui/booking/departureBoard.test.mjs (`npm run test:unit` runs every ui/booking/*.test.mjs).
import assert from "node:assert/strict";
import { test } from "node:test";
import { adjustmentLabel, gridMove, monthDays, monthRange, monthWeeks, occupancy, shiftMonth, timelineRows } from "./departureBoard.ts";

test("monthWeeks starts on Monday and pads both ends", () => {
  const weeks = monthWeeks("2026-11"); // 1 Nov 2026 is a Sunday
  assert.equal(weeks.length, 6);
  assert.deepEqual(weeks[0], [null, null, null, null, null, null, "2026-11-01"]);
  assert.deepEqual(weeks[5], ["2026-11-30", null, null, null, null, null, null]);
  assert.ok(weeks.every((w) => w.length === 7));
  const feb = monthWeeks("2027-02"); // 1 Feb 2027 is a Monday, 28 days
  assert.equal(feb.length, 4);
  assert.equal(feb[0][0], "2027-02-01");
  assert.equal(feb[3][6], "2027-02-28");
});

test("shiftMonth and monthRange cross years and month lengths", () => {
  assert.equal(shiftMonth("2026-12", 1), "2027-01");
  assert.equal(shiftMonth("2027-01", -1), "2026-12");
  assert.deepEqual(monthRange("2028-02"), { from: "2028-02-01", to: "2028-02-29" });
  assert.deepEqual(monthRange("2026-11"), { from: "2026-11-01", to: "2026-11-30" });
});

test("adjustmentLabel and occupancy", () => {
  assert.equal(adjustmentLabel({ adjust_pct: "-0.1000", amount: null, currency: null }), "-10 %");
  assert.equal(adjustmentLabel({ adjust_pct: "0.0525", amount: null, currency: null }), "+5.25 %");
  assert.equal(adjustmentLabel({ adjust_pct: null, amount: "25.00", currency: "EUR" }), "+25 EUR per traveller");
  assert.equal(adjustmentLabel({ adjust_pct: null, amount: "-15", currency: "USD" }), "-15 USD per traveller");
  assert.equal(occupancy({ occupancy_pct: "50.0" }), 50);
  assert.equal(occupancy({ occupancy_pct: "120.0" }), 100);
  assert.equal(occupancy({ occupancy_pct: null }), null);
});

test("monthDays lists every day of the month", () => {
  assert.equal(monthDays("2027-02").length, 28);
  assert.equal(monthDays("2026-12")[0], "2026-12-01");
  assert.equal(monthDays("2026-12").at(-1), "2026-12-31");
});

test("timelineRows groups by trip plan, rows by title, departures by day", () => {
  const d = (source_id, tour_title, start_date) => ({ source_id, tour_title, country: "Laos", start_date });
  const rows = timelineRows([d("p2", "Zebra Ridge", "2026-12-04"), d("p1", "Amber Valley", "2026-12-09"), d("p1", "Amber Valley", "2026-12-09"), d("p3", null, "2026-12-01")]);
  assert.deepEqual(rows.map((r) => r.source_id), ["p1", "p2", "p3"]);
  assert.equal(rows[0].count, 2);
  assert.equal(rows[0].byDay["2026-12-09"].length, 2);
  assert.deepEqual(Object.keys(rows[1].byDay), ["2026-12-04"]);
});

test("gridMove steps within a row and to the nearest column of the next row", () => {
  // row 0: columns 2, 9; row 1: column 8; row 3: column 1
  const cells = [[0, 2], [0, 9], [1, 8], [3, 1]];
  assert.equal(gridMove(cells, 0, "ArrowRight"), 1);
  assert.equal(gridMove(cells, 1, "ArrowRight"), null);
  assert.equal(gridMove(cells, 1, "ArrowLeft"), 0);
  assert.equal(gridMove(cells, 0, "ArrowLeft"), null);
  assert.equal(gridMove(cells, 1, "ArrowDown"), 2);
  assert.equal(gridMove(cells, 0, "ArrowDown"), 2);
  assert.equal(gridMove(cells, 2, "ArrowDown"), 3); // skips the empty row
  assert.equal(gridMove(cells, 2, "ArrowUp"), 1); // column 9 is nearer to 8 than column 2
  assert.equal(gridMove(cells, 3, "ArrowDown"), null);
  assert.equal(gridMove(cells, 0, "End"), 1);
  assert.equal(gridMove(cells, 1, "Home"), 0);
  assert.equal(gridMove(cells, 0, "Enter"), null);
});
