// lib/policySections.test.mjs — AA-1320: the sections of Pricing > Policy. No parameter is lost between the sections,
// the URL value falls back to the first section, a planned-only section says so, and every section has words.
// Run: npm run test:unit. The .ts sources have extension-less imports, so a small resolve hook maps them.
import assert from "node:assert/strict";
import { register } from "node:module";
import { test } from "node:test";

const HOOKS = `
import { existsSync } from "node:fs";
import { fileURLToPath } from "node:url";
const ROOT = ${JSON.stringify(new URL("../", import.meta.url).href)};
export async function resolve(specifier, context, next) {
  const local = specifier.startsWith("@/") ? new URL(specifier.slice(2), ROOT).href
    : /^\\.\\.?\\//.test(specifier) && context.parentURL ? new URL(specifier, context.parentURL).href : null;
  if (local && !/\\.(ts|mjs|js)$/.test(local) && existsSync(fileURLToPath(local + ".ts"))) return next(local + ".ts", context);
  return next(specifier, context);
}
`;
register(`data:text/javascript,${encodeURIComponent(HOOKS)}`);

const { SECTIONS } = await import("./api/policyParams.ts");
const { groupSections, matchingSections, pickSection, waitingCount } = await import("./policySections.ts");
const { M } = await import("../app/(staff)/pricing/policy/_parts/messages.ts");

const param = (key, section, over = {}) => ({ key, section, in_use: true, open: null, ...over });
const ITEMS = [
  param("desk_a", "desk", { open: { status: "pending" } }),
  param("quote_a", "quotes", { in_use: false }),
  param("quote_b", "quotes", { open: { status: "draft" } }),
  param("quote_c", "quotes", { open: { status: "pending" } }),
  param("late_a", "surcharges", { in_use: false, open: { status: "draft" } }),
  param("new_a", "a_section_of_tomorrow"),
];
const keys = (groups) => groups.flatMap((g) => [...g.used, ...g.planned].map((p) => p.key));

test("the sections come in the page's order, planned last, and together hold every parameter once", () => {
  const groups = groupSections(ITEMS);
  assert.deepEqual(groups.map((g) => g.section), ["quotes", "surcharges", "desk", "a_section_of_tomorrow"]);
  assert.deepEqual(keys(groups), ["quote_b", "quote_c", "quote_a", "late_a", "desk_a", "new_a"]);
  assert.deepEqual(keys(groups).sort(), ITEMS.map((p) => p.key).sort());
});

test("a missing, unknown or empty section opens the first one with parameters", () => {
  const groups = groupSections(ITEMS);
  assert.equal(pickSection("desk", groups).section, "desk");
  for (const value of ["", "no_such_section", "hotels"]) assert.equal(pickSection(value, groups).section, "quotes");
  assert.equal(pickSection("quotes", []), null);
  assert.deepEqual(groupSections([]), []);
});

test("a section nobody uses yet is all planned, also when a search shows a part of it", () => {
  const groups = groupSections([...ITEMS, param("late_b", "surcharges", { in_use: false })]);
  assert.deepEqual(groups.filter((g) => g.allPlanned).map((g) => g.section), ["surcharges"]);
  const found = matchingSections(groups, (p) => p.key === "late_b" || p.key === "quote_a");
  assert.deepEqual(found.map((g) => [g.section, keys([g]), g.allPlanned]), [["quotes", ["quote_a"], false], ["surcharges", ["late_b"], true]]);
  assert.deepEqual(matchingSections(groups, () => false), []);
});

test("drafts and pending changes both count as waiting, planned parameters included", () => {
  assert.equal(waitingCount(ITEMS), 4);
  assert.deepEqual(groupSections(ITEMS).map((g) => g.waiting), [2, 1, 1, 0]);
});

test("every section has a title and a hint in English and Vietnamese", () => {
  for (const section of SECTIONS) {
    for (const lang of ["en", "vi"]) {
      assert.ok(M[lang][`section_${section}`], `${lang} section_${section}`);
      assert.ok(M[lang][`sectionHint_${section}`], `${lang} sectionHint_${section}`);
    }
  }
});
