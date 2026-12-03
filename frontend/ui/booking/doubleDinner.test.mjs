// ui/booking/doubleDinner.test.mjs — AA-1369: the rows of the case's double-dinner notice.
// Run: npm run test:unit (Node 22 strips the TypeScript types of doubleDinner.ts itself).
import assert from "node:assert/strict";
import { test } from "node:test";
import { warningRows } from "./doubleDinner.ts";

test("no warnings: no rows", () => {
  assert.deepEqual(warningRows(undefined), []);
  assert.deepEqual(warningRows(null), []);
  assert.deepEqual(warningRows({}), []);
});

test("each line's warnings by date, lines kept in order, unknown codes left out", () => {
  const rows = warningRows({
    l2: [
      { code: "double_dinner", date: "2027-01-04", meal_plan: "FB" },
      { code: "double_dinner", date: "2027-01-03", meal_plan: "HB" },
    ],
    l1: [{ code: "something_else", date: "2027-01-01", meal_plan: "HB" }],
  });
  assert.deepEqual(
    rows.map(([ref, w]) => `${ref} ${w.date} ${w.meal_plan}`),
    ["l2 2027-01-03 HB", "l2 2027-01-04 FB"],
  );
});
