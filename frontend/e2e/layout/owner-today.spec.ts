// e2e/layout/owner-today.spec.ts
// AA-1394 — the business owner's Today (/today, root ADR 0025 decision 5 and Note S308), against the same mocked API as
// layout.spec.ts (fixtures.ts OWNER_TODAY; no real sign-in). Two ways in: her own session (GET /booking/today/owner
// answers viewer "business_owner", and GET /booking/staff/me/self-approval says is_business_owner) and the tech lead's
// preview (/today?view=owner → ?preview=true). Checks: "Only you decide" comes first, above her other queues; a row
// shows the amount in USD, how long it waited and the change, and opens a drawer (a row never approves); Approve in the
// drawer posts to the row's own approve endpoint; the CIS row "Tour content to approve (CIS)" is a link without a
// number; money this month, the B2B funnel, sellable tours by country and the pilot agencies link to their lists; the
// sidebar leaves out Staff and Roles for her (display only); a person who is not her gets the ordinary Today; no
// sideways scroll at 390.
// Screenshots (1440 light / dark, 390 light / dark, the drawer) land in $LAYOUT_SHOTS_DIR/owner-today-*.png.

import path from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { answer, CLOCK, OWNER_TODAY } from "./fixtures";
import { OUT } from "./paths";

function fakeAccessToken(): string {
  const b64 = (o: object) => Buffer.from(JSON.stringify(o)).toString("base64url");
  return `${b64({ alg: "none", typ: "JWT" })}.${b64({ token_use: "access", client_id: "layout-mock", sub: "u-layout", exp: 4102444800 })}.layout-mock`;
}

type Seen = { errors: string[]; ownerQueries: string[]; workQueries: string[]; posts: string[] };

/** `asOwner`: the signed-in person is the business owner (her own session, not the preview). */
async function prepare(page: Page, baseURL: string, { asOwner = false } = {}): Promise<Seen> {
  const seen: Seen = { errors: [], ownerQueries: [], workQueries: [], posts: [] };
  const origin = new URL(baseURL).origin;
  await page.clock.setFixedTime(new Date(CLOCK));
  await page.context().addCookies([{ name: "bk_access", value: fakeAccessToken(), url: origin }]);
  page.on("console", (m) => {
    if (m.type() === "error") seen.errors.push(m.text().slice(0, 300));
  });
  page.on("pageerror", (e) => seen.errors.push(`pageerror: ${String(e).slice(0, 300)}`));
  await page.route("**/*", async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    if (url.origin !== origin) return route.fulfill({ status: 204, body: "" });
    if (!url.pathname.startsWith("/api/booking/")) return route.continue();
    const p = url.pathname.slice("/api/booking/".length);
    if (req.method() === "POST") {
      seen.posts.push(p);
      return route.fulfill({ status: 200, json: {} });
    }
    if (p === "today/owner") seen.ownerQueries.push(url.search);
    if (p === "my-work/summary") seen.workQueries.push(url.search);
    if (asOwner && p === "today/owner") return route.fulfill({ status: 200, json: { ...OWNER_TODAY, viewer: "business_owner" } });
    if (asOwner && p === "staff/me/self-approval") {
      return route.fulfill({ status: 200, json: { is_business_owner: true, approve: true, payout: true } });
    }
    const a = answer(req.method(), p, url.searchParams);
    if (!a) return route.fulfill({ status: 501, json: { detail: "layout_mock_unmocked" } });
    return route.fulfill({ status: a.status, json: a.body });
  });
  return seen;
}

const band = (page: Page) => page.getByTestId("owner-decisions");
const decisionRow = (page: Page, id: string) => page.getByTestId(`owner-decision-${id}`);
const PRICE_ROW = OWNER_TODAY.decide!.find((q) => q.key === "agency_prices_to_approve")!.items[0];

/** The Admin group of the sidebar, unfolded (groups other than the current page's start folded). */
async function adminItems(page: Page) {
  const toggle = page.getByTestId("nav-group-admin-toggle");
  if ((await toggle.getAttribute("aria-expanded")) !== "true") await toggle.click();
  return page.getByTestId("nav-group-admin").getByRole("group");
}

