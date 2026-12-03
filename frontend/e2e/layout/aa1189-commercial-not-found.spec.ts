// e2e/layout/aa1189-commercial-not-found.spec.ts
// S300 audit addition to the per-agency Commercial panel: an agency id that matches no B2B partner (?partner=<unknown>
// from the Agencies tab, ?tenant=<unknown> from the CIS Tenant 360 link) opens the standard Booking not-found state —
// no panel, no "New assortment rule" button, no "No rule yet: the agency sees and sells every AA tour." line — and
// reads nothing for that id (rate cards, rules, preview, tariff). A known agency still opens the panel.
// 1440 x 900 and 390 x 844, against the same mocked API as layout.spec.ts (fixtures.ts; no real sign-in).
// Screenshots land in $LAYOUT_SHOTS_DIR/aa1189-commercial-*.png.

import path from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { answer, CLOCK } from "./fixtures";
import { OUT } from "./paths";

function fakeAccessToken(): string {
  const b64 = (o: object) => Buffer.from(JSON.stringify(o)).toString("base64url");
  return `${b64({ alg: "none", typ: "JWT" })}.${b64({ token_use: "access", client_id: "layout-mock", sub: "u-layout", exp: 4102444800 })}.layout-mock`;
}

const UNKNOWN = "7d9f8b00-0000-4000-8000-0000000d2f99";
// The reads of one agency the panel makes once it knows the agency.
const AGENCY_READS = /^pricing\/(partner-rate-cards|partner-assortment|partner-tariffs\/)/;

async function prepare(page: Page, baseURL: string): Promise<{ errors: string[]; agencyReads: string[] }> {
  const errors: string[] = [];
  const agencyReads: string[] = [];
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
    if (AGENCY_READS.test(p)) agencyReads.push(`${p}${url.search}`);
    const a = answer(req.method(), p, url.searchParams);
    if (!a) return route.fulfill({ status: 501, json: { detail: "layout_mock_unmocked" } });
    return route.fulfill({ status: a.status, json: a.body });
  });
  return { errors, agencyReads };
}

async function noSidewaysScroll(page: Page): Promise<void> {
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow, "the page does not scroll sideways").toBeLessThanOrEqual(1);
}

for (const vp of [
  { name: "1440", use: { viewport: { width: 1440, height: 900 } } },
  { name: "390", use: { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true } },
]) {
  test.describe(`Commercial panel, unknown agency (${vp.name})`, () => {
    test.use({ ...vp.use, colorScheme: "light" });

    for (const [kind, query] of [
      ["partner", `partner=${UNKNOWN}`],
      ["tenant", `tenant=${UNKNOWN}`],
    ] as const) {
      test(`?${kind}=<unknown> opens the not-found state`, async ({ page, baseURL }) => {
        const { errors, agencyReads } = await prepare(page, baseURL!);
        await page.goto(`/pricing/agency-tiers/commercial?${query}`, { waitUntil: "domcontentloaded" });
        const box = page.getByTestId("commercial-not-found");
        await expect(box.getByText("Agency not found")).toBeVisible({ timeout: 15_000 });
        await expect(box.getByRole("link", { name: "Back to agencies" })).toHaveAttribute("href", "/pricing/agency-tiers?tab=agencies");
        await expect(page.getByRole("button", { name: /New assortment rule/ })).toHaveCount(0);
        await expect(page.getByText(/No rule yet/)).toHaveCount(0);
        await expect(page.getByTestId("commercial-terms")).toHaveCount(0);
        await noSidewaysScroll(page);
        await page.screenshot({ path: path.join(OUT, `aa1189-commercial-unknown-${kind}-${vp.name}.png`) });
        expect(agencyReads, "nothing is read for an unknown agency").toEqual([]);
        expect(errors.filter((e) => !e.includes("layout_mock_unmocked"))).toEqual([]);
      });
    }

    test("a known agency still opens the panel", async ({ page, baseURL }) => {
      const { errors } = await prepare(page, baseURL!);
      await page.goto("/pricing/agency-tiers/commercial?partner=pt-1", { waitUntil: "domcontentloaded" });
      await expect(page.getByTestId("commercial-terms")).toBeVisible({ timeout: 15_000 });
      await expect(page.getByRole("button", { name: /New assortment rule/ })).toBeVisible();
      await expect(page.getByTestId("commercial-not-found")).toHaveCount(0);
      await noSidewaysScroll(page);
      expect(errors.filter((e) => !e.includes("layout_mock_unmocked"))).toEqual([]);
    });
  });
}
