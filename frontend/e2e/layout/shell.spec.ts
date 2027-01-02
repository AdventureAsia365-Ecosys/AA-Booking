// e2e/layout/shell.spec.ts
// AA-1297 — the Booking shell, drawn by the kit AppShell from ui/local/useBookingShell.tsx, on the production build with the
// mocked API: what a person stored before still counts, the account menu by keyboard, signing out, a role with few tabs,
// and a phone: the page's name is never cut, the language and theme switches are in the account menu, Alerts has the unread number. The menu's
// groups and links: sidebar-groups.spec.ts; the Apps menu: aa1390-today-peers.spec.ts. The kit parts on their own are
// tested in AA-CIS-App. Pictures (1440, 1024, 768, 390; light and dark; EN and VI) land in $LAYOUT_SHOTS_DIR/shell-*.png.

import path from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { answer, CLOCK } from "./fixtures";
import { OUT } from "./paths";

interface Who { lang?: "en" | "vi"; claims?: object; stored?: Record<string, string>; unread?: number }

function token(claims: object): string {
  const b64 = (o: object) => Buffer.from(JSON.stringify(o)).toString("base64url");
  return `${b64({ alg: "none", typ: "JWT" })}.${b64({ token_use: "access", client_id: "layout-mock", sub: "u-layout", exp: 4102444800, ...claims })}.layout-mock`;
}

const side = (page: Page) => page.getByTestId("admin-sidebar");
const nav = (page: Page) => page.getByTestId("sidebar-nav");
const bar = (page: Page) => page.getByRole("banner");
const bottom = (page: Page) => page.getByTestId("admin-bottom-nav");
const account = (page: Page) => page.getByRole("button", { name: /^Layout Check, / });
const width = (page: Page) => side(page).evaluate((el) => Math.round(el.getBoundingClientRect().width));

async function open(page: Page, baseURL: string, to: string, { lang = "en", claims = {}, stored = {}, unread = 3 }: Who = {}) {
  const origin = new URL(baseURL).origin;
  const seen = { errors: [] as string[], notifications: 0 };
  await page.clock.setFixedTime(new Date(CLOCK));
  await page.context().addCookies([
    { name: "bk_access", value: token(claims), url: origin },
    { name: "bk_lang", value: lang, url: origin },
  ]);
  page.on("console", (m) => { if (m.type() === "error") seen.errors.push(m.text().slice(0, 300)); });
  page.on("pageerror", (e) => seen.errors.push(`pageerror: ${String(e).slice(0, 300)}`));
  await page.addInitScript((kv) => {
    if (sessionStorage.getItem("seeded")) return; // a reload keeps what the page stored itself
    sessionStorage.setItem("seeded", "1");
    for (const [k, v] of Object.entries(kv)) localStorage.setItem(k, v);
  }, stored);
  await page.route("**/api/booking/**", async (route) => {
    const url = new URL(route.request().url());
    const p = url.pathname.slice("/api/booking/".length);
    const a = answer(route.request().method(), p, url.searchParams);
    if (!a) return route.fulfill({ status: 501, json: { detail: "layout_mock_unmocked" } });
    if (p !== "notifications") return route.fulfill({ status: a.status, json: a.body });
    seen.notifications += 1;
    return route.fulfill({ status: 200, json: { ...(a.body as object), unread_count: unread } });
  });
  await page.goto(to, { waitUntil: "load" });
  await expect(side(page)).toHaveAttribute("data-hydrated", "true", { timeout: 20_000 });
  return seen;
}

const sideways = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);

test("what was stored before still counts: the rail, the folded groups, the theme", async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const stored = { cis_sidebar: "collapsed", "aa_nav_groups:booking": "supply=open", bk_theme: "dark" };
  const seen = await open(page, baseURL!, "/cases", { stored });
  await expect.poll(() => width(page)).toBe(68);
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await expect(side(page).getByRole("button", { name: "Sign out" })).toBeHidden();
  await page.getByTestId("sidebar-collapse").click();
  await expect.poll(() => width(page)).toBe(236);
  await expect(page.getByTestId("nav-group-supply-toggle")).toHaveAttribute("aria-expanded", "true");
  await expect(page.getByTestId("nav-group-pricing-toggle")).toHaveAttribute("aria-expanded", "false");
  await page.getByRole("button", { name: "Theme: Dark. Switch to System" }).click();
  await page.reload({ waitUntil: "load" });
  await expect(side(page)).toHaveAttribute("data-collapsed", "false");
  await expect(page.getByRole("button", { name: "Theme: System. Switch to Light" })).toBeVisible();
  expect(seen.errors).toEqual([]);
});

