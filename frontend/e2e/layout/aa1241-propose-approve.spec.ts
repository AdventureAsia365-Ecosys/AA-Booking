// e2e/layout/aa1241-propose-approve.spec.ts
// AA-1241 (S300 UI audit P2-08, Booking batch B5 P1, decision D4) — one maker-checker style on the Pricing pages,
// against the same mocked API as layout.spec.ts (fixtures.ts). Every write would be an unmocked call, so the test opens
// each step, checks its words, cancels it, and asserts 0 write requests were sent:
//   - Pricing rules: the pending rule sits in the "Waiting for approval" band above the table; its Reject opens the kit
//     confirm with a required reason; "New rule" opens the ProposeDrawer ("Propose a pricing rule", the object band,
//     "What changes", who approves, "Submit for approval").
//   - Policy > Cancellation fees: the pending schedule sits in its own band.
//   - Agency tiers > Agencies: a tier move is an undoable change (the select shows the new tier, the toast offers Undo,
//     nothing is sent before the toast closes; Undo puts the tier back); setting the select back to the stored tier
//     cancels the move, so nothing is sent when the earlier toast times out.
//   - Agency tiers > Tiers: the pending tier discount waits in its band (Approve behind the kit confirm), and the
//     table has no Approve button of its own.
//   - Policy > Parameters: the pending parameter change waits in its band; Reject asks for a reason of at most 300
//     characters (the API's limit).
// At 1440 x 900 and 390 x 844: the drawer fits, the page never scrolls sideways, the console stays clean. Screenshots
// (desktop and phone) go to e2e/layout/results/aa1241-*.png.

import fs from "node:fs";
import path from "node:path";
import { expect, test, type Locator, type Page } from "@playwright/test";
import { answer, CLOCK } from "./fixtures";
import { OUT } from "./paths";

function fakeAccessToken(): string {
  const b64 = (o: object) => Buffer.from(JSON.stringify(o)).toString("base64url");
  return `${b64({ alg: "none", typ: "JWT" })}.${b64({ token_use: "access", client_id: "layout-mock", sub: "u-layout", exp: 4102444800 })}.layout-mock`;
}

type Seen = { unmocked: string[]; writes: string[]; consoleErrors: string[] };

async function prepare(page: Page, baseURL: string): Promise<Seen> {
  const seen: Seen = { unmocked: [], writes: [], consoleErrors: [] };
  const origin = new URL(baseURL).origin;
  await page.clock.setFixedTime(new Date(CLOCK));
  await page.context().addCookies([{ name: "bk_access", value: fakeAccessToken(), url: origin }]);
  page.on("console", (m) => {
    if (m.type() === "error") seen.consoleErrors.push(m.text().slice(0, 300));
  });
  page.on("pageerror", (e) => seen.consoleErrors.push(`pageerror: ${String(e).slice(0, 300)}`));
  await page.route("**/*", async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    if (url.origin === origin) {
      if (!url.pathname.startsWith("/api/booking/")) return route.continue();
      if (req.method() !== "GET") seen.writes.push(`${req.method()} ${url.pathname}`);
      const a = answer(req.method(), url.pathname.slice("/api/booking/".length), url.searchParams);
      if (!a) {
        seen.unmocked.push(`${req.method()} ${url.pathname}${url.search}`);
        return route.fulfill({ status: 501, json: { detail: "layout_mock_unmocked", message: "No fixture for this call." } });
      }
      return route.fulfill({ status: a.status, json: a.body });
    }
    return route.fulfill({ status: 204, body: "" });
  });
  return seen;
}

async function fits(page: Page, box: Locator) {
  const vw = page.viewportSize()!.width;
  // The drawer slides in (0.18 s): measure once it has settled.
  await expect.poll(async () => {
    const b = await box.boundingBox();
    return b ? b.x >= 0 && b.x + b.width <= vw + 0.5 : false;
  }, { message: "on screen", timeout: 5_000 }).toBe(true);
  const m = await page.evaluate(() => {
    const se = document.scrollingElement as HTMLElement;
    const main = document.querySelector("main");
    return { doc: se.scrollWidth - se.clientWidth, main: main ? main.scrollWidth - main.clientWidth : 0 };
  });
  expect(m.doc, "the page never scrolls sideways").toBeLessThanOrEqual(0);
  expect(m.main, "<main> never scrolls sideways").toBeLessThanOrEqual(0);
}

