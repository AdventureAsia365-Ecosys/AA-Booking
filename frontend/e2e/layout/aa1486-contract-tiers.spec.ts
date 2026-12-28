// e2e/layout/aa1486-contract-tiers.spec.ts
// AA-1486: publishing a supplier contract without cancellation tiers needs a stated reason, against the mocked API of
// layout.spec.ts (fixtures.ts; the draft has no tiers; the test token adds contract.publish, stub-api.mjs).
//   - the publish dialog warns and asks for a reason; Publish stays off while it is blank; the reason goes with the
//     publish; it is empty again at the next opening; a draft with tiers asks nothing and sends none;
//   - tiers taken away while the page is open: the refused publish asks for the reason in the same dialog;
//   - "Published without cancellation tiers" on Suppliers (every supplier, 5 first, then all) and on a supplier's
//     Contracts tab; hidden when there is none;
//   - 1440 x 900 and 390 x 844: no sideways scroll.
// Screenshots land in $LAYOUT_SHOTS_DIR/aa1486-*.png.

import path from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { answer, CLOCK } from "./fixtures";
import { OUT } from "./paths";

const REASON = "The supplier has not sent its cancellation terms yet";

function fakeAccessToken(): string {
  const b64 = (o: object) => Buffer.from(JSON.stringify(o)).toString("base64url");
  return `${b64({ alg: "none", typ: "JWT" })}.${b64({ token_use: "access", client_id: "layout-mock", sub: "u-layout", exp: 4102444800, layout_permissions: ["contract.publish"] })}.layout-mock`;
}

type Options = { tiers?: boolean; noList?: boolean; gone?: boolean };

/** The mocked API; `tiers`: every contract has tiers; `noList`: no published contract without them; `gone`: someone
 *  took the tiers away after the list was read. */
async function prepare(page: Page, baseURL: string, { tiers = false, noList = false, gone = false }: Options = {}) {
  const origin = new URL(baseURL).origin;
  const writes: unknown[] = [];
  await page.clock.setFixedTime(new Date(CLOCK));
  await page.context().addCookies([{ name: "bk_access", value: fakeAccessToken(), url: origin }]);
  await page.route("**/*", async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    if (url.origin !== origin) return route.fulfill({ status: 204, body: "" });
    if (!url.pathname.startsWith("/api/booking/")) return route.continue();
    const p = url.pathname.slice("/api/booking/".length);
    if (req.method() === "PATCH" && /^contracts\/[^/]+$/.test(p)) {
      writes.push(req.postDataJSON());
      if (gone && !req.postDataJSON().no_tiers_reason) return route.fulfill({ status: 409, json: { detail: "cancellation_tiers_missing", message: "Raw API text." } });
      return route.fulfill({ status: 409, json: { detail: "contract_not_draft", message: "Answered by the test." } });
    }
    const a = answer(req.method(), p, url.searchParams);
    if (!a) return route.fulfill({ status: 501, json: { detail: "layout_mock_unmocked" } });
    if (noList && p === "contracts/without-cancellation-tiers") return route.fulfill({ status: 200, json: { items: [] } });
    if (tiers && !(gone && writes.length) && /^suppliers\/[^/]+\/contracts$/.test(p)) {
      const body = a.body as { items: object[] };
      return route.fulfill({ status: 200, json: { ...body, items: body.items.map((k) => ({ ...k, has_cancellation_tiers: true })) } });
    }
    return route.fulfill({ status: a.status, json: a.body });
  });
  return writes;
}

async function openPublish(page: Page) {
  await page.getByRole("button", { name: /^Actions for .* 1$/ }).first().click();
  await page.getByRole("menuitem", { name: "Publish", exact: true }).click();
  const dialog = page.getByTestId("confirm-dialog");
  await expect(dialog).toBeVisible();
  return dialog;
}

async function noSidewaysScroll(page: Page) {
  expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
}

