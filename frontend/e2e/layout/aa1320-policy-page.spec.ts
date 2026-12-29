// e2e/layout/aa1320-policy-page.spec.ts
// AA-1320 — Pricing > Policy as a short settings page, against the mocked API of layout.spec.ts with a listing of the
// real size (98 parameters in 15 sections, 23 in Operations, long texts, 3 open changes). At 1440 x 900 every section
// stays under 4,000 px of <main> (the frame scrolls, not the document), in English and Vietnamese. Also: the rail by
// keyboard and the phone Select, the planned fold, a search that reaches a planned parameter, a section chosen while a
// search is typed, the failed load with Retry, and axe on a section with its fold and a row's Details open.

import fs from "node:fs";
import path from "node:path";
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { SECTIONS, type PolicyListing, type PolicyParam, type Section } from "../../lib/api/policyParams";
import { answer, CLOCK } from "./fixtures";
import { OUT } from "./paths";

const LIMIT = 4000;
const SIZES: Record<Section, number> = {
  quotes: 4, prices: 12, surcharges: 4, payments: 5, holds: 5, desk: 5, travellers: 2, departures: 3, operations: 23,
  agency_billing: 2, rounding: 1, retention: 11, security: 8, ops: 2, hotels: 11,
};
const PLANNED: Partial<Record<Section, number>> = { quotes: 1, prices: 4, surcharges: 4, payments: 3 };
const TOTAL = Object.values(SIZES).reduce((a, b) => a + b, 0);
const WHAT = "What this value controls on the quotes, tariffs and trip cases staff work with, where its effect shows first, and which other value on this page is read together with it before a reminder is sent.";

function realSize(): PolicyListing {
  const base = answer("GET", "pricing/policy", new URLSearchParams())!.body as PolicyListing;
  const plain = base.items.find((p) => p.key === "b2b_hold_hours")!;
  const planned = base.items.find((p) => p.key === "tariff_year_start")!;
  // One of each: a pending change, another maker's draft, the viewer's own draft.
  const open = base.items.filter((p) => p.open).slice(0, 3).map((p) => p.open!);
  const items = SECTIONS.flatMap((section) =>
    Array.from({ length: SIZES[section] }, (_, i): PolicyParam => {
      const isPlanned = i < (PLANNED[section] ?? 0);
      const key = `${section}_invented_parameter_${i + 1}`;
      const from = isPlanned ? planned : plain;
      const change = section === "operations" && i < open.length ? { ...open[i], key, id: `open-${i}` } : null;
      return {
        ...from, key, section, open: change,
        label: `Invented ${section.replace("_", " ")} parameter number ${i + 1} with a rather long name`,
        guide: { en: { ...from.guide!.en!, what: WHAT }, vi: { ...from.guide!.vi!, what: WHAT } },
      };
    }));
  return { ...base, items, pending: 1 };
}

function fakeAccessToken(): string {
  const b64 = (o: object) => Buffer.from(JSON.stringify(o)).toString("base64url");
  return `${b64({ alg: "none", typ: "JWT" })}.${b64({ token_use: "access", client_id: "layout-mock", sub: "u-layout", exp: 4102444800 })}.layout-mock`;
}

type Seen = { lists: number; fail: boolean; unmocked: string[]; consoleErrors: string[] };

async function prepare(page: Page, baseURL: string, lang: "en" | "vi" = "en"): Promise<Seen> {
  const seen: Seen = { lists: 0, fail: false, unmocked: [], consoleErrors: [] };
  const origin = new URL(baseURL).origin;
  const listing = realSize();
  await page.clock.setFixedTime(new Date(CLOCK));
  await page.context().addCookies([
    { name: "bk_access", value: fakeAccessToken(), url: origin },
    { name: "bk_lang", value: lang, url: origin },
  ]);
  page.on("console", (m) => {
    if (m.type() === "error") seen.consoleErrors.push(m.text().slice(0, 300));
  });
  page.on("pageerror", (e) => seen.consoleErrors.push(`pageerror: ${String(e).slice(0, 300)}`));
  await page.route("**/*", async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    if (url.origin !== origin) return route.fulfill({ status: 204, body: "" });
    if (!url.pathname.startsWith("/api/booking/")) return route.continue();
    const at = url.pathname.slice("/api/booking/".length);
    if (req.method() === "GET" && at === "pricing/policy") {
      seen.lists += 1;
      if (seen.fail) return route.fulfill({ status: 500, json: { detail: "internal_error", message: "Invented failure" } });
      return route.fulfill({ status: 200, json: listing });
    }
    const a = answer(req.method(), at, url.searchParams);
    if (!a) {
      seen.unmocked.push(`${req.method()} ${url.pathname}${url.search}`);
      return route.fulfill({ status: 501, json: { detail: "layout_mock_unmocked", message: "No fixture for this call." } });
    }
    return route.fulfill({ status: a.status, json: a.body });
  });
  return seen;
}

