// e2e/layout/aa1320-season-timeline.spec.ts
// AA-1320 — Pricing > Seasons: the year of every calendar as bars with the same facts in words, and the list under it with
// the empty calendars in a fold, against the mocked API of layout.spec.ts (fixtures.ts). At 1440 x 900 and 390 x 844, EN
// and VI, light and dark: no sideways scroll, axe, targets of 44 px, the drawer from a name, the link to a missing
// holiday event, the My work view without timeline and fold, a failed read that leaves the list, the empty state (what
// Dev shows until a range is approved) and a new read after an approval. CLOCK is in 2026.

import fs from "node:fs";
import path from "node:path";
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import type { SeasonCalendar } from "../../lib/api/priceVersions";
import { answer, CLOCK } from "./fixtures";
import { OUT } from "./paths";

const TOKEN = (() => {
  const b64 = (o: object) => Buffer.from(JSON.stringify(o)).toString("base64url");
  return `${b64({ alg: "none", typ: "JWT" })}.${b64({ token_use: "access", client_id: "layout-mock", sub: "u-layout", exp: 4102444800 })}.layout-mock`;
})();

const get = (at: string, query = "") => answer("GET", at, new URLSearchParams(query))!.body;
const LISTED = (get("pricing/season-calendars") as { items: SeasonCalendar[] }).items;
const PERSON = { id: "u-009", name: "Invented Maker" };

/** Exactly the kinds the list has to tell apart. */
const cal = (id: string, more: Partial<SeasonCalendar> = {}): SeasonCalendar =>
  ({ ...LISTED[0], id, name: `Calendar ${id}`, ranges: 0, waiting: 0, plans: 0, pending_default_season: null, ...more });
const KINDS = [
  cal("ranged", { ranges: 1 }),
  cal("few tours", { plans: 2 }),
  cal("only waits", { waiting: 1, approvable: 1 }),
  cal("many tours", { plans: 9 }),
  cal("default asked", { pending_default_season: "high", default_requested_by: PERSON, default_request_reason: "Invented" }),
  cal("high default", { default_season: "high" }),
];
const pendingRange = {
  id: "r-1", calendar_id: "only waits", kind: "season", season_code: "high", date_from: "2026-06-01", date_to: "2026-06-30",
  holiday_country: null, holiday_code: null, days_before: 0, days_after: 0, note: "Invented reason", status: "pending", state: "pending",
  created_by: PERSON, decided_by: null, reject_reason: null, withdraw_reason: null, end_requested_by: null, end_reason: null, ended_by: null,
};

type Seen = { years: string[]; posts: string[]; unmocked: string[]; consoleErrors: string[] };