test("one current item, also on Settings; Notifications marks none in the sidebar; the crumb names the page", async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await open(page, baseURL!, "/settings");
  const current = nav(page).locator('[aria-current="page"]');
  await expect(current).toHaveCount(1);
  await expect(current).toHaveAccessibleName("Settings");
  await expect(bar(page)).toContainText(/Booking\s*\/\s*Settings/);
  await page.goto("/notifications");
  await expect(bar(page)).toContainText(/Booking\s*\/\s*Notifications/);
  await expect(current).toHaveCount(0);
});

test("the staff card and Collapse stay in view with every group open", async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 1440, height: 700 });
  const stored = { "aa_nav_groups:booking": "b2b=open,operations=open,supply=open,pricing=open,catalog-from-cis=open,admin=open" };
  await open(page, baseURL!, "/cases", { stored });
  await expect(page.getByTestId("sidebar-staff")).toBeInViewport({ ratio: 1 });
  await expect(page.getByTestId("sidebar-staff")).toContainText("Layout Check");
  await expect(page.getByTestId("sidebar-staff")).toContainText("Admin");
  await expect(page.getByTestId("sidebar-collapse")).toBeInViewport({ ratio: 1 });
});

test("the account menu by keyboard: the role, Esc gives the focus back, CIS in a new tab, Settings through the router", async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await open(page, baseURL!, "/cases");
  await account(page).focus();
  await page.keyboard.press("Enter");
  const item = (name: string | RegExp) => page.getByRole("menuitem", { name });
  await expect(bar(page)).toContainText("Admin · layout.check@example.test");
  await expect(item("Settings")).toBeFocused();
  await page.keyboard.press("ArrowDown");
  await expect(item(/^Open CIS admin/)).toBeFocused();
  await expect(item(/^Open CIS admin/)).toHaveAttribute("target", "_blank");
  await page.keyboard.press("Escape");
  await expect(page.getByRole("menu")).toHaveCount(0);
  await expect(account(page)).toBeFocused();
  await page.evaluate(() => { (window as unknown as { kept: boolean }).kept = true; });
  await page.keyboard.press("Enter");
  await item("Settings").click();
  await expect(page).toHaveURL(/\/settings$/);
  expect(await page.evaluate(() => (window as unknown as { kept?: boolean }).kept), "the app was not loaded again").toBe(true);
});

for (const from of ["account menu", "staff card"]) {
  test(`Sign out of the ${from} follows the address of the answer`, async ({ page, baseURL }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await open(page, baseURL!, "/cases");
    await page.route("https://staff-auth.example.test/**", (r) => r.fulfill({ status: 200, contentType: "text/html", body: "signed out" }));
    await page.route("**/api/auth/logout", (r) => r.fulfill({ status: 200, json: { logoutUrl: "https://staff-auth.example.test/logout?client_id=demo" } }));
    if (from === "account menu") {
      await account(page).click();
      await page.getByRole("menuitem", { name: "Sign out" }).click();
    } else {
      await side(page).getByRole("button", { name: "Sign out" }).click();
    }
    await expect(page).toHaveURL(/^https:\/\/staff-auth\.example\.test\/logout/);
  });
}

test("a role with few tabs sees only those, in the sidebar, in the bottom bar and by address", async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await open(page, baseURL!, "/cases", { claims: { layout_tabs: ["cases", "hotels"] } });
  await expect(bottom(page).getByRole("link")).toHaveText([/Today/, /Cases/, /Alerts/]);
  const hrefs = await nav(page).getByRole("link", { includeHidden: true }).evaluateAll((els) => els.map((e) => e.getAttribute("href")));
  expect(hrefs).toEqual(["/today", "/cases", "/hotels", "/settings"]);
  await page.goto("/b2b-desk");
  await expect(page.getByText("You do not have access to this page")).toBeVisible();
});

