// e2e/layout/aa1390-today-peers.spec.ts
// AA-1390 (root ADR 0025 decision 6) — what waits in CIS on Booking Today and in the Apps menu, against the mocked API of
// layout.spec.ts with GET /booking/today/peers stubbed per test (no real sign-in, no call to CIS). Checks: the CIS rows
// with CIS's own numbers and links; every state in which CIS gave no fresh count is said and is never "all clear";
// none / disabled are silent; a person without My work still sees CIS; the business owner's rows and sentence; the
// preview asks nothing; the menu's number is Today's; no page but Today asks, until the menu opens; the CIS rows arrive
// late without a layout shift; Settings saves one side at a time; English and Vietnamese, 1440 and 390 px.
// Screenshots land in $LAYOUT_SHOTS_DIR/aa1390-*.png.

import path from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { MY_WORK_CAPABILITIES } from "../../lib/myWork";
import { answer, CLOCK, MY_WORK, OWNER_TODAY, WORKQUEUE_SETTINGS } from "./fixtures";
import { OUT } from "./paths";

/** `claims`: extra or denied rights the layout stub gives the staff profile (stub-api.mjs). */
function fakeAccessToken(claims: object): string {
  const b64 = (o: object) => Buffer.from(JSON.stringify(o)).toString("base64url");
  return `${b64({ alg: "none", typ: "JWT" })}.${b64({ token_use: "access", client_id: "layout-mock", sub: "u-layout", exp: 4102444800, ...claims })}.layout-mock`;
}

const q = (key: string, band: string, counted: number | null) => ({
  key, band, counted, late: null, due_today: null, available: counted !== null,
});
const QUEUES = [
  q("settings_to_approve", "decide", 0),
  q("review_waiting", "decide", 12),
  q("content_to_publish", "decide", 4),
  q("supply_drafts", "decide", null),
  q("tours_without_cover", "watch", 31),
];
const cis = (state: string, queues: object[] = [], checked: string | null = null) => ({
  peers: [
    { app: "cis", state, checked_at: checked, age_s: checked ? 5 : null, queues },
    { app: "partner", state: "none", checked_at: null, age_s: null, queues: [] },
  ],
});
const COUNTED = cis("partial", QUEUES, CLOCK);
/** Booking's list with nothing waiting: only CIS decides whether the page may say "all clear". */
const QUIET = { ...MY_WORK, tiles: MY_WORK.tiles.map((t) => ({ ...t, available: true, count: 0, items: [], oldest_at: null, earliest_due: null })) };

type Setup = {
  peers?: object | number;
  owner?: "business_owner" | "quiet_owner";
  /** The My work summary, or the status it fails with; a function is asked on every read. */
  work?: object | number | (() => object | number);
  claims?: { layout_permissions?: string[]; layout_denied?: string[] };
  lang?: "vi";
  peersDelayMs?: number;
};
type Seen = { errors: string[]; peers: number; order: string[]; puts: object[] };

async function prepare(page: Page, baseURL: string, setup: Setup = {}): Promise<Seen> {
  const seen: Seen = { errors: [], peers: 0, order: [], puts: [] };
  const origin = new URL(baseURL).origin;
  const fails = typeof setup.work === "number" || typeof setup.work === "function";
  await page.clock.setFixedTime(new Date(CLOCK));
  await page.context().addCookies([{ name: "bk_access", value: fakeAccessToken(setup.claims ?? {}), url: origin }]);
  if (setup.lang) await page.context().addCookies([{ name: "bk_lang", value: setup.lang, url: origin }]);
  page.on("console", (m) => {
    if (m.type() === "error" && typeof setup.peers !== "number" && !fails) seen.errors.push(m.text().slice(0, 300));
  });
  page.on("pageerror", (e) => seen.errors.push(`pageerror: ${String(e).slice(0, 300)}`));
  await page.route("**/*", async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    if (url.origin !== origin) return route.fulfill({ status: 204, body: "" });
    if (!url.pathname.startsWith("/api/booking/")) return route.continue();
    const p = url.pathname.slice("/api/booking/".length);
    if (p === "today/peers") {
      seen.peers += 1;
      seen.order.push("peers asked");
      if (setup.peersDelayMs) await new Promise((r) => setTimeout(r, setup.peersDelayMs));
      if (typeof setup.peers === "number") return route.fulfill({ status: setup.peers, json: { detail: "layout_mock" } });
      return route.fulfill({ status: 200, json: setup.peers ?? COUNTED });
    }
    if (p === "workqueue-settings") {
      if (req.method() === "PUT") seen.puts.push(req.postDataJSON() as object);
      return route.fulfill({ status: 200, json: { ...WORKQUEUE_SETTINGS, ...(req.method() === "PUT" ? (req.postDataJSON() as object) : {}) } });
    }
    if (p === "today/owner" && setup.owner && !url.search) {
      const decide = setup.owner === "quiet_owner" ? [] : OWNER_TODAY.decide;
      return route.fulfill({ status: 200, json: { ...OWNER_TODAY, viewer: "business_owner", decide } });
    }
    if (p === "my-work/summary") {
      seen.order.push("booking answered");
      const work = typeof setup.work === "function" ? (setup.work as () => object | number)() : setup.work;
      if (typeof work === "number") return route.fulfill({ status: work, json: { detail: "layout_mock" } });
      if (work) return route.fulfill({ status: 200, json: work });
    }
    const a = answer(req.method(), p, url.searchParams);
    if (!a) return route.fulfill({ status: 501, json: { detail: "layout_mock_unmocked" } });
    return route.fulfill({ status: a.status, json: a.body });
  });
  return seen;
}

