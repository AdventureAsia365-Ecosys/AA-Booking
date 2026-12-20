// e2e/layout/s305-b2b-desk-ux.spec.ts
// B2B desk UX, phase 1 (approval-UX advisory, 05/12/2026), against the same mocked API as layout.spec.ts (fixtures.ts;
// no real sign-in, invented names only):
//   - each supplier request row says what is asked (supplier, hotel / tour, date, nights, travellers, agency, code),
//     the due chip ("in 5 h", "2 h late") and ONE primary action;
//   - the tab badge "Supplier requests" and the list length are one number (AA-1434: no counter tiles above the tabs);
//   - "Record answer" opens a right-side drawer with three choices and the price the agency will see;
//   - "Remind selected" reports per item ("1 reminded, 1 skipped: …");
//   - the "Waiting for suppliers" tab says "Waiting for the agency" with the hold's end, never "Ready for AA to confirm";
//   - "Show test data" is off by default and asks the API with include_test=true when on.
// Screenshots (light and dark, 1440 / 1280 / 390) land in $LAYOUT_SHOTS_DIR/s305-b2b-desk-*.png.

import path from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { answer, CLOCK } from "./fixtures";
import { OUT } from "./paths";

function fakeAccessToken(): string {
  const b64 = (o: object) => Buffer.from(JSON.stringify(o)).toString("base64url");
  return `${b64({ alg: "none", typ: "JWT" })}.${b64({ token_use: "access", client_id: "layout-mock", sub: "u-layout", exp: 4102444800 })}.layout-mock`;
}

const at = (hours: number) => new Date(Date.parse(CLOCK) + hours * 3_600_000).toISOString();

function request(n: number, over: Record<string, unknown>) {
  return {
    id: `00000000-0000-4000-8000-0000000305a${n}`, code: `SR-00003${n}`, partner_id: "p-1",
    agency_name: "Invented Kestrel Travel", proposal_ref: `PR-${n}`, supplier_id: `s-${n}`,
    supplier_name: "Invented Lotus Bay DMC", status: "open", sent_at: at(-20), due_at: at(5), answer_hours: 24,
    next_reminder_at: null, reminder_count: 0, last_reminded_at: null, overdue_notified_at: null, mail_status: "sent",
    redirected: false, mail_error: null, answered_at: null, answered_by: null, supplier_ref: null, new_net_amount: null,
    new_net_currency: null, decline_code: null, cancelled_at: null, cancelled_by: null, cancel_reason: null,
    created_by: "u-layout", created_at: at(-20), first_quote_id: `q-${n}`, item_count: 1,
    first_item: "Invented Lantern Hotel - Deluxe", start_date: "2026-11-20", end_date: "2026-11-23", nights: 3,
    party_size: 2, net_total: "540.00", net_currency: "USD", test_data: false, ...over,
  };
}

const ROWS = [
  request(1, { due_at: at(-2), supplier_name: "Invented River Bend DMC", reminder_count: 2 }),
  request(2, {
    first_item: "Invented Old Quarter Walk", nights: null, end_date: null, item_count: 3, party_size: 4,
    net_total: "1240.00",
  }),
];
const LIST = { items: ROWS, time_zone: "Asia/Ho_Chi_Minh", counts: { open: 2, overdue: 1, answered: 0, all: 2 } };
const SUMMARY = {
  on_request: { open: 3, overdue: 1, due_soon: 1 }, open_incidents: 0, departures_at_risk: 0, due_soon_hours: 24,
  supplier_requests: LIST.counts, supplier_gate: { waiting: 0 }, agency_bookings: { awaiting_approval: 0 },
  include_test: false,
};
const PREVIEW = {
  code: "SR-000031",
  quotes: [{ hold_id: "h-1", quote_id: "q-1", currency: "USD", current_total: "1240.00", new_total: "1310.00",
             change: "70.00", change_pct: "5.6", direction: "higher", waits_for_others: false, kept: null }],
};
const UNCHANGED = {
  code: "SR-000031",
  quotes: [{ ...PREVIEW.quotes[0], new_total: "1240.00", change: "0.00", change_pct: "0.0", direction: "unchanged" }],
};
const GATE = {
  items: [{
    hold_id: "00000000-0000-4000-8000-0000000305b1", quote_id: "q-9", partner_id: "p-1",
    agency_name: "Invented Kestrel Travel", proposal_ref: "PR-9", title: "Invented Lantern Hotel · Deluxe",
    start_date: "2026-11-20", end_date: "2026-11-23", expires_at: at(30), ready: true,
    lines: [{ line_ref: "room", title: "Invented Lantern Hotel · Deluxe", service_date: "2026-11-20", nights: 3,
              days: null, basis: "supplier", supplier_state: "confirmed", due_at: null, blocking: false,
              requests: [{ code: "SR-000039", status: "confirmed", due_at: at(-10), supplier_name: "Invented Lotus Bay DMC" }] }],
    final_quote: null,
  }],
};

