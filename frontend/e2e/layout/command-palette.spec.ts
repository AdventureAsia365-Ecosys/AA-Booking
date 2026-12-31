// e2e/layout/command-palette.spec.ts
// AA-1293 / AA-1294 — the kit command palette and keys in the staff admin, against the same mocked API as layout.spec.ts
// (no real sign-in): a trip case and a page from Ctrl K, a page by its Vietnamese name, no search and no request for a
// person without trip cases, `[` in the `?` list and stopped by the switch, not listed in the compact window; desktop and
// phone, with axe. The palette's own rules are tested in AA-CIS-App (visual/kit-palette.spec.ts). `[` at 960: layout.spec.ts.
// Screenshots land in $LAYOUT_SHOTS_DIR/command-palette-*.png.

import path from "node:path";
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { answer, CLOCK } from "./fixtures";
import { OUT } from "./paths";

function fakeAccessToken(denied: string[]): string {
  const b64 = (o: object) => Buffer.from(JSON.stringify(o)).toString("base64url");
  return `${b64({ alg: "none", typ: "JWT" })}.${b64({ token_use: "access", client_id: "layout-mock", sub: "u-layout", exp: 4102444800, layout_denied: denied })}.layout-mock`;
}

type Seen = { errors: string[]; searches: string[] };

async function prepare(page: Page, baseURL: string, { denied = [] as string[], lang = "en" } = {}): Promise<Seen> {
  const seen: Seen = { errors: [], searches: [] };
  const origin = new URL(baseURL).origin;
  await page.clock.setFixedTime(new Date(CLOCK));
  await page.context().addCookies([
    { name: "bk_access", value: fakeAccessToken(denied), url: origin },
    { name: "bk_lang", value: lang, url: origin },
  ]);
  page.on("console", (m) => {
    if (m.type() === "error") seen.errors.push(m.text().slice(0, 300));
  });
  page.on("pageerror", (e) => seen.errors.push(`pageerror: ${String(e).slice(0, 300)}`));
  await page.route("**/*", async (route) => {
    const url = new URL(route.request().url());
    if (url.origin !== origin) return route.fulfill({ status: 204, body: "" });
    if (!url.pathname.startsWith("/api/booking/")) return route.continue();
    const p = url.pathname.slice("/api/booking/".length);
    if (p === "trip-cases" && url.searchParams.has("q")) seen.searches.push(url.searchParams.get("q")!);
    const a = answer(route.request().method(), p, url.searchParams);
    if (!a) return route.fulfill({ status: 501, json: { detail: "layout_mock_unmocked" } });
    return route.fulfill({ status: a.status, json: a.body });
  });
  return seen;
}

const palette = (page: Page) => page.getByRole("dialog", { name: /^(Global search|Tìm kiếm chung)$/ });
const box = (page: Page) => palette(page).getByRole("combobox");
const option = (page: Page, name: string | RegExp) => palette(page).getByRole("option", { name });
const list = (page: Page) => page.getByTestId("kit-shortcuts");
const sidebar = (page: Page) => page.getByTestId("admin-sidebar");

/** Opens the palette; the first tries may come before the shell hears its keys. */
async function open(page: Page) {
  await expect(async () => {
    if (!(await palette(page).isVisible())) await page.keyboard.press("Control+k");
    await expect(box(page)).toBeFocused({ timeout: 1_000 });
  }).toPass({ timeout: 20_000 });
}

async function openList(page: Page) {
  await expect(async () => {
    if (!(await list(page).isVisible())) await page.keyboard.press("?");
    await expect(list(page)).toBeVisible({ timeout: 1_000 });
  }).toPass({ timeout: 20_000 });
}

async function noAxeViolation(page: Page, selector: string) {
  const { violations } = await new AxeBuilder({ page }).include(selector).analyze();
  expect(violations.map((v) => `${v.id}: ${v.nodes[0]?.html}`)).toEqual([]);
}

