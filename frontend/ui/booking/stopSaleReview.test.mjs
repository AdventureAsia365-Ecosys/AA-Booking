// ui/booking/stopSaleReview.test.mjs — the views of Supply → Stop-sales: the dates of a pending stop-sale are already
// closed, so the default view says "in effect", and past dates have their own view. Run: npm run test:unit.
import assert from "node:assert/strict";
import { test } from "node:test";
import { REVIEWS, reviewCopy, reviewFromUrl, reviewToUrl } from "./stopSaleReview.ts";

test("the URL value picks the view, anything else is the default view", () => {
  assert.equal(reviewFromUrl("me"), "me");
  assert.equal(reviewFromUrl("past"), "past");
  for (const value of [null, undefined, "", "waiting", "expired", "ME"]) assert.equal(reviewFromUrl(value), "waiting");
});

test("every view survives a round trip through the URL, the default one leaves it clean", () => {
  for (const review of REVIEWS) assert.equal(reviewFromUrl(reviewToUrl(review)), review);
  assert.equal(reviewToUrl("waiting"), null);
});

test("the waiting views say the stop-sales are already in effect, never just 'waiting for review'", () => {
  for (const review of ["waiting", "me"]) {
    const copy = reviewCopy(review);
    assert.equal(copy.title, "In effect · waiting for a second look");
    assert.match(copy.emptyDescription, /closes its dates at once/);
    assert.doesNotMatch(copy.title, /review/i);
  }
});

test("the past view says there is nothing left to decide", () => {
  const copy = reviewCopy("past");
  assert.equal(copy.title, "Past dates (nothing to decide)");
  assert.match(copy.emptyDescription, /still allowed/);
});
