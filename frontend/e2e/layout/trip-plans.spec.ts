// e2e/layout/trip-plans.spec.ts
// AA-996 (Figma audit slice 2) — trip plan commercial and list, at 1440 x 900 and 390 x 844 (light), against the
// production build with the Booking API mocked (same harness as layout.spec.ts; see playwright.config.ts for why the
// fake session is safe). Nothing is written: a non-GET call fails the test.
//
// Layout: no horizontal page scroll (document and <main>), the drawer never scrolls sideways, console clean, every
// API call answered. Behaviour the audit asked for:
//   - list: duration "N days / N-1 nights", the tour's places as the subtitle (never "No SKU"), the price matrix's
//     "from" price, row menu "Edit commercial" and "Edit in CIS ↗";
//   - commercial drawer: Operations contact select, read-only Included / Not included from CIS, the price chain and the
//     link to the tour's price versions (AA-1091), whose draft holds the price rows;
//   - detail: supplier, price from and the price matrix panel;
//   - AA-1327: the list opens on the Sellable segment (counts on the tabs), the detail on its Selling tab;
//   (AA-1046: the /cases/new check went with the page: a staff-made case was a B2C case.)
// Shots: $LAYOUT_SHOTS_DIR (default e2e/layout/results) as slice2-<name>-<width>.png.

import fs from "node:fs";
import path from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { answer, CHOICES_PLAN, CLOCK } from "./fixtures";
import { OUT } from "./paths";

type Collected = { unmocked: string[]; consoleErrors: string[]; writes: string[] };

const PIXEL = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII=", "base64");

function fakeAccessToken(): string {
  const b64 = (o: object) => Buffer.from(JSON.stringify(o)).toString("base64url");
  return `${b64({ alg: "none", typ: "JWT" })}.${b64({ token_use: "access", client_id: "layout-mock", sub: "u-layout", exp: 4102444800 })}.layout-mock`;
}

async function prepare(page: Page, baseURL: string): Promise<Collected> {
  const c: Collected = { unmocked: [], consoleErrors: [], writes: [] };
  const origin = new URL(baseURL).origin;
  await page.clock.setFixedTime(new Date(CLOCK));
  await page.context().addCookies([{ name: "bk_access", value: fakeAccessToken(), url: origin }]);
  page.on("console", (m) => {
    if (m.type() === "error") c.consoleErrors.push(m.text().slice(0, 300));
  });
  page.on("pageerror", (e) => c.consoleErrors.push(`pageerror: ${String(e).slice(0, 300)}`));
  await page.route("**/*", async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    if (url.origin === origin) {
      if (!url.pathname.startsWith("/api/booking/")) return route.continue();
      if (req.method() !== "GET") c.writes.push(`${req.method()} ${url.pathname}`);
      const a = answer(req.method(), url.pathname.slice("/api/booking/".length), url.searchParams);
      if (!a) {
        c.unmocked.push(`${req.method()} ${url.pathname}${url.search}`);
        return route.fulfill({ status: 501, json: { detail: "layout_mock_unmocked", message: "No fixture for this call." } });
      }
      return route.fulfill({ status: a.status, json: a.body });
    }
    if (req.resourceType() === "image") return route.fulfill({ status: 200, contentType: "image/png", body: PIXEL });
    return route.fulfill({ status: 204, body: "" });
  });
  return c;
}

async function open(page: Page, url: string, ready: string, c: Collected) {
  await page.goto(url, { waitUntil: "domcontentloaded" });
  try {
    await expect(page.locator(ready).first()).toBeVisible({ timeout: 15_000 });
  } catch (e) {
    const shown = (await page.locator("main").innerText({ timeout: 2_000 }).catch(() => "")).slice(0, 400);
    throw new Error(`${url}: not ready. unmocked=${JSON.stringify(c.unmocked)} console=${JSON.stringify(c.consoleErrors)} main="${shown}"\n${e}`);
  }
  await page.waitForTimeout(400);
}

