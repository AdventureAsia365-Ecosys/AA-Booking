// e2e/layout/today.spec.ts
// AA-1318 — the Today page (/today, root ADR 0025 decisions 1-2), against the same mocked API as layout.spec.ts
// (fixtures.ts MY_WORK, the My work v2 summary; no real sign-in). Was my-work.spec.ts (AA-1159 / AA-1190, the
// dashboard's My work band). Checks: "/" redirects to /today with the query kept; the summary is read with ?items=5;
// the bands Late → Due today → Waiting → Keep an eye on; a queue whose few items came with the answer is drawn by
// name (each item links to its own page), a larger queue is one row linking to its filtered list; an unreadable queue
// says "Not available yet"; the empty queues fold into one line; the self-approvals row is watched, not counted; the
// price setup card speaks one vocabulary ("sellable of N served (M not served)", "Ready to make sellable"); the
// profit tile says when cases have no cost yet; Refresh reloads; Vietnamese labels; no sideways scroll at 390; the
// layout shift while the answers arrive late stays under 0.1. AA-1177 / AA-1159 list checks (stop-sales, contracts
// ending soon) kept. AA-1190: every queue row, CLICKED (a client-side <Link> navigation), makes the same filtered
// reads as a direct load of its link.
// Screenshots (1440 light / dark, 390 light / dark, 1440 vi) land in $LAYOUT_SHOTS_DIR/today-*.png.

import path from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { answer, CLOCK, MY_WORK } from "./fixtures";
import { OUT } from "./paths";

function fakeAccessToken(): string {
  const b64 = (o: object) => Buffer.from(JSON.stringify(o)).toString("base64url");
  return `${b64({ alg: "none", typ: "JWT" })}.${b64({ token_use: "access", client_id: "layout-mock", sub: "u-layout", exp: 4102444800 })}.layout-mock`;
}

async function prepare(
  page: Page,
  baseURL: string,
  delayMs = 0,
): Promise<{ errors: string[]; summaryCalls: () => number; summaryQueries: string[] }> {
  const errors: string[] = [];
  let calls = 0;
  const summaryQueries: string[] = [];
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
    if (url.origin === origin) {
      if (!url.pathname.startsWith("/api/booking/")) return route.continue();
      const p = url.pathname.slice("/api/booking/".length);
      if (p === "my-work/summary") {
        calls += 1;
        summaryQueries.push(url.search);
      }
      if (delayMs && (p === "my-work/summary" || p === "my-work/price-setup")) await new Promise((r) => setTimeout(r, delayMs));
      const a = answer(req.method(), p, url.searchParams);
      if (!a) return route.fulfill({ status: 501, json: { detail: "layout_mock_unmocked" } });
      return route.fulfill({ status: a.status, json: a.body });
    }
    return route.fulfill({ status: 204, body: "" });
  });
  return { errors, summaryCalls: () => calls, summaryQueries };
}

const needs = (page: Page) => page.getByTestId("today-needs");
const row = (page: Page, id: string) => page.getByTestId(`kit-needs-row-${id}`);
const action = (page: Page, id: string) => page.getByTestId(`kit-needs-action-${id}`);

/** Opens what hides a queue's link: the folded empty queues, or a band's "Show N more". */
async function reveal(page: Page, key: string): Promise<ReturnType<Page["getByTestId"]>> {
  const direct = action(page, key);
  if (await direct.count()) return direct;
  for (const more of await page.locator('[data-testid^="kit-needs-more-"]').all()) {
    if ((await more.getAttribute("aria-expanded")) !== "true") await more.click();
  }
  if (await direct.count()) return direct;
  await page.getByTestId("kit-needs-empty-toggle").click();
  return page.getByTestId(`kit-needs-empty-${key}`);
}

