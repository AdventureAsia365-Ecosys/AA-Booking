// ui/booking/stopSaleReview.ts — the views of Supply → Stop-sales (the URL's `review`). A stop-sale closes its dates
// the moment it is entered (pending); the second person only takes a later look. `waiting` / `me`: the stop-sales in
// effect that wait for that look (a pending one only while its dates are not over, an end request whatever its
// dates; `me` leaves out what the viewer entered or asked to end, the My work tile's view). `past`: the pending
// stop-sales whose dates are over, nothing left to decide (deciding them is still allowed). Pure: the page
// translates the message keys it returns.

export type StopSaleReview = "waiting" | "me" | "past";

export const REVIEWS: readonly StopSaleReview[] = ["waiting", "me", "past"];

/** The view a URL value asks for; anything unknown is the default view (`waiting`). */
export function reviewFromUrl(value: string | null | undefined): StopSaleReview {
  return value === "me" || value === "past" ? value : "waiting";
}

/** The URL value of a view: the default view keeps the URL clean. */
export function reviewToUrl(review: StopSaleReview): string | null {
  return review === "waiting" ? null : review;
}

/** The section's English message keys for a view (the page's messages file holds the Vietnamese side); literal
 *  types, so the page's typed translator checks each key. */
export function reviewCopy(review: StopSaleReview) {
  if (review === "past") {
    return {
      title: "Past dates (nothing to decide)",
      count: "{0} with dates over",
      emptyTitle: "No past stop-sale left pending",
      emptyDescription: "A pending stop-sale whose dates are over shows here. It already closed its dates; deciding it is still allowed.",
    } as const;
  }
  return {
    title: "In effect · waiting for a second look",
    count: "{0} waiting",
    emptyTitle: "Nothing waits for a second look",
    emptyDescription: "A stop-sale is entered on a published supplier contract and closes its dates at once; it shows here until a second person looks at it.",
  } as const;
}
