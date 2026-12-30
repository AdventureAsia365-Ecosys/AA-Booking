// lib/dmcList.test.mjs — AA-1430 (tech lead 18/12): the DMC list confirmation choices and the CSV error report.
// Run: npm run test:unit.
import assert from "node:assert/strict";
import { test } from "node:test";

import { csvSafe, decisionsFrom, initialChoices, reportLines, rowsToConfirm, withNames } from "./dmcList.ts";

const base = { company_name: "Lantern Trails", country_code: "VN", supplier_code: null, matched_by: null, changes: [], diff: [], candidates: [], resolution: null, problems: [], notes: [], note_lines: [], create_blocked: null, replaces: [], repoints: [], hide_ids: [], names: {}, unhide: false, action: "none", written: [] };
const matched = {
  ...base,
  row: 2,
  status: "matched",
  bucket: "matched",
  supplier_code: "SUP-000001",
  diff: [
    { field: "contact_email", old: "a@x.example", new: "b@x.example", kind: "replace" },
    { field: "website", old: null, new: "https://x.example", kind: "fill" },
  ],
};
const dup = { ...base, row: 3, status: "possible_duplicate", bucket: "possible_duplicate", candidates: [{ code: "SUP-000009", company_name: "Lantern Trail", country_code: "VN", similarity: 91, by: "similar_name", hidden: false }] };
const bad = { ...base, row: 4, status: "invalid", bucket: "invalid", company_name: "=HYPERLINK()", problems: ["Contact email: x is not an e-mail address"] };
const fresh = { ...base, row: 5, status: "new", bucket: "new", replaces: ["SUP-000004"], repoints: ["SUP-000003"], hide_ids: ["id-b", "id-a"] };
const shownMatched = { bucket: "matched", diff: ["contact_email:replace", "website:fill"], hides: [] };
const shownDup = { bucket: "possible_duplicate", diff: [], hides: [] };

test("a code is shown with its company name, or alone when the name is not known", () => {
  const r = { ...base, names: { "SUP-000013": "Old Saffron Co" } };
  assert.equal(withNames(r, ["SUP-000013", "SUP-000014"]), "SUP-000013 Old Saffron Co, SUP-000014");
});

test("a matched supplier starts with fill / add fields ticked and replace fields unticked", () => {
  const choices = initialChoices([matched, dup, bad, fresh]);
  assert.deepEqual(Object.keys(choices), ["2", "3", "5"]);
  assert.deepEqual(choices[2], { skip: false, fields: ["website"], match: "" });
  // the dialog always lists new rows (with what they hide), matched rows and possible duplicates
  assert.deepEqual(rowsToConfirm([matched, dup, bad, fresh]).map((r) => r.row), [2, 3, 5]);
});

test("decisions: one per row, the explicit fields shown (never all alone), each with what was shown", () => {
  const rows = [matched, dup, bad, fresh];
  assert.deepEqual(decisionsFrom(rows, initialChoices(rows)), [
    { row: 2, update: ["website"], expect: shownMatched },
    { row: 3, expect: shownDup },
    { row: 4, expect: { bucket: "invalid", diff: [], hides: [] } },
    { row: 5, expect: { bucket: "new", diff: [], hides: ["id-a", "id-b"] } }, // ids, never codes: a code can change company
  ]);
  const all = { 2: { skip: false, fields: ["website", "contact_email"], match: "" }, 3: { skip: false, fields: [], match: "new" } };
  const [d2, d3] = decisionsFrom([matched, dup], all);
  assert.deepEqual(d2, { row: 2, update: ["contact_email", "website"], expect: shownMatched });
  assert.deepEqual(d3, { row: 3, match: "new", update: [], expect: shownDup });
  const skip = { 2: { skip: true, fields: ["website"], match: "" }, 3: { skip: false, fields: [], match: "SUP-000009" } };
  assert.deepEqual(decisionsFrom([matched, dup], skip).map((d) => [d.update, d.match]), [["skip", undefined], [[], "SUP-000009"]]);
});

test("the error report lists the rows left out and never lets a cell read as a formula", () => {
  const lines = reportLines([matched, dup, bad, fresh, { ...fresh, row: 6, notes: ["Bank details ignored"] }]);
  assert.deepEqual(lines.map((l) => l.row), [3, 4, 6]);
  assert.equal(lines[1].company, "'=HYPERLINK()");
  assert.match(lines[0].reasons, /possible duplicate: SUP-000009 Lantern Trail \(91%\)/);
  const [blocked] = reportLines([{ ...dup, create_blocked: "SUP-000009 already has this name in this country" }]);
  assert.match(blocked.reasons, /^cannot be created as new: SUP-000009 already has this name/);
  assert.equal(csvSafe("-1"), "'-1");
  assert.equal(csvSafe("Lantern"), "Lantern");
});