for (const scheme of ["light", "dark"] as const) {
  test.describe(`Today (${scheme})`, () => {
    test.use({ colorScheme: scheme });

    test("1440: bands, named items, queue rows, the price card and the KPI tiles", async ({ page, baseURL }) => {
      await page.setViewportSize({ width: 1440, height: 900 });
      const { errors, summaryCalls, summaryQueries } = await prepare(page, baseURL!);
      await page.goto("/?from=bookmark", { waitUntil: "domcontentloaded" });
      await page.waitForURL((u) => u.pathname === "/today" && u.search === "?from=bookmark");
      await expect(row(page, "supplier_bills_to_approve")).toContainText("5");
      expect(summaryQueries).toContain("?items=5");
      await expect(page.getByRole("heading", { level: 1 })).toHaveText("Today");
      // AA-1434: the case writer's own cases are their own list, above Needs you now, and not repeated in it
      const own = page.getByTestId("today-own-cases");
      await expect(own.getByTestId("kit-needs-row-my_open_cases")).toContainText("4");
      await expect(needs(page).getByTestId("kit-needs-row-my_open_cases")).toHaveCount(0);
      expect((await own.boundingBox())!.y).toBeLessThan((await needs(page).boundingBox())!.y);
      // Late first: the overdue checks and the overdue bill, by name, each opening its own page
      await expect(row(page, "trip_checks_overdue:check:c-1")).toHaveAttribute("data-band", "late");
      await expect(row(page, "trip_checks_overdue:check:c-1")).toContainText("TC-000001");
      await expect(action(page, "trip_checks_overdue:check:c-1")).toHaveAttribute("href", "/cases/TC-000001?tab=checks");
      await expect(action(page, "supplier_bills_overdue:bill:SB-000201")).toHaveAttribute("href", "/billing?bill=SB-000201");
      // a bill due today: the due-soon queue sits in "Due today"
      await expect(row(page, "supplier_bills_due_soon")).toHaveAttribute("data-band", "due_today");
      await expect(action(page, "supplier_bills_due_soon")).toHaveAttribute("href", "/billing?bill_status=open&bill_due=soon");
      // larger queues are one row linking to their filtered list
      await expect(action(page, "supplier_bills_to_approve")).toHaveAttribute("href", "/billing?bill_status=received&approvable=me");
      // the self-approvals are watched, never counted; an unreadable queue never reads as 0
      await expect(row(page, "owner_self_approvals")).toHaveAttribute("data-band", "watch");
      // (it sorts after the queues with work in its band: open the band's "Show N more" first)
      for (const more of await page.locator('[data-testid^="kit-needs-more-"]').all()) await more.click();
      await expect(row(page, "agency_invoices_overdue")).toContainText("Not available yet");
      // the three empty queues fold into one line
      await expect(page.getByTestId("kit-needs-empty-toggle")).toContainText("Nothing waiting in 3 queues");
      await page.getByTestId("kit-needs-empty-toggle").click();
      await expect(page.getByTestId("kit-needs-empty-b2b_on_request")).toHaveAttribute("href", "/b2b-desk");
      await expect(needs(page).getByRole("link", { name: /CIS: My work/ })).toHaveAttribute("href", /\/admin\/my-work$/);
      // the price setup card: one vocabulary with the price setup page
      await expect(page.getByTestId("today-price-setup-sellable")).toHaveText("30 sellable of 55 served tours (3 not served)");
      await expect(page.getByTestId("today-price-setup-make_sellable")).toContainText("Ready to make sellable");
      await expect(page.getByTestId("today-price-setup")).not.toContainText("Ready to sell");
      await expect(page.getByTestId("today-price-setup-add_components")).toHaveAttribute("href", "/pricing/workbench?next_step=add_components");
      await expect(page.getByTestId("today-price-setup-approve_fx")).toHaveCount(0);
      // at most four KPI tiles; the profit tile says the margin leaves out the cases with no cost yet
      await expect(page.getByTestId("today-kpis").locator("[data-testid^=today-kpi-]")).toHaveCount(4);
      await expect(page.getByTestId("today-kpi-profit")).toContainText("Margin 31.2 % on 38 costed cases · 3 with no cost yet");
      // S309 UAT: the supplier answers tile opens the rows it counts (not the trip cases), and the skip link has a target
      await expect(page.getByTestId("today-kpi-supplier-answers")).toContainText("6");
      await expect(page.locator("a", { has: page.getByTestId("today-kpi-supplier-answers") })).toHaveAttribute("href", "/suppliers?bookings=requested");
      await expect(page.locator("main#main")).toHaveCount(1);
      const before = summaryCalls();
      await page.getByTestId("today-refresh").click();
      await expect.poll(summaryCalls).toBeGreaterThan(before);
      await needs(page).screenshot({ path: path.join(OUT, `today-needs-1440-${scheme}.png`) });
      await page.screenshot({ path: path.join(OUT, `today-1440-${scheme}.png`), fullPage: true });
      expect(errors).toEqual([]);
    });

    test("390: the list stacks and the page never scrolls sideways", async ({ page, baseURL }) => {
      await page.setViewportSize({ width: 390, height: 844 });
      const { errors } = await prepare(page, baseURL!);
      await page.goto("/today", { waitUntil: "domcontentloaded" });
      await expect(row(page, "supplier_bills_to_pay")).toContainText("2");
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      expect(overflow).toBeLessThanOrEqual(0);
      await page.screenshot({ path: path.join(OUT, `today-390-${scheme}.png`), fullPage: true });
      expect(errors).toEqual([]);
    });
  });
}