const needs = (page: Page) => page.getByTestId("today-needs");
const source = (page: Page) => page.getByTestId("kit-needs-source-cis");
const summary = (page: Page) => needs(page).getByTestId("kit-needs-summary");
const count = (page: Page) => page.getByTestId("topbar-cis-count");

async function showAll(page: Page): Promise<void> {
  for (const more of await needs(page).locator('[data-testid^="kit-needs-more-"]').all()) await more.click();
}

async function noSidewaysScroll(page: Page): Promise<void> {
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
}

for (const width of [1440, 390]) {
  for (const lang of [undefined, "vi"] as const) {
    test(`${width} ${lang ?? "en"}: the CIS rows with CIS's own numbers, and the same total in the Apps menu`, async ({ page, baseURL }) => {
      await page.setViewportSize({ width, height: 900 });
      const seen = await prepare(page, baseURL!, { lang });
      await page.goto("/today", { waitUntil: "domcontentloaded" });
      await expect(source(page)).toContainText(lang ? "CIS" : "CIS · checked");
      await showAll(page);
      const review = page.getByTestId("kit-needs-row-cis:review_waiting");
      await expect(review).toContainText("12");
      await expect(review).toContainText(lang ? "CIS: Hàng chờ duyệt: sẵn sàng để duyệt" : "CIS: Review Queue: ready to review");
      const open = page.getByTestId("kit-needs-action-cis:content_to_publish");
      await expect(open).toHaveAttribute("href", /^https:\/\/[^/]+\/admin\/today\/to-publish$/);
      await expect(open).toHaveAttribute("target", "_blank");
      await expect(page.getByTestId("kit-needs-row-cis:supply_drafts")).toContainText("—"); // no number, never 0
      await expect(page.getByTestId("kit-needs-row-cis:tours_without_cover")).toHaveAttribute("data-band", "watch");
      await expect(page.getByTestId("kit-needs-row-cis:settings_to_approve")).toHaveCount(0); // nothing waiting there
      expect(seen.order).toEqual(["booking answered", "peers asked"]); // Booking's own rows first
      await noSidewaysScroll(page);
      await page.screenshot({ path: path.join(OUT, `aa1390-today-${width}-${lang ?? "en"}.png`), fullPage: true });
      // the menu: one queue has no number, so the total is not known
      await page.getByTestId("topbar-apps").click();
      await expect(count(page)).toHaveText("–");
      await expect(page.getByTestId("topbar-cis-console")).toHaveAttribute("href", /\/admin\/dashboard$/);
      const panel = (await page.getByTestId("topbar-apps-panel").boundingBox())!;
      expect(panel.x).toBeGreaterThanOrEqual(0);
      expect(panel.x + panel.width).toBeLessThanOrEqual(width);
      await page.screenshot({ path: path.join(OUT, `aa1390-apps-${width}-${lang ?? "en"}.png`) });
      await page.keyboard.press("Escape");
      await expect(page.getByTestId("topbar-apps-panel")).toHaveCount(0);
      expect(seen.peers).toBe(1); // Today and the menu share one answer
      expect(seen.errors).toEqual([]);
    });
  }
}