async function shot(page: Page, name: string) {
  fs.mkdirSync(OUT, { recursive: true });
  await page.screenshot({ path: path.join(OUT, `${name}.png`) });
}

const VIEWPORTS = [
  { name: "1440", viewport: { width: 1440, height: 900 }, mobile: false },
  { name: "390", viewport: { width: 390, height: 844 }, mobile: true },
];

for (const v of VIEWPORTS) {
  test.describe(`AA-1241 propose / approve at ${v.name}`, () => {
    test.use({ viewport: v.viewport, colorScheme: "light", isMobile: v.mobile, hasTouch: v.mobile });

    test(`pricing rules: the pending band and the propose drawer (${v.name})`, async ({ page, baseURL }) => {
      const seen = await prepare(page, baseURL!);
      await page.goto("/pricing/rules", { waitUntil: "domcontentloaded" });
      const band = page.getByTestId("rules-pending");
      await expect(band).toBeVisible({ timeout: 15_000 });
      await expect(band).toContainText("Waiting for approval (1)");
      await expect(band).toContainText("target 30%");
      await shot(page, `aa1241-rules-band-${v.name}-light`);

      // A second person's Reject: the kit confirm names the rule and asks for a reason.
      await band.getByRole("button", { name: "Reject" }).click();
      const confirm = page.getByTestId("rules-pending-confirm");
      await expect(confirm).toBeVisible();
      await expect(confirm).toContainText("Reject this proposal?");
      await expect(confirm).toContainText("Its day stays taken");
      await expect(confirm.getByRole("button", { name: "Reject" })).toBeDisabled();
      await confirm.getByRole("button", { name: "Cancel" }).click();
      await expect(confirm).toHaveCount(0);

      // The propose drawer.
      await page.locator("main").getByRole("button", { name: "New rule" }).click();
      const drawer = page.getByTestId("propose-drawer");
      await expect(drawer).toBeVisible();
      await expect(drawer).toContainText("Propose a pricing rule");
      await expect(drawer).toContainText("What changes");
      await expect(drawer).toContainText("Another staff member with pricing rights approves it");
      await expect(drawer.getByRole("button", { name: "Submit for approval" })).toBeVisible();
      await expect(drawer).not.toContainText("Save as pending");
      await fits(page, drawer);
      await shot(page, `aa1241-rules-propose-${v.name}-light`);
      await drawer.getByRole("button", { name: "Cancel" }).click();
      await expect(drawer).toHaveCount(0);

      expect(seen.writes, "nothing is written").toEqual([]);
      expect(seen.unmocked).toEqual([]);
      expect(seen.consoleErrors).toEqual([]);
    });

    test(`cancellation fees: the pending schedule waits in its band (${v.name})`, async ({ page, baseURL }) => {
      const seen = await prepare(page, baseURL!);
      await page.goto("/pricing/policy?tab=cancellation", { waitUntil: "domcontentloaded" });
      const band = page.getByTestId("cancellation-pending");
      await expect(band).toBeVisible({ timeout: 15_000 });
      await expect(band).toContainText("B2B FIT cancellation scale");
      await expect(band.getByRole("button", { name: "Approve" })).toBeVisible();
      await shot(page, `aa1241-cancellation-band-${v.name}-light`);
      expect(seen.writes).toEqual([]);
      expect(seen.consoleErrors).toEqual([]);
    });

    test(`agency tiers: a tier move is undoable and sends nothing before the toast closes (${v.name})`, async ({ page, baseURL }) => {
      const seen = await prepare(page, baseURL!);
      await page.goto("/pricing/agency-tiers?tab=agencies", { waitUntil: "domcontentloaded" });
      const select = page.locator("main").getByRole("combobox", { name: /^Tier of / }).first();
      await expect(select).toBeVisible({ timeout: 15_000 });
      const before = await select.inputValue();
      const other = await select.evaluate((el, cur) => Array.from((el as HTMLSelectElement).options).map((o) => o.value).find((x) => x !== cur) ?? "", before);
      await select.selectOption(other);
      await expect(select).toHaveValue(other);
      const undo = page.getByRole("button", { name: "Undo" });
      await expect(undo).toBeVisible();
      await shot(page, `aa1241-tier-undo-${v.name}-light`);
      expect(seen.writes, "nothing is sent while Undo is offered").toEqual([]);
      await undo.click();
      await expect(select).toHaveValue(before);
      expect(seen.writes, "Undo sends nothing").toEqual([]);
      expect(seen.consoleErrors).toEqual([]);
    });

    test(`agency tiers: setting the tier back before the toast closes writes nothing (${v.name})`, async ({ page, baseURL }) => {
      const seen = await prepare(page, baseURL!);
      await page.goto("/pricing/agency-tiers?tab=agencies", { waitUntil: "domcontentloaded" });
      const select = page.locator("main").getByRole("combobox", { name: /^Tier of / }).first();
      await expect(select).toBeVisible({ timeout: 15_000 });
      const before = await select.inputValue();
      const other = await select.evaluate((el, cur) => Array.from((el as HTMLSelectElement).options).map((o) => o.value).find((x) => x !== cur) ?? "", before);
      await select.selectOption(other);
      await expect(page.getByRole("button", { name: "Undo" })).toBeVisible();
      await select.selectOption(before);
      await expect(select).toHaveValue(before);
      // the first toast closes after 6 s: its commit must not write the abandoned tier
      await page.waitForTimeout(7_000);
      expect(seen.writes, "the abandoned move is never sent").toEqual([]);
      await expect(select).toHaveValue(before);
      expect(seen.consoleErrors).toEqual([]);
    });

    test(`agency tiers: the pending discount waits in its band, the table has no Approve (${v.name})`, async ({ page, baseURL }) => {
      const seen = await prepare(page, baseURL!);
      await page.goto("/pricing/agency-tiers", { waitUntil: "domcontentloaded" });
      const band = page.getByTestId("discount-pending");
      await expect(band).toBeVisible({ timeout: 15_000 });
      await expect(band).toContainText("Waiting for approval (1)");
      await expect(page.locator("main table").getByRole("button", { name: /^Approve/ })).toHaveCount(0);
      await band.getByRole("button", { name: "Approve" }).click();
      const confirm = page.getByTestId("discount-pending-confirm");
      await expect(confirm).toBeVisible();
      await expect(confirm).toContainText("Quotes priced on or after its day use it.");
      await confirm.getByRole("button", { name: "Cancel" }).click();
      await shot(page, `aa1241-discount-band-${v.name}-light`);
      expect(seen.writes).toEqual([]);
      expect(seen.unmocked).toEqual([]);
      expect(seen.consoleErrors).toEqual([]);
    });

    test(`policy parameters: the pending change waits in its band; Reject takes the API's reason limit (${v.name})`, async ({ page, baseURL }) => {
      const seen = await prepare(page, baseURL!);
      await page.goto("/pricing/policy", { waitUntil: "domcontentloaded" });
      const band = page.getByTestId("param-pending");
      await expect(band).toBeVisible({ timeout: 15_000 });
      await expect(band).toContainText("Shorter quotes in the high season");
      await band.getByRole("button", { name: "Reject" }).click();
      const confirm = page.getByTestId("param-pending-confirm");
      await expect(confirm).toBeVisible();
      await expect(confirm.getByRole("textbox")).toHaveAttribute("maxlength", "300");
      await confirm.getByRole("button", { name: "Cancel" }).click();
      expect(seen.writes).toEqual([]);
      expect(seen.unmocked).toEqual([]);
      expect(seen.consoleErrors).toEqual([]);
    });
  });
}
