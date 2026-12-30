// e2e/layout/aa1489-dmc-list.spec.ts
// AA-1489, against the same mocked API as layout.spec.ts: the DMC list drawer at 1440 and 390 px, in English and
// Vietnamese. The count shows every problem of a row and what goes to the notes; the confirmation shows the address and
// notes changes, and "Create a new supplier" cannot be picked for a row that cannot be created. Nothing is wider than
// its dialog. Every name is invented. Screenshots land in $LAYOUT_SHOTS_DIR/aa1489-*.png.

import path from "node:path";
import { expect, test, type Locator, type Page } from "@playwright/test";
import { answer, CLOCK } from "./fixtures";
import { OUT } from "./paths";

function fakeAccessToken(): string {
  const b64 = (o: object) => Buffer.from(JSON.stringify(o)).toString("base64url");
  return `${b64({ alg: "none", typ: "JWT" })}.${b64({ token_use: "access", client_id: "layout-mock", sub: "u-layout", exp: 4102444800 })}.layout-mock`;
}

const ROW = {
  country_code: "VN", supplier_code: null, matched_by: null, changes: [], diff: [], candidates: [], resolution: null,
  problems: [], notes: [], note_lines: [], create_blocked: null, replaces: [], repoints: [], hide_ids: [], names: {}, unhide: false, action: "none", written: [],
};
const TERMS = "Payment terms (DMC list): deposit 30%; balance 30 days before arrival; basis Deposit, then the balance; method Bank transfer; note in USD";
const NO_CATEGORY = "Categories is blank: a new supplier needs at least one category";
const BLOCKED = "SUP-000013 already has this name in this country: link the row to it, it cannot be created a second time";
const RESULT = {
  dry_run: true, sha256: "a".repeat(64), filename: "invented.xlsx", batch: null, ignored_headers: [], bank_headers: [], template_version: 3,
  counts: { rows: 4, skipped: 0, new: 1, matched: 1, unchanged: 0, possible_duplicate: 1, conflicting: 0, invalid: 1, to_hide: 0, bank_ignored: 1 },
  rows: [
    {
      ...ROW, row: 2, status: "new", bucket: "new", company_name: "Invented Copper Quay Trails", note_lines: ["Place (DMC list): Copper Quay", TERMS],
      notes: ["Website: read as https://copperquay.example; the rest of the cell goes to the notes"],
    },
    { ...ROW, row: 3, status: "invalid", bucket: "invalid", company_name: "Invented Blank Co", problems: ["Website: no web address can be read in 'verify'", NO_CATEGORY] },
    {
      ...ROW, row: 4, status: "possible_duplicate", bucket: "possible_duplicate", company_name: "Invented Tin Harbour Tours", create_blocked: BLOCKED,
      candidates: [{ code: "SUP-000013", company_name: "Invented Tin Harbour Tours", country_code: "VN", similarity: 100, by: "name", hidden: true }],
    },
    {
      ...ROW, row: 5, status: "matched", bucket: "matched", company_name: "Invented Zinc Meadow", supplier_code: "SUP-000014", changes: ["address", "internal_notes"],
      note_lines: [TERMS],
      diff: [
        { field: "address", old: null, new: "12 Bank Road, Copper Quay", kind: "fill" },
        { field: "internal_notes", old: "old friend", new: `old friend\n${TERMS}`, kind: "add" },
      ],
    },
  ],
};

async function open(page: Page, baseURL: string, lang: "en" | "vi"): Promise<void> {
  const origin = new URL(baseURL).origin;
  await page.clock.setFixedTime(new Date(CLOCK));
  await page.context().addCookies([
    { name: "bk_access", value: fakeAccessToken(), url: origin },
    { name: "bk_lang", value: lang, url: origin },
  ]);
  await page.route("**/*", async (route) => {
    const url = new URL(route.request().url());
    if (url.origin !== origin) return route.fulfill({ status: 204, body: "" });
    if (!url.pathname.startsWith("/api/booking/")) return route.continue();
    const p = url.pathname.slice("/api/booking/".length);
    if (p === "supplier-lists") return route.fulfill({ status: 200, json: RESULT });
    if (p === "supplier-lists/batches") return route.fulfill({ status: 200, json: { items: [] } });
    const a = answer(route.request().method(), p, url.searchParams);
    if (!a) return route.fulfill({ status: 501, json: { detail: "layout_mock_unmocked" } });
    return route.fulfill({ status: a.status, json: a.body });
  });
  await page.goto("/suppliers", { waitUntil: "domcontentloaded" });
}