async function noSidewaysScroll(page: Page): Promise<void> {
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
}

for (const scheme of ["light", "dark"] as const) {
  test.describe(`Owner Today (${scheme})`, () => {
    test.use({ colorScheme: scheme });

    test("1440: her decisions first, each opening a drawer, then money, funnel, sellable tours and pilots", async ({ page, baseURL }) => {
      await page.setViewportSize({ width: 1440, height: 900 });
      const seen = await prepare(page, baseURL!, { asOwner: true });
      await page.goto("/today", { waitUntil: "domcontentloaded" });
      await expect(band(page)).toBeVisible();
      expect(seen.ownerQueries).toContain("");
      // "Only you decide" is the first block of the page, above her other queues
      const bandTop = (await band(page).boundingBox())!.y;
      const needsTop = (await page.getByTestId("today-needs").boundingBox())!.y;
      expect(bandTop).toBeLessThan(needsTop);
      // 2 tour price versions + 2 payouts + 1 bank change + 1 clause + 7 prices + 1 billing change (the empty bill queue is left out)
      await expect(band(page)).toContainText("14 waiting");
      await expect(page.getByTestId("owner-queue-supplier_bills_to_approve")).toHaveCount(0);
      // tour prices come first, by tour title, with the version, its dates and what changes; not repeated in her list
      await expect(band(page).locator("[data-testid^=owner-queue-]").first()).toHaveAttribute("data-testid", "owner-queue-price_versions_to_approve");
      const price = decisionRow(page, "price_version:pv-3");
      await expect(price).toContainText("Version 3, travel 1 Apr 2027 to 31 Oct 2027");
      await expect(price).toContainText("1 new, 2 up, 0 down");
      await expect(decisionRow(page, "price_version:pv-5")).toContainText(/900\.00 USD\s*→\s*950\.00 USD/);
      await expect(price).toHaveAttribute("href", "/pricing/workbench?tour=tour-1&tab=versions&version=pv-3");
      await expect(page.getByTestId("owner-queue-price_versions_to_approve").getByRole("link", { name: /^Open all 2/ })).toHaveAttribute("href", "/pricing/workbench?pending_versions=me");
      await expect(page.getByTestId("today-needs")).not.toContainText("Price versions to approve");
      // a payout row: who, the amount in USD from the bill's rate, how long it waited
      const pay = decisionRow(page, "bill_pay:SB-0912");
      await expect(pay).toContainText("Riverside Lodge Company");
      await expect(pay).toContainText("1,120");
      await expect(pay).toContainText(/Waiting \d+ days/);
      // a bill without a USD rate shows its own currency and says so
      await expect(decisionRow(page, "bill_pay:SB-0913")).toContainText("no USD rate on the bill");
      // a bank change names both accounts by bank and last four digits only
      await expect(decisionRow(page, "bank:SUP-0042")).toContainText("now: ACB •••• 1234");
      await expect(decisionRow(page, "bank:SUP-0042")).toContainText("new: Vietcombank •••• 6789");
      // a queue with more than its named rows links to its list
      await expect(page.getByTestId("owner-queue-agency_prices_to_approve").getByRole("link")).toHaveText("2 more in the list");
      await expect(page.getByTestId("owner-queue-agency_prices_to_approve").getByRole("link")).toHaveAttribute("href", "/pricing/agency-tiers");
      // no approval on a row: the band has no Approve button until a drawer opens
      await expect(band(page).getByRole("button", { name: "Approve" })).toHaveCount(0);
      // the CIS content row: a link, no number
      const cis = page.getByTestId("owner-cis-content");
      await expect(cis).toContainText("Tour content to approve (CIS)");
      await expect(cis.getByRole("link")).toHaveAttribute("href", /\/admin\/review$/);
      await expect(cis).not.toContainText(/\d/);
      // money this month: at most four tiles, the profit tile with the costed-only flag
      await expect(page.getByTestId("owner-money").locator("[data-testid^=today-kpi-], [data-testid^=owner-kpi-]")).toHaveCount(4);
      await expect(page.getByTestId("today-kpi-profit")).toContainText("with no cost yet");
      // an invoice queue that could not be counted never reads as "Nothing overdue"
      await expect(page.getByTestId("owner-kpi-overdue-invoices")).toContainText("Could not count this queue");
      // the funnel, the sellable tours and the pilot agencies link to their lists
      await expect(page.getByTestId("owner-funnel").getByRole("link", { name: /Booked/ })).toHaveAttribute("href", "/cases?source=crm&from=2026-10-01&to=2026-10-31");
      await expect(page.getByTestId("owner-sellable-head")).toHaveText("41 sellable of 63 served tours");
      await expect(page.getByTestId("owner-sellable").getByRole("link", { name: /Vietnam: open its sellable tours/ })).toHaveAttribute("href", "/pricing/workbench?country=Vietnam&next_step=done");
      await expect(page.getByTestId("owner-sellable").getByRole("link", { name: /Vietnam: open its served tours/ })).toHaveAttribute("href", "/pricing/workbench?country=Vietnam&served=true");
      await expect(page.getByTestId("owner-pilots").getByRole("link", { name: "Tenant 360" })).toHaveAttribute("href", /\/admin\/tenants\//);
      // her sidebar leaves out the engineering entries (display only)
      const admin = await adminItems(page);
      await expect(admin.getByRole("button", { name: "Audit log", exact: true })).toBeVisible();
      await expect(admin.getByRole("button", { name: "Staff", exact: true })).toHaveCount(0);
      await expect(admin.getByRole("button", { name: "Roles", exact: true })).toHaveCount(0);
      await page.screenshot({ path: path.join(OUT, `owner-today-1440-${scheme}.png`), fullPage: true });
      await page.getByTestId("owner-funnel").scrollIntoViewIfNeeded();
      await page.screenshot({ path: path.join(OUT, `owner-today-1440-business-${scheme}.png`) });

      // a price row opens the drawer with the change; Approve there posts to the row's own endpoint
      await decisionRow(page, PRICE_ROW.id).click();
      const drawer = page.getByTestId("owner-decision-drawer");
      await expect(drawer).toBeVisible();
      await expect(page.getByTestId("owner-decision-change")).toContainText("0%");
      await expect(page.getByTestId("owner-decision-change")).toContainText("3%");
      // a queue with a count and no named rows links to its list by its count
      await expect(page.getByTestId("owner-queue-billing_changes_to_approve").getByRole("link").first()).toHaveText("Open all 1");
      await page.waitForTimeout(400); // the drawer's slide-in
      if (scheme === "light") await page.screenshot({ path: path.join(OUT, "owner-today-drawer-1440.png") });
      await page.getByTestId("owner-decision-approve").click();
      await expect.poll(() => seen.posts).toContain(`pricing/partner-tier-discounts/${PRICE_ROW.ref}/approve`);
      expect(seen.errors).toEqual([]);
    });

    test("390: the band stacks and the page never scrolls sideways", async ({ page, baseURL }) => {
      await page.setViewportSize({ width: 390, height: 844 });
      const seen = await prepare(page, baseURL!, { asOwner: true });
      await page.goto("/today", { waitUntil: "domcontentloaded" });
      await expect(decisionRow(page, "bill_pay:SB-0912")).toBeVisible();
      // the version's dates and change wrap, never cut
      for (const text of ["Version 3, travel 1 Apr 2027 to 31 Oct 2027", "1 new, 2 up, 0 down"]) {
        const line = decisionRow(page, "price_version:pv-3").getByText(text);
        await expect(line).toBeVisible();
        expect(await line.evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(0);
      }
      await expect(page.getByTestId("owner-pilots")).toBeVisible();
      await noSidewaysScroll(page);
      await page.screenshot({ path: path.join(OUT, `owner-today-390-${scheme}.png`), fullPage: true });
      expect(seen.errors).toEqual([]);
    });
  });
}

// AA-1394 live check (09/12/2026): "every number links to its list page and matches it". Each funnel number, the
// sellable card's served numbers and the agency terms "Open all N" open a list; the list total is the number clicked
// (the fixture answers the tile's number only for the tile's own query: fixtures.ts funnelPage).
test("every owner number opens its list with the same total", async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const seen = await prepare(page, baseURL!);
  const funnel = OWNER_TODAY.funnel!;
  for (const [what, n] of [["quotes", funnel.quotes!], ["holds", funnel.holds!]] as const) {
    await page.goto("/today?view=owner", { waitUntil: "domcontentloaded" });
    const link = page.getByTestId(`owner-funnel-${what}`).getByRole("link");
    await expect(link).toHaveText(String(n));
    await expect(link).toHaveAttribute("href", `/b2b-desk?tab=${what}&from=${funnel.from}&to=${funnel.to}&test=1`);
    await link.click();
    await expect(page).toHaveURL(new RegExp(`/b2b-desk\\?tab=${what}&`));
    await expect(page.getByTestId(`desk-${what}-total`)).toHaveAttribute("data-total", String(n));
    await expect(page.getByTestId(`desk-${what}-total`)).toContainText(`${funnel.from} to ${funnel.to}`);
  }
  // the served numbers (the total and each country) open the price setup on the served tours
  await page.goto("/today?view=owner", { waitUntil: "domcontentloaded" });
  const head = page.getByTestId("owner-sellable-head");
  await expect(head.getByRole("link", { name: /^63, Served tours/ })).toHaveAttribute("href", "/pricing/workbench?served=true");
  await expect(head.getByRole("link", { name: /^41, Sellable tours/ })).toHaveAttribute("href", "/pricing/workbench?next_step=done");
  const served = page.getByTestId("owner-sellable").getByRole("link", { name: /Vietnam: open its served tours/ });
  await expect(served).toHaveText("24");
  await served.click();
  await expect(page).toHaveURL(/\/pricing\/workbench\?country=Vietnam&served=true/);
  await expect(page.getByTestId("workbench-served-filter")).toBeVisible();
  // the agency terms queue opens the drafts she may approve: as many as the queue counts
  await page.goto("/today?view=owner", { waitUntil: "domcontentloaded" });
  const terms = page.getByTestId("owner-queue-terms_clauses_to_approve").getByRole("link", { name: /^Open all 1/ });
  await expect(terms).toHaveAttribute("href", "/agency-billing?tab=settings&clauses=to_approve");
  await terms.click();
  await expect(page.getByTestId("terms-clauses-to-approve")).toHaveAttribute("data-total", "1");
  expect(seen.errors).toEqual([]);
});

for (const scheme of ["light", "dark"] as const) {
  test.describe(`Owner lists and status chips (${scheme})`, () => {
    test.use({ colorScheme: scheme });
    for (const width of [1440, 390]) {
      test(`${width}: the desk Quotes and Holds tabs and the trip case chips`, async ({ page, baseURL }) => {
        await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
        const seen = await prepare(page, baseURL!);
        const f = OWNER_TODAY.funnel!;
        for (const what of ["quotes", "holds"]) {
          await page.goto(`/b2b-desk?tab=${what}&from=${f.from}&to=${f.to}&test=1`, { waitUntil: "domcontentloaded" });
          await expect(page.getByTestId(`desk-${what}-total`)).toBeVisible();
          await noSidewaysScroll(page);
          await page.screenshot({ path: path.join(OUT, `owner-list-${what}-${width}-${scheme}.png`), fullPage: true });
        }
        // AA-1391: /cases status and B2B chips are the kit Badge (1px border, an icon per status tone)
        await page.goto("/cases", { waitUntil: "domcontentloaded" });
        const chip = page.locator("[data-kit-badge]").first();
        await expect(chip).toBeVisible();
        expect(await chip.evaluate((el) => getComputedStyle(el).borderTopWidth)).toBe("1px");
        await expect(page.locator('[data-kit-badge="danger"] [data-kit-badge-icon], [data-kit-badge="success"] [data-kit-badge-icon]').first()).toBeVisible();
        await noSidewaysScroll(page);
        await page.screenshot({ path: path.join(OUT, `cases-chips-${width}-${scheme}.png`), fullPage: width === 390 });
        expect(seen.errors).toEqual([]);
      });
    }
  });
}

// AA-1391: a chip with help text keeps that help on hover. The kit Badge titles a plain string label with the label
// itself, and the browser shows the innermost title, so Pill hands the label in as an element: the closest title
// above the label is the help, and no chip under a help wrapper carries a title of its own.
test("a status chip with help shows the help on hover, not its own label", async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const seen = await prepare(page, baseURL!);
  await page.goto("/b2b-desk?tab=on-request", { waitUntil: "domcontentloaded" });
  const label = page.locator("main [data-pill-help] [data-kit-badge]").getByText("Overdue", { exact: true }).first();
  await expect(label).toBeVisible();
  const shown = await label.evaluate((el) => el.closest("[title]")?.getAttribute("title") ?? null);
  expect(shown).toBe("Past the 1 business day answer deadline");
  await expect(page.locator("main [data-pill-help] [data-kit-badge][title]")).toHaveCount(0);
  expect(seen.errors).toEqual([]);
});