async function fits(page: Page, c: Collected) {
  const m = await page.evaluate(() => {
    const se = document.scrollingElement as HTMLElement;
    const main = document.querySelector("main");
    const dialog = document.querySelector('[role="dialog"]') as HTMLElement | null;
    const scroller = dialog ? (Array.from(dialog.querySelectorAll("*")) as HTMLElement[]).find((el) => getComputedStyle(el).overflowY === "auto") : null;
    return {
      doc: se.scrollWidth - se.clientWidth,
      main: main ? main.scrollWidth - main.clientWidth : 0,
      dialogRight: dialog ? dialog.getBoundingClientRect().right - window.innerWidth : 0,
      dialogInner: scroller ? scroller.scrollWidth - scroller.clientWidth : 0,
    };
  });
  expect(c.unmocked, "every Booking API call has a fixture").toEqual([]);
  expect(c.consoleErrors, "console is clean").toEqual([]);
  expect(c.writes, "nothing is written").toEqual([]);
  expect(m.doc, "the page never scrolls sideways").toBeLessThanOrEqual(0);
  expect(m.main, "<main> never scrolls sideways").toBeLessThanOrEqual(0);
  expect(m.dialogRight, "the drawer stays inside the window").toBeLessThanOrEqual(1);
  expect(m.dialogInner, "the drawer body never scrolls sideways").toBeLessThanOrEqual(0);
}

async function shot(page: Page, name: string, width: number) {
  fs.mkdirSync(OUT, { recursive: true });
  await page.screenshot({ path: path.join(OUT, `slice2-${name}-${width}.png`) });
}

const PLAN = "tour-00002";