/** No element inside is cut off or pushed past the right edge of the box. */
async function expectFits(box: Locator, what: string): Promise<void> {
  const over = await box.evaluate((el) => {
    const right = el.getBoundingClientRect().right;
    return [...el.querySelectorAll<HTMLElement>("span, p, button, label, table")]
      .filter((n) => n.getClientRects().length > 0 && n.getBoundingClientRect().right > right + 1)
      .map((n) => (n.textContent ?? "").slice(0, 60));
  });
  expect(over, what).toEqual([]);
}

const WORDS = {
  en: { open: "Import DMC list", count: "Count", apply: "Apply", kept: "Kept in the notes: ", category: NO_CATEGORY, create: "Create a new supplier", address: "Address" },
  vi: { open: "Nhập danh sách DMC", count: "Đếm", apply: "Áp dụng", kept: "Giữ trong ghi chú: ", category: "Cột Categories đang trống: nhà cung cấp mới cần ít nhất một loại", create: "Tạo nhà cung cấp mới", address: "Địa chỉ" },
} as const;

for (const width of [1440, 390]) {
  test.describe(`${width} px`, () => {
    test.use({ viewport: { width, height: width === 390 ? 844 : 900 }, colorScheme: "light" });
    for (const lang of ["en", "vi"] as const) {
      test(`the count and the confirmation of a DMC list (${lang})`, async ({ page, baseURL }) => {
        const w = WORDS[lang];
        await open(page, baseURL!, lang);
        const drawer = page.getByRole("dialog").first();
        await expect(async () => {
          await page.getByRole("button", { name: w.open }).first().click({ timeout: 2_000 }); // a click before hydration is lost
          await expect(drawer).toBeVisible({ timeout: 2_000 });
        }).toPass();
        await drawer.locator('input[type="file"]').setInputFiles({ name: "invented.xlsx", mimeType: "application/octet-stream", buffer: Buffer.from("invented") });
        await drawer.getByRole("button", { name: w.count, exact: true }).click();
        // the table draws each row twice (wide and phone): only the shown one counts
        const counts = page.getByTestId("dmc-list-counts");
        await expect(counts.getByText(w.kept).filter({ visible: true }).first()).toBeVisible();
        await expect(counts.getByText(w.category).filter({ visible: true })).toBeVisible();
        await expect(counts.getByText(BLOCKED).filter({ visible: true })).toBeVisible();
        await expectFits(drawer, "the drawer");
        await counts.getByText(w.kept).filter({ visible: true }).first().scrollIntoViewIfNeeded();
        await page.screenshot({ path: path.join(OUT, `aa1489-count-${lang}-${width}.png`) });

        await drawer.getByRole("button", { name: w.apply, exact: true }).click();
        const confirm = page.getByTestId("dmc-list-confirm");
        await expect(confirm.getByTestId("dmc-confirm-new").getByText(w.kept)).toBeVisible();
        const dup = confirm.getByTestId("dmc-confirm-row-4");
        await expect(dup.getByLabel(w.create)).toBeDisabled();
        await expect(dup.getByText(BLOCKED)).toBeVisible();
        await expect(confirm.getByTestId("dmc-confirm-row-5").getByText(w.address, { exact: true }).filter({ visible: true }).first()).toBeVisible();
        await expectFits(confirm, "the confirmation");
        await dup.scrollIntoViewIfNeeded();
        await page.screenshot({ path: path.join(OUT, `aa1489-confirm-${lang}-${width}.png`) });
      });
    }
  });
}
