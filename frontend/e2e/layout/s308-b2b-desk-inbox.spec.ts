// e2e/layout/s308-b2b-desk-inbox.spec.ts
// The B2B desk inbox, against the same mocked API as layout.spec.ts (fixtures.ts DESK_INBOX; no real sign-in):
//   - /b2b-desk opens on the Inbox: one row per case, longest wait first, each with its kind, next move and link;
//   - the kind chips carry the counts and filter the rows (URL `kind`); "Due first" orders by deadline (URL `order`);
//   - a row opens its detail drawer with the link to where AA makes the move;
//   - an on-request line whose service date has passed says so;
//   - review round 1: a link keeps "Show test data", a hold opens the Waiting for suppliers tab narrowed to it, a hold
//     no tab lists says so in its drawer, a price change whose hold ends soon shows both pills;
//   - the old ?tab=agency-bookings URL lands on the Agency bookings page;
//   - at 390 px nothing scrolls sideways; Vietnamese when picked.
// Screenshots land in $LAYOUT_SHOTS_DIR/s308-b2b-desk-inbox-*.png.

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

const rows = (page: Page) => page.locator("main [data-kit-row]");

test.describe("1440 x 900 desktop (S308 inbox)", () => {
  test.use({ viewport: { width: 1440, height: 900 }, colorScheme: "light" });

  test("the desk opens on its inbox, filters by kind and orders by deadline", async ({ page, baseURL }) => {
    const errors = await prepare(page, baseURL!);
    await page.goto("/b2b-desk", { waitUntil: "domcontentloaded" });
    await expect(page.getByRole("tab", { name: /^Inbox/ })).toHaveAttribute("aria-selected", "true", { timeout: 15_000 });
    await expect(rows(page)).toHaveCount(25);
    await expect(rows(page).first()).toContainText("Send the booking to the supplier"); // waited longest
    await expect(page.getByText("Service date passed").first()).toBeVisible();
    await page.screenshot({ path: path.join(OUT, "s308-b2b-desk-inbox-1440.png"), fullPage: true });

    const chips = page.getByTestId("inbox-kinds");
    await chips.getByRole("radio", { name: /Price changed/ }).click();
    await expect(page).toHaveURL(/kind=price_changed/);
    await expect(rows(page)).toHaveCount(2);
    await expect(rows(page).first()).toContainText("11,950.00");

    await chips.getByRole("radio", { name: /^All/ }).click();
    await page.getByTestId("inbox-order").getByRole("radio", { name: "Due first" }).click();
    await expect(page).toHaveURL(/order=due/);
    await expect(rows(page).first()).toContainText("late");

    await rows(page).first().click();
    const drawer = page.getByTestId("inbox-detail");
    await expect(drawer).toBeVisible();
    await expect(drawer.getByRole("link", { name: /^Open / })).toBeVisible();
    await page.screenshot({ path: path.join(OUT, "s308-b2b-desk-inbox-drawer-1440.png") });
    expect(errors.filter((e) => !e.includes("layout_mock_unmocked"))).toEqual([]);
  });

  test("links keep test data and narrow to the hold; a hold on no tab says so", async ({ page, baseURL }) => {
    const errors = await prepare(page, baseURL!);
    await page.goto("/b2b-desk?test=1&kind=price_changed", { waitUntil: "domcontentloaded" });
    await expect(rows(page)).toHaveCount(2, { timeout: 15_000 });
    await expect(rows(page).first().getByText("Hold ends soon")).toBeVisible();
    const gate = rows(page).first().getByRole("link", { name: /^Open Waiting for suppliers/ });
    await expect(gate).toHaveAttribute("href", /tab=supplier-gate&gate=all&hold=[^&]+&test=1$/);

    await page.getByTestId("inbox-kinds").getByRole("radio", { name: /Hold ends soon/ }).click();
    await expect(rows(page)).toHaveCount(6); // 4 hold-ends-soon rows and the 2 price changes of holds ending soon
    await rows(page).filter({ hasText: "Remind the agency" }).first().click();
    const drawer = page.getByTestId("inbox-detail");
    await expect(drawer.getByTestId("inbox-no-tab")).toBeVisible();
    await expect(drawer.getByRole("link", { name: /^Open / })).toHaveCount(0);
    expect(errors.filter((e) => !e.includes("layout_mock_unmocked"))).toEqual([]);
  });

  test("the former Agency bookings tab URL lands on its own page", async ({ page, baseURL }) => {
    const errors = await prepare(page, baseURL!);
    await page.goto("/b2b-desk?tab=agency-bookings", { waitUntil: "domcontentloaded" });
    await expect(page).toHaveURL(/\/agency-bookings$/, { timeout: 15_000 });
    await expect(page.getByRole("heading", { name: "Agency bookings", level: 1 })).toBeVisible();
    await expect(page.getByRole("tab", { name: /^Agency bookings/ })).toHaveCount(0);
    expect(errors.filter((e) => !e.includes("layout_mock_unmocked"))).toEqual([]);
  });

  test("the inbox reads in Vietnamese when picked", async ({ page, baseURL }) => {
    const errors = await prepare(page, baseURL!);
    await page.context().addCookies([{ name: "bk_lang", value: "vi", url: new URL(baseURL!).origin }]);
    await page.goto("/b2b-desk", { waitUntil: "domcontentloaded" });
    await expect(page.getByText("Gửi booking cho nhà cung cấp").first()).toBeVisible({ timeout: 15_000 });
    await expect(page.getByText("Đã qua ngày dịch vụ").first()).toBeVisible();
    expect(errors.filter((e) => !e.includes("layout_mock_unmocked"))).toEqual([]);
  });
});

test.describe("390 x 844 phone (S308 inbox)", () => {
  test.use({ viewport: { width: 390, height: 844 }, colorScheme: "light", isMobile: true, hasTouch: true });

  test("the inbox fits the phone", async ({ page, baseURL }) => {
    const errors = await prepare(page, baseURL!);
    await page.goto("/b2b-desk", { waitUntil: "domcontentloaded" });
    await expect(rows(page).first()).toBeVisible({ timeout: 15_000 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(1);
    await page.screenshot({ path: path.join(OUT, "s308-b2b-desk-inbox-390.png"), fullPage: true });
    expect(errors.filter((e) => !e.includes("layout_mock_unmocked"))).toEqual([]);
  });
});