for (const [width, height] of [[1440, 900], [390, 844]] as const) {
  test.describe(`${width} x ${height}`, () => {
    test.use({ viewport: { width, height }, colorScheme: "light" });

    test("the publish dialog asks for a reason and starts empty each time", async ({ page, baseURL }) => {
      const writes = await prepare(page, baseURL!);
      await page.goto("/suppliers/SUP-000001?tab=contracts", { waitUntil: "domcontentloaded" });
      let dialog = await openPublish(page);
      await expect(dialog.getByTestId("no-tiers-warning")).toContainText("No cancellation tiers");
      const reason = dialog.getByLabel("Reason for publishing without cancellation tiers");
      const publish = dialog.getByRole("button", { name: "Publish", exact: true });
      await expect(publish).toBeDisabled();
      await reason.fill("   ");
      await expect(publish).toBeDisabled();
      await reason.fill(`  ${REASON} `);
      await expect(publish).toBeEnabled();
      await noSidewaysScroll(page);
      await page.screenshot({ path: path.join(OUT, `aa1486-publish-${width}.png`) });
      await dialog.getByRole("button", { name: "Cancel" }).click();
      await expect(dialog).toBeHidden();
      expect(writes).toEqual([]);

      dialog = await openPublish(page);
      await expect(dialog.getByLabel("Reason for publishing without cancellation tiers")).toHaveValue("");
      await expect(dialog.getByRole("button", { name: "Publish", exact: true })).toBeDisabled();
      await dialog.getByLabel("Reason for publishing without cancellation tiers").fill(REASON);
      await dialog.getByRole("button", { name: "Publish", exact: true }).click();
      await expect.poll(() => writes).toEqual([{ status: "published", no_tiers_reason: REASON }]);
    });

    test("the lists of published contracts without tiers", async ({ page, baseURL }) => {
      await prepare(page, baseURL!);
      await page.goto("/suppliers", { waitUntil: "domcontentloaded" });
      const panel = page.getByTestId("contracts-without-tiers");
      const rows = page.getByTestId("contracts-without-tiers-row");
      await expect(panel).toContainText("Published without cancellation tiers", { timeout: 15_000 });
      await expect(rows).toHaveCount(5);
      await expect(rows.nth(0)).toContainText("Reason: The supplier sends its cancellation terms");
      await expect(rows.nth(1)).toContainText("No reason recorded");
      await noSidewaysScroll(page);
      await panel.scrollIntoViewIfNeeded();
      await page.screenshot({ path: path.join(OUT, `aa1486-suppliers-${width}.png`) });
      await panel.getByRole("button", { name: "Show all 10" }).click();
      await expect(rows).toHaveCount(10);

      await page.goto("/suppliers/SUP-000001?tab=contracts", { waitUntil: "domcontentloaded" });
      await expect(rows).toHaveCount(1, { timeout: 15_000 });
      await expect(rows.getByRole("link")).toHaveCount(0); // the supplier is the page itself
      await noSidewaysScroll(page);
      await panel.scrollIntoViewIfNeeded();
      await page.screenshot({ path: path.join(OUT, `aa1486-contracts-tab-${width}.png`) });
    });
  });
}

test("a draft with tiers asks nothing and the empty list is hidden", async ({ page, baseURL }) => {
  const writes = await prepare(page, baseURL!, { tiers: true, noList: true });
  await page.goto("/suppliers/SUP-000001?tab=contracts", { waitUntil: "domcontentloaded" });
  const dialog = await openPublish(page);
  await expect(dialog.getByTestId("no-tiers-warning")).toHaveCount(0);
  await expect(dialog.getByLabel("Reason for publishing without cancellation tiers")).toHaveCount(0);
  await expect(page.getByTestId("contracts-without-tiers")).toHaveCount(0);
  await dialog.getByRole("button", { name: "Publish", exact: true }).click();
  await expect.poll(() => writes).toEqual([{ status: "published" }]);
});

test("tiers taken away while the page is open: the dialog then asks for the reason", async ({ page, baseURL }) => {
  const writes = await prepare(page, baseURL!, { tiers: true, gone: true });
  await page.goto("/suppliers/SUP-000001?tab=contracts", { waitUntil: "domcontentloaded" });
  const dialog = await openPublish(page);
  const publish = dialog.getByRole("button", { name: "Publish", exact: true });
  await publish.click();
  await expect(dialog).toContainText("This contract has no cancellation tiers. Give the reason to publish it without them.");
  await expect(publish).toBeDisabled();
  await dialog.getByLabel("Reason for publishing without cancellation tiers").fill(REASON);
  await publish.click();
  await expect.poll(() => writes).toEqual([{ status: "published" }, { status: "published", no_tiers_reason: REASON }]);
});