test("the tech lead's preview: /today?view=owner asks for the preview and says so", async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const seen = await prepare(page, baseURL!);
  await page.goto("/today?view=owner", { waitUntil: "domcontentloaded" });
  await expect(page.getByTestId("owner-preview-note")).toContainText("Preview of the business owner's Today");
  await expect(band(page)).toBeVisible();
  expect(seen.ownerQueries).toContain("?preview=true");
  // his own sidebar is unchanged
  await expect((await adminItems(page)).getByRole("button", { name: "Staff", exact: true })).toBeVisible();
  await page.getByTestId("owner-preview-note").getByRole("link", { name: "Back to my Today" }).click();
  await expect(page.getByTestId("today-needs")).toBeVisible();
  await expect(band(page)).toHaveCount(0);
  expect(seen.errors).toEqual([]);
});

test("a tour price row opens its version with the diff, where it is approved", async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const seen = await prepare(page, baseURL!, { asOwner: true });
  await page.goto("/today", { waitUntil: "domcontentloaded" });
  await decisionRow(page, "price_version:pv-3").click();
  await expect(page).toHaveURL(/\/pricing\/workbench\?tour=tour-1&tab=versions&version=pv-3$/);
  await expect(page.getByTestId("version-diff")).toBeVisible();
  await expect(page.getByTestId("version-pending")).toContainText("v3");
  expect(seen.posts).toEqual([]); // the click approved nothing
  await page.waitForTimeout(400); // the drawer's slide-in
  await page.screenshot({ path: path.join(OUT, "owner-today-price-version-1440.png") });
  await page.getByTestId("version-pending").getByRole("button", { name: "Approve" }).click();
  await page.getByTestId("version-pending-confirm").getByRole("button", { name: "Approve" }).click();
  await expect.poll(() => seen.posts).toContain("catalog/price-versions/pv-3/approve");
  expect(seen.errors).toEqual([]);
});