const NOT_COUNTED: [string, object | number, RegExp][] = [
  ["stale", cis("stale", [q("review_waiting", "decide", 0)], CLOCK), /CIS · could not refresh, last checked/],
  ["unavailable", cis("unavailable"), /CIS · did not answer/],
  ["rate_limited", cis("rate_limited"), /CIS · did not answer/],
  ["link_required", cis("link_required"), /CIS · did not answer/],
  ["mfa_required", cis("mfa_required"), /CIS · did not answer/],
  ["view_as", cis("view_as"), /CIS · did not answer/],
  ["Booking's own route failing", 500, /CIS · did not answer/],
];
for (const [name, peers, chip] of NOT_COUNTED) {
  test(`${name}: said on the page, never all clear, "–" in the menu, Retry asks again`, async ({ page, baseURL }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    const seen = await prepare(page, baseURL!, { peers, work: QUIET });
    await page.goto("/today", { waitUntil: "domcontentloaded" });
    await expect(source(page)).toContainText(chip);
    await expect(summary(page)).toContainText("CIS did not answer");
    await expect(needs(page)).not.toContainText(/all clear:|0 waiting/i);
    await expect(page.locator("main")).not.toContainText(/all clear:/i); // "Your cases" above the list neither
    await expect(page.getByTestId("today-own-cases")).toContainText("Nothing assigned to you");
    if (name.endsWith("_required") || name === "view_as") {
      await expect(page.getByTestId(`kit-needs-row-cis:${name}`)).toContainText("CIS: ");
    }
    await expect(page.getByTestId("today-kpis")).toBeVisible(); // the rest of the page works
    const before = seen.peers;
    await page.getByTestId("kit-needs-retry-cis").click();
    await expect.poll(() => seen.peers).toBeGreaterThan(before);
    await page.getByTestId("topbar-apps").click();
    await expect(count(page)).toHaveText("–");
    await noSidewaysScroll(page);
    if (name === "unavailable" || name === "mfa_required") {
      await page.keyboard.press("Escape");
      await page.screenshot({ path: path.join(OUT, `aa1390-${name}-390.png`) });
    }
    expect(seen.errors).toEqual([]);
  });
}

const MY_WORK_DOWN: [string, object][] = [
  ["CIS answers zero", cis("ok", [q("review_waiting", "decide", 0)], CLOCK)],
  ["CIS is down too", cis("unavailable")],
];
for (const [name, peers] of MY_WORK_DOWN) {
  test(`Booking's My work does not answer, ${name}: no list on the page says all clear`, async ({ page, baseURL }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    const seen = await prepare(page, baseURL!, { peers, work: 500 });
    await page.goto("/today", { waitUntil: "domcontentloaded" });
    const own = page.getByTestId("today-own-cases");
    await expect(own.getByTestId("kit-needs-summary")).toContainText("Booking did not answer");
    await expect(summary(page)).toContainText(/Booking(, CIS)? did not answer/);
    await expect(page.locator("main")).not.toContainText(/all clear:/i);
    await expect(page.locator('[data-kit-needs-empty="all-clear"]')).toHaveCount(0);
    await expect(own).not.toContainText("Nothing assigned to you"); // not known
    const before = seen.order.length;
    await own.getByTestId("kit-needs-retry-booking").click();
    await expect.poll(() => seen.order.length).toBeGreaterThan(before);
    await noSidewaysScroll(page);
    expect(seen.errors).toEqual([]);
  });
}

test("a refresh of My work that fails over a held zero: Your cases says so, never all clear", async ({ page, baseURL }) => {
  let down = false;
  const seen = await prepare(page, baseURL!, { peers: cis("none"), work: () => (down ? 500 : QUIET) });
  await page.goto("/today", { waitUntil: "domcontentloaded" });
  const own = page.getByTestId("today-own-cases");
  await expect(own).toContainText("Nothing assigned to you");
  down = true;
  await page.getByTestId("today-refresh").click();
  await expect(own.getByTestId("kit-needs-summary")).toContainText("Booking did not answer");
  await expect(page.locator("main")).not.toContainText(/all clear:/i);
  down = false;
  await own.getByTestId("kit-needs-retry-booking").click();
  await expect(own).toContainText("Nothing assigned to you");
  expect(seen.errors).toEqual([]);
});

for (const state of ["none", "disabled"]) {
  test(`${state}: CIS is no source, and Booking alone may say all clear`, async ({ page, baseURL }) => {
    const seen = await prepare(page, baseURL!, { peers: cis(state), work: QUIET });
    await page.goto("/today", { waitUntil: "domcontentloaded" });
    await expect(needs(page).locator('[data-kit-needs-empty="all-clear"]')).toBeVisible();
    await expect(source(page)).toHaveCount(0);
    await page.getByTestId("topbar-apps").click();
    await expect(page.getByTestId("topbar-cis-console")).toBeVisible();
    await expect(count(page)).toHaveCount(0);
    expect(seen.errors).toEqual([]);
  });
}

