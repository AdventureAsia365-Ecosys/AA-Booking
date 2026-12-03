// e2e/layout/s303-supplier-gate.spec.ts
// AA-1358 S303 polish, against the same mocked API as layout.spec.ts (fixtures.ts; no real sign-in): the B2B desk's
// "Waiting for suppliers" tab
//   - names each hold by its tour / hotel title and travel dates and each line by its title, date and nights or days;
//     the agency's CRM keys ("crm-line:<uuid>") only appear shortened ("crm-line · 72ed25fd"), never in full;
//   - counts the waiting lines in words ("1 line waits for suppliers", "2 lines wait for suppliers");
//   - at 390 px keeps the status pill inside its card (it was clipped at the right edge);
//   - reads in Vietnamese when the staff member picked it (bk_lang cookie), counts included.
// Screenshots land in $LAYOUT_SHOTS_DIR/s303-supplier-gate-*.png.

import path from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { answer, CLOCK } from "./fixtures";
import { OUT } from "./paths";

function fakeAccessToken(): string {
  const b64 = (o: object) => Buffer.from(JSON.stringify(o)).toString("base64url");
  return `${b64({ alg: "none", typ: "JWT" })}.${b64({ token_use: "access", client_id: "layout-mock", sub: "u-layout", exp: 4102444800 })}.layout-mock`;
}

const LINE_ID = "72ed25fd-27ea-4ceb-8e9a-585b1aed1ca5";
const PROPOSAL_ID = "4a82a638-b717-4572-8d4a-ab2b44a435aa";
const DUE = "2026-10-24T07:00:00Z";

function line(ref: string, title: string, over: Record<string, unknown> = {}) {
  return {
    line_ref: ref, title, service_date: "2026-11-20", nights: null, days: null, basis: "supplier",
    supplier_state: "not_requested", due_at: null, blocking: true, requests: [], ...over,
  };
}

const HOLDS = {
  items: [
    {
      hold_id: "00000000-0000-4000-8000-0000000013a1", quote_id: "q-1", partner_id: "p-1",
      agency_name: "Invented Lotus Travel", proposal_ref: `crm-line:${LINE_ID}`,
      title: "Invented Lantern Hotel · Deluxe", start_date: "2026-11-20", end_date: "2026-11-21",
      expires_at: "2026-10-25T02:07:00Z", ready: false,
      lines: [line(LINE_ID, "Invented Lantern Hotel · Deluxe", { nights: 2 })],
    },
    {
      hold_id: "00000000-0000-4000-8000-0000000013a2", quote_id: "q-2", partner_id: "p-1",
      agency_name: "Invented Lotus Travel", proposal_ref: `crm-proposal:${PROPOSAL_ID}`,
      title: "Invented Old Quarter Walk", start_date: "2026-11-22", end_date: "2026-11-24",
      expires_at: "2026-10-26T10:11:00Z", ready: false,
      lines: [
        line("f80adb7c-a4bd-455e-b78f-bcc741482515", "Invented Old Quarter Walk", {
          days: 3, supplier_state: "waiting", due_at: DUE,
          requests: [{ code: "SR-000008", status: "open", due_at: DUE, supplier_name: "Invented River DMC" }],
        }),
        line("0f6c1e7a-3b0c-4d55-9a51-0d8c7a1c2b3d", "Invented Night Train", { nights: 1 }),
        line("1a2b3c4d-0000-4000-8000-000000000001", "Invented Contract Room", { basis: "contract", blocking: false, supplier_state: null }),
      ],
    },
  ],
};

async function prepare(page: Page, baseURL: string): Promise<string[]> {
  const errors: string[] = [];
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
    if (url.origin !== origin) return route.fulfill({ status: 204, body: "" });
    if (!url.pathname.startsWith("/api/booking/")) return route.continue();
    const p = url.pathname.slice("/api/booking/".length);
    if (p === "b2b-desk/supplier-gate") return route.fulfill({ status: 200, json: HOLDS });
    const a = answer(req.method(), p, url.searchParams);
    if (!a) return route.fulfill({ status: 501, json: { detail: "layout_mock_unmocked" } });
    return route.fulfill({ status: a.status, json: a.body });
  });
  return errors;
}