test("the preview reads her queues and approves nothing", async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const seen = await prepare(page, baseURL!);
  await page.goto("/today?view=owner", { waitUntil: "domcontentloaded" });
  await expect(page.getByTestId("owner-preview-note")).toContainText("your own changes included");
  await expect(page.getByTestId("today-needs")).toBeVisible();
  expect(seen.workQueries.length).toBeGreaterThan(0);
  expect(seen.workQueries.filter((q) => q.includes("items=")).every((q) => q.includes("preview=true"))).toBe(true); // the list under the band too
  for (const id of ["bill_pay:SB-0912", "bank:SUP-0042", "terms_clause:price_error", PRICE_ROW.id]) {
    await decisionRow(page, id).click();
    const drawer = page.getByTestId("owner-decision-preview");
    await expect(drawer).toContainText("Preview only.");
    await expect(drawer.getByRole("button", { name: /Approve|Reject|payout/i })).toHaveCount(0);
    await expect(drawer.getByRole("link", { name: "Open the full page" })).toBeVisible();
    if (id.startsWith("bill_pay")) {
      await page.waitForTimeout(400);
      await page.screenshot({ path: path.join(OUT, "owner-today-preview-1440.png") });
    }
    await drawer.getByRole("button", { name: "Close" }).last().click();
    await expect(drawer).toHaveCount(0);
  }
  // the list the preview opens shows every waiting version, not only the viewer's queue
  await page.goto("/pricing/workbench?pending_versions=all", { waitUntil: "domcontentloaded" });
  await expect(page.getByTestId("pending-versions")).toContainText("Price versions waiting for approval: 2");
  expect(seen.posts).toEqual([]);
  expect(seen.errors).toEqual([]);
});

