// e2e/layout/aa1319-case-next-step.spec.ts
// AA-1319, against the same mocked API as layout.spec.ts (case-fixtures.ts, then fixtures.ts; no real sign-in): the
// workspace of a sold B2B case at 1440 and 390 px
//   - the header names the one next step; its button only opens the place, and the target tab shows the sentence alone;
//   - 7 bookings to request + 1 confirmed: select all + "Request selected" is 2 clicks and exactly 7 POSTs, and the next
//     step moves on; one 409 is listed by booking code while the other 6 succeed, and its line stays selected;
//   - a reader has no checkbox and no button; a disabled Generate says why; so does a blocked cancel in the row menu;
//   - the progress has the five agency steps; Activity and the cancelled banner show no staff id and no UUID;
//   - no sideways scroll, no unmocked call, a clean console.
// Screenshots land in $LAYOUT_SHOTS_DIR/aa1319-*.png.

import path from "node:path";
import { expect, test, type Page } from "@playwright/test";
import type { SupplierBooking, SupplierBookingStatus } from "../../lib/api/supplierBookings";
import { CUSTOM_CASE, caseAnswer } from "./case-fixtures";
import { answer, CLOCK } from "./fixtures";
import { OUT } from "./paths";

const HOLD = "5f0c1d2e-3333-4444-8555-666677778888";
const STAFF = "0a1b2c3d-1111-4222-8333-444455556666";
const AT = "2026-10-20T08:15:00+00:00";
const LEAK = /cog:|[0-9a-f]{8}-[0-9a-f]{4}-/i;

function booking(n: number, status: SupplierBookingStatus): SupplierBooking {
  return {
    id: `00000000-0000-4000-8000-${String(n).padStart(12, "0")}`, code: `SB-${String(n).padStart(6, "0")}`,
    trip_case: { id: "c-1", code: CUSTOM_CASE, status: "confirmed" }, channel: "b2b", version_item_id: null, item_position: n,
    supplier: { id: "s-1", code: "SUP-000001", name: "Lantern Ridge Lodges" }, hotel_room_type_id: null, service_id: null,
    item_description: `Lake room night ${n}`, service_date: "2026-11-12", nights: 1, pax: 2, net_amount: "120.00", net_currency: "USD",
    status, live: true, requested_at: null, requested_by: null, confirmed_at: null, confirmed_by: null,
    confirmation_ref: status === "confirmed" ? "LRL-88" : null, declined_at: null, decline_code: null, cancelled_at: null,
    cancel_reason: null, voucher_file_id: null, b2b_line: null, notes: null, service_time: null, pickup_point: null,
    dropoff_point: null, voucher_note: null, supplier_cancel_fee: null, supplier_cancel_fee_currency: null, quote_part_id: null,
    quantity: null, tour_day: null, request_answer: null, files: [], created_at: AT, updated_at: AT,
  };
}

const status = (id: string, from: string | null, to: string, note: string) => ({
  id, kind: "status", at: AT, actor: { id: `cog:${STAFF}`, name: null }, action: "trip_case.status_changed", entity_label: null,
  summary: `${from ?? "opened"} -> ${to}: ${note}`, before: { status: from }, after: { status: to },
});
const audit = (id: string, action: string, summary: string | null) => ({
  id, kind: "audit", at: AT, actor: { id: `cog:${STAFF}`, name: "Mai Example" }, action, entity_label: null, summary, before: null, after: null,
});
const CANCEL_NOTE = `B2B cancel by cog:${STAFF} (agency_cancelled); fee 25% = 310.50 USD`;
const ACTIVITY = {
  items: [
    status("h-3", "supplier_confirming", "cancelled", CANCEL_NOTE),
    status("h-2", "confirmed", "supplier_confirming", "automatic: first supplier request"),
    audit("a-2", "trip_case_version.items_replaced", null),
    audit("a-1", "trip_case.assigned", `Assigned to cog:${STAFF} from hold ${HOLD}`),
    status("h-1", null, "confirmed", `B2B confirm by cog:${STAFF} of hold ${HOLD}`),
  ],
  next_before: null,
};

interface World {
  bookings: SupplierBooking[];
  status?: string;
  /** Booking ids the API refuses to request (409). */
  refuse?: string[];
  denied?: string[];
  extra?: string[];
  close?: object;
}
interface Seen {
  errors: string[];
  unmocked: string[];
  posts: string[];
}