test("Vietnamese labels when VI is picked", async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await prepare(page, baseURL!);
  // The UI language cookie the EN | VI switch writes (ui/local/lang.ts).
  await page.context().addCookies([{ name: "bk_lang", value: "vi", url: new URL(baseURL!).origin }]);
  await page.goto("/today", { waitUntil: "domcontentloaded" });
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Hôm nay");
  await expect(row(page, "supplier_bills_to_approve")).toContainText("HĐ nhà cung cấp cần duyệt");
  await needs(page).screenshot({ path: path.join(OUT, "today-1440-vi.png") });
});

test("S309 UAT: the supplier answers tile equals the list it opens; a bill in two queues says which", async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const { errors } = await prepare(page, baseURL!);
  await page.goto("/today", { waitUntil: "domcontentloaded" });
  const tile = page.getByTestId("today-kpi-supplier-answers");
  await expect(tile).toContainText("6");
  const count = Number((await tile.locator("[data-kit-kpi-value]").textContent())?.trim());
  expect(count).toBe(6);
  await page.locator("a", { has: tile }).click();
  await expect(page).toHaveURL(/\/suppliers\?bookings=requested$/);
  const list = page.getByTestId("supplier-answers-pending");
  await expect(list).toBeVisible();
  await expect(page.getByTestId("supplier-answers-total")).toHaveText(`${count} waiting`);
  await expect(list.locator("tbody tr")).toHaveCount(count);
  await expect(list).toContainText("Late"); // asked before the policy's 3 answer days
  await expect(page.locator("main#main")).toHaveCount(1);
  await page.screenshot({ path: path.join(OUT, "suppliers-answers-pending-1440-light.png"), fullPage: true });
  expect(errors).toEqual([]);
});

test("CLS: the answers arrive late and nothing on screen moves (< 0.1)", async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const { errors } = await prepare(page, baseURL!, 700);
  await page.addInitScript(() => {
    (window as unknown as { __cls: number }).__cls = 0;
    new PerformanceObserver((list) => {
      for (const e of list.getEntries() as unknown as { value: number; hadRecentInput: boolean }[]) {
        if (!e.hadRecentInput) (window as unknown as { __cls: number }).__cls += e.value;
      }
    }).observe({ type: "layout-shift", buffered: true });
  });
  await page.goto("/today", { waitUntil: "domcontentloaded" });
  await expect(row(page, "supplier_bills_to_approve")).toContainText("5");
  await expect(page.getByTestId("today-price-setup-sellable")).toBeVisible();
  await expect(page.getByTestId("today-kpi-profit")).toContainText("Margin");
  await page.waitForTimeout(500);
  const cls = await page.evaluate(() => (window as unknown as { __cls: number }).__cls);
  expect(cls).toBeLessThan(0.1);
  expect(errors).toEqual([]);
});

test("the stop-sale tile's list: only what the viewer may decide, phone width without sideways scroll", async ({ page, baseURL }) => {
  const { errors } = await prepare(page, baseURL!);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/stop-sales?review=me", { waitUntil: "domcontentloaded" });
  await expect(page.getByText("2 waiting")).toBeVisible();
  await expect(page.getByText("Mekong Riverside Co.")).toBeVisible();
  // The fixture's first stop-sale was entered by the viewer: "Only what I can decide" leaves it out.
  await expect(page.getByText("Lotus Bay Travel")).toHaveCount(0);
  await expect(page.getByText("Lifting it")).toBeVisible();
  await page.screenshot({ path: path.join(OUT, "stop-sales-1440-light.png") });
  await page.setViewportSize({ width: 390, height: 844 });
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
  expect(errors).toEqual([]);
});