test("a phone: the bell is Alerts in the bottom bar, with one request for the number", async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const seen = await open(page, baseURL!, "/cases");
  await expect(bottom(page).getByRole("link", { name: "Alerts 3 unread" })).toHaveAttribute("href", "/notifications");
  await expect(bar(page).getByRole("button", { name: /^Notifications/ })).toHaveCount(0);
  expect(seen.notifications).toBe(1);
  await page.setViewportSize({ width: 1440, height: 900 });
  await expect(bar(page).getByRole("button", { name: "Notifications, 3 unread" })).toBeVisible();
  await expect(bottom(page)).toBeHidden();
});

test("a phone: the language and theme switches are in the account menu, and only there", async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const seen = await open(page, baseURL!, "/cases");
  await expect(page.getByTestId("lang-switch").filter({ visible: true })).toHaveCount(0);
  await account(page).click();
  await page.getByTestId("lang-switch").filter({ visible: true }).getByRole("button", { name: "VI" }).click();
  await expect(bar(page)).toContainText("Hồ sơ chuyến đi");
  await expect(bar(page)).toContainText("Ngôn ngữ");
  await expect(page.getByTestId("topbar-theme")).toBeHidden();
  await page.getByTestId("account-theme").getByText("Tối", { exact: true }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await page.setViewportSize({ width: 1440, height: 900 });
  await expect(page.getByTestId("lang-switch").filter({ visible: true })).toHaveCount(1);
  await expect(page.getByTestId("topbar-theme")).toBeVisible();
  await expect(page.getByTestId("account-theme")).toHaveCount(0);
  expect(seen.errors).toEqual([]);
});

test("a printed page has no sidebar, top bar or bottom bar (app/globals.css)", async ({ page, baseURL }) => {
  await open(page, baseURL!, "/cases");
  await page.emulateMedia({ media: "print" });
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 900 });
    for (const part of [side(page), bar(page), bottom(page)]) await expect(part).toBeHidden();
  }
});

for (const lang of ["en", "vi"] as const) {
  test(`a phone: the top bar cuts no page's name at 390 (${lang})`, async ({ page, baseURL }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await open(page, baseURL!, "/notifications", { lang });
    await page.evaluate(() => document.fonts.ready);
    const cut = await page.evaluate(() => {
      // Every name the crumb can show: this page's and the sidebar's entries, each put in the crumb in turn.
      const title = document.querySelector<HTMLElement>('header[data-kit-top="bar"] span[title]')!;
      const entries = [...document.querySelectorAll<HTMLElement>('[data-testid="sidebar-nav"] a')].map((a) => a.title);
      return [title.textContent!, ...entries].map((name) => {
        title.textContent = name;
        return { name, over: title.scrollWidth - title.clientWidth, room: title.parentElement!.clientWidth };
      });
    });
    expect(cut.length).toBeGreaterThan(25);
    expect(cut.filter((c) => c.over > 0)).toEqual([]);
    expect(await sideways(page)).toBeLessThanOrEqual(0);
  });
}

for (const [w, h] of [[1440, 900], [1024, 800], [768, 900], [390, 844]] as const) {
  for (const scheme of ["light", "dark"] as const) {
    for (const lang of ["en", "vi"] as const) {
      test(`pictures ${w} ${scheme} ${lang}: the bar fits, nothing scrolls sideways`, async ({ page, baseURL }) => {
        const shot = (state: string) => page.screenshot({ path: path.join(OUT, `shell-${w}-${scheme}-${lang}-${state}.png`) });
        await page.setViewportSize({ width: w, height: h });
        const seen = await open(page, baseURL!, "/pricing/rules", { lang, stored: { bk_theme: scheme } });
        expect(await bar(page).evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(0);
        expect(await sideways(page)).toBeLessThanOrEqual(0);
        await shot("page");
        await account(page).click();
        await expect(page.getByRole("menuitem")).toHaveCount(3);
        await shot("account-menu");
        await page.keyboard.press("Escape");
        if (w === 390) {
          await bottom(page).getByRole("button", { name: "Menu" }).click();
          await expect(side(page)).toBeInViewport({ ratio: 1 });
          await shot("drawer");
        }
        expect(seen.errors).toEqual([]);
      });
    }
  }
}