function token(w: World): string {
  const b64 = (o: object) => Buffer.from(JSON.stringify(o)).toString("base64url");
  const claims = { token_use: "access", client_id: "layout-mock", sub: "u-layout", exp: 4102444800, layout_denied: w.denied ?? [], layout_permissions: w.extra ?? [] };
  return `${b64({ alg: "none", typ: "JWT" })}.${b64(claims)}.layout-mock`;
}

function supply(w: World) {
  const confirmed = w.bookings.filter((b) => b.status === "confirmed").length;
  const total = w.bookings.length;
  return { state: confirmed === total ? "booked" : "confirming", items_to_book: total, items_booked: confirmed, live: total, confirmed, waiting: total - confirmed, declined: 0 };
}

/** The reads of the case, from the state the POSTs change. */
function caseRead(w: World, p: string): object | null {
  const trip = { id: "c-1", code: CUSTOM_CASE, status: w.status ?? "confirmed", channel: "b2b" };
  const base = `trip-cases/${CUSTOM_CASE}`;
  if (p === base) {
    const c = caseAnswer("GET", p)?.body as Record<string, unknown>;
    const cancelled = { from_status: "supplier_confirming", to_status: "cancelled", changed_by: null, note: CANCEL_NOTE, changed_at: AT };
    return { ...c, channel: "b2b", status: trip.status, supply: supply(w), status_history: trip.status === "cancelled" ? [cancelled] : [] };
  }
  if (p === `${base}/supplier-bookings`) {
    return { trip_case: trip, supply: supply(w), items: w.bookings, unbooked_items: [], documents_allowed: false };
  }
  if (p === `${base}/readiness`) {
    const waiting = w.bookings.filter((b) => b.status !== "confirmed");
    const blockers = waiting.map((b) => ({ kind: "booking_waiting", ref: b.code, label: null, service_date: b.service_date, text: "", line: false }));
    return { trip_case: trip, ready: !blockers.length, blockers, reconfirm: { days: 7, from_date: "2026-11-05", open: false, missing: [] }, today: "2026-10-23" };
  }
  if (p === `${base}/supplier-costs`) return { trip_case: trip, lines: [], totals: [] };
  if (p === `${base}/activity`) return ACTIVITY;
  if (p === `${base}/close`) return w.close ?? null;
  if (p === `b2b-desk/bookings/${CUSTOM_CASE}/vouchers`) return { release: { status: "ready", waiting_for: [], from_date: null, days_before: 7 } };
  // The agency booking card of the Overview.
  const booked = `b2b-desk/bookings/${CUSTOM_CASE}`;
  if (p === `${booked}/confirmation`) return { line_warnings: {} };
  if (p === `${booked}/payment-terms`) return { terms: null };
  if (p === `${booked}/amendments`) return { trip_case_code: CUSTOM_CASE, items: [] };
  return null;
}

function requestAnswer(w: World, p: string): { status: number; json: object } | null {
  const id = /^supplier-bookings\/([^/]+)\/request$/.exec(p)?.[1];
  const b = w.bookings.find((x) => x.id === id);
  if (!b) return null;
  if (w.refuse?.includes(b.id)) return { status: 409, json: { detail: "supplier_inactive", message: "The supplier is not active" } };
  b.status = "requested";
  return { status: 200, json: b };
}

async function prepare(page: Page, baseURL: string, w: World): Promise<Seen> {
  const seen: Seen = { errors: [], unmocked: [], posts: [] };
  const origin = new URL(baseURL).origin;
  // A running clock: the readiness is read again when the bookings' read time moves.
  await page.clock.install({ time: new Date(CLOCK) });
  await page.context().addCookies([{ name: "bk_access", value: token(w), url: origin }]);
  page.on("console", (m) => {
    // Chrome logs every refused fetch itself; the planted 409 is checked by the test.
    if (m.type() === "error" && !(w.refuse && m.text().includes("409"))) seen.errors.push(m.text().slice(0, 300));
  });
  page.on("pageerror", (e) => seen.errors.push(`pageerror: ${String(e).slice(0, 300)}`));
  await page.route("**/*", async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    if (url.origin !== origin) return route.fulfill({ status: 204, body: "" });
    if (!url.pathname.startsWith("/api/booking/")) return route.continue();
    const p = url.pathname.slice("/api/booking/".length);
    if (req.method() === "POST") seen.posts.push(p);
    const mine = req.method() === "GET" ? caseRead(w, p) : null;
    if (mine) return route.fulfill({ status: 200, json: mine });
    const asked = req.method() === "POST" ? requestAnswer(w, p) : null;
    if (asked) return route.fulfill(asked);
    const a = caseAnswer(req.method(), p) ?? answer(req.method(), p, url.searchParams);
    if (!a) {
      seen.unmocked.push(`${req.method()} ${p}`);
      return route.fulfill({ status: 501, json: { detail: "layout_mock_unmocked" } });
    }
    return route.fulfill({ status: a.status, json: a.body });
  });
  return seen;
}