async function prepare(page: Page, baseURL: string): Promise<{ errors: string[]; seen: string[] }> {
  const errors: string[] = [];
  const seen: string[] = [];
  const origin = new URL(baseURL).origin;
  await page.clock.setFixedTime(new Date(CLOCK));
  await page.context().addCookies([{ name: "bk_access", value: fakeAccessToken(), url: origin }]);
  page.on("console", (m) => {
    if (m.type() === "error") errors.push(m.text().slice(0, 300));
  });
  page.on("pageerror", (e) => errors.push(`pageerror: ${String(e).slice(0, 300)}`));
  await page.route("**/*", async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    if (url.origin !== origin) return route.fulfill({ status: 204, body: "" });
    if (!url.pathname.startsWith("/api/booking/")) return route.continue();
    const p = url.pathname.slice("/api/booking/".length);
    seen.push(`${req.method()} ${p}?${url.searchParams.toString()}`);
    if (p === "b2b-desk/summary") return route.fulfill({ status: 200, json: SUMMARY });
    if (p === "b2b-desk/supplier-requests") return route.fulfill({ status: 200, json: LIST });
    if (p === "b2b-desk/supplier-gate") return route.fulfill({ status: 200, json: GATE });
    if (p.endsWith("/preview")) {
      return route.fulfill({ status: 200, json: url.searchParams.get("new_net_amount") ? PREVIEW : UNCHANGED });
    }
    if (p === "b2b-desk/supplier-requests/remind") {
      return route.fulfill({ status: 200, json: { reminded: 1, skipped: 1, results: [
        { ref: "SR-000031", code: "SR-000031", outcome: "reminded", reason: null, message: null },
        { ref: "SR-000032", code: null, outcome: "skipped", reason: "closed", message: "SR-000032 is confirmed" },
      ] } });
    }
    const a = answer(req.method(), p, url.searchParams);
    if (!a) return route.fulfill({ status: 501, json: { detail: "layout_mock_unmocked" } });
    return route.fulfill({ status: a.status, json: a.body });
  });
  return { errors, seen };
}

function realErrors(errors: string[]): string[] {
  return errors.filter((e) => !e.includes("layout_mock_unmocked"));
}

for (const scheme of ["light", "dark"] as const) {
  test.describe(`1440 x 900 ${scheme} (S305 desk UX)`, () => {
    test.use({ viewport: { width: 1440, height: 900 }, colorScheme: scheme });

    test("rows say what is asked; tab badge = list length; the drawer previews the price", async ({ page, baseURL }) => {
      const { errors } = await prepare(page, baseURL!);
      await page.goto("/b2b-desk?tab=supplier-requests", { waitUntil: "domcontentloaded" });
      const rows = page.getByTestId("supplier-request-row");
      await expect(rows).toHaveCount(2, { timeout: 15_000 });
      await expect(page.getByText("2 h late")).toBeVisible();
      await expect(page.getByText("in 5 h")).toBeVisible();
      await expect(rows.first()).toContainText("Invented Lantern Hotel - Deluxe");
      await expect(rows.first()).toContainText("3 night(s)");
      await expect(rows.first()).toContainText("Invented Kestrel Travel · SR-000031");
      await expect(rows.nth(1)).toContainText("+2 more");
      // tab badge = list length (AA-1434: no counter tile above the tabs any more)
      await expect(page.getByTestId("desk-tile-supplier-waiting")).toHaveCount(0);
      await expect(page.getByRole("tab", { name: /Supplier requests\s*2/ })).toBeVisible();
      expect(await rows.count()).toBe(2);
      await expect(page.getByRole("switch", { name: "Show test data" })).toHaveAttribute("aria-checked", "false");
      await page.screenshot({ path: path.join(OUT, `s305-b2b-desk-requests-1440-${scheme}.png`), fullPage: true });

      await page.getByRole("button", { name: "Record the answer of SR-000031" }).click();
      const drawer = page.getByTestId("record-answer-drawer");
      await expect(drawer).toBeVisible();
      await drawer.getByText("Confirmed, new price").click();
      await drawer.getByLabel("Supplier reference").fill("LB-77");
      await drawer.getByLabel("New supplier price").fill("620");
      await expect(drawer.getByTestId("answer-preview")).toContainText("Agency will see: 1,240.00 → 1,310.00 USD (+70.00, +5.6 %)");
      await expect(drawer.getByRole("button", { name: "Save & next" })).toBeDisabled(); // no other overdue request
      await page.screenshot({ path: path.join(OUT, `s305-b2b-desk-drawer-1440-${scheme}.png`) });
      expect(realErrors(errors)).toEqual([]);
    });
  });
}

