// e2e/layout/s309-supply-records.spec.ts
// AA-1324 / AA-1325 / AA-1326 (UI audit S300 P3-B08, supply records), against the same mocked API as layout.spec.ts
// (fixtures.ts; no real sign-in):
//   - supplier 360: the readiness strip (contract, rates, bank, bookings to send) is on the first screen at 1440 x 900
//     and at 390 x 844; Recent activity shows at most 5 rows; the header actions are kit buttons;
//   - supplier form: Save with nothing filled says how many fields need attention and focuses the first one; an edit
//     lists its changed fields before Save; the action bar stays in the window;
//   - hotels: the table is the default view with a Sellable column; the quick look fits one screen and opens the hotel
//     page, which has its tabs;
//   - services and add-ons list a Sellable column.
// Screenshots land in $LAYOUT_SHOTS_DIR/s309-supply-*.png.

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
    if (url.origin !== origin) return route.fulfill({ status: 204, body: "" });
    if (!url.pathname.startsWith("/api/booking/")) return route.continue();
    const a = answer(req.method(), url.pathname.slice("/api/booking/".length), url.searchParams);
    if (!a) return route.fulfill({ status: 501, json: { detail: "layout_mock_unmocked" } });
    return route.fulfill({ status: a.status, json: a.body });
  });
  return errors;
}

const clean = (errors: string[]) => errors.filter((e) => !e.includes("layout_mock_unmocked"));

async function stripOnFirstScreen(page: Page, height: number): Promise<void> {
  const strip = page.getByTestId("supplier-readiness");
  await expect(strip).toBeVisible({ timeout: 15_000 });
  const items = strip.locator("[data-readiness]");
  await expect(items).toHaveCount(4);
  await expect(strip.locator('[data-readiness="contract"]')).toHaveAttribute("data-state", "warn");
  await expect(strip.locator('[data-readiness="bank"]')).toHaveAttribute("data-state", "warn");
  await expect(strip.locator('[data-readiness="bookings"]')).toContainText("3 not yet requested");
  const box = await strip.boundingBox();
  expect(box, "the strip renders").not.toBeNull();
  expect(box!.y + box!.height, "the whole strip is on the first screen").toBeLessThanOrEqual(height);
}