for (const width of [1440, 390]) {
  test.describe(`palette at ${width}`, () => {
    test.use({ viewport: { width, height: 900 }, colorScheme: "light" });

    test("one letter searches no case; a case by its code opens with Enter", async ({ page, baseURL }) => {
      const seen = await prepare(page, baseURL!);
      await page.goto("/services", { waitUntil: "domcontentloaded" });
      await open(page);
      await box(page).fill("T");
      await expect(option(page, "Trip cases")).toBeVisible();
      await box(page).fill("TC-0");
      const cases = palette(page).getByRole("group", { name: "Trip cases" }).getByRole("option");
      await expect(cases.first()).toBeVisible();
      expect(seen.searches, "asked once, for the whole word").toEqual(["TC-0"]);
      await noAxeViolation(page, '[role="dialog"]');
      await page.screenshot({ path: path.join(OUT, `command-palette-${width}.png`) });
      const code = /TC-\d+/.exec((await cases.first().textContent())!)![0];
      await page.keyboard.press("Enter");
      await expect(palette(page)).toHaveCount(0);
      await expect(page).toHaveURL(new RegExp(`/cases/${code}$`));
    });

    test("in Vietnamese a page is found by either name", async ({ page, baseURL }) => {
      await prepare(page, baseURL!, { lang: "vi" });
      await page.goto("/services", { waitUntil: "domcontentloaded" });
      await expect(page.locator("html")).toHaveAttribute("lang", "vi");
      await open(page);
      for (const words of ["Trip cases", "Hồ sơ chuyến đi"]) {
        await box(page).fill(words);
        await expect(palette(page).getByRole("group", { name: "Trang" }).getByRole("option", { name: "Hồ sơ chuyến đi" })).toBeVisible();
      }
      await page.keyboard.press("Enter");
      await expect(page).toHaveURL(/\/cases$/);
    });
  });
}

test.describe("who gets what, and the keys", () => {
  test.use({ viewport: { width: 1440, height: 900 }, colorScheme: "light" });

  test("without trip cases: no such page, no source, no request", async ({ page, baseURL }) => {
    const seen = await prepare(page, baseURL!, { denied: ["trip_case.read"] });
    await page.goto("/services", { waitUntil: "domcontentloaded" });
    await open(page);
    await expect(box(page)).toHaveAttribute("placeholder", "Search pages…");
    await box(page).fill("trip cases");
    await page.waitForTimeout(600); // longer than the typing pause: a request would have left by now
    await expect(option(page, "Trip cases")).toHaveCount(0);
    await box(page).fill("services");
    await expect(option(page, /Services/).first()).toBeVisible();
    expect(seen.searches).toEqual([]);
  });

  test("Escape closes it, and nothing creates a case", async ({ page, baseURL }) => {
    const seen = await prepare(page, baseURL!);
    await page.goto("/services", { waitUntil: "domcontentloaded" });
    await open(page);
    await expect(palette(page).getByRole("group", { name: "Actions" }).getByRole("option")).toHaveText([/Keyboard shortcuts/]);
    await page.keyboard.press("Escape");
    await expect(palette(page)).toHaveCount(0);
    expect(seen.errors, "console is clean").toEqual([]);
  });

  test("[ folds the sidebar, stands in the ? list, and the switch stops it", async ({ page, baseURL }) => {
    await prepare(page, baseURL!);
    await page.goto("/services", { waitUntil: "domcontentloaded" });
    await openList(page);
    await expect(list(page)).toContainText("Collapse or expand the sidebar");
    await noAxeViolation(page, '[data-testid="kit-shortcuts"]');
    await page.keyboard.press("[");
    await expect(sidebar(page), "not under a dialog").toHaveAttribute("data-collapsed", "false");
    await page.keyboard.press("Escape");
    await expect(list(page)).toHaveCount(0);
    await page.keyboard.press("[");
    await expect(sidebar(page)).toHaveAttribute("data-collapsed", "true");
    await page.keyboard.press("[");
    await expect(sidebar(page)).toHaveAttribute("data-collapsed", "false");

    await openList(page);
    await list(page).getByRole("switch", { name: "Single-key shortcuts" }).click();
    await page.keyboard.press("Escape");
    await expect(list(page)).toHaveCount(0);
    await page.keyboard.press("[");
    await open(page); // Ctrl K still works, so the key before it was heard and ignored
    await expect(sidebar(page)).toHaveAttribute("data-collapsed", "false");
  });

  test("the compact window does not list [", async ({ page, baseURL }) => {
    await page.setViewportSize({ width: 960, height: 900 });
    await prepare(page, baseURL!);
    await page.goto("/services", { waitUntil: "domcontentloaded" });
    await openList(page);
    await expect(list(page)).not.toContainText("Collapse or expand the sidebar");
  });
});