test("a fresh answer: 0 only because CIS said so, and the menu shows the total of the rows", async ({ page, baseURL }) => {
  await prepare(page, baseURL!, { peers: cis("ok", [q("review_waiting", "decide", 0)], CLOCK), work: QUIET });
  await page.goto("/today", { waitUntil: "domcontentloaded" });
  await expect(needs(page).locator('[data-kit-needs-empty="all-clear"]')).toBeVisible();
  await page.getByTestId("topbar-apps").click();
  await expect(count(page)).toHaveText("0");
});

test("another page asks nothing until the Apps menu opens", async ({ page, baseURL }) => {
  const seen = await prepare(page, baseURL!, { peers: cis("ok", [q("review_waiting", "decide", 12), q("tours_without_cover", "watch", 31)], CLOCK) });
  await page.goto("/notifications", { waitUntil: "networkidle" });
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  expect(seen.peers).toBe(0);
  await page.getByTestId("topbar-apps").click();
  await expect(count(page)).toHaveText("12"); // the watched queue is not in the total
  expect(seen.peers).toBe(1);
  expect(seen.errors).toEqual([]);
});

test("CLS: CIS answers late and nothing on screen moves (< 0.1)", async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await prepare(page, baseURL!, { peersDelayMs: 1200 });
  await page.addInitScript(() => {
    (window as unknown as { __cls: number }).__cls = 0;
    new PerformanceObserver((list) => {
      for (const e of list.getEntries() as unknown as { value: number; hadRecentInput: boolean }[]) {
        if (!e.hadRecentInput) (window as unknown as { __cls: number }).__cls += e.value;
      }
    }).observe({ type: "layout-shift", buffered: true });
  });
  await page.goto("/today", { waitUntil: "domcontentloaded" });
  // Booking's rows are usable while CIS is still counting, and the page says that it is
  await expect(page.getByTestId("kit-needs-row-supplier_bills_to_approve")).toContainText("5");
  await expect(source(page)).toContainText("CIS · checking");
  await expect(source(page)).toContainText("CIS · checked", { timeout: 15_000 });
  await expect(page.getByTestId("today-kpi-profit")).toContainText("Margin");
  await page.evaluate(() => new Promise((r) => requestIdleCallback(r)));
  expect(await page.evaluate(() => (window as unknown as { __cls: number }).__cls)).toBeLessThan(0.1);
});

for (const width of [1440, 390]) {
  test(`${width}: the business owner's CIS rows, her own total untouched`, async ({ page, baseURL }) => {
    await page.setViewportSize({ width, height: 900 });
    const seen = await prepare(page, baseURL!, { owner: "business_owner" });
    await page.goto("/today", { waitUntil: "domcontentloaded" });
    await expect(page.getByTestId("owner-cis-content-count")).toHaveText("4");
    await expect(page.getByTestId("owner-cis-content").getByRole("link")).toHaveAttribute("href", /\/admin\/today\/to-publish$/);
    await expect(page.getByTestId("owner-cis-review_waiting-count")).toHaveText("12");
    await expect(page.locator('[data-testid^="owner-cis-supply"], [data-testid^="owner-cis-tours"]')).toHaveCount(0);
    await expect(page.getByTestId("owner-decisions")).toContainText("14 waiting"); // Booking's own total
    await expect(page.getByTestId("owner-money")).toBeVisible();
    await noSidewaysScroll(page);
    await page.getByTestId("owner-cis-content").scrollIntoViewIfNeeded();
    await page.screenshot({ path: path.join(OUT, `aa1390-owner-${width}.png`), fullPage: true });
    await page.getByTestId("topbar-apps").click();
    await expect(count(page)).toHaveText("16"); // her rows only
    expect(seen.errors).toEqual([]);
  });
}

/** A content creator holds none of the capabilities of a Booking queue. */
const NO_MY_WORK = { layout_denied: [...MY_WORK_CAPABILITIES] };

