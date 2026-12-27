// e2e/layout/aa1480-photos.spec.ts
// AA-1480: every staff screen that shows a CIS photo loads the URL the API sent, here files of the photos CDN: the small
// file (600 px) in lists, strips and galleries, the large one (1600 px) for a cover or an opened photo. The real page
// policy (CSP) must allow the host, no image request may go to the CIS API, and a photo without a URL is the neutral tile.
// 1440 x 900 and 390 x 844, against the same mocked API as layout.spec.ts (fixtures.ts; no real sign-in).

import { expect, test, type Page } from "@playwright/test";
import { answer, CLOCK } from "./fixtures";

const CDN = "https://img.lumiguides.it.com/";
const PIXEL = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==", "base64");

function fakeAccessToken(): string {
  const b64 = (o: object) => Buffer.from(JSON.stringify(o)).toString("base64url");
  return `${b64({ alg: "none", typ: "JWT" })}.${b64({ token_use: "access", client_id: "layout-mock", sub: "u-layout", exp: 4102444800 })}.layout-mock`;
}

async function prepare(page: Page, baseURL: string): Promise<{ images: string[]; errors: string[] }> {
  const images: string[] = [];
  const errors: string[] = [];
  const origin = new URL(baseURL).origin;
  await page.clock.setFixedTime(new Date(CLOCK));
  await page.context().addCookies([{ name: "bk_access", value: fakeAccessToken(), url: origin }]);
  page.on("console", (m) => {
    if (m.type() === "error") errors.push(m.text().slice(0, 300));
  });
  await page.route("**/*", async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    if (url.origin !== origin) {
      if (req.resourceType() !== "image") return route.fulfill({ status: 204, body: "" });
      images.push(req.url());
      return route.fulfill({ status: 200, contentType: "image/png", body: PIXEL });
    }
    if (!url.pathname.startsWith("/api/booking/")) return route.continue();
    const a = answer(req.method(), url.pathname.slice("/api/booking/".length), url.searchParams);
    if (!a) return route.fulfill({ status: 501, json: { detail: "layout_mock_unmocked" } });
    return route.fulfill({ status: a.status, json: a.body });
  });
  return { images, errors };
}

/** A photo of this name and size is on the page: a CDN file that was painted (a blocked or broken one becomes the neutral tile). */
async function shown(page: Page, name: string, width: 600 | 1600): Promise<void> {
  const img = page.locator(`img[src^="${CDN}testland/${name}"][src*="-${width}.webp?v="]:visible`).first();
  // A list that renders its rows again swaps the <img> node while the scroll waits for it to be stable, and that call
  // does not look the locator up again: take the current node each time, inside the same 15 s.
  await expect(async () => img.scrollIntoViewIfNeeded({ timeout: 5_000 })).toPass({ timeout: 15_000 });
  await expect.poll(() => img.evaluate((el: HTMLImageElement) => el.complete && el.naturalWidth > 0)).toBe(true);
}

for (const vp of [
  { name: "1440", use: { viewport: { width: 1440, height: 900 } } },
  { name: "390", use: { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true } },
]) {
  test.describe(`CIS photos (${vp.name})`, () => {
    test.use({ ...vp.use, colorScheme: "light" });

    test("lists, covers, galleries and the opened photo load the URL of the API", async ({ page, baseURL }) => {
      const { images, errors } = await prepare(page, baseURL!);
      await page.goto("/catalog/trip-plans", { waitUntil: "domcontentloaded" });
      await shown(page, "layout-tour-", 600);
      await page.goto("/catalog/trip-plans/tour-00001?tab=overview", { waitUntil: "domcontentloaded" });
      await shown(page, "layout-tour-", 1600);
      await page.goto("/catalog/trip-plans/tour-00001?tab=photos", { waitUntil: "domcontentloaded" });
      await shown(page, "layout-plan-0", 600);
      await page.goto("/catalog/countries", { waitUntil: "domcontentloaded" });
      await shown(page, "layout-country-", 600);
      await expect(page.locator('[data-cis-photo="none"]').first(), "a country without a photo").toBeAttached();
      await page.goto("/catalog/countries/LA", { waitUntil: "domcontentloaded" });
      await shown(page, "layout-country-", 1600);
      await shown(page, "layout-gallery-0", 600);
      await page.getByTestId("country-photos").getByRole("button").first().click();
      await shown(page, "layout-gallery-0", 1600);

      expect(images.filter((u) => !u.startsWith(CDN))).toEqual([]);
      expect(errors.filter((e) => !e.includes("layout_mock_unmocked") && !e.includes("501"))).toEqual([]);
    });
  });
}
