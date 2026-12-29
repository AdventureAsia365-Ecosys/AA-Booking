// e2e/layout/aa1320-holiday-copy.spec.ts
// AA-1320 — Pricing > Holiday events, "Copy last year", against the mocked API of layout.spec.ts (fixtures.ts) with
// its own events (the shared ones are all of one year). At 1440 x 900 and 390 x 844: the exact proposals in order, no
// day sent that nobody confirmed, the answers of the API per row (already there, refused, sent again), the question
// before typed days are lost, and no button without season.write. CLOCK is in 2026: the default target year is 2027.

import fs from "node:fs";
import path from "node:path";
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Locator, type Page } from "@playwright/test";
import type { HolidayEvent } from "../../lib/api/priceVersions";
import { answer, CLOCK } from "./fixtures";
import { OUT } from "./paths";

const REASON = "Invented reason for the check";

function event(country: string, code: string, name: string, from: string, to: string, state: HolidayEvent["state"] = "approved"): HolidayEvent {
  const by = { id: "u-002", name: "Invented Maker" };
  return {
    id: `${country}-${code}-${from}-${state}`, country_iso2: country, code, name, year: Number(from.slice(0, 4)), date_from: from, date_to: to,
    reason: "Invented calendar", status: state === "ending" ? "approved" : (state as HolidayEvent["status"]), state, created_by: by,
    decided_by: null, reject_reason: null, withdraw_reason: null, end_requested_by: null, end_reason: null, ended_by: null, calendars: 0,
  };
}

const EVENTS = [
  event("VN", "founders_day", "Founders day", "2025-04-30", "2025-05-01"),
  event("VN", "founders_day", "Founders day", "2026-04-30", "2026-05-01"),
  event("VN", "lantern_new_year", "Lantern new year 2026", "2026-02-17", "2026-02-21"),
  event("TH", "water_days", "Water days", "2026-04-13", "2026-04-15"),
  event("TH", "harvest_day", "Harvest day", "2026-09-02", "2026-09-02"),
  event("TH", "harvest_day", "Harvest day", "2027-09-02", "2027-09-02", "pending"),
  event("TH", "refused_day", "Refused day", "2026-10-02", "2026-10-02", "rejected"),
];

type Reply = { status: number; json: unknown };
type Seen = { posts: Record<string, unknown>[]; unmocked: string[]; consoleErrors: string[] };

const REFUSED: Reply = { status: 409, json: { detail: "event_exists", message: "already exists (pending or approved)" } };
const BROKEN: Reply = { status: 500, json: { detail: "boom", message: "The invented service is down." } };

function token(denied: string[]): string {
  const b64 = (o: object) => Buffer.from(JSON.stringify(o)).toString("base64url");
  return `${b64({ alg: "none", typ: "JWT" })}.${b64({ token_use: "access", client_id: "layout-mock", sub: "u-layout", exp: 4102444800, layout_denied: denied })}.layout-mock`;
}

