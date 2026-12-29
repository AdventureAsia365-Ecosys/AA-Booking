// e2e/layout/confirm-writes.spec.ts
// AA-1216 (S300 UI audit P0-06) — the irreversible or agency-visible writes stop at a kit confirm that names the
// object, against the same mocked API as layout.spec.ts (fixtures.ts). Every write would be an unmocked call: the test
// opens each confirm, checks it names the object, cancels it, and asserts 0 write requests were sent.
//   - Agency invoice (draft): Issue invoice (takes the next gap-free number), Remove on a line.
//   - AA-1321, Agency billing > Draft: Issue selected names every draft; its run (answered here) reports each result.
//     A paid invoice shows who approved each payment and when, and the money before the lines on a phone.
//   - B2B desk: Accept an on-request line (the agency sees the answer in its CRM at once).
//   - Add-ons: Back to draft and Retire on a published add-on (it leaves sale at once), Retire on a draft.
// The read-only proposal builder half (0 enabled inputs under the banner) is in case-workspace.spec.ts.
// At 1440 x 900 and 390 x 844: the dialog fits, the page never scrolls sideways, the console stays clean.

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
    // Fonts and CIS images are not needed to check the dialogs: answer them locally (no network in the check).
    return route.fulfill({ status: 204, body: "" });
  });
  return seen;
}

async function fits(page: Page, dialog: Locator) {
  const box = await dialog.boundingBox();
  const vw = page.viewportSize()!.width;
  expect(box, "the dialog is on screen").not.toBeNull();
  expect(box!.x).toBeGreaterThanOrEqual(0);
  expect(box!.x + box!.width).toBeLessThanOrEqual(vw);
  const m = await page.evaluate(() => {
    const se = document.scrollingElement as HTMLElement;
    const main = document.querySelector("main");
    return { doc: se.scrollWidth - se.clientWidth, main: main ? main.scrollWidth - main.clientWidth : 0 };
  });
  expect(m.doc, "the page never scrolls sideways").toBeLessThanOrEqual(0);
  expect(m.main, "<main> never scrolls sideways").toBeLessThanOrEqual(0);
}

/** Opens a confirm with `trigger`, checks its text, cancels it, and checks nothing was written. */
async function stopsAtConfirm(page: Page, seen: Seen, trigger: Locator, testId: string, texts: (string | RegExp)[], confirmLabel: string, shot?: string) {
  await expect(trigger).toBeVisible({ timeout: 15_000 });
  await trigger.click();
  const dialog = page.getByTestId(testId);
  await expect(dialog).toBeVisible();
  for (const text of texts) await expect(dialog).toContainText(text);
  await expect(dialog.getByRole("button", { name: confirmLabel })).toBeEnabled();
  expect(seen.writes, "nothing is written before the confirm").toEqual([]);
  await fits(page, dialog);
  if (shot) {
    fs.mkdirSync(OUT, { recursive: true });
    await page.screenshot({ path: path.join(OUT, `${shot}.png`) });
  }
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await expect(dialog).toHaveCount(0);
  expect(seen.writes, "Cancel writes nothing").toEqual([]);
}

const VIEWPORTS = [
  { name: "1440", viewport: { width: 1440, height: 900 }, mobile: false },
  { name: "390", viewport: { width: 390, height: 844 }, mobile: true },
];