async function settled(page: Page, seen: Seen, shot: string, width: number) {
  await page.screenshot({ path: path.join(OUT, `aa1319-${shot}-${width}.png`), fullPage: true });
  const scroll = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(scroll).toBeLessThanOrEqual(0);
  expect(seen.unmocked).toEqual([]);
  expect(seen.errors).toEqual([]);
}

const eight = () => [1, 2, 3, 4, 5, 6, 7, 8].map((n) => booking(n, n === 8 ? "confirmed" : "pending"));
const nextStep = (page: Page) => page.getByTestId("case-next-step");
const SUPPLIERS = `/cases/${CUSTOM_CASE}?tab=suppliers`;

/** Every line: one click at 1440; on the phone cards one tap a line. Only the line boxes ("Select row"): the kit may
 *  draw a "select all" box above the cards, and tapping that one too would undo the others. */
async function selectAll(page: Page, width: number) {
  if (width >= 1024) return page.getByRole("checkbox", { name: /all/i }).click();
  const boxes = page.getByRole("main").getByRole("checkbox", { name: "Select row" });
  await expect(boxes).toHaveCount(8);
  for (const box of await boxes.all()) await box.click();
}

for (const width of [1440, 390]) {
  test.describe(`at ${width}`, () => {
    test.use({ viewport: { width, height: width === 390 ? 844 : 900 } });

    test("the header names the next step and opens the Suppliers tab", async ({ page, baseURL }) => {
      const seen = await prepare(page, baseURL!, { bookings: eight() });
      await page.goto(`/cases/${CUSTOM_CASE}`);
      await expect(nextStep(page)).toContainText("7 supplier bookings are still to request.");
      const progress = page.getByTestId("b2b-progress");
      await expect(progress.getByRole("listitem")).toHaveCount(5);
      await expect(progress.locator('[data-step="suppliers"]')).toHaveAttribute("data-state", "current");
      await expect(progress.locator('[data-step="suppliers"]')).toContainText("Suppliers confirmed (1/8)");
      await expect(page.getByText(/^(Discovery|Proposal sent)$/)).toHaveCount(0);
      await settled(page, seen, "overview", width);
      await nextStep(page).getByRole("button", { name: "Request 7 supplier bookings" }).click();
      await expect(page).toHaveURL(/tab=suppliers/);
      await expect(nextStep(page)).toContainText("7 supplier bookings are still to request.");
      await expect(nextStep(page).getByRole("button")).toHaveCount(0);
      expect(seen.posts).toEqual([]);
    });

    test("select all and Request selected: 7 calls, then the next step moves on", async ({ page, baseURL }) => {
      const w = { bookings: eight() };
      const seen = await prepare(page, baseURL!, w);
      await page.goto(SUPPLIERS);
      await expect(page.getByTestId("generate-reason")).toHaveText("Every item has a booking or needs none");
      await expect(page.getByRole("button", { name: "Generate from approved version" })).toBeDisabled();
      await selectAll(page, width);
      const bar = page.getByTestId("request-selected");
      await expect(bar).toContainText("1 already requested or closed: skipped");
      await expect(bar).toContainText("It sends no e-mail.");
      await settled(page, seen, "selected", width);
      await bar.getByRole("button", { name: "Request selected (7)" }).click();
      await expect(nextStep(page)).toContainText("7 supplier bookings wait for the supplier's answer.");
      await expect(bar).toHaveCount(0);
      expect(seen.posts).toEqual(w.bookings.slice(0, 7).map((b) => `supplier-bookings/${b.id}/request`));
      await settled(page, seen, "requested", width);
    });

    test("one refused booking is listed; the other six are requested", async ({ page, baseURL }) => {
      const w: World = { bookings: eight() };
      w.refuse = [w.bookings[2]!.id];
      const seen = await prepare(page, baseURL!, w);
      await page.goto(SUPPLIERS);
      await selectAll(page, width);
      const bar = page.getByTestId("request-selected");
      await bar.getByRole("button", { name: "Request selected (7)" }).click();
      const alert = page.getByRole("main").getByRole("alert");
      await expect(alert).toContainText("1 supplier booking could not be requested");
      await expect(alert).toContainText("SB-000003: The supplier is not active");
      await expect(bar.getByRole("button", { name: "Request selected (1)" })).toBeEnabled();
      expect(seen.posts).toHaveLength(7);
      expect(w.bookings.filter((b) => b.status === "requested")).toHaveLength(6);
      await settled(page, seen, "refused", width);
    });

    test("a reader sees the step without a button, a checkbox or an action", async ({ page, baseURL }) => {
      const seen = await prepare(page, baseURL!, { bookings: eight(), denied: ["ops.write"] });
      await page.goto(`/cases/${CUSTOM_CASE}`);
      await expect(nextStep(page)).toContainText("7 supplier bookings are still to request.");
      await expect(nextStep(page).getByRole("button")).toHaveCount(0);
      await page.goto(SUPPLIERS);
      await expect(page.getByText("Lake room night 1").first()).toBeVisible();
      await expect(page.getByRole("main").getByRole("checkbox")).toHaveCount(0);
      await expect(page.getByRole("button", { name: /Request|Generate|Add booking/ })).toHaveCount(0);
      await settled(page, seen, "reader", width);
    });

    test("Activity and the cancelled banner read in words", async ({ page, baseURL }) => {
      const seen = await prepare(page, baseURL!, { bookings: eight(), status: "cancelled" });
      await page.goto(`/cases/${CUSTOM_CASE}?tab=activity`);
      const main = page.getByRole("main");
      await expect(main).toContainText("Status: Supplier confirming → Cancelled");
      await expect(main).toContainText("Status: Confirmed → Supplier confirming");
      await expect(main).toContainText("Proposal version · items replaced");
      await expect(main).toContainText("This trip case is cancelled.");
      await expect(main.getByText("Cancelled by the agency. Cancellation fee 310.50 USD (25%)")).toHaveCount(2);
      expect(await main.innerText()).not.toMatch(LEAK);
      await expect(nextStep(page)).toHaveCount(0);
      await settled(page, seen, "activity", width);
    });
  });
}

