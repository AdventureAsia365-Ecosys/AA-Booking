// e2e/layout/price-setup-journey.spec.ts
// AA-1258 / AA-1259 (S300 UI audit journey T1, findings J-04 / J-05) — set up the hotels and services of one tour on
// Price setup without leaving the drawer, against the production build with the Booking API mocked (same harness as
// layout.spec.ts; playwright.config.ts says why the fake session is safe):
//   - the drawer opens from the URL (`?tour=&tab=components`) and a reload keeps it open on the same tour and tab;
//   - the can-operate check shows the 12 nights without a hotel as one line, no rule code;
//   - a "No match" transfer is resolved with "Choose existing" (GET /booking/supply/options), another with "Create
//     service" (POST /booking/services, answered here), and Save sends both in one PUT …/components;
//   - the page never navigates while that happens (0 times leaving the drawer), at 1440 x 900, console clean;
//   - a service created inactive (it waits for a second person) is not added to the tour: the sheet says so instead.

import fs from "node:fs";
import path from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { answer, CLOCK } from "./fixtures";
import { OUT } from "./paths";

type Seen = { unmocked: string[]; writes: { method: string; path: string; body: unknown }[]; consoleErrors: string[]; navigations: string[] };

function fakeAccessToken(): string {
  const b64 = (o: object) => Buffer.from(JSON.stringify(o)).toString("base64url");
  return `${b64({ alg: "none", typ: "JWT" })}.${b64({ token_use: "access", client_id: "layout-mock", sub: "u-layout", exp: 4102444800 })}.layout-mock`;
}

const CREATED_SERVICE = { id: "svc-0900", code: "SVC-000900", title: "Invented harbour transfer", service_type: "transfer", unit: "vehicle", status: "active" };

async function prepare(page: Page, baseURL: string, created: object = CREATED_SERVICE): Promise<Seen> {
  const seen: Seen = { unmocked: [], writes: [], consoleErrors: [], navigations: [] };
  const origin = new URL(baseURL).origin;
  await page.clock.setFixedTime(new Date(CLOCK));
  await page.context().addCookies([{ name: "bk_access", value: fakeAccessToken(), url: origin }]);
  page.on("console", (m) => {
    if (m.type() === "error") seen.consoleErrors.push(m.text().slice(0, 300));
  });
  page.on("pageerror", (e) => seen.consoleErrors.push(`pageerror: ${String(e).slice(0, 300)}`));
  page.on("framenavigated", (f) => {
    if (f === page.mainFrame()) seen.navigations.push(new URL(f.url()).pathname);
  });
  await page.route("**/*", async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    if (url.origin !== origin) return route.fulfill({ status: 204, body: "" });
    if (!url.pathname.startsWith("/api/booking/")) return route.continue();
    const api = url.pathname.slice("/api/booking/".length);
    if (req.method() !== "GET") {
      seen.writes.push({ method: req.method(), path: api, body: req.postDataJSON() });
      if (req.method() === "POST" && api === "services") return route.fulfill({ status: 201, json: created });
      if (req.method() === "PUT" && /^catalog\/trip-plans\/[^/]+\/components$/.test(api)) {
        return route.fulfill({ status: 200, json: { trip_plan_id: "tp-0001", source_id: "tour-1", items: [] } });
      }
    }
    const a = answer(req.method(), api, url.searchParams);
    if (!a) {
      seen.unmocked.push(`${req.method()} ${url.pathname}${url.search}`);
      return route.fulfill({ status: 501, json: { detail: "layout_mock_unmocked", message: "No fixture for this call." } });
    }
    return route.fulfill({ status: a.status, json: a.body });
  });
  return seen;
}

test.use({ viewport: { width: 1440, height: 900 } });

