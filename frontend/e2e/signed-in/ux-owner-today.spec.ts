// e2e/signed-in/ux-owner-today.spec.ts — AA-1299 (S309 decision D11): the business owner's journey "Today → the
// profit of this month's trips", walked on the deployed staff admin and measured (clicks, time per step) with the UX
// measurement recorder (helpers/uxJourney.ts, a copy of the AA-CIS-App canonical one).
//
// Identity: the read-only E2E staff user (e2e-booking@, booking-admin; the backend refuses its writes with 403
// e2e_read_only), signed in once by the setup project. Agent-run like the rest of the signed-in suite (no workflow
// here: the mailbox role does not trust this repo yet):
//
//   cd frontend && AWS_PROFILE=aa365-sso AWS_REGION=us-west-1 npm run test:signed-in -- ux-owner-today
//
// Path: Today (the sign-in lands there; opened as /today?view=owner) → the money tile of this month → Costs & profit,
// Profit tab of this month, its table loaded (rows or the empty state). The business owner (and the tech lead's
// preview) gets the owner view and clicks "Revenue, trips this month" in "Money this month" (variant "owner view");
// this E2E account gets the staff Today, whose "Profit, trips this month" tile opens the same page with the same one
// click (variant "staff Today"). ADR 0025 named the profit "two clicks deep" before Today (S300 hand count, Booking T6:
// 2 clicks a finance page). Writes are watched: any non-read request fails the test; the Web Vitals beacon is answered
// in the browser.
//
// Output: e2e/results/ux-measure/booking-owner-profit.{json,md} (gitignored), "ux-measure.v1", for the root report
// (AA-Ecosys tools/ux/ux_report.py).
import path from "node:path";
import { expect, test } from "@playwright/test";
import { allOk, guardWrites, measure, writeResults, type UxJourneyDef } from "./helpers/uxJourney";

const OUT = path.join(__dirname, "..", "results", "ux-measure");

const DEF: UxJourneyDef = {
  id: "booking.owner_profit",
  title: "Owner Today to the profit of the month",
  app: "booking",
  role: "business owner",
  identity: "E2E Booking staff (read-only, owner view)",
  start: "/today?view=owner (where the sign-in lands, owner view)",
  end: "Costs & profit, Profit tab of this month, table loaded (/finance)",
};

test.use({ locale: "en-US", viewport: { width: 1440, height: 900 } });

test("business owner: Today → the profit of this month", async ({ page, baseURL }) => {
  test.setTimeout(180_000);
  const origin = new URL(baseURL!).origin;
  const writes = await guardWrites(page, origin);
  const money = page.getByTestId("owner-money");
  // The owner's Revenue tile, or the Profit tile of the staff Today when this account does not get the owner view.
  const tile = page.getByRole("link", { name: /^(Revenue|Profit), trips this month/ });
  const table = page.locator('main [data-kit-row], main [data-testid="kit-empty-state"]');

  const journey = await measure(page, DEF, async (j) => {
    await j.land("Today shows the money of the month", `${origin}/today?view=owner`, tile);
    j.variant = (await money.count()) > 0 ? "owner view" : "staff Today";
    await j.click("Open the profit from the money tile", tile.first(), table, { url: /\/finance\?/ });
    j.observed.profit_table = (await page.locator("main [data-kit-row]").count()) > 0 ? "rows" : "empty";
  });

  writeResults(OUT, "booking-owner-profit", "AA-Booking", origin, [journey]);
  expect(writes, "the measurement made no write").toEqual([]);
  expect(allOk([journey]), JSON.stringify(journey.runs.map((r) => r.error ?? "ok"))).toBe(true);
});
