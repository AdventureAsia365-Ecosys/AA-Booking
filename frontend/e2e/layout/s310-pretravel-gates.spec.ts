// e2e/layout/s310-pretravel-gates.spec.ts
// AA-1363 (bk-094), against the same mocked API as layout.spec.ts (case-fixtures.ts, then fixtures.ts; no real sign-in):
// the Suppliers tab of a B2B trip in Pre-departure
//   - "Ready to travel" names what still blocks the trip (an agency line on the B2B desk, a tour line with no
//     confirmed supplier booking) and the supplier bookings to reconfirm, with a Reconfirm action that posts once;
//   - the header says why the vouchers wait (unpaid) instead of the download button, with a preview;
//   - every API call of the page is answered (no unmocked call), the console stays clean, at 1440 and 390 px.
// Screenshots land in $LAYOUT_SHOTS_DIR/s310-pretravel-*.png.

import path from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { CUSTOM_CASE, caseAnswer } from "./case-fixtures";
import { answer, CLOCK } from "./fixtures";
import { OUT } from "./paths";

function fakeAccessToken(): string {
  const b64 = (o: object) => Buffer.from(JSON.stringify(o)).toString("base64url");
  return `${b64({ alg: "none", typ: "JWT" })}.${b64({ token_use: "access", client_id: "layout-mock", sub: "u-layout", exp: 4102444800 })}.layout-mock`;
}

const BOOKING_ID = "00000000-0000-4000-8000-0000000013b1";
const SUPPLIERS = {
  trip_case: { id: "cccc0101-0000-4000-8000-000000000000", code: CUSTOM_CASE, status: "pre_departure", channel: "b2b" },
  supply: { state: "confirming", items_to_book: 1, items_booked: 1, live: 1, confirmed: 1, waiting: 0, declined: 0 },
  items: [],
  unbooked_items: [],
  documents_allowed: false,
};
const READINESS = {
  trip_case: { id: SUPPLIERS.trip_case.id, code: CUSTOM_CASE, status: "pre_departure" },
  ready: false,
  blockers: [
    { kind: "desk_open", ref: "room", label: "hotel_room", service_date: "2026-11-12", text: "", line: true },
    { kind: "tour_no_parts", ref: "tour", label: "trip_plan", service_date: "2026-11-12", text: "", line: true },
  ],
  reconfirm: { days: 7, from_date: "2026-11-05", open: true, missing: [{ id: BOOKING_ID, code: "SB-000311" }] },
  today: "2026-10-23",
};
const RELEASE = { release: { status: "waiting", waiting_for: ["payment", "date"], from_date: "2026-11-05", days_before: 7 } };

async function prepare(page: Page, baseURL: string): Promise<{ errors: string[]; unmocked: string[]; posts: string[] }> {
  const out = { errors: [] as string[], unmocked: [] as string[], posts: [] as string[] };
  const origin = new URL(baseURL).origin;
  await page.clock.setFixedTime(new Date(CLOCK));
  await page.context().addCookies([{ name: "bk_access", value: fakeAccessToken(), url: origin }]);
  page.on("console", (m) => {
    if (m.type() === "error") out.errors.push(m.text().slice(0, 300));
  });
  page.on("pageerror", (e) => out.errors.push(`pageerror: ${String(e).slice(0, 300)}`));
  await page.route("**/*", async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    if (url.origin !== origin) return route.fulfill({ status: 204, body: "" });
    if (!url.pathname.startsWith("/api/booking/")) return route.continue();
    const p = url.pathname.slice("/api/booking/".length);
    if (req.method() === "GET" && p === `trip-cases/${CUSTOM_CASE}`) {
      const base = caseAnswer("GET", p)?.body as Record<string, unknown>;
      return route.fulfill({ status: 200, json: { ...base, channel: "b2b", status: "pre_departure" } });
    }
    if (p === `trip-cases/${CUSTOM_CASE}/supplier-bookings`) return route.fulfill({ status: 200, json: SUPPLIERS });
    if (p === `trip-cases/${CUSTOM_CASE}/readiness`) return route.fulfill({ status: 200, json: READINESS });
    if (p === `trip-cases/${CUSTOM_CASE}/supplier-costs`) {
      return route.fulfill({ status: 200, json: { trip_case: SUPPLIERS.trip_case, lines: [], totals: [] } });
    }
    if (p === `b2b-desk/bookings/${CUSTOM_CASE}/vouchers`) return route.fulfill({ status: 200, json: RELEASE });
    if (req.method() === "POST" && p === `supplier-bookings/${BOOKING_ID}/reconfirm`) {
      out.posts.push(p);
      return route.fulfill({ status: 200, json: { id: BOOKING_ID, code: "SB-000311" } });
    }
    const a = caseAnswer(req.method(), p) ?? answer(req.method(), p, url.searchParams);
    if (!a) {
      out.unmocked.push(`${req.method()} ${p}`);
      return route.fulfill({ status: 501, json: { detail: "layout_mock_unmocked" } });
    }
    return route.fulfill({ status: a.status, json: a.body });
  });
  return out;
}

for (const width of [1440, 390]) {
  test(`pre-travel gates on the Suppliers tab at ${width}`, async ({ page, baseURL }) => {
    await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
    const seen = await prepare(page, baseURL ?? "");
    await page.goto(`/cases/${CUSTOM_CASE}?tab=suppliers`);
    const card = page.getByTestId("pretravel-card");
    await expect(card).toBeVisible();
    await expect(card).toContainText("Line room is still on the B2B desk");
    await expect(card).toContainText("Tour line tour has no confirmed supplier booking");
    await expect(card).toContainText("SB-000311 is not reconfirmed yet");
    await expect(page.getByTestId("vouchers-waiting")).toContainText("Vouchers wait: the agency has not paid in full");
    await expect(page.getByRole("button", { name: "Preview vouchers" })).toBeVisible();
    // AA-1319: the reason wraps, so nothing of the header is cut off at the right edge (the shell clips, it never scrolls).
    for (const part of [page.getByTestId("vouchers-waiting"), page.getByRole("button", { name: "Confirmation" })]) {
      const box = (await part.boundingBox())!;
      expect(box.x + box.width).toBeLessThanOrEqual(width);
    }
    await page.screenshot({ path: path.join(OUT, `s310-pretravel-${width}.png`), fullPage: true });
    await card.getByRole("button", { name: "Reconfirm" }).click();
    await expect.poll(() => seen.posts.length).toBe(1);
    const scroll = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(scroll).toBeLessThanOrEqual(0);
    expect(seen.unmocked).toEqual([]);
    expect(seen.errors).toEqual([]);
  });
}
