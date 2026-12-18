// lib/dmcList.test.mjs — AA-1430 (tech lead 18/12): the DMC list confirmation choices and the CSV error report.
// Run: npm run test:unit.
import assert from "node:assert/strict";
import { test } from "node:test";

import { csvSafe, decisionsFrom, initialChoices, reportLines, rowsToConfirm } from "./dmcList.ts";

const base = { company_name: "Lantern Trails", country_code: "VN", supplier_code: null, matched_by: null, changes: [], diff: [], candidates: [], resolution: null, problems: [], notes: [], replaces: [], action: "none", written: [] };
const matched = {
  ...base,
  row: 2,
  status: "matched",
  supplier_code: "SUP-000001",
  diff: [
    { field: "contact_email", old: "a@x.example", new: "b@x.example", kind: "replace" },
    { field: "website", old: null, new: "https://x.example", kind: "fill" },
  ],
};
const dup = { ...base, row: 3, status: "possible_duplicate", candidates: [{ code: "SUP-000009", company_name: "Lantern Trail", country_code: "VN", similarity: 91, by: "similar_name" }] };
const bad = { ...base, row: 4, status: "invalid", company_name: "=HYPERLINK()", problems: ["Contact email: x is not an e-mail address"] };
const fresh = { ...base, row: 5, status: "new" };

test("a matched supplier starts with fill / add fields ticked and replace fields unticked", () => {
  const choices = initialChoices([matched, dup, bad, fresh]);
  assert.deepEqual(Object.keys(choices), ["2", "3"]);
  assert.deepEqual(choices[2], { skip: false, fields: ["website"], match: "" });
  assert.deepEqual(rowsToConfirm([matched, dup, bad, fresh]).map((r) => r.row), [2, 3]);
});

test("decisions: chosen fields only, all, skip; a possible duplicate without an answer is left out", () => {
  const rows = [matched, dup];
  assert.deepEqual(decisionsFrom(rows, initialChoices(rows)), [{ row: 2, update: ["website"] }]);
  const all = { 2: { skip: false, fields: ["website", "contact_email"], match: "" }, 3: { skip: false, fields: [], match: "new" } };
  assert.deepEqual(decisionsFrom(rows, all), [{ row: 2, update: "all" }, { row: 3, match: "new" }]);
  const skip = { 2: { skip: true, fields: ["website"], match: "" }, 3: { skip: false, fields: [], match: "SUP-000009" } };
  assert.deepEqual(decisionsFrom(rows, skip), [{ row: 2, update: "skip" }, { row: 3, match: "SUP-000009" }]);
});

test("the error report lists the rows left out and never lets a cell read as a formula", () => {
  const lines = reportLines([matched, dup, bad, fresh, { ...fresh, row: 6, notes: ["Bank details ignored"] }]);
  assert.deepEqual(lines.map((l) => l.row), [3, 4, 6]);
  assert.equal(lines[1].company, "'=HYPERLINK()");
  assert.match(lines[0].reasons, /possible duplicate: SUP-000009 Lantern Trail \(91%\)/);
  assert.equal(csvSafe("-1"), "'-1");
  assert.equal(csvSafe("Lantern"), "Lantern");
});
