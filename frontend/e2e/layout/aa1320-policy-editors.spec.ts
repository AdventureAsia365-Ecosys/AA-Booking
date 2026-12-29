// e2e/layout/aa1320-policy-editors.spec.ts
// AA-1320 — Pricing > Policy: every value type has a typed editor in the Change drawer, against the mocked API of
// layout.spec.ts (fixtures.ts). At 1440 x 900 and 390 x 844, one parameter per type: the drawer shows the value in force
// without a free-text box for it (only the reason, the date and the one-domain field are text), an edit sends exactly
// the JSON the API stores, and an unfinished row, a missing part of a day or a currency that is not enabled sends
// nothing. Typed changes are asked about before Escape closes the drawer.
// Also here: a dialog opened from a table card on a phone starts its text at the left (app/globals.css).

import fs from "node:fs";
import path from "node:path";
import { expect, test, type Locator, type Page } from "@playwright/test";
import { answer, CLOCK } from "./fixtures";
import { OUT } from "./paths";

const DAY = CLOCK.slice(0, 10);
const REASON = "Invented reason for the check";

function fakeAccessToken(permissions: string[]): string {
  const b64 = (o: object) => Buffer.from(JSON.stringify(o)).toString("base64url");
  return `${b64({ alg: "none", typ: "JWT" })}.${b64({ token_use: "access", client_id: "layout-mock", sub: "u-layout", exp: 4102444800, layout_permissions: permissions })}.layout-mock`;
}

type Seen = { proposals: unknown[]; unmocked: string[]; consoleErrors: string[] };

