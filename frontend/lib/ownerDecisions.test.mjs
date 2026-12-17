// lib/ownerDecisions.test.mjs — AA-1394: the business owner's "Only you decide" band (pure helpers).
// Run: node --test lib/ownerDecisions.test.mjs (`npm run test:unit` runs every lib/*.test.mjs).
import assert from "node:assert/strict";
import { test } from "node:test";

const { QUEUE_TITLES, priceChangeWords, drawerOf, waitedDays, moreInQueue, waitingTotal, wantsOwnerPreview } = await import(
  new URL("./ownerDecisions.ts", import.meta.url).href
);

test("every decision kind opens a drawer, never a row action", () => {
  assert.equal(drawerOf("bill_pay"), "bill");
  assert.equal(drawerOf("bill_approve"), "bill");
  assert.equal(drawerOf("bank"), "bank");
  assert.equal(drawerOf("terms_clause"), "clause");
  assert.equal(drawerOf("price_version"), "page"); // its diff must be on screen: the version's own page
  for (const k of ["tier_discount", "rate_card", "assortment"]) assert.equal(drawerOf(k), "price");
});

test("each queue of the API has a title, in the API's order, tour prices first", () => {
  assert.deepEqual(Object.keys(QUEUE_TITLES).slice(0, 4), [
    "price_versions_to_approve",
    "supplier_bills_to_pay",
    "supplier_bills_to_approve",
    "supplier_bank_to_approve",
  ]);
  assert.ok(QUEUE_TITLES.terms_clauses_to_approve && QUEUE_TITLES.agency_prices_to_approve);
});

test("a price version is worded from its diff, never as zero when the diff is unreadable", () => {
  const c = (added, up, down, removed) => ({ added, up, down, removed });
  assert.equal(priceChangeWords(c(1, 2, 0, 0)), "counts");
  assert.equal(priceChangeWords(c(0, 0, 0, 2)), "removed");
  assert.equal(priceChangeWords(c(0, 0, 0, 0)), "none");
  assert.equal(priceChangeWords(c(null, null, null, null)), "unknown");
  assert.equal(priceChangeWords(null), "unknown");
});

test("waited days count whole days and never go below zero", () => {
  const now = Date.parse("2026-12-08T10:00:00Z");
  assert.equal(waitedDays("2026-12-05T09:00:00Z", now), 3);
  assert.equal(waitedDays("2026-12-08T09:00:00Z", now), 0);
  assert.equal(waitedDays("2026-12-09T09:00:00Z", now), 0);
  assert.equal(waitedDays(null, now), null);
});

test("the band says how many more the list holds and the total waiting", () => {
  assert.equal(moreInQueue({ count: 7, items: [1, 2, 3, 4, 5] }), 2);
  assert.equal(moreInQueue({ count: null, items: [] }), 0);
  assert.equal(
    waitingTotal([
      { available: true, count: 2 },
      { available: false, count: null },
      { available: true, count: 0 },
      { available: true, count: 5 },
    ]),
    7,
  );
});

test("the preview is asked with ?view=owner only", () => {
  assert.equal(wantsOwnerPreview(new URLSearchParams("view=owner")), true);
  assert.equal(wantsOwnerPreview(new URLSearchParams("view=staff")), false);
  assert.equal(wantsOwnerPreview(null), false);
});

test("the terms queue's list shows the drafts another person edited, the queue's own count", async () => {
  const { clausesToApprove, CLAUSES_TO_APPROVE } = await import(new URL("./ownerDecisions.ts", import.meta.url).href);
  const items = [
    { code: "a", status: "draft", updated_by: "u-other" },
    { code: "b", status: "draft", updated_by: "u-me" }, // her own edit: not hers to approve
    { code: "c", status: "approved", updated_by: "u-other" },
    { code: "d", status: "draft", updated_by: "u-third" },
  ];
  assert.deepEqual(clausesToApprove(items, "u-me").map((c) => c.code), ["a", "d"]);
  assert.equal(CLAUSES_TO_APPROVE, "to_approve");
});