test("the contracts ending soon list: every kind on Suppliers, phone width without sideways scroll", async ({ page, baseURL }) => {
  const { errors } = await prepare(page, baseURL!);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/suppliers?contracts=ending", { waitUntil: "domcontentloaded" });
  const panel = page.getByTestId("contracts-expiring");
  await expect(panel).toContainText("end within 60 days");
  await expect(page.getByTestId("contracts-expiring-row")).toHaveCount(2);
  await expect(panel).toContainText("Mekong Riverside Co.");
  await expect(panel).toContainText("E-mailed");
  await expect(panel).toContainText("Notified");
  await expect(page.getByText("Contracts ending within 60 days")).toBeVisible();
  await page.screenshot({ path: path.join(OUT, "suppliers-contracts-ending-1440-light.png") });
  await page.setViewportSize({ width: 390, height: 844 });
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
  await page.screenshot({ path: path.join(OUT, "suppliers-contracts-ending-390-light.png"), fullPage: true });
  expect(errors).toEqual([]);
});

// --- AA-1190: a queue click opens its list filtered, exactly like a direct load of its link ------------------------

const QUIET_MS = 800;
const SETTLE_CAP_MS = 8_000;

/** Records the BFF reads (/api/booking/<path>?query) and waits until none has been in flight for a while. */
function recorder(page: Page, origin: string) {
  const seen: string[] = [];
  let inflight = 0;
  let last = Date.now();
  let on = false;
  const isApi = (u: string) => u.startsWith(origin) && new URL(u).pathname.startsWith("/api/booking/");
  page.on("request", (r) => {
    if (!isApi(r.url())) return;
    inflight++;
    last = Date.now();
    if (on) { const u = new URL(r.url()); seen.push(`${u.pathname}${u.search}`); }
  });
  const done = (r: { url(): string }) => { if (isApi(r.url())) { inflight = Math.max(0, inflight - 1); last = Date.now(); } };
  page.on("requestfinished", done);
  page.on("requestfailed", done);
  return {
    // the quiet window starts now: a page whose first read only starts after hydration is still waited for
    start() { seen.length = 0; on = true; last = Date.now(); },
    // the quiet window starts again (keeps what was seen): after a client navigation, whose reads start only once
    // the new page has mounted, which can take longer than the quiet window on a loaded machine
    restartQuiet() { last = Date.now(); },
    async settle(): Promise<string[]> {
      const t0 = Date.now();
      // Nothing seen yet = the page has not hydrated (a slow load alone can outlast the quiet window), not "no reads".
      while (Date.now() - t0 < SETTLE_CAP_MS && (seen.length === 0 || inflight > 0 || Date.now() - last < QUIET_MS)) await page.waitForTimeout(100);
      on = false;
      return [...seen];
    },
  };
}


const pathOf = (read: string) => read.split("?")[0];
// The queues drawn as one row with a filtered link (the ones drawn by name link to each item's own page).
const QUEUE_ROWS = MY_WORK.tiles.filter(
  (x) => Object.keys(x.filter).length > 0 && x.available && !((x.items?.length ?? 0) > 0 && (x.count ?? 0) <= (x.items?.length ?? 0)),
);

for (const t of QUEUE_ROWS) {
  test(`queue ${t.key}: a click opens its list with the same filtered reads as a direct load`, async ({ page, baseURL }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await prepare(page, baseURL!);
    const rec = recorder(page, new URL(baseURL!).origin);
    // Today's own reads (the shell, the list, the tiles): the target's reads are the others
    rec.start();
    await page.goto("/today", { waitUntil: "domcontentloaded" });
    await expect(row(page, "supplier_bills_to_approve")).toContainText("5");
    const today = new Set((await rec.settle()).map(pathOf));
    const link = await reveal(page, t.key);
    const target = (await link.getAttribute("href")) ?? "";
    expect(target.startsWith("/") && target.includes("?"), `${t.key} links to ${target}`).toBe(true);

    rec.start();
    await link.click();
    await page.waitForURL((u) => `${u.pathname}${u.search}` === target, { timeout: 20_000 });
    rec.restartQuiet();
    const clicked = await rec.settle();

    rec.start();
    await page.goto(target, { waitUntil: "domcontentloaded" });
    const direct = (await rec.settle()).filter((r) => !today.has(pathOf(r)));
    expect(direct.length, `${target}: a direct load makes no read of its own`).toBeGreaterThan(0);
    for (const r of new Set(direct)) expect(clicked, `${target}: a direct load reads ${r}; after the click it did not`).toContain(r);
  });
}