test("the row menu has no answer without the desk right, and says why a cancel is blocked", async ({ page, baseURL }) => {
  const line = (s: string) => ({ hold_id: HOLD, line_ref: "tour", status: s });
  const bookings = [{ ...booking(1, "requested"), b2b_line: line("on_request") }, { ...booking(2, "confirmed"), b2b_line: line("confirmed") }];
  const seen = await prepare(page, baseURL!, { bookings, denied: ["b2b_desk.write"] });
  await page.goto(SUPPLIERS);
  await page.getByRole("button", { name: "Actions for SB-000001" }).click();
  await expect(page.getByRole("menuitem", { name: "Cancel booking…" })).toBeVisible();
  await expect(page.getByRole("menuitem", { name: /Confirm|Declined/ })).toHaveCount(0);
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "Actions for SB-000002" }).click();
  await expect(page.getByRole("menuitem", { name: "Cancel booking (agency line is confirmed)" })).toBeDisabled();
  await settled(page, seen, "row-menu", 1440);
});

test("a completed trip is offered to close only to who may", async ({ page, baseURL }) => {
  const w: World = {
    bookings: [booking(8, "confirmed")], status: "completed", extra: ["trip_case.approve_close"],
    close: { trip_case: { id: "c-1", code: CUSTOM_CASE, status: "completed" }, closed: false, closure: null, can_close: false, blockers: null, preview: null },
  };
  const seen = await prepare(page, baseURL!, w);
  await page.goto(`/cases/${CUSTOM_CASE}`);
  await nextStep(page).getByRole("button", { name: "Check and close the trip" }).click();
  await expect(page.getByTestId("case-close-card")).toBeVisible();
  await settled(page, seen, "close", 1440);
});
