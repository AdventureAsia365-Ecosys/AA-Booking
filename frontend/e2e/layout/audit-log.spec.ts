// e2e/layout/audit-log.spec.ts
// AA-1226 — the Audit log reads in words, against the same mocked API as layout.spec.ts (fixtures.ts auditLogs: a B2B
// hold stored with the id-fragment label "hold 1e629798" and an ISO time in its summary, a case status move written as
// "pre_departure -> on_trip", a contract whose diff holds supplier ids, and the API's `names` for those ids).
// Checks, at 1440 and 390, light and dark: no UUID, id fragment or ISO date / time anywhere in the page text, with every
// change grid open; the hold reads by its resolved name; the status move reads "Pre-departure → On trip"; the change
// grid shows field labels, status labels, the named supplier and "Linked record" for the id the API could not name;
// a system row says "By System"; a bill entered against a departure names the departure with its day in words; a case
// assignment summary names the staff (an unnamed one reads "Linked record"); an old "from hold 1e629798" summary drops
// the id fragment. Screenshots land in $LAYOUT_SHOTS_DIR/audit-log-*.png.

import path from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { answer, CLOCK } from "./fixtures";
import { OUT } from "./paths";

function fakeAccessToken(): string {
  const b64 = (o: object) => Buffer.from(JSON.stringify(o)).toString("base64url");
  return `${b64({ alg: "none", typ: "JWT" })}.${b64({ token_use: "access", client_id: "layout-mock", sub: "u-layout", exp: 4102444800 })}.layout-mock`;
}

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
    if (url.origin === origin) {
      if (!url.pathname.startsWith("/api/booking/")) return route.continue();
      const a = answer(req.method(), url.pathname.slice("/api/booking/".length), url.searchParams);
      if (!a) return route.fulfill({ status: 501, json: { detail: "layout_mock_unmocked" } });
      return route.fulfill({ status: a.status, json: a.body });
    }
    return route.fulfill({ status: 204, body: "" });
  });
  return errors;
}

const UUID = /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/i;
const ID_FRAGMENT = /(?<![\w-])(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{8,}(?![\w-])/i;
const ISO = /\b\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2})?\b/;
const RAW_KEY = /\b(?:pre_departure|on_trip|supplier_id|auto_renew|expires_at)\b/;

async function openEveryDiff(page: Page) {
  const rows = page.getByTestId("audit-row");
  await expect(rows.first()).toBeVisible();
  // A click turns the button into "Hide changes", so always open the first one still closed.
  const closed = page.getByRole("button", { name: /^Show changes/ });
  for (let n = await closed.count(); n > 0; n -= 1) await closed.first().click();
  await expect(closed).toHaveCount(0);
}

for (const scheme of ["light", "dark"] as const) {
  for (const width of [1440, 390] as const) {
    test(`audit log in words at ${width} (${scheme})`, async ({ page, baseURL }) => {
      await page.emulateMedia({ colorScheme: scheme });
      await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
      const errors = await prepare(page, baseURL as string);
      await page.goto("/audit-log");
      await openEveryDiff(page);
      const main = page.locator("main");
      const text = (await main.innerText()).replace(/\s+/g, " ");
      expect(text).not.toMatch(UUID);
      expect(text).not.toMatch(ID_FRAGMENT);
      expect(text).not.toMatch(ISO);
      expect(text).not.toMatch(RAW_KEY);

      const rows = page.getByTestId("audit-row");
      const hold = rows.nth(0);
      await expect(hold.getByTestId("audit-record")).toHaveText("Lotus Travel · Ha Long Bay Overnight Cruise");
      await expect(hold).toContainText("By System");
      await expect(hold.getByTestId("audit-summary")).toContainText("released by the agency");
      const status = rows.nth(1);
      await expect(status.getByTestId("audit-record")).toHaveText("TC-000042");
      await expect(status.getByTestId("audit-summary")).toContainText("Pre-departure → On trip");
      const diff = status.getByTestId("audit-diff");
      await expect(diff.getByRole("row", { name: /Status/ })).toContainText("On trip");
      const contract = rows.nth(2).getByTestId("audit-diff");
      await expect(contract.getByRole("row", { name: /Supplier/ })).toContainText("Emerald Riverside Boutique Hotel and Spa");
      await expect(contract.getByRole("row", { name: /Supplier/ })).toContainText("Linked record");
      await expect(contract.getByRole("row", { name: /Auto renew/ })).toContainText("Yes");
      await expect(contract).toContainText("1 field did not change");
      const bill = rows.nth(3).getByTestId("audit-diff");
      await expect(bill.getByRole("row", { name: /Departure/ })).toContainText("Ha Long Bay Overnight Cruise · ");
      await expect(bill.getByRole("row", { name: /Departure/ })).toContainText("2026");
      await expect(rows.nth(4).getByTestId("audit-summary")).toContainText("Linked record → Pham Quoc Bao-Long Sales Lead");
      await expect(rows.nth(5).getByTestId("audit-summary")).toHaveText(/from hold$/);

      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      expect(overflow).toBeLessThanOrEqual(0);
      // The shell scrolls its content pane, not the window: put every scrolled box back at the top for the shot.
      await page.evaluate(() => {
        window.scrollTo(0, 0);
        for (const el of document.querySelectorAll<HTMLElement>("*")) if (el.scrollTop) el.scrollTop = 0;
      });
      await page.screenshot({ path: path.join(OUT, `audit-log-${width}-${scheme}.png`), fullPage: false });
      expect(errors).toEqual([]);
    });
  }
}