async function prepare(page: Page, baseURL: string, permissions: string[] = []): Promise<Seen> {
  const seen: Seen = { proposals: [], unmocked: [], consoleErrors: [] };
  const origin = new URL(baseURL).origin;
  await page.clock.setFixedTime(new Date(CLOCK));
  await page.context().addCookies([{ name: "bk_access", value: fakeAccessToken(permissions), url: origin }]);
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
    if (req.method() === "POST" && at === "pricing/policy") {
      seen.proposals.push(req.postDataJSON());
      return route.fulfill({ status: 201, json: { id: "pp-new", status: "pending" } });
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

async function open(page: Page, key: string): Promise<Locator> {
  await page.getByTestId(`policy-change-${key}`).filter({ visible: true }).getByRole("button", { name: "Change" }).click();
  const drawer = page.getByTestId("propose-drawer");
  await expect(drawer).toBeVisible();
  return drawer;
}

async function submit(drawer: Locator) {
  await drawer.getByLabel("Reason").fill(REASON);
  await drawer.getByRole("button", { name: "Submit for approval" }).click();
}

const number = (d: Locator, name: string) => d.getByRole("spinbutton", { name, exact: true });
const add = (d: Locator) => d.getByTestId("policy-add").click();

type Case = { type: string; key: string; edit: (d: Locator) => Promise<unknown>; value: unknown; text?: string };

const CASES: Case[] = [
  { type: "integer", key: "b2b_hold_hours", edit: (d) => number(d, "New value").fill("24"), value: 24 },
  { type: "decimal, a comma", key: "surcharge_fx_threshold_pct", edit: (d) => number(d, "New value").fill("7,5"), value: "7.5" },
  { type: "boolean", key: "provisional_cis_ref_quotable", edit: (d) => d.getByLabel("New value").selectOption({ label: "Yes" }), value: true },
  { type: "code", key: "hotel_night_default_board", edit: (d) => d.getByLabel("New value").selectOption("HB"), value: "HB" },
  {
    type: "month_day", key: "tariff_year_start", value: "02-29",
    edit: async (d) => {
      await d.getByLabel("Month").selectOption({ label: "February" });
      await d.getByLabel("Day", { exact: true }).selectOption("29");
    },
  },
  {
    type: "month_days", key: "gala_dinner_days", value: ["01-01", "12-24"],
    edit: async (d) => {
      await d.getByLabel("Month").selectOption({ label: "January" });
      await d.getByLabel("Day", { exact: true }).selectOption("1");
      await add(d);
      await d.getByRole("button", { name: "Remove 12-31" }).click();
    },
  },
  { type: "codes", key: "surcharge_causes", edit: (d) => d.getByRole("checkbox", { name: "Fuel" }).check(), value: ["fuel", "fx", "tax"] },
  {
    // the stored code never shows: the value in force, the range and the choices are words
    type: "code in words", key: "b2b_cancel_fee_rule", value: "supplier_plus_policy",
    edit: async (d) => {
      await expect(d).toContainText("The higher of the two fees");
      await expect(d).not.toContainText("max_policy_or_supplier");
      await d.getByLabel("New value").selectOption({ label: "Supplier fees plus our own fee" });
    },
  },
  {
    type: "codes, staff roles by name", key: "contract_expiry_mail_roles", value: ["admin", "contracting", "sales"],
    edit: async (d) => {
      await expect(d.getByRole("checkbox", { name: "Product & operations" })).toBeChecked();
      await expect(d).not.toContainText("content_creator");
      await d.getByRole("checkbox", { name: "B2B desk" }).check();
    },
  },
  {
    type: "integers", key: "agency_reminder_steps_days", value: [1, 3, 14],
    edit: async (d) => {
      await d.getByRole("button", { name: "Remove 7" }).click();
      await number(d, "Number to add").fill("3");
      await number(d, "Number to add").press("Enter");
    },
  },
  {
    type: "domains", key: "free_mail_domains", value: ["alpha.example", "mail.example", "post.example"], text: "Domain name to add",
    edit: async (d) => {
      const box = d.getByRole("textbox", { name: "Domain name to add" });
      await box.fill("alpha");
      await expect(d.getByTestId("policy-value")).toContainText("Not a domain name");
      await box.fill("@Alpha.example");
      await add(d);
    },
  },
  {
    type: "pax_bands", key: "price_pax_bands", value: [[1, 1], [2, 2], [3, 5], [6, 7], [8, 8], [9, null]],
    edit: async (d) => {
      await number(d, "Band 3: to").fill("5");
      await add(d);
    },
  },
  {
    type: "amount_map by currency", key: "rounding_increment_by_currency", value: { AUD: "5", EUR: "5", GBP: "5", SGD: "5", USD: "2.5" },
    edit: async (d) => {
      await expect(d.getByTestId("policy-value").getByRole("spinbutton")).toHaveCount(1);
      await expect(d.getByTestId("policy-amounts-kept")).toContainText("AUD 5, EUR 5, GBP 5, SGD 5");
      await number(d, "USD").fill("2,5");
    },
  },
  {
    type: "amount_map by service type", key: "child_price_pct_by_service_type",
    value: { activity: "75", entrance: "50", guide: "90", meal: "60", transfer: "100" }, edit: (d) => number(d, "Guide").fill("90"),
  },
  {
    type: "currency_map", key: "agency_currency_by_country", value: { "*": "USD", TH: "USD", VN: "USD" },
    edit: async (d) => {
      await d.getByLabel("Currency of Vietnam").selectOption("USD");
      await add(d);
      await d.getByLabel("Country 2").selectOption({ label: "Thailand" });
    },
  },
];

// A map nobody has set: the row of every other country already holds the currency it shows.
CASES.push({
  type: "currency_map without a value", key: "agency_currency_unset", value: { "*": "USD", TH: "USD" },
  edit: async (d) => {
    await add(d);
    await d.getByLabel("Country 1").selectOption({ label: "Thailand" });
  },
});

const VIEWPORTS = [
  { name: "1440", viewport: { width: 1440, height: 900 }, mobile: false },
  { name: "390", viewport: { width: 390, height: 844 }, mobile: true },
];

for (const v of VIEWPORTS) {
  test.describe(`AA-1320 typed policy editors at ${v.name}`, () => {
    test.use({ viewport: v.viewport, colorScheme: "light", isMobile: v.mobile, hasTouch: v.mobile });

    for (const c of CASES) {
      test(`${c.type}: no free text, the exact request (${v.name})`, async ({ page, baseURL }) => {
        const seen = await prepare(page, baseURL!);
        await page.goto(`/pricing/policy?q=${c.key}`, { waitUntil: "domcontentloaded" });
        const drawer = await open(page, c.key);

        // The only text boxes are the reason and, for domains, the one-domain field (the date is no plain text box).
        const names = await drawer.getByRole("textbox").evaluateAll((els) =>
          els.filter((e) => !e.closest("[data-kit-date], [data-kit-field='date']") && (e as HTMLInputElement).type !== "date")
            .map((e) => e.getAttribute("aria-label") ?? e.closest("label")?.textContent ?? ""));
        expect(names.filter((n) => !n.startsWith("Reason") && !n.startsWith("Takes effect on"))).toEqual(c.text ? [c.text] : []);

        await c.edit(drawer);
        // The drawer body never scrolls sideways.
        expect(await drawer.evaluate((el) => Math.max(...[el, ...el.querySelectorAll("*")]
          .filter((e) => /auto|scroll/.test(getComputedStyle(e).overflowX)).map((e) => e.scrollWidth - e.clientWidth), 0))).toBeLessThanOrEqual(0);
        await drawer.getByTestId("policy-value").scrollIntoViewIfNeeded();
        fs.mkdirSync(OUT, { recursive: true });
        await page.screenshot({ path: path.join(OUT, `aa1320-${c.key}-${v.name}-light.png`) });

        await submit(drawer);
        await expect(drawer).toHaveCount(0);
        expect(seen.proposals).toEqual([{ key: c.key, value: c.value, effective_from: DAY, reason: REASON, submit: true }]);
        expect(seen.unmocked).toEqual([]);
        expect(seen.consoleErrors).toEqual([]);
      });
    }

    const REFUSED: { name: string; key: string; edit: (d: Locator) => Promise<unknown>; says: string }[] = [
      { name: "a row without a country", key: "agency_currency_by_country", edit: add, says: "not complete" },
      {
        name: "another change while a stored currency is not enabled", key: "agency_currency_by_country", says: "Not enabled: VND",
        edit: async (d) => {
          await add(d);
          await d.getByLabel("Country 2").selectOption({ label: "Thailand" });
        },
      },
      { name: "a day with one part missing", key: "tariff_year_start", edit: (d) => d.getByLabel("Day", { exact: true }).selectOption(""), says: "not complete" },
      { name: "a number typed but not added", key: "agency_reminder_steps_days", edit: (d) => number(d, "Number to add").fill("21"), says: "not complete" },
      { name: "an amount in the wrong form", key: "rounding_increment_by_currency", edit: (d) => number(d, "USD").fill("2.555"), says: "right form" },
      { name: "a band without its last number", key: "price_pax_bands", edit: (d) => number(d, "Band 3: to").fill(""), says: "not complete" },
    ];
    for (const r of REFUSED) {
      test(`nothing is sent: ${r.name} (${v.name})`, async ({ page, baseURL }) => {
        const seen = await prepare(page, baseURL!);
        await page.goto(`/pricing/policy?q=${r.key}`, { waitUntil: "domcontentloaded" });
        const drawer = await open(page, r.key);
        await r.edit(drawer);
        await submit(drawer);
        await expect(drawer.getByRole("alert")).toContainText(r.says);
        expect(seen.proposals).toEqual([]);
      });
    }

    test(`a typed change is asked about before Escape closes the drawer (${v.name})`, async ({ page, baseURL }) => {
      const seen = await prepare(page, baseURL!);
      await page.goto("/pricing/policy?q=price_pax_bands", { waitUntil: "domcontentloaded" });
      const drawer = await open(page, "price_pax_bands");
      await number(drawer, "Band 3: to").fill("5");
      await page.keyboard.press("Escape");
      const question = page.locator('[data-kit-modal="box"]');
      await expect(question).toBeVisible();
      await page.keyboard.press("Escape"); // answers the question only
      await expect(question).toHaveCount(0);
      await expect(number(drawer, "Band 3: to")).toHaveValue("5");
      expect(seen.proposals).toEqual([]);
    });

    test(`a drawer opened from a table cell starts its text at the left (${v.name})`, async ({ page, baseURL }) => {
      await prepare(page, baseURL!, ["operable_exception.approve"]);
      await page.goto("/pricing/workbench", { waitUntil: "domcontentloaded" });
      await page.getByRole("button", { name: "Allow sale…" }).filter({ visible: true }).first().click();
      const drawer = page.locator("[data-kit-drawer]");
      await expect(drawer).toBeVisible();
      // What the drawer sits in is right-aligned on a phone: without the rule it would inherit that.
      if (v.mobile) expect(await drawer.evaluate((e) => getComputedStyle(e.parentElement!).textAlign)).toBe("right");
      for (const el of [drawer, drawer.getByText("Sale exception").first(), drawer.locator("p, label").first()]) {
        expect(await el.evaluate((e) => getComputedStyle(e).textAlign)).toMatch(/^(start|left)$/);
      }
      await page.screenshot({ path: path.join(OUT, `aa1320-sale-exception-${v.name}-light.png`) });
    });
  });
}