test("T1: a tour's hotels and services are set up without leaving the drawer", async ({ page, baseURL }) => {
  const seen = await prepare(page, baseURL!);
  await page.goto("/pricing/workbench?tour=tour-1&tab=components");
  const drawer = page.getByTestId("components-drawer");
  await expect(drawer).toBeVisible();

  // AA-1258: the URL keeps the drawer across a reload.
  await page.reload();
  await expect(drawer).toBeVisible();
  await expect(page.getByTestId("plan-tabs").getByRole("tab", { selected: true })).toHaveText(/Hotels/);

  // AA-1258 (J-04): nights 1 to 12 are one line, with no rule code.
  const findings = page.getByTestId("operability-findings");
  await expect(findings).toContainText("Nights 1 to 12 have no hotel");
  await expect(findings).not.toContainText("(N1)");
  fs.mkdirSync(OUT, { recursive: true });
  await page.screenshot({ path: path.join(OUT, "t1-price-drawer-open-1440.png") });

  const startNavigations = seen.navigations.length;
  const unmatched = drawer.getByTestId("need-unmatched");
  await expect(unmatched).toHaveCount(2);

  // AA-1259: choose an existing service for the first "No match".
  await unmatched.first().getByRole("button", { name: "Choose existing" }).click();
  await drawer.getByRole("combobox", { name: "Type 2+ letters of a service" }).fill("lagoon");
  await drawer.getByRole("option", { name: /Invented lagoon pier transfer/ }).click();
  await expect(drawer.getByTestId("need-resolved")).toHaveCount(1);

  // AA-1259: create the service of the other one in the sheet.
  await drawer.getByTestId("need-unmatched").first().getByRole("button", { name: "Create service" }).click();
  const sheet = drawer.getByTestId("create-supply-sheet");
  const supplierSelect = sheet.locator("select").filter({ has: page.locator("option", { hasText: "Pick a supplier" }) });
  await expect(supplierSelect).toHaveCount(1);
  await supplierSelect.selectOption({ index: 1 });
  await sheet.getByRole("textbox").fill(CREATED_SERVICE.title);
  await sheet.getByRole("button", { name: "Create and add" }).click();
  await expect(drawer.getByTestId("need-resolved")).toHaveCount(2);
  await drawer.getByTestId("need-resolved").first().scrollIntoViewIfNeeded();
  await page.screenshot({ path: path.join(OUT, "t1-price-drawer-resolved-1440.png") });

  await page.getByRole("button", { name: "Save 2 changes" }).click();
  await expect.poll(() => seen.writes.filter((w) => w.method === "PUT").length).toBe(1);

  const create = seen.writes.find((w) => w.method === "POST" && w.path === "services");
  expect(create?.body).toMatchObject({ service_type: "transfer", unit: "vehicle", title: CREATED_SERVICE.title });
  const put = seen.writes.find((w) => w.method === "PUT")!.body as { items: { day_no: number; service_id?: string }[] };
  expect(put.items).toEqual(
    expect.arrayContaining([
      expect.objectContaining({ day_no: 1, service_id: "svc-0001" }),
      expect.objectContaining({ day_no: 3, service_id: CREATED_SERVICE.id }),
    ]),
  );
  expect(seen.navigations.slice(startNavigations).filter((p) => p !== "/pricing/workbench"), "never left Price setup").toEqual([]);
  expect(seen.unmocked).toEqual([]);
  expect(seen.consoleErrors).toEqual([]);
});

// AA-1260: Price readiness folded into Price setup.
test("the readiness route lands on Price setup with its filters, and the step rail filters the table", async ({ page, baseURL }) => {
  const seen = await prepare(page, baseURL!);
  await page.goto("/pricing/readiness?status=missing_rates&operable=blocked");
  await expect(page).toHaveURL(/\/pricing\/workbench\?status=missing_rates&operable=blocked$/);
  await expect(page.getByRole("heading", { level: 1, name: "Price setup" })).toBeVisible();

  const rail = page.getByTestId("step-rail");
  await expect(rail.getByRole("tab", { selected: true })).toHaveText(/All tours/);
  await rail.getByRole("tab", { name: /Load supplier rates/ }).click();
  await expect(page).toHaveURL(/next_step=load_rates/);
  await expect(rail.getByRole("tab", { selected: true })).toHaveText(/Load supplier rates/);
  await expect(page.getByRole("columnheader", { name: "Can operate" })).toBeVisible();
  await page.evaluate(() => document.querySelector("main")?.scrollTo(0, 0));
  await page.screenshot({ path: path.join(OUT, "price-setup-rail-1440.png") });
  expect(seen.unmocked).toEqual([]);
  expect(seen.consoleErrors).toEqual([]);
});

test("T1b: a service created inactive waits for activation and is not added to the tour", async ({ page, baseURL }) => {
  const seen = await prepare(page, baseURL!, { ...CREATED_SERVICE, status: "inactive" });
  await page.goto("/pricing/workbench?tour=tour-1&tab=components");
  const drawer = page.getByTestId("components-drawer");
  await expect(drawer).toBeVisible();
  await drawer.getByTestId("need-unmatched").first().getByRole("button", { name: "Create service" }).click();
  const sheet = drawer.getByTestId("create-supply-sheet");
  await sheet.locator("select").filter({ has: page.locator("option", { hasText: "Pick a supplier" }) }).selectOption({ index: 1 });
  await sheet.getByRole("textbox").fill(CREATED_SERVICE.title);
  await sheet.getByRole("button", { name: "Create and add" }).click();
  const waits = drawer.getByTestId("sheet-waits");
  await expect(waits).toContainText("stays inactive until a second person activates it");
  await expect(waits.getByRole("link", { name: "Open it (new tab)" })).toHaveAttribute("href", `/services/${CREATED_SERVICE.code}`);
  await expect(drawer.getByTestId("need-resolved")).toHaveCount(0);
  await waits.getByRole("button", { name: "Close" }).click();
  await expect(drawer.getByTestId("need-unmatched")).toHaveCount(2);
  expect(seen.writes.filter((w) => w.method === "PUT")).toEqual([]);
  expect(seen.unmocked).toEqual([]);
  expect(seen.consoleErrors).toEqual([]);
});