test.describe("1440 x 900 desktop (supply records)", () => {
  test.use({ viewport: { width: 1440, height: 900 }, colorScheme: "light" });

  test("supplier 360: readiness on the first screen, activity capped at 5, kit buttons", async ({ page, baseURL }) => {
    const errors = await prepare(page, baseURL!);
    await page.goto("/suppliers/SUP-000001", { waitUntil: "domcontentloaded" });
    await stripOnFirstScreen(page, 900);
    await expect(page.getByRole("button", { name: "Edit profile" })).toBeVisible();
    const rows = page.getByTestId("recent-activity-rows").locator("li");
    await expect(rows).toHaveCount(5);
    await expect(page.getByText("Showing the latest 5")).toBeVisible();
    // AA-1246: the kit RecordLayout, facts left, tab in the middle, activity right.
    const record = page.getByTestId("supplier-record");
    const facts = (await record.locator('[data-kit-record-part="facts"]').boundingBox())!;
    const tab = (await record.getByRole("tabpanel").boundingBox())!;
    const side = (await record.locator('[data-kit-record-part="side"]').boundingBox())!;
    expect(facts.x + facts.width).toBeLessThan(tab.x);
    expect(tab.x + tab.width).toBeLessThan(side.x);
    await page.screenshot({ path: path.join(OUT, "s309-supply-supplier-1440.png"), fullPage: false });
    // the strip stays on every tab
    await page.goto("/suppliers/SUP-000001?tab=contracts", { waitUntil: "domcontentloaded" });
    await expect(page.getByTestId("supplier-readiness")).toBeVisible({ timeout: 15_000 });
    expect(clean(errors)).toEqual([]);
  });

  test("supplier form: Save names the fields to fix and focuses the first", async ({ page, baseURL }) => {
    const errors = await prepare(page, baseURL!);
    await page.goto("/suppliers/new", { waitUntil: "domcontentloaded" });
    const bar = page.getByTestId("supplier-form-bar");
    await expect(bar).toBeVisible({ timeout: 15_000 });
    const barBox = await bar.boundingBox();
    expect(barBox!.y + barBox!.height, "the action bar is in the window").toBeLessThanOrEqual(900);
    await expect(page.getByTestId("supplier-form-rail")).toBeVisible();
    await bar.getByRole("button", { name: "Save supplier" }).click();
    await expect(bar.getByText("2 field(s) need attention")).toBeVisible();
    await expect(page.getByRole("textbox", { name: /Supplier name/ })).toBeFocused();
    await page.screenshot({ path: path.join(OUT, "s309-supply-supplier-form-1440.png"), fullPage: false });
    expect(clean(errors)).toEqual([]);
  });

  test("supplier edit: the bar lists the changed fields before Save", async ({ page, baseURL }) => {
    const errors = await prepare(page, baseURL!);
    await page.goto("/suppliers/SUP-000001/edit", { waitUntil: "domcontentloaded" });
    const bar = page.getByTestId("supplier-form-bar");
    await expect(bar.getByText("No changes yet")).toBeVisible({ timeout: 15_000 });
    await page.getByRole("textbox", { name: /Job title/ }).fill("Invented Head of Contracting");
    await expect(page.getByTestId("supplier-form-changed")).toContainText("Job title");
    expect(clean(errors)).toEqual([]);
  });

  test("hotels: table first with Sellable, a one-screen quick look, the hotel page with tabs", async ({ page, baseURL }) => {
    const errors = await prepare(page, baseURL!);
    await page.goto("/hotels", { waitUntil: "domcontentloaded" });
    await expect(page.getByRole("columnheader", { name: "Sellable" })).toBeVisible({ timeout: 15_000 });
    await expect(page.locator("[data-sellable]").first()).toBeVisible();
    await page.goto("/hotels?hotel=HTL-000001", { waitUntil: "domcontentloaded" });
    const quick = page.getByTestId("hotel-quick-view");
    await expect(quick).toBeVisible({ timeout: 15_000 });
    const dialog = page.getByRole("dialog");
    const fits = await dialog.evaluate((el) => {
      const scrollers = [el, ...el.querySelectorAll<HTMLElement>("*")].filter((n) => n.scrollHeight > n.clientHeight + 1 && getComputedStyle(n).overflowY !== "visible");
      return scrollers.length === 0;
    });
    expect(fits, "the quick look needs no scrolling at 1440 x 900").toBe(true);
    await page.screenshot({ path: path.join(OUT, "s309-supply-hotel-quick-1440.png"), fullPage: false });
    await dialog.getByRole("button", { name: "Open hotel page" }).click();
    await expect(page).toHaveURL(/\/hotels\/HTL-000001$/);
    await expect(page.getByRole("tab", { name: /Rooms/ })).toBeVisible({ timeout: 15_000 });
    await expect(page.getByRole("tab", { name: /Rates/ })).toBeVisible();
    await expect(page.getByTestId("hotel-activity")).toBeVisible();
    await page.screenshot({ path: path.join(OUT, "s309-supply-hotel-page-1440.png"), fullPage: false });
    expect(clean(errors)).toEqual([]);
  });

  test("services and add-ons list a Sellable column", async ({ page, baseURL }) => {
    const errors = await prepare(page, baseURL!);
    await page.goto("/services", { waitUntil: "domcontentloaded" });
    await expect(page.getByRole("columnheader", { name: "Sellable" })).toBeVisible({ timeout: 15_000 });
    await page.goto("/add-ons", { waitUntil: "domcontentloaded" });
    await expect(page.getByRole("columnheader", { name: "Sellable" })).toBeVisible({ timeout: 15_000 });
    await expect(page.getByText(/add-ons · \d+ sellable/)).toBeVisible();
    expect(clean(errors)).toEqual([]);
  });
});

test.describe("390 x 844 phone (supply records)", () => {
  test.use({ viewport: { width: 390, height: 844 }, colorScheme: "light", isMobile: true, hasTouch: true });

  test("supplier 360: the readiness strip is on the first screen", async ({ page, baseURL }) => {
    const errors = await prepare(page, baseURL!);
    await page.goto("/suppliers/SUP-000001", { waitUntil: "domcontentloaded" });
    const strip = page.getByTestId("supplier-readiness");
    await expect(strip).toBeVisible({ timeout: 15_000 });
    const top = (await strip.boundingBox())!.y;
    expect(top, "the strip starts on the first screen").toBeLessThan(844);
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(1);
    // AA-1246: the facts are folded, so the tabs come right after the strips; "Show all facts" opens them.
    const record = page.getByTestId("supplier-record");
    await expect(record.getByText("Street address")).toBeHidden();
    await page.screenshot({ path: path.join(OUT, "s309-supply-supplier-390.png"), fullPage: false });
    const nav = (await page.getByText("More", { exact: true }).last().boundingBox())!;
    expect((await record.getByRole("tabpanel").boundingBox())!.y, "the open tab starts above the bottom bar").toBeLessThan(nav.y);
    await record.getByRole("button", { name: "Show all facts" }).click();
    await expect(record.getByText("Street address")).toBeVisible();
    expect(clean(errors)).toEqual([]);
  });
});
