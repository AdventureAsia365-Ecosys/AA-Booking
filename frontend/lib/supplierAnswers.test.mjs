// lib/supplierAnswers.test.mjs — S309 UAT (Today KPI parity, root ADR 0025): the Today tile "Supplier answers pending"
// counted supplier bookings asked and not answered (summary `requested`) but opened the trip cases in Confirmed /
// Supplier confirming (0 on the tile, 9 on the list). The tile now opens /suppliers?bookings=requested, which lists the
// same rows (status=requested&open_case=true; the backend shares one WHERE, test_bk026 "tile equals the list").
// Run: node --test lib/supplierAnswers.test.mjs (`npm run test:unit` runs every lib/*.test.mjs).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const { SUPPLIER_ANSWERS_HREF, SUPPLIER_ANSWERS_PARAM, SUPPLIER_ANSWERS_PERMS, answerLate, showsSupplierAnswers, supplierAnswersQuery } =
  await import(new URL("./supplierAnswers.ts", import.meta.url).href);
const { canSeePage } = await import(new URL("./rbac.ts", import.meta.url).href);

const read = (rel) => readFileSync(new URL(rel, import.meta.url), "utf8");

test("the tile's link is the Suppliers page with the list switched on", () => {
  const url = new URL(SUPPLIER_ANSWERS_HREF, "https://booking.example");
  assert.equal(url.pathname, "/suppliers");
  assert.equal(showsSupplierAnswers(url.searchParams.get(SUPPLIER_ANSWERS_PARAM)), true);
  assert.equal(showsSupplierAnswers(null), false);
  assert.equal(showsSupplierAnswers("confirmed"), false);
});

test("the list reads exactly the rows the summary counts (requested, open cases), one page at a time", () => {
  assert.deepEqual(supplierAnswersQuery({ limit: 25, offset: 50 }), { status: "requested", open_case: true, limit: 25, offset: 50 });
});

test("whoever sees the tile may open its page", () => {
  assert.ok(SUPPLIER_ANSWERS_PERMS.includes("ops.read"));
  assert.equal(canSeePage([...SUPPLIER_ANSWERS_PERMS], "/suppliers"), true);
});

test("a booking is late after the policy's answer days, never without the policy", () => {
  const now = Date.parse("2026-12-09T10:00:00Z");
  assert.equal(answerLate("2026-12-05T09:00:00Z", 3, now), true);
  assert.equal(answerLate("2026-12-07T09:00:00Z", 3, now), false);
  assert.equal(answerLate("2026-12-01T09:00:00Z", undefined, now), false);
  assert.equal(answerLate(null, 3, now), false);
});

test("the tile, the Suppliers page and the list use these definitions (no second copy of the link or the query)", () => {
  const tile = read("../app/(staff)/today/_parts/TodayKpis.tsx");
  assert.match(tile, /<TileLink href=\{SUPPLIER_ANSWERS_HREF\}/);
  assert.match(tile, /key: "supplier_answers", perms: SUPPLIER_ANSWERS_PERMS/);
  assert.doesNotMatch(tile, /casesHref\(\["confirmed", "supplier_confirming"\]\)/);
  const page = read("../app/(staff)/suppliers/_parts/SuppliersListView.tsx");
  assert.match(page, /<SupplierAnswersPending \/>/);
  const list = read("../app/(staff)/suppliers/_parts/SupplierAnswersPending.tsx");
  assert.match(list, /showsSupplierAnswers\(get\(SUPPLIER_ANSWERS_PARAM\)\)/);
  assert.match(list, /supplierAnswersQuery\(/);
  assert.match(list, /supplierBookingsApi\.list\(query\)/);
});