test("a person who is not her gets the ordinary Today", async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const seen = await prepare(page, baseURL!);
  await page.goto("/today", { waitUntil: "domcontentloaded" });
  await expect(page.getByTestId("today-needs")).toBeVisible();
  await expect(page.getByTestId("today-price-setup-sellable")).toBeVisible();
  await expect(band(page)).toHaveCount(0);
  expect(seen.errors).toEqual([]);
});

// AA-1392: "Your job here" opens the role guide in the CIS docs reader at the person's section (lib/roleGuide.ts):
// her own session at "Business owner", the tech lead (staff-me.json: staff.admin) at "Tech lead (admin)", also in his
// preview of her page; a Vietnamese UI links the .vi.md copy.
const guideLink = (page: Page) => page.getByTestId("today-role-guide-link");
const GUIDE = "/admin/docs?path=docs%2Fguides%2Froles-who-does-what.md#doc-";

test("Your job here: her session opens the business owner section", async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const seen = await prepare(page, baseURL!, { asOwner: true });
  await page.goto("/today", { waitUntil: "domcontentloaded" });
  await expect(band(page)).toBeVisible();
  await expect(guideLink(page)).toHaveAttribute("data-section", "business_owner");
  await expect(guideLink(page)).toHaveAttribute("href", new RegExp(`${escape(GUIDE)}business-owner$`));
  await expect(guideLink(page)).toHaveAttribute("target", "_blank");
  await expect(guideLink(page)).toHaveText("Your job here");
  expect(seen.errors).toEqual([]);
});

