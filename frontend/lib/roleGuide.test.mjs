// lib/roleGuide.test.mjs — AA-1392: the "Your job here" link of the Booking Today page (lib/roleGuide.ts and its
// Vietnamese twin lib/roleGuide.vi.ts).
// Run: node --test lib/roleGuide.test.mjs (`npm run test:unit` runs every lib/*.test.mjs).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const { ROLE_GUIDE, roleGuideHref, roleGuideSection } = await import(new URL("./roleGuide.ts", import.meta.url).href);
const { ROLE_GUIDE_VI } = await import(new URL("./roleGuide.vi.ts", import.meta.url).href);

const SECTIONS = ["tech_lead", "business_owner", "content_b2b", "other"];
const CIS = "https://cis.example.test";
const MATRIX = JSON.parse(readFileSync(new URL("./rbac.permissions.fixture.json", import.meta.url), "utf8"));

// The CIS docs reader's heading slug (AA-CIS-App frontend/lib/docsReader.ts slugify), copied to check the table.
const slugify = (text) =>
  text
    .trim()
    .toLowerCase()
    .replace(/[^\p{L}\p{N}\s_-]/gu, "")
    .replace(/\s/g, "-");

test("the business owner first, then the capabilities, never the role name", () => {
  assert.equal(roleGuideSection(true, MATRIX.builtin.admin), "business_owner");
  assert.equal(roleGuideSection(false, MATRIX.builtin.admin), "tech_lead");
  assert.equal(roleGuideSection(false, MATRIX.builtin.sales), "content_b2b");
  assert.equal(roleGuideSection(false, MATRIX.builtin.contracting), "other");
  assert.equal(roleGuideSection(false, MATRIX.builtin.finance), "other");
  assert.equal(roleGuideSection(false, MATRIX.builtin.content_creator), "other");
  // A custom role that works B2B bookings reads the staff member's section.
  assert.equal(roleGuideSection(false, MATRIX.custom.custom_product_ops_accounting), "content_b2b");
  assert.equal(roleGuideSection(false, []), "other");
});

test("every anchor is the reader's slug of the heading it names, in both languages", () => {
  for (const doc of [ROLE_GUIDE, ROLE_GUIDE_VI]) {
    assert.deepEqual(Object.keys(doc.anchors).sort(), [...SECTIONS].sort());
    for (const s of SECTIONS) assert.equal(doc.anchors[s], slugify(doc.headings[s]), `${doc.path} ${s}`);
  }
});

test("the link opens the guide in the CIS docs reader at the role's heading", () => {
  assert.equal(
    roleGuideHref(CIS, ROLE_GUIDE, "content_b2b"),
    `${CIS}/admin/docs?path=docs%2Fguides%2Froles-who-does-what.md#doc-content--b2b-staff-member`,
  );
  const vi = roleGuideHref(CIS, ROLE_GUIDE_VI, "business_owner");
  assert.ok(vi.startsWith(`${CIS}/admin/docs?path=docs%2Fguides%2Froles-who-does-what.vi.md#doc-`));
  assert.equal(decodeURIComponent(vi.split("#doc-")[1]), ROLE_GUIDE_VI.anchors.business_owner);
});