async function prepare(page: Page, baseURL: string, { lang = "en", theme = "light", calendars = LISTED, timeline = null as null | (() => { status: number; json: unknown }) } = {}): Promise<Seen> {
  const seen: Seen = { years: [], posts: [], unmocked: [], consoleErrors: [] };
  const origin = new URL(baseURL).origin;
  await page.clock.setFixedTime(new Date(CLOCK));
  await page.addInitScript((t) => localStorage.setItem("bk_theme", t), theme);
  await page.context().addCookies([
    { name: "bk_access", value: TOKEN, url: origin },
    { name: "bk_lang", value: lang, url: origin },
  ]);
  page.on("console", (m) => {
    if (m.type() === "error" && !/status of 500/.test(m.text())) seen.consoleErrors.push(m.text().slice(0, 300));
  });
  page.on("pageerror", (e) => seen.consoleErrors.push(`pageerror: ${String(e).slice(0, 300)}`));
  await page.route("**/*", async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    if (url.origin !== origin) return route.fulfill({ status: 204, body: "" });
    if (!url.pathname.startsWith("/api/booking/")) return route.continue();
    const at = url.pathname.slice("/api/booking/".length);
    if (req.method() === "POST" && /^pricing\/(season-ranges|holiday-events)\/.+\/approve$/.test(at)) {
      seen.posts.push(at);
      return route.fulfill({ status: 200, json: {} });
    }
    if (at === "pricing/season-calendars") return route.fulfill({ status: 200, json: { ...(get(at) as object), items: calendars } });
    if (at.startsWith("pricing/season-calendars/")) {
      const c = calendars.find((x) => x.id === decodeURIComponent(at.split("/")[2]))!;
      return route.fulfill({ status: 200, json: { ...c, segments: [], stop_sales: [], ranges: c.waiting ? [pendingRange] : [] } });
    }
    if (at === "pricing/season-timeline") {
      seen.years.push(url.searchParams.get("year")!);
      if (timeline) return route.fulfill(timeline());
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

const open = (page: Page, query = "") => page.goto(`/pricing/seasons${query}`, { waitUntil: "domcontentloaded" });
const timelineOf = (page: Page) => page.getByTestId("season-timeline");
const rowOf = (page: Page, name: string) => page.getByTestId("timeline-row").filter({ has: page.getByRole("button", { name, exact: true }) });

/** How far anything scrolls sideways: the document and the page frame (a table card may scroll in itself). */
const sideways = (page: Page) => page.evaluate(() =>
  Math.max(...[document.documentElement, document.querySelector("main")!, ...document.querySelectorAll('[data-testid="season-timeline"], [data-testid="season-timeline"] *')]
    .filter((e) => e === document.documentElement || /auto|scroll|visible/.test(getComputedStyle(e).overflowX))
    .map((e) => (getComputedStyle(e).display === "inline" ? 0 : e.scrollWidth - e.clientWidth))));

for (const v of [
  { name: "1440", viewport: { width: 1440, height: 900 }, mobile: false },
  { name: "390", viewport: { width: 390, height: 844 }, mobile: true },
]) {
  test.describe(`AA-1320 season timeline at ${v.name}`, () => {
    test.use({ viewport: v.viewport, isMobile: v.mobile, hasTouch: v.mobile });

    for (const [lang, theme] of [["en", "light"], ["vi", "dark"]] as const) {
      test(`the year by country, in bars and in words (${v.name}, ${lang}, ${theme})`, async ({ page, baseURL }) => {
        await page.emulateMedia({ colorScheme: theme });
        const seen = await prepare(page, baseURL!, { lang, theme });
        await open(page);
        const en = lang === "en";
        const place = rowOf(page, "Invented place 1");
        await expect(place).toBeVisible();
        await expect(page.getByTestId("timeline-group").getByRole("heading")).toHaveText(
          en ? ["Invented isles", "Vietnam", "Supplier contracts", "Country not known"] : ["Invented isles", "Vietnam", "Hợp đồng nhà cung cấp", "Chưa rõ quốc gia"],
        );
        if (en) {
          await expect(place.getByRole("listitem")).toHaveText([
            "Festive (Invented festival of lanterns 0): 6 Feb 2026 to 20 Feb 2026", "Peak: 21 Feb 2026 to 31 Mar 2026", "High: 1 Jun 2026 to 31 Aug 2026",
            "Peak: 31 Dec 2026", "Other days: Low", "Stop-sale: 1 Jan 2026", "Stop-sale: 10 Jul 2026 to 25 Jul 2026",
          ]);
          await expect(rowOf(page, "Invented place 2")).toContainText("Low all year");
          await expect(rowOf(page, "Invented place 4").getByRole("listitem")).toHaveText(["High: 1 Jan 2026 to 31 Dec 2026"]);
        } else await expect(place).toContainText("Các ngày khác: Thấp điểm");

        // The last day of the year is drawn, inside the bar; the picture is not read out.
        const bar = place.getByTestId("timeline-bar");
        await expect(bar).toHaveAttribute("aria-hidden", "true");
        const track = (await bar.locator("> div").first().boundingBox())!;
        const last = (await bar.locator("> div").first().locator("> span").last().boundingBox())!;
        expect(last.width).toBeGreaterThanOrEqual(3);
        expect(last.x + last.width).toBeLessThanOrEqual(track.x + track.width + 0.5);
        expect(last.x + last.width).toBeGreaterThan(track.x + track.width - 3);
        expect(track.width).toBeGreaterThan(v.mobile ? 280 : 500);

        const yearBox = timelineOf(page).getByRole("combobox").first();
        for (const target of [place.getByRole("button"), page.getByTestId("timeline-missing").getByRole("link").first(), yearBox]) {
          expect((await target.boundingBox())!.height).toBeGreaterThanOrEqual(44);
        }
        expect(await sideways(page)).toBeLessThanOrEqual(1);
        expect((await new AxeBuilder({ page }).include('[data-testid="season-timeline"]').analyze()).violations.map((x) => x.id)).toEqual([]);
        fs.mkdirSync(OUT, { recursive: true });
        await timelineOf(page).screenshot({ path: path.join(OUT, `aa1320-season-timeline-${v.name}-${lang}-${theme}.png`) });
        expect(seen.years).toEqual(["2026"]);
        expect(seen.unmocked).toEqual([]);
        expect(seen.consoleErrors).toEqual([]);
      });
    }

    test(`another year, the calendar from its name, the missing event's link (${v.name})`, async ({ page, baseURL }) => {
      const seen = await prepare(page, baseURL!);
      await open(page);
      const year = page.getByLabel("Year of the timeline");
      await expect(year.locator("option")).toHaveText(["2025", "2026", "2027", "2028"]);
      await year.selectOption("2028");
      const missing = rowOf(page, "Invented place 2").getByTestId("timeline-missing");
      await expect(missing).toContainText("Festive dates missing for 2028:");
      await expect(missing.getByRole("link", { name: "VN invented_festival_4" })).toHaveAttribute("href", "/pricing/holiday-events?country=VN&year=2028");
      expect(seen.years).toEqual(["2026", "2028"]);
      await rowOf(page, "Invented place 1").getByRole("button").click();
      await expect(page.getByTestId("calendar-drawer")).toBeVisible();
      await expect(page.getByRole("dialog", { name: "Invented place 1" })).toBeVisible();
    });

    test(`the list keeps every calendar that says something or waits; the empty ones are in the fold (${v.name})`, async ({ page, baseURL }) => {
      await prepare(page, baseURL!, { calendars: KINDS });
      await open(page);
      const name = (id: string) => page.getByText(`Calendar ${id}`, { exact: true });
      for (const id of ["ranged", "only waits", "default asked", "high default"]) await expect(name(id)).toBeVisible();
      for (const id of ["few tours", "many tours"]) await expect(name(id)).toHaveCount(0);
      const fold = page.getByTestId("empty-calendars");
      await fold.getByRole("button", { name: "Calendars with no ranges (2)" }).click();
      await expect(fold.getByText(/^Calendar (few|many) tours$/)).toHaveText(["Calendar many tours", "Calendar few tours"]);
      expect((await new AxeBuilder({ page }).analyze()).violations.map((x) => x.id)).toEqual([]);
      await name("few tours").click();
      await expect(page.getByTestId("calendar-drawer")).toBeVisible();
    });

    test(`the My work view: only what the viewer approves, no timeline, no fold (${v.name})`, async ({ page, baseURL }) => {
      const seen = await prepare(page, baseURL!, { calendars: KINDS });
      await open(page, "?approvable=me");
      await expect(page.getByText("Calendar only waits", { exact: true })).toBeVisible();
      await expect(page.getByText("Calendar ranged", { exact: true })).toHaveCount(0);
      await expect(timelineOf(page)).toHaveCount(0);
      await expect(page.getByTestId("empty-calendars")).toHaveCount(0);
      expect(seen.years).toEqual([]);
    });

    test(`a failed timeline leaves the list and can be tried again (${v.name})`, async ({ page, baseURL }) => {
      let down = true;
      await prepare(page, baseURL!, {
        timeline: () => (down ? { status: 500, json: { detail: "boom", message: "The invented service is down." } }
          : { status: 200, json: get("pricing/season-timeline", "year=2026") }),
      });
      await open(page);
      await expect(timelineOf(page)).toContainText("The invented service is down.", { timeout: 20_000 });
      await expect(page.getByText(LISTED[1].name, { exact: true })).toBeVisible();
      down = false;
      await timelineOf(page).getByRole("button", { name: "Retry" }).click();
      await expect(rowOf(page, "Invented place 1")).toBeVisible();
    });

    test(`no season set anywhere: said in plain words, the calendars in the fold (${v.name})`, async ({ page, baseURL }) => {
      await prepare(page, baseURL!, { calendars: [cal("few tours", { plans: 2 })], timeline: () => ({ status: 200, json: { year: 2026, items: [] } }) });
      await open(page);
      await expect(timelineOf(page)).toContainText("No seasons set yet");
      await expect(page.getByTestId("timeline-legend")).toHaveCount(0);
      await expect(page.getByText("No calendar has a range or a waiting change")).toBeVisible();
      await expect(page.getByRole("button", { name: "Calendars with no ranges (1)" })).toBeVisible();
      await page.screenshot({ path: path.join(OUT, `aa1320-season-timeline-empty-${v.name}.png`), fullPage: true });
    });

    test(`an approved range and an approved holiday event renew the timeline (${v.name})`, async ({ page, baseURL }) => {
      const seen = await prepare(page, baseURL!, { calendars: KINDS });
      await open(page);
      await page.getByText("Calendar only waits", { exact: true }).click();
      const approve = async (band: string) => {
        await page.getByTestId(band).getByRole("button", { name: /^Approve/ }).first().click();
        await page.locator('[data-kit-modal="box"]').getByRole("button", { name: /^Approve/ }).click();
      };
      await approve("range-pending");
      await expect.poll(() => seen.years).toEqual(["2026", "2026"]);
      expect(seen.posts).toEqual(["pricing/season-ranges/r-1/approve"]);
      await page.keyboard.press("Escape");
      await expect(page.getByTestId("calendar-drawer")).toHaveCount(0);

      await page.getByTestId("timeline-missing").getByRole("link").first().click();
      await expect(page).toHaveURL(/\/pricing\/holiday-events\?country=VN&year=2026$/);
      await approve("event-pending");
      await expect.poll(() => seen.posts.length).toBe(2);
      await page.goBack();
      await expect(rowOf(page, "Invented place 1")).toBeVisible();
      await expect.poll(() => seen.years).toEqual(["2026", "2026", "2026"]);
    });
  });
}
