// lib/rateSheetPackages.test.mjs — AA-1360 (S303 live check): the rate-sheet Check lists the Package sheet's packages
// (tour title or key, new / replaces / existing, waiting for approval, rate count), the intro names the Package sheet,
// and the diff against the previous contract says that publishing does not remove that contract.
// Run: node --test lib/rateSheetPackages.test.mjs (`npm run test:unit` runs every lib/*.test.mjs).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { packageKind, packageRows } from "../app/(staff)/suppliers/_parts/packagePreview.ts";

const read = (path) => readFileSync(new URL(`../${path}`, import.meta.url), "utf8");
const pkg = (extra = {}) => ({
  tour_key: "T-1", title: "Invented Lake Loop", package_new: true, package_status: "active", replaces_supplier_id: null,
  rates: 3, ...extra,
});

test("a package reads as new, replacing another DMC's, or new rates for the existing one", () => {
  assert.equal(packageKind(pkg()), "new");
  assert.equal(packageKind(pkg({ package_new: false })), "existing");
  assert.equal(packageKind(pkg({ replaces_supplier_id: "other-dmc" })), "replaces");
  assert.equal(packageKind(pkg({ package_new: false, replaces_supplier_id: "other-dmc" })), "replaces");
});

test("each package row shows the tour title with its key, else the key alone", () => {
  assert.deepEqual(packageRows([pkg(), pkg({ tour_key: "T-2", title: null, package_status: "inactive", rates: 1 })]), [
    { key: "T-1", label: "Invented Lake Loop", keyNote: "T-1", kind: "new", waitsForApproval: false,
      goesLiveOnPublish: false, replacesComponents: false, rates: 3 },
    { key: "T-2", label: "T-2", keyNote: null, kind: "new", waitsForApproval: true, goesLiveOnPublish: false,
      replacesComponents: false, rates: 1 },
  ]);
  assert.deepEqual(packageRows(undefined), []);
  assert.deepEqual(packageRows([pkg({ title: "   " })])[0].label, "T-1");
});

test("AA-1380: a package the publish switches on goes live with it, not after a separate approval", () => {
  const [row] = packageRows([pkg({ package_status: "inactive", activates_on_publish: true, replaces_components: true })]);
  assert.equal(row.waitsForApproval, false);
  assert.equal(row.goesLiveOnPublish, true);
  assert.equal(row.replacesComponents, true);
});

test("the drawer lists the packages, and its intro names the Package sheet in English and Vietnamese", () => {
  const drawer = read("app/(staff)/suppliers/_parts/RateSheetDrawer.tsx");
  assert.match(drawer, /packageRows\(preview\?\.packages\)/);
  assert.match(drawer, /<Packages preview=\{preview\} \/>/);
  assert.match(drawer, /data-testid="rate-sheet-packages"/);
  const msg = read("app/(staff)/suppliers/_parts/RateSheetDrawer.messages.ts");
  const intro = msg.match(/"(Optional sheets:[^"]*)":/)?.[1] ?? "";
  assert.match(intro, /Package \(a DMC's net price of a whole tour, by tour key\)/);
  assert.equal(msg.split(intro).length - 1, 3, "the intro key, its English value and the Vietnamese entry");
});

test("the diff against the previous contract says that publishing does not remove it", () => {
  const msg = read("app/(staff)/suppliers/_parts/RateReview.messages.ts");
  assert.match(msg, /Publishing this draft does not remove or expire \{0\}/);
  assert.doesNotMatch(msg, /"Not in this contract any more:"/);
  assert.doesNotMatch(msg, /\{3\} removed/);
  const review = read("app/(staff)/suppliers/_parts/RateReview.tsx");
  assert.match(review, /Publishing this draft does not remove or expire \{0\}/);
});