test.describe("1440 x 900 light: bulk, gate, test data (S305 desk UX)", () => {
  test.use({ viewport: { width: 1440, height: 900 }, colorScheme: "light" });

  test("Remind selected reports per item", async ({ page, baseURL }) => {
    const { errors } = await prepare(page, baseURL!);
    await page.goto("/b2b-desk?tab=supplier-requests", { waitUntil: "domcontentloaded" });
    await expect(page.getByTestId("supplier-request-row")).toHaveCount(2, { timeout: 15_000 });
    await page.getByRole("checkbox", { name: /select all/i }).check();
    await page.getByRole("button", { name: "Remind selected" }).click();
    await expect(page.getByText("1 reminded, 1 skipped: 1 already answered or withdrawn")).toBeVisible();
    await page.screenshot({ path: path.join(OUT, "s305-b2b-desk-bulk-1440-light.png") });
    expect(realErrors(errors)).toEqual([]);
  });

  test("a hold whose suppliers all said yes waits for the agency", async ({ page, baseURL }) => {
    const { errors } = await prepare(page, baseURL!);
    await page.goto("/b2b-desk?tab=supplier-gate&gate=all", { waitUntil: "domcontentloaded" });
    await expect(page.getByText("Waiting for the agency")).toBeVisible({ timeout: 15_000 });
    await expect(page.getByText("The agency confirms in its CRM; the hold ends")).toBeVisible();
    await expect(page.getByText("Ready for AA to confirm")).toHaveCount(0);
    await page.screenshot({ path: path.join(OUT, "s305-b2b-desk-gate-1440-light.png"), fullPage: true });
    expect(realErrors(errors)).toEqual([]);
  });

  test("Show test data asks every desk list with include_test", async ({ page, baseURL }) => {
    const { errors, seen } = await prepare(page, baseURL!);
    await page.goto("/b2b-desk?tab=supplier-requests", { waitUntil: "domcontentloaded" });
    await expect(page.getByTestId("supplier-request-row")).toHaveCount(2, { timeout: 15_000 });
    expect(seen.filter((s) => s.includes("supplier-requests?") || s.includes("summary?")).every((s) => s.includes("include_test=false"))).toBe(true);
    await page.getByRole("switch", { name: "Show test data" }).click();
    await expect(page).toHaveURL(/test=1/);
    await expect.poll(() => seen.some((s) => s.startsWith("GET b2b-desk/supplier-requests?") && s.includes("include_test=true"))).toBe(true);
    await expect.poll(() => seen.some((s) => s.startsWith("GET b2b-desk/summary?") && s.includes("include_test=true"))).toBe(true);
    expect(realErrors(errors)).toEqual([]);
  });
});

test.describe("1280 x 800 squeeze (S305 desk UX)", () => {
  test.use({ viewport: { width: 1280, height: 800 }, colorScheme: "light" });

  test("the requests table and tiles fit", async ({ page, baseURL }) => {
    const { errors } = await prepare(page, baseURL!);
    await page.goto("/b2b-desk?tab=supplier-requests", { waitUntil: "domcontentloaded" });
    await expect(page.getByTestId("supplier-request-row")).toHaveCount(2, { timeout: 15_000 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(1);
    await page.screenshot({ path: path.join(OUT, "s305-b2b-desk-requests-1280-light.png"), fullPage: true });
    expect(realErrors(errors)).toEqual([]);
  });
});

for (const scheme of ["light", "dark"] as const) {
  test.describe(`390 x 844 phone ${scheme} (S305 desk UX)`, () => {
    test.use({ viewport: { width: 390, height: 844 }, colorScheme: scheme, isMobile: true, hasTouch: true });

    test("cards say what is asked and the drawer takes the full width", async ({ page, baseURL }) => {
      const { errors } = await prepare(page, baseURL!);
      await page.goto("/b2b-desk?tab=supplier-requests", { waitUntil: "domcontentloaded" });
      await expect(page.getByTestId("supplier-request-row")).toHaveCount(2, { timeout: 15_000 });
      expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(1);
      await page.screenshot({ path: path.join(OUT, `s305-b2b-desk-requests-390-${scheme}.png`), fullPage: true });
      await page.getByRole("button", { name: "Record the answer of SR-000031" }).click();
      await expect(page.getByTestId("record-answer-drawer")).toBeVisible();
      await expect(page.getByTestId("answer-preview")).toContainText("Agency price stays");
      await page.screenshot({ path: path.join(OUT, `s305-b2b-desk-drawer-390-${scheme}.png`) });
      expect(realErrors(errors)).toEqual([]);
    });
  });
}