const rows = (page: Page) => page.locator('[data-testid^="policy-row-"]');
const section = (page: Page, key: Section) => page.getByTestId(`policy-section-${key}`);
const fold = (page: Page) => page.getByTestId("policy-planned").getByRole("button", { name: /^(Planned|Dự kiến) \(/ });
const box = (page: Page) => page.getByTestId("policy-search-input");

async function sizes(page: Page) {
  return page.evaluate(() => {
    const main = document.querySelector("main")!;
    const doc = document.scrollingElement!;
    return { height: main.scrollHeight, mainOver: main.scrollWidth - main.clientWidth, docOver: doc.scrollWidth - doc.clientWidth };
  });
}

async function shot(page: Page, name: string) {
  fs.mkdirSync(OUT, { recursive: true });
  await page.screenshot({ path: path.join(OUT, `aa1320-page-${name}.png`) });
}

const VIEWPORTS = [
  { name: "1440", viewport: { width: 1440, height: 900 }, mobile: false },
  { name: "390", viewport: { width: 390, height: 844 }, mobile: true },
];

for (const v of VIEWPORTS) {
  test.describe(`AA-1320 policy page at ${v.name}`, () => {
    test.use({ viewport: v.viewport, colorScheme: "light", isMobile: v.mobile, hasTouch: v.mobile });

    for (const lang of ["en", "vi"] as const) {
      test(`every section shows its parameters, together all of them (${lang}, ${v.name})`, async ({ page, baseURL }) => {
        const seen = await prepare(page, baseURL!, lang);
        const found = new Set<string>();
        await page.goto("/pricing/policy", { waitUntil: "domcontentloaded" });
        await expect(section(page, "quotes")).toBeVisible();
        await expect(page.getByTestId("param-pending-row")).toHaveCount(1);
        await expect(page.getByTestId("param-drafts-row")).toHaveCount(2);
        for (const key of SECTIONS) {
          if (v.mobile) await page.getByTestId("policy-section-pick").getByRole("combobox").selectOption(key);
          else await page.getByTestId("policy-rail").locator(`a[href$="section=${key}"]`).click();
          await expect(section(page, key)).toBeVisible();
          await expect(page.locator('[data-testid^="policy-section-"]:not([data-testid="policy-section-pick"])')).toHaveCount(1);
          const closed = await sizes(page);
          if (PLANNED[key]) await fold(page).click();
          await expect(rows(page)).toHaveCount(SIZES[key]);
          for (const id of await rows(page).evaluateAll((els) => els.map((e) => e.getAttribute("data-testid")!))) found.add(id);
          const m = await sizes(page);
          if (!v.mobile) {
            expect(closed.height, `${key}: height of the page`).toBeLessThan(LIMIT);
            expect(m.height, `${key}: height with the planned values open`).toBeLessThan(LIMIT);
          }
          expect(m.mainOver, `${key}: no sideways scroll`).toBeLessThanOrEqual(0);
          expect(m.docOver, `${key}: no sideways scroll`).toBeLessThanOrEqual(0);
          if (key === "operations" || key === "surcharges") await shot(page, `${key}-${lang}-${v.name}`);
        }
        expect(found.size).toBe(TOTAL);
        expect(seen.lists, "choosing a section reads nothing again").toBe(1);
        expect(seen.unmocked).toEqual([]);
        expect(seen.consoleErrors).toEqual([]);
      });
    }

    test(`the planned values are closed, then open with their reason (${v.name})`, async ({ page, baseURL }) => {
      await prepare(page, baseURL!);
      await page.goto("/pricing/policy?section=surcharges", { waitUntil: "domcontentloaded" });
      await expect(section(page, "surcharges")).toContainText("Nothing here is used yet.");
      await expect(fold(page)).toHaveAttribute("aria-expanded", "false");
      await expect(rows(page)).toHaveCount(0);
      await fold(page).click();
      await expect(fold(page)).toHaveAttribute("aria-expanded", "true");
      await expect(rows(page)).toHaveCount(4);
      await expect(page.getByTestId("policy-enforced-surcharges_invented_parameter_1")).toContainText("Not enforced yet: The feature that reads this value");
      // Another section starts closed again.
      await page.goto("/pricing/policy?section=no_such_section", { waitUntil: "domcontentloaded" });
      await expect(section(page, "quotes")).toBeVisible();
      await expect(fold(page)).toHaveText("Planned (1)");
      await expect(rows(page)).toHaveCount(3);
    });

    test(`a search shows every match, planned ones too, and a section ends it (${v.name})`, async ({ page, baseURL }) => {
      await prepare(page, baseURL!);
      await page.goto("/pricing/policy?q=invented_parameter_4", { waitUntil: "domcontentloaded" });
      await expect(page.getByTestId("policy-row-surcharges_invented_parameter_4")).toBeVisible();
      await expect(page.getByTestId("policy-row-operations_invented_parameter_4")).toBeVisible();
      await expect(page.locator('[data-testid="policy-rail"] [aria-current]')).toHaveCount(0);
      const pick = page.getByTestId("policy-section-pick").getByRole("combobox");
      if (v.mobile) {
        await expect(pick).toHaveValue("");
        await pick.selectOption("retention");
      } else await page.getByTestId("policy-rail").getByRole("link", { name: "Data retention" }).click();
      await expect(section(page, "retention")).toBeVisible();
      await expect(section(page, "operations")).toHaveCount(0);
      await expect(box(page)).toHaveValue("");
      await expect(page).toHaveURL(/\/pricing\/policy\?section=retention$/);

      // Words typed just before a section is chosen do not come back.
      await box(page).fill("parameter_2");
      if (v.mobile) await pick.selectOption("security");
      else await page.getByTestId("policy-rail").getByRole("link", { name: "Staff sign-in" }).click();
      await expect(section(page, "security")).toBeVisible();
      await page.waitForTimeout(700); // longer than the search's 300 ms
      await expect(page).toHaveURL(/\/pricing\/policy\?section=security$/);
      await expect(box(page)).toHaveValue("");

      // A search from a section and back: the section is still there.
      await box(page).fill("no such words");
      await expect(page.getByTestId("policy-search-count")).toContainText("No parameter matches");
      await expect(rows(page)).toHaveCount(0);
      await box(page).fill("");
      await expect(section(page, "security")).toBeVisible();
      await expect(rows(page)).toHaveCount(SIZES.security);
    });

    test(`a failed load says so, Retry loads the page (${v.name})`, async ({ page, baseURL }) => {
      const seen = await prepare(page, baseURL!);
      seen.fail = true;
      await page.goto("/pricing/policy?section=desk", { waitUntil: "domcontentloaded" });
      const state = page.getByTestId("policy-list-state");
      const retry = state.getByRole("button", { name: "Retry" });
      await expect(retry).toBeVisible({ timeout: 20_000 });
      await expect(rows(page)).toHaveCount(0);
      seen.fail = false;
      await retry.click();
      await expect(section(page, "desk")).toBeVisible();
      await expect(state).toHaveCount(0);
    });

    test(`axe: an open fold, a row's Details (${v.name})`, async ({ page, baseURL }) => {
      await prepare(page, baseURL!);
      await page.goto("/pricing/policy?section=prices", { waitUntil: "domcontentloaded" });
      await fold(page).click();
      const row = page.getByTestId("policy-row-prices_invented_parameter_5");
      const details = row.getByRole("button", { name: "Details" });
      await details.click();
      await expect(details).toHaveAttribute("aria-expanded", "true");
      const open = page.getByTestId("policy-details-prices_invented_parameter_5");
      for (const text of ["prices_invented_parameter_5", "v1 · since", "Pricing lead", "In use", "When to change it"]) await expect(open).toContainText(text);
      await shot(page, `details-${v.name}`);
      const axe = await new AxeBuilder({ page }).include('[data-testid="policy-sections"]').analyze();
      expect(axe.violations.map((x) => `${x.id}: ${x.nodes[0].html.slice(0, 200)}`)).toEqual([]);
      await open.getByRole("button", { name: "History" }).click();
      await expect(page.getByTestId("policy-history")).toBeVisible();
    });
  });
}

test.describe("AA-1320 policy page, the rail", () => {
  test.use({ viewport: { width: 1440, height: 900 }, colorScheme: "light" });

  test("works by keyboard, keeps the focus and starts the next section at its top", async ({ page, baseURL }) => {
    await prepare(page, baseURL!);
    await page.goto("/pricing/policy?section=operations", { waitUntil: "domcontentloaded" });
    const rail = page.getByRole("navigation", { name: "Sections" });
    const current = rail.locator('[aria-current="true"]');
    await expect(current).toContainText("Operations reminders");
    await expect(current).toContainText("3 waiting");
    await expect(rail.getByRole("link", { name: "Surcharges after confirmation" })).toContainText("Planned");
    await expect(page.getByTestId("policy-section-pick")).toBeHidden();

    await rows(page).last().scrollIntoViewIfNeeded();
    const next = rail.getByRole("link", { name: "Agency invoices" });
    await next.focus();
    await page.keyboard.press("Enter");
    await expect(section(page, "agency_billing")).toBeVisible();
    await expect(next).toBeFocused();
    await expect(current).toContainText("Agency invoices");
    await expect(rows(page).first()).toBeInViewport();
  });

  for (const width of [1024, 1280]) {
    test(`the rail and the rows fit at ${width}`, async ({ page, baseURL }) => {
      await page.setViewportSize({ width, height: 800 });
      await prepare(page, baseURL!);
      await page.goto("/pricing/policy?section=operations", { waitUntil: "domcontentloaded" });
      await expect(rows(page)).toHaveCount(SIZES.operations);
      await expect(page.getByTestId("policy-rail")).toBeVisible();
      const m = await sizes(page);
      expect(m.mainOver).toBeLessThanOrEqual(0);
      expect(m.docOver).toBeLessThanOrEqual(0);
      await shot(page, `operations-en-${width}`);
    });
  }
});