/** The page with `events`; the n-th proposal is answered with `replies[n]` (201 when it is not given) and then listed. */
async function prepare(page: Page, baseURL: string, { events = EVENTS, replies = [] as (Reply | undefined)[], denied = [] as string[] } = {}): Promise<Seen> {
  const seen: Seen = { posts: [], unmocked: [], consoleErrors: [] };
  const items = [...events];
  const origin = new URL(baseURL).origin;
  await page.clock.setFixedTime(new Date(CLOCK));
  await page.context().addCookies([{ name: "bk_access", value: token(denied), url: origin }]);
  page.on("console", (m) => {
    // a refused proposal is logged by the browser itself
    if (m.type() === "error" && !/status of (409|500)/.test(m.text())) seen.consoleErrors.push(m.text().slice(0, 300));
  });
  page.on("pageerror", (e) => seen.consoleErrors.push(`pageerror: ${String(e).slice(0, 300)}`));
  await page.route("**/*", async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    if (url.origin !== origin) return route.fulfill({ status: 204, body: "" });
    if (!url.pathname.startsWith("/api/booking/")) return route.continue();
    const at = url.pathname.slice("/api/booking/".length);
    const a = answer(req.method() === "POST" && at === "pricing/holiday-events" ? "GET" : req.method(), at, url.searchParams);
    if (at === "pricing/holiday-events" && req.method() === "POST") {
      const body = req.postDataJSON();
      const reply = replies[seen.posts.length];
      seen.posts.push(body);
      if (reply) return route.fulfill(reply);
      const made = event(body.country_iso2, body.code, body.name, body.date_from, body.date_to, "pending");
      items.push(made);
      return route.fulfill({ status: 201, json: made });
    }
    if (at === "pricing/holiday-events") {
      const [country, year] = [url.searchParams.get("country"), url.searchParams.get("year")];
      const list = items.filter((e) => (!country || e.country_iso2 === country) && (!year || e.year === Number(year)));
      return route.fulfill({ status: 200, json: { ...(a!.body as object), items: list } });
    }
    if (!a) {
      seen.unmocked.push(`${req.method()} ${url.pathname}${url.search}`);
      return route.fulfill({ status: 501, json: { detail: "layout_mock_unmocked", message: "No fixture for this call." } });
    }
    return route.fulfill({ status: a.status, json: a.body });
  });
  return seen;
}

async function open(page: Page, query = ""): Promise<Locator> {
  await page.goto(`/pricing/holiday-events${query}`, { waitUntil: "domcontentloaded" });
  await page.getByRole("button", { name: "Copy last year" }).first().click();
  const drawer = page.getByTestId("propose-drawer");
  await expect(drawer).toBeVisible();
  return drawer;
}

const row = (d: Locator, name: string) => d.getByRole("group", { name, exact: true });
const day = (r: Locator, end: "First day" | "Last day") => r.getByRole("textbox", { name: end, exact: true });

async function type(r: Locator, end: "First day" | "Last day", text: string) {
  await day(r, end).fill(text);
  await day(r, end).press("Enter");
}

async function submit(d: Locator) {
  await d.getByRole("textbox", { name: /^Reason/ }).fill(REASON);
  await d.getByRole("button", { name: "Submit for approval" }).click();
}

const proposal = (country_iso2: string, code: string, name: string, date_from: string, date_to: string) =>
  ({ country_iso2, code, name, date_from, date_to, reason: REASON });
const LANTERN = proposal("VN", "lantern_new_year", "Lantern new year 2027", "2027-02-06", "2027-02-10");
const WATER = proposal("TH", "water_days", "Water days", "2027-04-13", "2027-04-15");
const FOUNDERS = proposal("VN", "founders_day", "Founders day", "2027-04-30", "2027-05-01");

/** Fill the two rows that start without days. */
async function confirmDays(d: Locator) {
  const lantern = row(d, "Lantern new year 2026 (VN)");
  await type(lantern, "First day", "6 Feb 2027");
  await type(lantern, "Last day", "10/02/2027");
  await row(d, "Water days (TH)").getByRole("checkbox", { name: "Same days as last year" }).check();
}