for (const v of VIEWPORTS) {
  test.describe(`AA-1216 confirms at ${v.name}`, () => {
    test.use({ viewport: v.viewport, colorScheme: "light", isMobile: v.mobile, hasTouch: v.mobile });

    test(`agency invoice: Issue and Remove line stop at a confirm (${v.name})`, async ({ page, baseURL }) => {
      const seen = await prepare(page, baseURL!);
      await page.goto("/agency-billing/invoices/DRAFT-AAS-0001", { waitUntil: "domcontentloaded" });
      const main = page.locator("main");
      await stopsAtConfirm(
        page, seen,
        main.getByRole("button", { name: "Issue invoice" }),
        "confirm-issue-invoice",
        [/^Issue software fee to /, "1,299.00", "next gap-free invoice number", "agency's payment terms"],
        "Issue invoice",
        `aa1216-issue-invoice-${v.name}-light`,
      );
      await stopsAtConfirm(
        page, seen,
        main.getByRole("button", { name: "Remove line 2" }),
        "confirm-remove-line",
        ["Remove line 2", "Extra staff seats above the plan, October 2026"],
        "Remove line",
        `aa1216-remove-line-${v.name}-light`,
      );
      expect(seen.unmocked).toEqual([]);
      expect(seen.consoleErrors).toEqual([]);
    });

    test(`agency billing: Issue selected names the drafts and Cancel writes nothing (${v.name})`, async ({ page, baseURL }) => {
      const seen = await prepare(page, baseURL!);
      await page.goto("/agency-billing", { waitUntil: "domcontentloaded" });
      const main = page.locator("main");
      const chips = main.getByTestId("invoice-status-chips");
      await expect(chips.getByRole("radio", { name: "All (47)" })).toBeVisible({ timeout: 15_000 });
      await expect(main.getByRole("checkbox")).toHaveCount(0);
      await chips.getByRole("radio", { name: "Draft (9)" }).click();
      await expect(page).toHaveURL(/status=draft/);
      // USD drafts are software fees; VND is not enabled in this mock, so its drafts are listed as left out.
      await expect(main.getByRole("link", { name: "Draft · Software fee · October 2026" }).first()).toBeVisible();
      const boxes = main.getByRole("checkbox", { name: "Select row" });
      await expect(boxes).toHaveCount(9);
      for (const i of [0, 1, 2]) await boxes.nth(i).check();
      await stopsAtConfirm(
        page, seen,
        main.getByRole("button", { name: "Issue selected" }),
        "confirm-issue-selected",
        ["Blue Bamboo Holidays", "Software fee", "October 2026", "AAS × 2", "2,598.00", "Left out: the currency is not enabled",
          "Tour settlement", "payment terms", "next gap-free invoice number"],
        "Issue invoices",
        `aa1321-issue-selected-${v.name}-light`,
      );
      // Another page or filter starts with nothing selected.
      await chips.getByRole("radio", { name: /^All/ }).click();
      // Wait for the URL: until it changes, the kit control still holds "Draft" and drops a click on it (AA-1243).
      await expect(page).not.toHaveURL(/status=/);
      await chips.getByRole("radio", { name: /^Draft/ }).click();
      await expect(boxes).toHaveCount(9);
      await expect(main.getByRole("button", { name: "Issue selected" })).toHaveCount(0);
      expect(seen.unmocked).toEqual([]);
      expect(seen.consoleErrors).toEqual([]);
    });

    test(`agency billing: a bulk issue runs in order and reports each draft (${v.name})`, async ({ page, baseURL }) => {
      const seen = await prepare(page, baseURL!);
      const sent: string[] = [];
      await page.route("**/api/booking/agency-invoices/*/issue", async (route) => {
        sent.push(new URL(route.request().url()).pathname.split("/").at(-2)!);
        if (sent.length === 1) return route.fulfill({ status: 409, json: { detail: "no_lines", message: "an invoice without lines is not issued" } });
        return route.fulfill({ status: 200, json: { id: sent.at(-1), number: "AAS-2026-000777" } });
      });
      await page.goto("/agency-billing?status=draft", { waitUntil: "domcontentloaded" });
      const main = page.locator("main");
      const boxes = main.getByRole("checkbox", { name: "Select row" });
      await expect(boxes).toHaveCount(9, { timeout: 15_000 });
      for (const i of [0, 1, 2]) await boxes.nth(i).check();
      await main.getByRole("button", { name: "Issue selected" }).click();
      await page.getByTestId("confirm-issue-selected").getByRole("button", { name: "Issue invoices" }).dblclick();
      const result = page.getByTestId("issue-selected-result");
      await expect(result).toContainText("1 of 2 invoices issued");
      await expect(result).toContainText("Not issued: an invoice without lines is not issued");
      await expect(result.getByRole("link", { name: "Issued as AAS-2026-000777" })).toBeVisible();
      expect(sent, "one call per enabled draft, in the list's order").toEqual(["a0000000-ab10-4037-8000-f1c7e0a00002", "a0000000-ab10-4037-8000-f1c7e0a00012"]);
      await fits(page, result);
      await page.screenshot({ path: path.join(OUT, `aa1321-issue-result-${v.name}-light.png`) });
      await result.getByRole("button", { name: "Close" }).last().click();
      await expect(result).toHaveCount(0);
      expect(seen.unmocked).toEqual([]);
    });

    test(`agency invoice: a paid invoice names who approved each payment and when (${v.name})`, async ({ page, baseURL }) => {
      const seen = await prepare(page, baseURL!);
      await page.goto("/agency-billing/invoices/AAS-2026-000900", { waitUntil: "domcontentloaded" });
      const payments = page.getByTestId("invoice-payment");
      await expect(payments).toHaveCount(2, { timeout: 15_000 });
      await expect(payments.nth(0).getByTestId("payment-recorded-by")).toContainText("Wren Recorder");
      await expect(payments.nth(0).getByTestId("payment-approved-by")).toContainText(/Approved by Marlow Checker · 13 Oct 2026.*\d{1,2}:15/);
      await expect(payments.nth(0)).not.toContainText("self-approval");
      await expect(payments.nth(1).getByTestId("payment-approved-by")).toContainText("A staff member");
      await expect(payments.nth(1)).toContainText("Business-owner self-approval");
      await expect(page.locator("main")).not.toContainText("cog:");
      await expect(page.getByTestId("invoice-document")).toContainText("Invented footer: tax treatment wording");
      await expect(page.getByTestId("invoice-document")).toContainText("Bank transfer to Example Bank");
      const rail = (await page.getByTestId("invoice-left-to-pay").boundingBox())!;
      const doc = (await page.getByTestId("invoice-document").boundingBox())!;
      if (v.mobile) expect(rail.y, "left to pay comes before the document on a phone").toBeLessThan(doc.y);
      else expect(rail.x, "the money is beside the document").toBeGreaterThanOrEqual(doc.x + doc.width);
      await fits(page, page.getByTestId("invoice-document"));
      await page.screenshot({ path: path.join(OUT, `aa1321-paid-invoice-${v.name}-light.png`), fullPage: true });
      await page.goto("/agency-billing/invoices/AAS-2026-000901", { waitUntil: "domcontentloaded" });
      await expect(page.getByTestId("invoice-payments")).toContainText("No payment was needed", { timeout: 15_000 });
      await page.goto("/agency-billing/invoices/DRAFT-AAS-0001", { waitUntil: "domcontentloaded" });
      await expect(page.getByTestId("invoice-document")).toContainText("are set when this draft is issued", { timeout: 15_000 });
      await expect(page.getByTestId("invoice-payments")).toHaveCount(0);
      expect(seen.writes).toEqual([]);
      expect(seen.unmocked).toEqual([]);
      expect(seen.consoleErrors).toEqual([]);
    });

    test(`B2B desk: Accept stops at a confirm naming the line (${v.name})`, async ({ page, baseURL }) => {
      const seen = await prepare(page, baseURL!);
      await page.goto("/b2b-desk?tab=on-request", { waitUntil: "domcontentloaded" });
      // Fixture row 1 (TC-000001) is an open service line; its label names the item, never the line UUID.
      await stopsAtConfirm(
        page, seen,
        page.locator("main").getByRole("button", { name: /^Accept Private Hoi An Ancient Town Walking Tour .* for TC-000001$/ }),
        "confirm-accept-line",
        ["TC-000001", "Southeast Asia Discovery Travel and Incentives Agency Ltd 0", "sees it in its CRM at once"],
        "Accept line",
        `aa1216-desk-accept-${v.name}-light`,
      );
      expect(seen.unmocked).toEqual([]);
      expect(seen.consoleErrors).toEqual([]);
    });

    test(`add-ons: Back to draft and Retire stop at a confirm (${v.name})`, async ({ page, baseURL }) => {
      const seen = await prepare(page, baseURL!);
      await page.goto("/add-ons", { waitUntil: "domcontentloaded" });
      // Fixture rows (a table at 1440, cards at 390): 0 = draft "Lotus lake paddle" (Retire), 1 = published "Lantern night
      // walk" (Back to draft, Retire), 2 = retired (Back to draft), 3 = draft (Retire). The dialog text checks the row.
      const main = page.locator("main");
      await stopsAtConfirm(
        page, seen,
        main.getByRole("button", { name: "Back to draft" }).first(),
        "confirm-addon-action",
        ["Move Lantern night walk back to draft", "SVC-000101", "until a second person publishes it again"],
        "Back to draft",
        `aa1216-addon-back-to-draft-${v.name}-light`,
      );
      await stopsAtConfirm(
        page, seen,
        main.getByRole("button", { name: "Retire" }).nth(1),
        "confirm-addon-action",
        ["Retire Lantern night walk", "Agencies stop seeing this add-on at once"],
        "Retire",
      );
      await stopsAtConfirm(
        page, seen,
        main.getByRole("button", { name: "Retire" }).first(),
        "confirm-addon-action",
        ["Retire Lotus lake paddle", "The draft is set aside"],
        "Retire",
      );
      expect(seen.unmocked).toEqual([]);
      expect(seen.consoleErrors).toEqual([]);
    });
  });
}