async function expectLabels(page: Page): Promise<void> {
  await expect(page.getByText("Invented Old Quarter Walk").first()).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText("1 line waits for suppliers")).toBeVisible();
  await expect(page.getByText("2 lines wait for suppliers")).toBeVisible();
  await expect(page.getByText("Ref crm-line · 72ed25fd")).toBeVisible();
  await expect(page.getByText("Ref crm-proposal · 4a82a638")).toBeVisible();
  await expect(page.getByText("2 nights").first()).toBeVisible();
  await expect(page.getByText("3 days")).toBeVisible();
  const body = await page.locator("main").innerText();
  expect(body, "no full CRM id is printed").not.toContain(LINE_ID);
  expect(body).not.toContain(PROPOSAL_ID);
  expect(body).not.toContain("line(s)");
}

test.describe("390 x 844 phone (S303)", () => {
  test.use({ viewport: { width: 390, height: 844 }, colorScheme: "light", isMobile: true, hasTouch: true });

  test("the waiting-for-suppliers cards name the booking and keep the pill inside", async ({ page, baseURL }) => {
    const errors = await prepare(page, baseURL!);
    await page.goto("/b2b-desk?tab=supplier-gate", { waitUntil: "domcontentloaded" });
    await expectLabels(page);
    const cards = page.locator("[data-kit-row]");
    await expect(cards).toHaveCount(2);
    const fit = await cards.evaluateAll((els) =>
      els.map((card) => {
        const box = card.getBoundingClientRect();
        return [...card.querySelectorAll("span.rounded-full")].map((pill) => {
          const r = pill.getBoundingClientRect();
          return { text: (pill.textContent ?? "").trim(), inside: r.left >= box.left - 1 && r.right <= box.right + 1 };
        });
      }),
    );
    for (const pill of fit.flat()) expect(pill.inside, `pill "${pill.text}" is inside its card`).toBe(true);
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(1);
    await cards.first().scrollIntoViewIfNeeded();
    await page.screenshot({ path: path.join(OUT, "s303-supplier-gate-390.png"), fullPage: true });
    expect(errors.filter((e) => !e.includes("layout_mock_unmocked"))).toEqual([]);
  });
});

test.describe("1440 x 900 desktop (S303)", () => {
  test.use({ viewport: { width: 1440, height: 900 }, colorScheme: "light" });

  test("the waiting-for-suppliers table names the booking and its lines", async ({ page, baseURL }) => {
    const errors = await prepare(page, baseURL!);
    await page.goto("/b2b-desk?tab=supplier-gate", { waitUntil: "domcontentloaded" });
    await expectLabels(page);
    await expect(page.getByRole("columnheader", { name: "Booking" })).toBeVisible();
    await page.screenshot({ path: path.join(OUT, "s303-supplier-gate-1440.png"), fullPage: true });
    expect(errors.filter((e) => !e.includes("layout_mock_unmocked"))).toEqual([]);
  });

  test("the counts and nights read in Vietnamese when picked", async ({ page, baseURL }) => {
    const errors = await prepare(page, baseURL!);
    await page.context().addCookies([{ name: "bk_lang", value: "vi", url: new URL(baseURL!).origin }]);
    await page.goto("/b2b-desk?tab=supplier-gate", { waitUntil: "domcontentloaded" });
    await expect(page.getByText("1 dòng chờ nhà cung cấp")).toBeVisible({ timeout: 15_000 });
    await expect(page.getByText("2 dòng chờ nhà cung cấp")).toBeVisible();
    await expect(page.getByText("2 đêm").first()).toBeVisible();
    await expect(page.getByText("Mã crm-line · 72ed25fd")).toBeVisible();
    expect(errors.filter((e) => !e.includes("layout_mock_unmocked"))).toEqual([]);
  });
});
