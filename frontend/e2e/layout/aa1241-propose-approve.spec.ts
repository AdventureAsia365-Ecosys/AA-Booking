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
//     characters (the API's limit). S310: the drafts wait in a draft band (Open -> the propose drawer with "Submit for
//     approval", Withdraw, and the band's Reject that discards another maker's draft); no table row has a button of its
//     own.
//   - S310, Price setup > a tour's price versions: the pending versions are listed in a band whose rows open them; an
//     opened pending version is decided in its own band on top of the diff (Approve, Reject with a 300-character
//     reason; a version whose dates have all passed: Reject only), the old Decisions block is gone; the maker's draft is
//     a band row (Withdraw) and its Submit opens the propose drawer; a published version is withdrawn through a drawer
//     that shows the outcome first; the season calendar's "Propose a change" is a button reachable by its name.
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
      await expect(page.locator("main table tbody").getByRole("button", { name: /^Approve/ })).toHaveCount(0);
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

    test(`price list versions: a pending version is decided in its band on top of its diff (${v.name})`, async ({ page, baseURL }) => {
      const seen = await prepare(page, baseURL!);
      // The season calendar with no open request, so its "Propose a change" button is drawn (registered after
      // prepare(): Playwright tries the latest route first).
      await page.route("**/api/booking/catalog/trip-plans/*/season-calendar", (route) =>
        route.fulfill({ status: 200, json: { source_id: "tour-1", season_calendar_id: "cal-1", season_calendar_name: "Invented bay", request: null } }),
      );
      await page.goto("/pricing/workbench?tour=tour-1&tab=versions", { waitUntil: "domcontentloaded" });
      const drawer = page.getByTestId("versions-drawer");
      await expect(drawer).toBeVisible({ timeout: 15_000 });

      // The calendar's proposal control is a real button with its own name (S310 live check).
      await expect(drawer.getByRole("button", { name: "Propose a change", exact: true })).toBeVisible();

      // The list: the pending versions in one band, each row opens its version; no decision button there.
      const list = page.getByTestId("versions-pending");
      await expect(list).toContainText("Waiting for approval (2)");
      await expect(list.getByRole("button", { name: /^(Approve|Reject|Withdraw)/ })).toHaveCount(0);
      await shot(page, `aa1241-versions-list-band-${v.name}-light`);
      await list.getByTestId("versions-pending-row").filter({ hasText: "v3 ·" }).getByRole("button", { name: "Open" }).click();

      // The opened version: the band on top of the diff, a second person's Approve and Reject, no Withdraw.
      const band = page.getByTestId("version-pending");
      await expect(band).toBeVisible();
      await expect(page.getByTestId("version-diff")).toBeVisible();
      await expect(page.getByTestId("version-decisions")).toHaveCount(0);
      await expect(band.getByRole("button", { name: "Withdraw" })).toHaveCount(0);
      await band.getByRole("button", { name: "Reject" }).click();
      const confirm = page.getByTestId("version-pending-confirm");
      await expect(confirm).toBeVisible();
      await expect(confirm).toContainText("The maker sees your reason.");
      await expect(confirm.getByRole("textbox")).toHaveAttribute("maxlength", "300");
      await expect(confirm.getByRole("button", { name: "Reject" })).toBeDisabled();
      await confirm.getByRole("button", { name: "Cancel" }).click();
      await expect(confirm).toHaveCount(0);
      await band.getByRole("button", { name: "Approve" }).click();
      await expect(confirm).toContainText("You have seen the changes above.");
      await shot(page, `aa1241-version-band-approve-${v.name}-light`);
      await confirm.getByRole("button", { name: "Cancel" }).click();
      await expect(confirm).toHaveCount(0);

      // A pending version whose travel dates have all passed: Reject only, and its title says why.
      await drawer.getByRole("button", { name: "All versions" }).click();
      await list.getByTestId("versions-pending-row").filter({ hasText: "v5 ·" }).getByRole("button", { name: "Open" }).click();
      await expect(band).toContainText("its travel dates have passed");
      await expect(band.getByRole("button", { name: "Reject" })).toBeVisible();
      await expect(band.getByRole("button", { name: /^Approve/ })).toHaveCount(0);

      expect(seen.writes, "nothing is written").toEqual([]);
      expect(seen.unmocked).toEqual([]);
      expect(seen.consoleErrors).toEqual([]);
    });

    test(`price list versions: the draft's band, its propose drawer and the published withdrawal drawer (${v.name})`, async ({ page, baseURL }) => {
      const seen = await prepare(page, baseURL!);
      await page.goto("/pricing/workbench?tour=tour-1&tab=versions", { waitUntil: "domcontentloaded" });
      const drawer = page.getByTestId("versions-drawer");
      await expect(drawer).toBeVisible({ timeout: 15_000 });
      await drawer.getByTestId("version-card").filter({ hasText: "v4" }).click();

      // The maker's draft: one band row with Withdraw (a reason the API needs), the editor without decision buttons.
      const band = page.getByTestId("version-draft-band");
      await expect(band).toContainText("Draft, not sent for approval");
      await expect(band).toContainText("Waiting for you to submit it");
      await band.getByRole("button", { name: "Withdraw" }).click();
      const confirm = page.getByTestId("version-draft-band-confirm");
      await expect(confirm.getByRole("textbox")).toHaveAttribute("maxlength", "300");
      await confirm.getByRole("button", { name: "Cancel" }).click();
      await expect(confirm).toHaveCount(0);
      const editor = page.getByTestId("version-draft");
      await expect(editor.getByRole("button", { name: /^(Withdraw|Approve|Reject)$/ })).toHaveCount(0);

      // S314: the allowed dates are shown, and a row that ends after them is marked on its field, not refused after Submit.
      await expect(editor).toContainText("The dates of a row stay between");
      const lastDay = editor.getByRole("textbox", { name: "Row 1 valid to" });
      const was = await lastDay.inputValue();
      await lastDay.fill("30 Apr 2028");
      await lastDay.blur();
      await editor.getByRole("button", { name: "Submit for approval" }).click();
      await expect(page.getByTestId("version-propose-drawer")).toHaveCount(0);
      await expect(editor).toContainText("After the version's last travel date.");
      await shot(page, `s314-version-row-outside-${v.name}-light`);
      await page.getByRole("button", { name: "Dismiss" }).click();
      await lastDay.fill(was);
      await lastDay.blur();

      // Submit opens the Pricing propose drawer: the reason first, who approves, "Submit for approval".
      await editor.getByRole("button", { name: "Submit for approval" }).click();
      const propose = page.getByTestId("version-propose-drawer");
      await expect(propose).toBeVisible();
      await expect(propose).toContainText("Propose price version v4");
      await expect(propose).toContainText("Another staff member with pricing rights approves it");
      await expect(propose.getByRole("textbox")).toHaveAttribute("maxlength", "300");
      await expect(propose.getByRole("button", { name: "Submit for approval" })).toBeDisabled();
      await fits(page, propose);
      await shot(page, `aa1241-version-propose-${v.name}-light`);
      await propose.getByRole("button", { name: "Cancel" }).click();
      await expect(propose).toHaveCount(0);

      // A published version: a second person withdraws it through a drawer that shows the outcome first.
      await drawer.getByRole("button", { name: "All versions" }).click();
      await drawer.getByTestId("version-card").filter({ hasText: "v2" }).click();
      await page.getByTestId("version-withdraw-published").click();
      const withdraw = page.getByTestId("version-withdraw-drawer");
      await expect(withdraw).toBeVisible();
      await expect(withdraw.getByTestId("withdraw-preview")).toContainText("cannot be quoted");
      await expect(withdraw.getByRole("button", { name: "Withdraw", exact: true })).toBeDisabled();
      await fits(page, withdraw);
      await shot(page, `aa1241-version-withdraw-${v.name}-light`);
      await withdraw.getByRole("button", { name: "Cancel" }).click();
      await expect(withdraw).toHaveCount(0);

      expect(seen.writes, "nothing is written").toEqual([]);
      expect(seen.unmocked).toEqual([]);
      expect(seen.consoleErrors).toEqual([]);
    });

    test(`policy parameters: drafts wait in the draft band, no row has a button of its own (${v.name})`, async ({ page, baseURL }) => {
      const seen = await prepare(page, baseURL!);
      await page.goto("/pricing/policy", { waitUntil: "domcontentloaded" });
      const band = page.getByTestId("param-drafts");
      await expect(band).toBeVisible({ timeout: 15_000 });
      await expect(band).toContainText("Drafts not sent for approval (2)");
      const sections = page.locator('[data-testid^="policy-section-"]');
      await expect(sections.first()).toBeVisible();
      await expect(sections.getByRole("button", { name: /^(Submit|Withdraw|Discard|Approve|Reject)/ })).toHaveCount(0);

      // Another maker's draft: the approver group discards it with a reason (at most 300 characters).
      const theirs = band.getByTestId("param-drafts-row").filter({ hasNotText: "Proposed by you" });
      await theirs.getByRole("button", { name: "Reject" }).click();
      const confirm = page.getByTestId("param-drafts-confirm");
      await expect(confirm).toContainText("The draft is discarded");
      await expect(confirm.getByRole("textbox")).toHaveAttribute("maxlength", "300");
      await confirm.getByRole("button", { name: "Cancel" }).click();
      await expect(confirm).toHaveCount(0);

      // The viewer's own draft: Withdraw in the band, Open -> the propose drawer with "Submit for approval".
      const mine = band.getByTestId("param-drafts-row").filter({ hasText: "Proposed by you" });
      await expect(mine.getByRole("button", { name: "Withdraw" })).toBeVisible();
      await mine.getByRole("button", { name: "Open" }).click();
      const propose = page.getByTestId("param-draft-drawer");
      await expect(propose).toBeVisible();
      await expect(propose).toContainText("Submit your draft");
      await expect(propose).toContainText("What changes");
      await expect(propose.getByRole("button", { name: "Submit for approval" })).toBeEnabled();
      await fits(page, propose);
      await shot(page, `aa1241-param-draft-${v.name}-light`);
      await propose.getByRole("button", { name: "Cancel" }).click();
      await expect(propose).toHaveCount(0);

      expect(seen.writes, "nothing is written").toEqual([]);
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