test("a person without My work sees what waits in CIS, and no Booking source", async ({ page, baseURL }) => {
  const seen = await prepare(page, baseURL!, { claims: NO_MY_WORK, peers: cis("ok", QUEUES.slice(0, 3), CLOCK) });
  await page.goto("/today", { waitUntil: "domcontentloaded" });
  await expect(page.getByTestId("kit-needs-row-cis:review_waiting")).toContainText("12");
  await expect(source(page)).toContainText("CIS · checked");
  await expect(page.getByTestId("kit-needs-source-booking")).toHaveCount(0);
  expect(seen.order).toEqual(["peers asked"]);
  expect(seen.errors).toEqual([]);
});

test("a person without My work and without CIS gets no list", async ({ page, baseURL }) => {
  await prepare(page, baseURL!, { claims: NO_MY_WORK, peers: cis("none") });
  await page.goto("/today", { waitUntil: "networkidle" });
  await expect(page.getByTestId("today-waiting")).toHaveCount(0);
  await expect(needs(page)).toHaveCount(0);
});

const OWNER_SENTENCE: [string, object, string][] = [
  ["CIS did not answer", cis("unavailable"), "Nothing waits for your decision in Booking."],
  ["CIS has something", cis("ok", [q("content_to_publish", "decide", 4)], CLOCK), "Nothing waits for your decision in Booking."],
  ["CIS says nothing waits", cis("ok", [q("content_to_publish", "decide", 0)], CLOCK), "Nothing waits for your decision."],
];
for (const [name, peers, sentence] of OWNER_SENTENCE) {
  test(`the business owner with no Booking decision, ${name}`, async ({ page, baseURL }) => {
    await prepare(page, baseURL!, { owner: "quiet_owner", peers });
    await page.goto("/today", { waitUntil: "domcontentloaded" });
    await expect(page.getByText(sentence, { exact: true })).toBeVisible();
    const row = page.getByTestId("owner-cis-content");
    await expect(row.getByRole("link")).toBeVisible();
    if (name === "CIS did not answer") {
      await expect(row).toContainText("CIS · did not answer");
      await expect(page.getByTestId("owner-cis-content-count")).toHaveCount(0);
    }
  });
}

test("the tech lead's preview of her page asks CIS nothing and says why there is no number", async ({ page, baseURL }) => {
  const seen = await prepare(page, baseURL!);
  await page.goto("/today?view=owner", { waitUntil: "networkidle" });
  const row = page.getByTestId("owner-cis-content");
  await expect(row).toContainText("No number in the preview");
  await expect(row).not.toContainText(/\d/);
  await expect(page.getByTestId("owner-money")).toBeVisible();
  await page.getByTestId("topbar-apps").click();
  await expect(count(page)).toHaveText("–");
  expect(seen.peers).toBe(0);
  expect(seen.errors).toEqual([]);
});

test("Settings: the relay switch and limits, each side saved on its own", async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const seen = await prepare(page, baseURL!, { claims: { layout_permissions: ["workqueue.approve"] } });
  await page.goto("/settings", { waitUntil: "domcontentloaded" });
  const relay = page.getByRole("switch", { name: "Show CIS items on Booking Today" });
  await expect(relay).toBeChecked();
  await relay.click();
  const serve = { serve_enabled: true, serve_per_minute: 60, serve_per_client_per_minute: 600 };
  await expect.poll(() => seen.puts.length).toBe(1);
  expect(seen.puts[0]).toEqual({ ...serve, relay_enabled: false }); // the limits are left out, so they stay
  await page.getByLabel("Wait for an answer (milliseconds)").fill("3000");
  await page.getByTestId("workqueue-relay-save").click();
  await expect.poll(() => seen.puts.length).toBe(2);
  expect(seen.puts[1]).toEqual({ ...serve, relay_fresh_s: 60, relay_stale_max_s: 900, relay_timeout_ms: 3000, relay_max_parallel: 8 });
  await page.getByTestId("workqueue-serve-save").click();
  await expect.poll(() => seen.puts.length).toBe(3);
  expect(seen.puts[2]).toEqual(serve);
  // the mock answers its first values again: the relay form is drawn anew from them
  await expect(page.getByLabel("Wait for an answer (milliseconds)")).toHaveValue("2000");
  // an emptied field is not saved as 0
  const stale = page.getByLabel("Show the last counts after a failure (seconds)");
  await stale.fill("");
  await expect(page.getByTestId("workqueue-relay-save")).toBeDisabled();
  await stale.fill("900");
  await expect(page.getByTestId("workqueue-relay-save")).toBeEnabled();
  await page.getByTestId("workqueue-relay-save").scrollIntoViewIfNeeded();
  await page.screenshot({ path: path.join(OUT, "aa1390-settings-1440.png") });
  expect(seen.errors).toEqual([]);
});