for (const width of [1440, 390] as const) {
  test.describe(`slice 2 at ${width}`, () => {
    test.use(
      width === 1440
        ? { viewport: { width, height: 900 }, colorScheme: "light" }
        : { viewport: { width, height: 844 }, colorScheme: "light", isMobile: true, hasTouch: true },
    );

    test(`trip plan list at ${width}: duration, places, from price`, async ({ page, baseURL }) => {
      const c = await prepare(page, baseURL!);
      await open(page, "/catalog/trip-plans", '[data-testid="kit-datatable-row"]', c);
      const text = await page.locator("main").innerText();
      expect(text).toMatch(/15 days\s+14 nights/); // two lines in the Duration cell
      expect(text).toContain("Hanoi · Ha Long Bay");
      expect(text).not.toContain("No SKU");
      // AA-1327: the list opens on Sellable (never on Not for sale), the segments carry their counts.
      await expect(page.getByRole("tab", { name: /^Sellable/ })).toHaveAttribute("aria-selected", "true");
      await expect(page.getByRole("tab", { name: /^Needs prices\s*96/ })).toBeVisible();
      await expect(page.getByRole("tab", { name: /^Not for sale\s*136/ })).toHaveAttribute("aria-selected", "false");
      await shot(page, "list", width);
      await fits(page, c);
      if (width === 1440) {
        expect(text).toContain("Sellable first");
        expect(text).toContain("12,485");
        await page.locator('button[aria-label^="Actions for"]').first().click();
        const menu = page.getByRole("menu");
        await expect(menu.getByRole("menuitem", { name: "Edit commercial" })).toBeVisible();
        await expect(menu.getByRole("menuitem", { name: "Edit in CIS ↗" })).toBeVisible();
        await shot(page, "list-menu", width);
        await page.keyboard.press("Escape");
      }
    });

    // AA-1091: prices change through price versions, never in this drawer: it shows the price chain and links to the
    // tour's Versions tab on Price setup, where a draft holds the price rows.
    test(`commercial drawer at ${width}: operations contact, inclusions, prices through versions`, async ({ page, baseURL }) => {
      const c = await prepare(page, baseURL!);
      await open(page, `/catalog/trip-plans/${PLAN}/commercial`, '[data-testid="price-versions-link"]', c);
      const drawer = page.getByRole("dialog");
      await expect(drawer.getByText("Operations contact", { exact: true })).toBeVisible(); // AA-1149: was "Supplier"
      await expect(drawer.locator("select").filter({ hasText: "No supplier" })).toHaveCount(1);
      await expect(drawer.getByText("Not included", { exact: true })).toBeVisible();
      await expect(drawer.getByTestId("price-chain")).toContainText("From price");
      await expect(drawer.getByTestId("price-row"), "no price is typed here").toHaveCount(0);
      await shot(page, "drawer", width);
      await fits(page, c);

      await drawer.getByRole("link", { name: "Open the price versions" }).click();
      await page.waitForURL((u) => `${u.pathname}${u.search}` === `/pricing/workbench?tour=${PLAN}&tab=versions`);
      const versions = page.getByTestId("versions-drawer");
      await versions.getByTestId("version-card").filter({ hasText: "v4" }).click(); // the viewer's draft
      const rows = page.getByTestId("version-draft").getByTestId("price-row");
      await expect(rows).toHaveCount(2);
      await page.getByRole("button", { name: "Add price row" }).click();
      await expect(rows).toHaveCount(3);
      await rows.last().scrollIntoViewIfNeeded();
      await shot(page, "version-new-row", width);
      await fits(page, c);
    });

    test(`trip plan detail at ${width}: supplier and price matrix panel`, async ({ page, baseURL }) => {
      const c = await prepare(page, baseURL!);
      await open(page, `/catalog/trip-plans/${PLAN}`, '[data-testid="price-matrix"]', c);
      // AA-1327: Booking-first, the Selling tab is the first and the default.
      await expect(page.getByRole("tab").first()).toHaveText(/Selling/);
      await expect(page.getByRole("tab", { name: "Selling" })).toHaveAttribute("aria-selected", "true");
      const text = await page.locator("main").innerText();
      expect(text).toContain("Red River Destination Management Company");
      expect(text).toContain("15 days / 14 nights");
      expect(text).toContain("11+ pax");
      await expect(page.getByTestId("price-matrix").locator("li")).toHaveCount(3);
      expect(text).toContain("margin 30.0 %"); // the first row is priced from its net cost
      await shot(page, "detail", width);
      await fits(page, c);
    });

    // AA-1455: the "DMCs & hotels" tab: N3 says selling is blocked by the pending operating DMC, the default DMC and the
    // hidden one, the agency override by agency name, one row per night and the night off the itinerary flagged.
    test(`trip plan DMCs and hotels at ${width}`, async ({ page, baseURL }) => {
      const c = await prepare(page, baseURL!);
      await open(page, `/catalog/trip-plans/${CHOICES_PLAN}?tab=choices`, '[data-testid="hotel-nights"]', c);
      await expect(page.getByRole("tab", { name: "DMCs & hotels" })).toHaveAttribute("aria-selected", "true");
      await expect(page.getByTestId("dmc-operator-blocked")).toContainText("SUP-001457 is not active (pending)");
      const dmcs = page.getByTestId("dmc-list");
      await expect(dmcs.locator("li").first()).toContainText("Default");
      await expect(dmcs.locator("li").nth(1)).toContainText("Hidden from agencies");
      await expect(page.getByTestId("dmc-overrides")).toContainText("only Invented Paper Kite Journeys");
      const nights = page.getByTestId("hotel-nights").locator("li");
      await expect(nights).toHaveCount(15); // nights 1..14 of a 15-day tour, then night 15 off the itinerary
      await expect(nights.first()).toContainText("Prices today");
      await expect(nights.last()).toContainText("Off the itinerary");
      await expect(page.getByTestId("hotel-overrides")).toBeVisible();
      await shot(page, "dmcs-hotels", width);
      await fits(page, c);
    });
  });
}
