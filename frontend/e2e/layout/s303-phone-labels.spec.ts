// e2e/layout/s303-phone-labels.spec.ts
// S303 live checks at 390 px, against the same mocked API as layout.spec.ts (fixtures.ts; no real sign-in):
//   - AA-1360: the price workbench's KPI tiles (two per row on a phone) never cut their label: "Need hotels and
//     services" wraps to two lines instead of "Need hotels and s…" (globals.css, kit core KpiTile untouched);
//   - AA-1357: the B2B desk's tab strip wraps on a phone, so "Supplier requests" is never cut at the edge
//     (the kit Tabs with LIST_TABS_WRAP); the Supplier requests tab shows each due time in the ops time zone with its label
//     ("GMT+7"), whatever the browser's zone.
// Screenshots land in $LAYOUT_SHOTS_DIR/s303-*.png.

import path from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { answer, CLOCK } from "./fixtures";
import { OUT } from "./paths";

function fakeAccessToken(): string {
  const b64 = (o: object) => Buffer.from(JSON.stringify(o)).toString("base64url");
  return `${b64({ alg: "none", typ: "JWT" })}.${b64({ token_use: "access", client_id: "layout-mock", sub: "u-layout", exp: 4102444800 })}.layout-mock`;
}

const DUE = "2026-10-24T07:00:00Z"; // 14:00 in Vietnam
const REQUEST = {
  id: "00000000-0000-4000-8000-0000000005a1", code: "SR-000001", partner_id: "p-1", agency_name: "Invented Travel Co",
  proposal_ref: "PR-1", supplier_id: "s-1", supplier_name: "Invented Lantern Hotel", status: "open",
  sent_at: "2026-10-23T01:00:00Z", due_at: DUE, answer_hours: 24, next_reminder_at: null, reminder_count: 0,
  last_reminded_at: null, overdue_notified_at: null, mail_status: "sent", redirected: false, mail_error: null,
  answered_at: null, answered_by: null, supplier_ref: null, new_net_amount: null, new_net_currency: null,
  decline_code: null, cancelled_at: null, cancelled_by: null, cancel_reason: null, created_by: "u-layout",
  created_at: "2026-10-23T01:00:00Z", first_quote_id: "q-1",
};

async function prepare(page: Page, baseURL: string): Promise<string[]> {
  const errors: string[] = [];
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
    if (p === "b2b-desk/supplier-requests") return route.fulfill({ status: 200, json: { items: [REQUEST], time_zone: "Asia/Ho_Chi_Minh" } });
    const a = answer(req.method(), p, url.searchParams);
    if (!a) return route.fulfill({ status: 501, json: { detail: "layout_mock_unmocked" } });
    return route.fulfill({ status: a.status, json: a.body });
  });
  return errors;
}

test.describe("390 x 844 phone (S303)", () => {
  // A browser zone far from Vietnam: the due time must still read in the ops zone.
  test.use({ viewport: { width: 390, height: 844 }, colorScheme: "light", isMobile: true, hasTouch: true, timezoneId: "America/Los_Angeles" });

  test("the price workbench tiles never cut their label", async ({ page, baseURL }) => {
    await prepare(page, baseURL!);
    await page.goto("/pricing/workbench", { waitUntil: "domcontentloaded" });
    const label = page.locator("[data-kit-kpi] > div:first-child span[title='Need hotels and services']");
    await expect(label).toBeVisible({ timeout: 15_000 });
    const labels = await page.locator("[data-kit-kpi] > div:first-child span[title]").evaluateAll((els) =>
      els.map((el) => ({ text: el.getAttribute("title"), w: el.scrollWidth - el.clientWidth, h: el.scrollHeight - el.clientHeight })),
    );
    expect(labels.length).toBeGreaterThan(3);
    for (const l of labels) expect(l, `tile label "${l.text}" fits its box`).toEqual({ text: l.text, w: 0, h: 0 });
    await page.locator("[data-kit-kpi]").first().locator("xpath=..").screenshot({ path: path.join(OUT, "s303-workbench-tiles-390.png") });
  });

  test("the B2B desk tabs wrap and the due time carries the ops zone", async ({ page, baseURL }) => {
    const errors = await prepare(page, baseURL!);
    await page.goto("/b2b-desk?tab=supplier-requests", { waitUntil: "domcontentloaded" });
    const strip = page.getByRole("tablist", { name: "Saved filters" });
    await expect(strip.getByRole("tab", { name: /Supplier requests/ })).toBeVisible({ timeout: 15_000 });
    const fit = await strip.evaluate((el) => {
      const box = el.getBoundingClientRect();
      const tabs = [...el.querySelectorAll('[role="tab"]')].map((t) => {
        const r = t.getBoundingClientRect();
        return { text: (t.textContent ?? "").trim(), inside: r.left >= box.left - 1 && r.right <= box.right + 1 };
      });
      return { overflow: el.scrollWidth - el.clientWidth, tabs };
    });
    expect(fit.overflow, "the tab strip does not scroll sideways").toBeLessThanOrEqual(1);
    for (const t of fit.tabs) expect(t.inside, `tab "${t.text}" is inside the strip`).toBe(true);
    await expect(page.getByText("24 Oct 2026, 14:00").first()).toBeVisible();
    await expect(page.getByText("GMT+7").first()).toBeVisible();
    await strip.scrollIntoViewIfNeeded();
    await page.screenshot({ path: path.join(OUT, "s303-b2b-desk-tabs-390.png") });
    expect(errors.filter((e) => !e.includes("layout_mock_unmocked"))).toEqual([]);
  });
});