for (const v of [
  { name: "1440", viewport: { width: 1440, height: 900 }, mobile: false },
  { name: "390", viewport: { width: 390, height: 844 }, mobile: true },
]) {
  test.describe(`AA-1320 copy last year's holiday events at ${v.name}`, () => {
    test.use({ viewport: v.viewport, colorScheme: "light", isMobile: v.mobile, hasTouch: v.mobile });

    test(`one proposal per event, in order, and the page shows them (${v.name})`, async ({ page, baseURL }) => {
      const seen = await prepare(page, baseURL!);
      const drawer = await open(page, "?year=2026&country=VN&state=waiting");
      await expect(drawer.getByLabel("Country")).toHaveValue("VN");
      await drawer.getByLabel("Country").selectOption("");

      // Moved or known for one year only: empty, with last year's days beside it. The same twice: filled in.
      const lantern = row(drawer, "Lantern new year 2026 (VN)");
      await expect(lantern).toContainText("Check the dates of 2027.");
      await expect(day(lantern, "First day")).toHaveValue("");
      await expect(lantern.getByRole("textbox", { name: "Name" })).toHaveValue("Lantern new year 2027");
      const founders = row(drawer, "Founders day (VN)");
      await expect(founders.getByRole("checkbox", { name: "Same days as last year" })).toBeChecked();
      await expect(day(founders, "First day")).toHaveValue("30 Apr 2027");
      // Already proposed for 2027: no fields. A rejected one is not copied.
      const harvest = row(drawer, "Harvest day (TH)");
      await expect(harvest).toContainText("Already in 2027");
      await expect(harvest.locator("input")).toHaveCount(0);
      await expect(row(drawer, "Refused day (TH)")).toHaveCount(0);

      await confirmDays(drawer);
      await expect(drawer.getByTestId("copy-count")).toHaveText("3 events go for approval; nothing changes until a second person approves.");
      expect(await drawer.evaluate((el) => Math.max(...[el, ...el.querySelectorAll("*")]
        .filter((e) => /auto|scroll/.test(getComputedStyle(e).overflowX)).map((e) => e.scrollWidth - e.clientWidth), 0))).toBeLessThanOrEqual(0);
      expect((await new AxeBuilder({ page }).include('[data-testid="propose-drawer"]').analyze()).violations.map((x) => x.id)).toEqual([]);
      fs.mkdirSync(OUT, { recursive: true });
      await page.screenshot({ path: path.join(OUT, `aa1320-holiday-copy-${v.name}-light.png`) });

      await submit(drawer);
      await expect(drawer).toHaveCount(0);
      expect(seen.posts).toEqual([LANTERN, WATER, FOUNDERS]);
      // The filters that would hide what was sent are gone: all of it waits in the band.
      await expect(page).toHaveURL(/\/pricing\/holiday-events\?year=2027$/);
      await page.getByRole("button", { name: "Show all 4" }).click(); // the band folds after three
      for (const name of ["Lantern new year 2027", "Water days", "Founders day"]) await expect(page.getByTestId("event-pending")).toContainText(name);
      expect(seen.unmocked).toEqual([]);
      expect(seen.consoleErrors).toEqual([]);
    });

    test(`nothing is sent while a day is missing or in another year (${v.name})`, async ({ page, baseURL }) => {
      const seen = await prepare(page, baseURL!);
      const drawer = await open(page, "?country=VN");
      const lantern = row(drawer, "Lantern new year 2026 (VN)");
      await submit(drawer);
      await expect(drawer.getByRole("alert")).toContainText("Lantern new year 2026 (VN)");
      await expect(drawer.getByRole("alert")).not.toContainText("Founders day");
      await expect(day(lantern, "First day")).toBeFocused();
      await expect(lantern).toContainText("Choose the day.");

      await type(lantern, "First day", "6 Feb 2028");
      await type(lantern, "Last day", "10 Feb 2028");
      await expect(lantern).toContainText("The first day must be in 2027.");
      await submit(drawer);
      await expect(day(lantern, "First day")).toBeFocused();

      await lantern.getByRole("checkbox", { name: "Lantern new year 2026" }).uncheck();
      await row(drawer, "Founders day (VN)").getByRole("checkbox", { name: "Founders day" }).uncheck();
      await submit(drawer);
      await expect(drawer.getByRole("alert")).toContainText("No event is ticked");
      expect(seen.posts).toEqual([]);

      // Escape asks before the typed days are lost.
      await page.keyboard.press("Escape");
      const question = page.locator('[data-kit-modal="box"]');
      await expect(question).toBeVisible();
      await page.keyboard.press("Escape");
      await expect(question).toHaveCount(0);
      await expect(drawer).toBeVisible();
    });

    test(`an event already there is no error, a refused one is sent again alone (${v.name})`, async ({ page, baseURL }) => {
      const seen = await prepare(page, baseURL!, { replies: [undefined, REFUSED, BROKEN] });
      const drawer = await open(page, "?country=VN");
      await drawer.getByLabel("Country").selectOption("");
      await confirmDays(drawer);
      await submit(drawer);
      await expect(row(drawer, "Lantern new year 2026 (VN)")).toContainText("Sent for approval");
      await expect(row(drawer, "Water days (TH)")).toContainText("Already in 2027");
      await expect(row(drawer, "Founders day (VN)")).toContainText("Not sent: The invented service is down.");
      await expect(drawer.getByRole("alert")).toContainText("Not sent: Founders day (VN).");
      await expect(drawer.getByLabel("Copy to year")).toBeDisabled();
      expect(seen.posts).toEqual([LANTERN, WATER, FOUNDERS]);

      await drawer.getByRole("button", { name: "Submit for approval" }).click();
      await expect(drawer).toHaveCount(0);
      expect(seen.posts).toEqual([LANTERN, WATER, FOUNDERS, FOUNDERS]);
      // Both sent events are in the page's country: its filter stays.
      await expect(page).toHaveURL(/\?country=VN&year=2027$/);
    });

    test(`when every event is already there the drawer says so (${v.name})`, async ({ page, baseURL }) => {
      const seen = await prepare(page, baseURL!, { replies: [REFUSED, REFUSED, REFUSED] });
      const drawer = await open(page);
      await confirmDays(drawer);
      await submit(drawer);
      await expect(drawer.getByRole("alert")).toContainText("Already in 2027:");
      expect(seen.posts).toHaveLength(3);
    });

    test(`days typed for one year are not dropped from the empty state of another (${v.name})`, async ({ page, baseURL }) => {
      await prepare(page, baseURL!);
      const drawer = await open(page, "?country=TH");
      await row(drawer, "Water days (TH)").getByRole("checkbox", { name: "Same days as last year" }).check();
      await drawer.getByLabel("Copy to year").selectOption("2028");
      await expect(drawer).toContainText("No holiday event was in use in 2027 in Thailand");
      await expect(drawer.getByRole("button", { name: "Propose a holiday event" })).toHaveCount(0);
    });

    test(`a failed load says so, can be tried again and sends nothing (${v.name})`, async ({ page, baseURL }) => {
      const seen = await prepare(page, baseURL!);
      let down = true;
      await page.route("**/api/booking/pricing/holiday-events", (route) => (down ? route.fulfill(BROKEN) : route.fallback()));
      const drawer = await open(page, "?year=2026");
      await expect(drawer).toContainText("The invented service is down.", { timeout: 20_000 });
      await submit(drawer);
      await expect(drawer.getByRole("alert").filter({ hasText: "not loaded yet" })).toBeVisible();
      down = false;
      await drawer.getByRole("button", { name: "Retry" }).click();
      await expect(row(drawer, "Founders day (VN)")).toBeVisible();
      expect(seen.posts).toEqual([]);
    });

    test(`nothing in use last year: says so and offers a new event (${v.name})`, async ({ page, baseURL }) => {
      const seen = await prepare(page, baseURL!);
      const drawer = await open(page, "?country=TH");
      await drawer.getByLabel("Copy to year").selectOption("2028");
      await expect(row(drawer, "Harvest day (TH)")).toHaveCount(0); // 2027 is only proposed, not in use
      await expect(drawer).toContainText("No holiday event was in use in 2027 in Thailand");
      await drawer.getByRole("button", { name: "Propose a holiday event" }).click();
      await expect(page.getByTestId("propose-drawer").getByLabel("Event code")).toBeVisible();
      expect(seen.posts).toEqual([]);
    });

    test(`the empty table offers the copy; without season.write there is no button (${v.name})`, async ({ page, baseURL }) => {
      await prepare(page, baseURL!, { events: [] });
      await page.goto("/pricing/holiday-events", { waitUntil: "domcontentloaded" });
      await expect(page.getByRole("button", { name: "Copy last year" })).toHaveCount(2);
      await page.context().clearCookies();
      await page.unrouteAll();
      await prepare(page, baseURL!, { events: [], denied: ["season.write"] });
      await page.goto("/pricing/holiday-events", { waitUntil: "domcontentloaded" });
      await expect(page.getByText("No holiday event yet")).toBeVisible();
      await expect(page.getByRole("button", { name: "Copy last year" })).toHaveCount(0);
    });
  });
}