test("Your job here: the tech lead opens his own section, on his Today and in the preview", async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const seen = await prepare(page, baseURL!);
  for (const url of ["/today", "/today?view=owner"]) {
    await page.goto(url, { waitUntil: "domcontentloaded" });
    await expect(guideLink(page)).toHaveAttribute("data-section", "tech_lead");
    await expect(guideLink(page)).toHaveAttribute("href", new RegExp(`${escape(GUIDE)}tech-lead-admin$`));
  }
  expect(seen.errors).toEqual([]);
});

test("Your job here: a Vietnamese UI links the Vietnamese copy at its own heading", async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.context().addCookies([{ name: "bk_lang", value: "vi", url: new URL(baseURL!).origin }]);
  const seen = await prepare(page, baseURL!);
  await page.goto("/today", { waitUntil: "domcontentloaded" });
  await expect(guideLink(page)).toHaveText("Việc của bạn ở đây");
  const href = await guideLink(page).getAttribute("href");
  expect(href).toContain("/admin/docs?path=docs%2Fguides%2Froles-who-does-what.vi.md#doc-");
  expect(decodeURIComponent(href!.split("#doc-")[1])).toBe("tech-lead-quản-trị");
  expect(seen.errors).toEqual([]);
});

for (const scheme of ["light", "dark"] as const) {
  test.describe(`Your job here (${scheme})`, () => {
    test.use({ colorScheme: scheme });
    for (const width of [1440, 390]) {
      test(`${width}: the link sits in the Today header`, async ({ page, baseURL }) => {
        await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
        const seen = await prepare(page, baseURL!);
        await page.goto("/today", { waitUntil: "domcontentloaded" });
        await expect(guideLink(page)).toBeVisible();
        await expect(page.getByTestId("today-needs")).toBeVisible();
        await page.screenshot({ path: path.join(OUT, `today-role-guide-${width}-${scheme}.png`) });
        expect(seen.errors).toEqual([]);
      });
    }
  });
}

/** A literal string as a RegExp source. */
function escape(s: string): string {
  return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}
