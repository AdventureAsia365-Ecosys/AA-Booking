// lib/gateLabels.test.mjs — AA-1358 (S303 polish): the "Waiting for suppliers" tab never shows a raw CRM key as the
// only label: the agency's reference is shortened to secondary text, and each line says how long it runs.
// Run: npm run test:unit.
import assert from "node:assert/strict";
import { test } from "node:test";

import { lineLength, shortRef, waitingLines } from "./gateLabels.ts";

test("a CRM key reads as its kind and the first block of its id", () => {
  assert.equal(shortRef("crm-line:72ed25fd-27ea-4ceb-8e9a-585b1aed1ca5"), "crm-line · 72ed25fd");
  assert.equal(shortRef("crm-proposal:4A82A638-B717-4572-8D4A-AB2B44A435AA"), "crm-proposal · 4a82a638");
  assert.equal(shortRef("72ed25fd-27ea-4ceb-8e9a-585b1aed1ca5"), "72ed25fd");
});

test("a short agency reference is kept, a long one is cut, nothing is empty-safe", () => {
  assert.equal(shortRef("PR-1"), "PR-1");
  assert.equal(shortRef("  B3-4 "), "B3-4");
  assert.equal(shortRef("an agency reference that runs far too long"), "an agency reference tha…");
  assert.equal(shortRef("an agency reference that runs far too long").length, 24);
  assert.equal(shortRef(null), "");
  assert.equal(shortRef("crm-line:not-a-uuid"), "crm-line:not-a-uuid");
});

test("a line runs its nights (rooms, services) or its days (a tour)", () => {
  assert.deepEqual(lineLength({ nights: 2, days: null }), { unit: "nights", n: 2 });
  assert.deepEqual(lineLength({ nights: null, days: 3 }), { unit: "days", n: 3 });
  assert.equal(lineLength({ nights: 0, days: null }), null);
  assert.equal(lineLength({ nights: null, days: null }), null);
});

test("the pill counts only the lines that still wait", () => {
  assert.equal(waitingLines([{ blocking: true }, { blocking: false }, { blocking: true }]), 2);
  assert.equal(waitingLines([]), 0);
});
