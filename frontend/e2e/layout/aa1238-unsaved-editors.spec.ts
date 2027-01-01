// e2e/layout/aa1238-unsaved-editors.spec.ts
// AA-1238 — an editor in a drawer or a dialog asks (the kit question, never window.confirm) before typed text is lost,
// against the same mocked API as layout.spec.ts. FormDrawer is checked in full on "Add departure"; every editor that
// wires the kit hook itself is checked for the same rule: opened and closed unchanged it closes; with something typed
// it asks, "Stay" keeps the text and "Leave" closes.
// AA-1484: the editors AA-1238 left (picked files, the create sheet, marked nights, profile choices, the rule boxes of a
// sale exception, the price of a proposal) are checked at 1440 and 390 px for every way to close: x, Escape, Cancel and
// a click outside.

import { expect, test, type Locator, type Page, type Route } from "@playwright/test";
import { caseAnswer, CUSTOM_CASE } from "./case-fixtures";
import { answer, CLOCK } from "./fixtures";

function fakeAccessToken(permissions: string[] = []): string {
  const b64 = (o: object) => Buffer.from(JSON.stringify(o)).toString("base64url");
  return `${b64({ alg: "none", typ: "JWT" })}.${b64({ token_use: "access", client_id: "layout-mock", sub: "u-layout", exp: 4102444800, layout_permissions: permissions })}.layout-mock`;
}

type Json = Record<string, unknown>;
type Extra = (method: string, path: string, route: Route) => Promise<unknown> | Json | null;

const at = (hours: number) => new Date(Date.parse(CLOCK) + hours * 3_600_000).toISOString();
const REQUEST = {
  id: "00000000-0000-4000-8000-0000000238a1", code: "SR-000031", partner_id: "p-1", agency_name: "Invented Kestrel Travel",
  proposal_ref: "PR-1", supplier_id: "s-1", supplier_name: "Invented Lotus Bay DMC", status: "open", sent_at: at(-20),
  due_at: at(5), answer_hours: 24, next_reminder_at: null, reminder_count: 0, last_reminded_at: null,
  overdue_notified_at: null, mail_status: "sent", redirected: false, mail_error: null, answered_at: null,
  answered_by: null, supplier_ref: null, new_net_amount: null, new_net_currency: null, decline_code: null,
  cancelled_at: null, cancelled_by: null, cancel_reason: null, created_by: "u-layout", created_at: at(-20),
  first_quote_id: "q-1", item_count: 1, first_item: "Invented Lantern Hotel - Deluxe", start_date: "2026-11-20",
  end_date: "2026-11-23", nights: 3, party_size: 2, net_total: "540.00", net_currency: "USD", test_data: false,
};
const REQUESTS = { items: [REQUEST], time_zone: "Asia/Ho_Chi_Minh", counts: { open: 1, overdue: 0, answered: 0, all: 1 } };
const SUPPLIER_BOOKING = {
  id: "00000000-0000-4000-8000-0000000238b1", code: "SB-000238", trip_case: { id: "c-1", code: CUSTOM_CASE, status: "confirmed" },
  channel: "b2b", version_item_id: null, item_position: null, supplier: { id: "s-1", code: "SUP-000001", name: "Invented Lotus Bay DMC" },
  hotel_room_type_id: null, service_id: null, item_description: "Invented lagoon boat", service_date: "2026-11-20",
  nights: null, pax: 2, net_amount: "80.00", net_currency: "USD", status: "requested", live: true, requested_at: at(-20),
  requested_by: null, confirmed_at: null, confirmed_by: null, confirmation_ref: null, declined_at: null, decline_code: null,
  cancelled_at: null, cancel_reason: null, voucher_file_id: null, b2b_line: null, notes: null, service_time: null,
  pickup_point: null, dropoff_point: null, voucher_note: null, supplier_cancel_fee: null, supplier_cancel_fee_currency: null,
  quote_part_id: null, quantity: null, tour_day: null, request_answer: null, files: [], created_at: at(-20), updated_at: at(-20),
};

/** The bill of the shared list as the detail endpoint answers it. */
function billDetail(code: string): Json | null {
  const list = answer("GET", "supplier-bills", new URLSearchParams())?.body as { items: ({ code: string } & Json)[] };
  const bill = list.items.find((b) => b.code === code);
  return bill ? { ...bill, lines: [], payouts: [], files: [] } : null;
}

function own(method: string, p: string): Json | null {
  if (method !== "GET") return null;
  if (p === "b2b-desk/supplier-requests") return REQUESTS;
  if (p.endsWith("/preview")) return { code: REQUEST.code, quotes: [] };
  if (p.startsWith("supplier-bills/BIL-")) return billDetail(p.split("/")[1]!);
  if (p === `trip-cases/${CUSTOM_CASE}/supplier-bookings`) {
    return {
      trip_case: { id: "c-1", code: CUSTOM_CASE, status: "confirmed", channel: "b2b" }, items: [SUPPLIER_BOOKING], unbooked_items: [],
      supply: { live: 1, confirmed: 0, unbooked: 0, complete: false }, documents_allowed: false,
    };
  }
  return null;
}

/** The case fixtures belong to the closed B2C part (read-only): the same cases as B2B ones can be edited. */
function asB2b(body: unknown): unknown {
  return JSON.parse(JSON.stringify(body).replaceAll('"channel":"b2c"', '"channel":"b2b"'));
}

/** Returned by an `extra` that answered the call itself. */
const HANDLED: Json = {};

type Seen = { writes: string[]; nativeDialogs: string[]; pageErrors: string[] };

async function prepare(page: Page, baseURL: string, extra: Extra = () => null, permissions: string[] = []): Promise<Seen> {
  const seen: Seen = { writes: [], nativeDialogs: [], pageErrors: [] };
  const origin = new URL(baseURL).origin;
  await page.clock.setFixedTime(new Date(CLOCK));
  await page.context().addCookies([{ name: "bk_access", value: fakeAccessToken(permissions), url: origin }]);
  page.on("pageerror", (e) => seen.pageErrors.push(String(e).slice(0, 300)));
  page.on("dialog", (d) => {
    seen.nativeDialogs.push(d.message());
    void d.dismiss();
  });
  await page.route("**/*", async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    if (url.origin !== origin) return route.fulfill({ status: 204, body: "" });
    if (!url.pathname.startsWith("/api/booking/")) return route.continue();
    const p = url.pathname.slice("/api/booking/".length);
    if (req.method() !== "GET") seen.writes.push(`${req.method()} ${p}`);
    const special = await extra(req.method(), p, route);
    if (special === HANDLED) return;
    if (special) return route.fulfill({ status: 200, json: special });
    const mine = own(req.method(), p);
    if (mine) return route.fulfill({ status: 200, json: mine });
    const inCase = caseAnswer(req.method(), p);
    const a = inCase ? { status: inCase.status, body: asB2b(inCase.body) } : answer(req.method(), p, url.searchParams);
    if (!a) return route.fulfill({ status: 501, json: { detail: "layout_mock_unmocked", message: "No fixture for this call." } });
    return route.fulfill({ status: a.status, json: a.body });
  });
  return seen;
}

const question = (page: Page) => page.getByTestId("unsaved-close-confirm");
const stay = (page: Page) => question(page).getByRole("button", { name: "Stay on this page" });
const leave = (page: Page) => question(page).getByRole("button", { name: "Leave without saving" });

test.use({ viewport: { width: 1440, height: 900 }, colorScheme: "light" });

const DEPARTURES = "/catalog/trip-plans/tour-00002?tab=departures";

test.describe("FormDrawer (Add departure)", () => {
  async function openDrawer(page: Page): Promise<Locator> {
    await page.goto(DEPARTURES, { waitUntil: "domcontentloaded" });
    await page.locator("main").getByRole("button", { name: "Add departure" }).click({ timeout: 15_000 });
    const drawer = page.getByRole("dialog", { name: "Add departure" });
    await expect(drawer).toBeVisible();
    return drawer;
  }

  test("unchanged: Escape, the x and Cancel close at once", async ({ page, baseURL }) => {
    const seen = await prepare(page, baseURL!);
    for (const close of ["Escape", "Close", "Cancel"]) {
      const drawer = await openDrawer(page);
      if (close === "Escape") await page.keyboard.press("Escape");
      else await drawer.getByRole("button", { name: close, exact: true }).click();
      await expect(drawer).toHaveCount(0);
      await expect(question(page)).toHaveCount(0);
    }
    expect(seen).toEqual({ writes: [], nativeDialogs: [], pageErrors: [] });
  });

  test("changed: asks; Escape and Stay keep the text; typed back to the start it is clean; Leave closes", async ({ page, baseURL }) => {
    const seen = await prepare(page, baseURL!);
    const drawer = await openDrawer(page);
    const seats = drawer.getByLabel("Minimum to operate");
    const start = await seats.inputValue();
    await seats.fill("7");
    await page.keyboard.press("Escape");
    await expect(question(page)).toBeVisible();
    await expect(stay(page)).toBeFocused();
    await page.keyboard.press("Escape"); // answers the question only
    await expect(question(page)).toHaveCount(0);
    await expect(drawer).toBeVisible();
    await expect(seats).toHaveValue("7");
    await expect(seats).toBeFocused();

    await drawer.getByRole("button", { name: "Cancel" }).click();
    await stay(page).click();
    await expect(question(page)).toHaveCount(0);
    await expect(seats).toHaveValue("7");

    await page.mouse.click(5, 450); // the backdrop
    await leave(page).click();
    await expect(drawer).toHaveCount(0);

    const again = await openDrawer(page);
    await again.getByLabel("Minimum to operate").fill("7");
    await again.getByLabel("Minimum to operate").fill(start);
    await page.keyboard.press("Escape");
    await expect(again).toHaveCount(0);
    expect(seen).toEqual({ writes: [], nativeDialogs: [], pageErrors: [] });
  });

  test("a running save cannot be closed; a finished save closes without a question", async ({ page, baseURL }) => {
    let finish = () => {};
    const gate = new Promise<void>((resolve) => { finish = resolve; });
    const seen = await prepare(page, baseURL!, async (method, p) => {
      if (method !== "POST" || !p.endsWith("/departures")) return null;
      await gate;
      const list = answer("GET", "catalog/trip-plans/tour-00002/departures", new URLSearchParams())!.body as { items: Json[] };
      return list.items[0]!;
    });
    const drawer = await openDrawer(page);
    await drawer.getByLabel("Minimum to operate").fill("7");
    await drawer.getByRole("button", { name: "Save" }).click();
    await expect(drawer.getByRole("button", { name: "Saving…" })).toBeDisabled();
    await page.keyboard.press("Escape");
    await expect(drawer).toBeVisible();
    await expect(question(page)).toHaveCount(0);
    finish();
    await expect(drawer).toHaveCount(0);
    await expect(question(page)).toHaveCount(0);
    expect(seen.writes).toEqual(["POST catalog/trip-plans/tour-00002/departures"]);
    expect(seen.nativeDialogs).toEqual([]);
  });
});

type Editor = {
  name: string;
  path: string;
  /** Opens the editor from the page. */
  open: (page: Page) => Promise<void>;
  dialog: (page: Page) => Locator;
  /** The field typed in. */
  field: (dialog: Locator) => Locator;
  text: string;
  /** The button that closes it. */
  cancel: string;
};

const button = (name: string | RegExp) => async (page: Page) => {
  await page.locator("main").getByRole("button", { name }).first().click({ timeout: 15_000 });
};
const named = (name: string | RegExp) => (page: Page) => page.getByRole("dialog", { name });

const EDITORS: Editor[] = [
  {
    name: "supplier bill form", path: "/billing?bill=BIL-000001",
    open: async (page) => { await page.getByRole("button", { name: "Edit", exact: true }).click({ timeout: 15_000 }); },
    dialog: named("Edit BIL-000001"),
    field: (d) => d.getByLabel("Supplier's bill number"), text: "VHR/77", cancel: "Cancel",
  },
  {
    name: "payout of a bill", path: "/billing?bill=BIL-000002",
    open: async (page) => { await page.getByRole("button", { name: "Record payout" }).click({ timeout: 15_000 }); },
    dialog: named(/Record a payout on/), field: (d) => d.getByLabel("Bank reference"), text: "FT-2026-77", cancel: "Cancel",
  },
  {
    name: "new season calendar", path: "/pricing/seasons", open: button("New calendar"), dialog: named("New calendar"),
    field: (d) => d.getByLabel(/^Name/), text: "Invented coast", cancel: "Cancel",
  },
  {
    name: "supplier answer", path: "/b2b-desk?tab=supplier-requests", open: button("Record the answer of SR-000031"),
    dialog: (page) => page.getByTestId("record-answer-drawer"), field: (d) => d.getByLabel("Supplier reference"), text: "LB-77",
    cancel: "Cancel",
  },
  {
    name: "shared cost of a departure", path: "/finance?tab=departures&departure=dep-1",
    open: async (page) => { await page.getByRole("button", { name: "Add shared cost" }).click({ timeout: 15_000 }); },
    dialog: named("Add shared cost"), field: (d) => d.getByLabel("Description"), text: "Coach with guide", cancel: "Cancel",
  },
  {
    name: "purchase orders for typed cases", path: "/finance?tab=orders", open: button("Create orders"), dialog: named("Create purchase orders"),
    field: (d) => d.getByLabel("Trip cases"), text: "TC-000123, TC-000124", cancel: "Cancel",
  },
  {
    name: "departure record", path: `${DEPARTURES}&departure=bbbb-0000-4000-8000-000000000000`,
    open: async () => {}, dialog: named(/^Departure /), field: (d) => d.getByLabel("Minimum to operate"), text: "9", cancel: "Close",
  },
  {
    name: "allotment row of a departure record", path: `${DEPARTURES}&departure=bbbb-0000-4000-8000-000000000000`,
    open: async () => {}, dialog: named(/^Departure /), field: (d) => d.getByLabel("Release (days before)"), text: "30", cancel: "Close",
  },
  {
    name: "ops sheet of a departure", path: "/departures?departure=cccc-0000-4000-8000-000000000001",
    open: async () => {}, dialog: named(/^Departure /), field: (d) => d.getByLabel("Ops note"), text: "Coach at gate C", cancel: "Close",
  },
  {
    name: "price adjustment of a departure", path: "/departures?departure=cccc-0000-4000-8000-000000000001",
    open: async () => {}, dialog: named(/^Departure /), field: (d) => d.getByLabel("Reason"), text: "Low season", cancel: "Close",
  },
  {
    name: "confirm a supplier booking", path: `/cases/${CUSTOM_CASE}?tab=suppliers`,
    open: async (page) => {
      await page.getByRole("button", { name: "Actions for SB-000238" }).click({ timeout: 15_000 });
      await page.getByRole("menuitem", { name: "Confirm…" }).click();
    },
    dialog: named("Confirm SB-000238"), field: (d) => d.getByLabel(/Supplier confirmation ref/), text: "HTL-1", cancel: "Cancel",
  },
];

for (const e of EDITORS) {
  test(`${e.name}: clean closes, typed text asks, Stay keeps it, Leave closes`, async ({ page, baseURL }) => {
    const seen = await prepare(page, baseURL!);
    await page.goto(e.path, { waitUntil: "domcontentloaded" });
    const dialog = e.dialog(page);

    await e.open(page);
    await expect(dialog).toBeVisible({ timeout: 15_000 });
    await dialog.getByRole("button", { name: e.cancel, exact: true }).last().click();
    await expect(dialog).toHaveCount(0);
    await expect(question(page)).toHaveCount(0);

    if (/departure=(bbbb|cccc)/.test(e.path)) await page.goto(e.path, { waitUntil: "domcontentloaded" });
    await e.open(page);
    const field = e.field(dialog);
    await field.fill(e.text, { timeout: 15_000 });
    await page.keyboard.press("Escape");
    await expect(question(page)).toBeVisible();
    await expect(stay(page)).toBeFocused();
    await page.keyboard.press("Escape");
    await expect(question(page)).toHaveCount(0);
    await expect(field).toHaveValue(e.text);

    await dialog.getByRole("button", { name: e.cancel, exact: true }).last().click();
    await leave(page).click();
    await expect(dialog).toHaveCount(0);
    await expect(question(page)).toHaveCount(0);
    expect(seen.writes.filter((w) => !w.includes("quote-preview"))).toEqual([]);
    expect(seen.nativeDialogs).toEqual([]);
    expect(seen.pageErrors).toEqual([]);
  });
}

test("supplier answer: a request left without saving opens empty again", async ({ page, baseURL }) => {
  await prepare(page, baseURL!);
  await page.goto("/b2b-desk?tab=supplier-requests", { waitUntil: "domcontentloaded" });
  const drawer = page.getByTestId("record-answer-drawer");
  await button("Record the answer of SR-000031")(page);
  await drawer.getByLabel("Supplier reference").fill("LB-77");
  await page.keyboard.press("Escape");
  await leave(page).click();
  await button("Record the answer of SR-000031")(page);
  await expect(drawer.getByLabel("Supplier reference")).toHaveValue("");
});

test("departure record: after a save it closes without a question", async ({ page, baseURL }) => {
  const seen = await prepare(page, baseURL!, (method, p) => (method === "PATCH" && p.includes("departures/") ? { id: "saved" } : null));
  await page.goto(`${DEPARTURES}&departure=bbbb-0000-4000-8000-000000000000`, { waitUntil: "domcontentloaded" });
  const drawer = page.getByRole("dialog", { name: /^Departure / });
  await drawer.getByLabel("Minimum to operate").fill("9", { timeout: 15_000 });
  await drawer.getByRole("button", { name: "Save departure" }).click();
  await expect(page.getByText("Departure saved")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(drawer).toHaveCount(0);
  await expect(question(page)).toHaveCount(0);
  expect(seen.writes).toHaveLength(1);
});

test("proposal builder: leaving with unsaved items asks in the page", async ({ page, baseURL }) => {
  const seen = await prepare(page, baseURL!);
  await page.goto(`/cases/${CUSTOM_CASE}/proposals/3`, { waitUntil: "domcontentloaded" });
  const main = page.locator("main");
  await main.getByRole("button", { name: /^Add item on day/ }).first().click({ timeout: 15_000 });
  const drawer = page.getByRole("dialog", { name: "Add item" });
  await drawer.getByLabel(/^Title/).fill("Invented lagoon boat");
  await drawer.getByRole("button", { name: "Add item" }).click();
  await expect(drawer).toHaveCount(0);
  await expect(question(page)).toHaveCount(0);
  await main.getByRole("button", { name: "Preview" }).first().click();
  await expect(question(page)).toBeVisible();
  await stay(page).click();
  await expect(page).toHaveURL(/\/proposals\/3$/);
  await expect(main.getByText("Invented lagoon boat").first()).toBeVisible();
  // a link is caught by the page guard, with the same words and only once
  await main.getByRole("link", { name: `Open case ${CUSTOM_CASE}` }).click();
  const linkQuestion = page.getByTestId("kit-leave-confirm");
  await expect(linkQuestion).toBeVisible();
  await linkQuestion.getByRole("button", { name: "Leave without saving" }).click();
  await expect(page).toHaveURL(new RegExp(`/cases/${CUSTOM_CASE}$`));
  expect(seen.nativeDialogs).toEqual([]);
});

// AA-1297: the menu entries are links, so the page guard catches them too (a router.push from a button it cannot).
test.describe("a menu entry with unsaved items asks in the page", () => {
  const builder = /\/proposals\/3$/;
  const linkQuestion = (page: Page) => page.getByTestId("kit-leave-confirm");

  async function addItem(page: Page) {
    await page.goto(`/cases/${CUSTOM_CASE}/proposals/3`, { waitUntil: "domcontentloaded" });
    await page.locator("main").getByRole("button", { name: /^Add item on day/ }).first().click({ timeout: 15_000 });
    const drawer = page.getByRole("dialog", { name: "Add item" });
    await drawer.getByLabel(/^Title/).fill("Invented lagoon boat");
    await drawer.getByRole("button", { name: "Add item" }).click();
    await expect(drawer).toHaveCount(0);
  }

  /** Clicks the entry and stays, then clicks it again and leaves. */
  async function stayThenLeave(page: Page, entry: Locator, to: RegExp) {
    await entry.click();
    await linkQuestion(page).getByRole("button", { name: "Stay on this page" }).click();
    await expect(linkQuestion(page)).toHaveCount(0);
    await expect(page).toHaveURL(builder);
    await expect(page.locator("main").getByText("Invented lagoon boat").first()).toBeVisible();
    await entry.click();
    await linkQuestion(page).getByRole("button", { name: "Leave without saving" }).click();
    await expect(page).toHaveURL(to);
  }

  test("sidebar entry", async ({ page, baseURL }) => {
    const seen = await prepare(page, baseURL!);
    await addItem(page);
    const entry = page.getByTestId("nav-group-sales").getByRole("link", { name: "Trip cases", exact: true });
    await stayThenLeave(page, entry, /\/cases$/);
    expect(seen.nativeDialogs).toEqual([]);
  });

  test("logo", async ({ page, baseURL }) => {
    const seen = await prepare(page, baseURL!);
    await addItem(page);
    await stayThenLeave(page, page.getByTestId("sidebar-logo"), /\/today$/);
    expect(seen.nativeDialogs).toEqual([]);
  });

  test("a new tab leaves the page as it is, so nothing is asked", async ({ page, context, baseURL }) => {
    await prepare(page, baseURL!);
    await addItem(page);
    const opened = context.waitForEvent("page");
    await page.getByTestId("sidebar-logo").click({ modifiers: ["ControlOrMeta"] });
    await (await opened).close();
    await expect(linkQuestion(page)).toHaveCount(0);
    await expect(page).toHaveURL(builder);
  });

  test("phone bar entry", async ({ page, baseURL }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    const seen = await prepare(page, baseURL!);
    await addItem(page);
    await stayThenLeave(page, page.getByTestId("admin-bottom-nav").getByRole("link", { name: "Cases" }), /\/cases$/);
    expect(seen.nativeDialogs).toEqual([]);
  });
});

test("record payment: the key stays for a retry and changes once the server says it belongs to another payment", async ({ page, baseURL }) => {
  const keys: string[] = [];
  const replies = [
    { status: 502, json: { detail: "bad_gateway", message: "No answer." } },
    { status: 409, json: { detail: "idempotency_conflict", message: "this Idempotency-Key was already used for another payment" } },
    { status: 502, json: { detail: "bad_gateway", message: "No answer." } },
  ];
  let down = false;
  let reloads = 0;
  const seen = await prepare(page, baseURL!, async (method, p, route) => {
    if (!down || method !== "GET" || !p.startsWith("agency-invoices/")) return null;
    reloads += 1;
    await route.fulfill({ status: 502, json: { detail: "bad_gateway", message: "No answer." } });
    return HANDLED;
  });
  await page.route("**/api/booking/agency-invoices/*/payments", async (route) => {
    if (route.request().method() !== "POST") return route.fallback();
    keys.push(route.request().headers()["idempotency-key"] ?? "");
    down = keys.length === 1; // the API is down: the reload of the invoice fails too
    return route.fulfill(replies[keys.length - 1]!);
  });
  await page.goto("/agency-billing/invoices/AAS-2026-000001", { waitUntil: "domcontentloaded" });
  await page.locator("main").getByRole("button", { name: "Record payment" }).click({ timeout: 15_000 });
  const drawer = page.getByRole("dialog", { name: /^Record payment/ });
  const send = drawer.getByRole("button", { name: "Record payment", exact: true });
  await drawer.getByLabel(/^Evidence/).fill("Slip 77");
  await send.click();
  await expect.poll(() => keys.length).toBe(1);
  await expect(drawer.getByRole("alert")).toBeVisible();
  await expect.poll(() => reloads, { timeout: 15_000 }).toBeGreaterThan(1);
  await page.waitForTimeout(300);
  await expect(drawer.getByLabel(/^Evidence/)).toHaveValue("Slip 77");
  await drawer.getByLabel("Note").fill("Second instalment");
  await send.click();
  await expect(drawer.getByText("An earlier payment from this form was recorded.", { exact: false })).toBeVisible();
  await expect(drawer.getByLabel("Note")).toHaveValue("Second instalment");
  await send.click();
  await expect.poll(() => keys.length).toBe(3);
  expect(keys[0]).not.toBe("");
  expect(keys[1]).toBe(keys[0]);
  expect(keys[2]).not.toBe(keys[1]);
  expect(seen.nativeDialogs).toEqual([]);
});

test("package price: picking another DMC asks before the typed prices go", async ({ page, baseURL }) => {
  const seen = await prepare(page, baseURL!, (method, p) => {
    if (method !== "GET" || !/^suppliers\/[^/]+\/package-price$/.test(p)) return null;
    return {
      supplier: { id: "s-1", code: p.split("/")[1]!, company_name: "Invented Lotus Bay DMC", status: "active" },
      tour: { tour_key: "tour-00002", title: "Invented coast", package_status: null },
      bands: [{ pax_min: 2, pax_max: 4, field: "net:2-4", column: "2-4" }], currencies: ["USD"], default_currency: "USD",
      draft: null, new_draft: { title: "Package prices", valid_from: "2026-11-01" }, source: null, source_contract: null, values: null,
    };
  });
  await page.goto("/pricing/workbench", { waitUntil: "domcontentloaded" });
  await page.getByTestId("package-price-open").first().click({ timeout: 15_000 });
  const drawer = page.getByRole("dialog", { name: /^DMC package price/ });
  const dmc = drawer.getByRole("combobox", { name: "DMC", exact: true });
  await expect(dmc.locator("option").nth(2)).toBeAttached();
  await dmc.selectOption({ index: 1 });
  const first = await dmc.inputValue();
  const net = drawer.getByTestId("package-price-net:2-4");
  await net.fill("540");
  await dmc.selectOption({ index: 2 });
  await stay(page).click();
  await expect(dmc).toHaveValue(first);
  await expect(net).toHaveValue("540");
  await dmc.selectOption({ index: 2 });
  await leave(page).click();
  await expect(dmc).not.toHaveValue(first);
  await expect(net).toHaveValue("");
  expect(seen.writes).toEqual([]);
  expect(seen.nativeDialogs).toEqual([]);
});

// ── AA-1484: the editors AA-1238 left ──

const WORKBOOK = { name: "invented.xlsx", mimeType: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", buffer: Buffer.from("invented") };
const COMPONENTS = "/pricing/workbench?tour=tour-1&tab=components";

type Rest = {
  name: string;
  path: string;
  open?: (page: Page) => Promise<void>;
  dialog: (page: Page) => Locator;
  /** Shown when the editor can be used. */
  ready: (dialog: Locator) => Locator;
  change: (dialog: Locator) => Promise<void>;
  /** What was typed, picked or unticked is still there. */
  kept: (dialog: Locator) => Promise<void>;
  /** The footer button that closes it; a drawer without one has the x only. */
  cancel?: string;
  permissions?: string[];
};

const files = (d: Locator) => d.locator('input[type="file"]');
/** An editor whose change is a picked file. */
const picked = {
  ready: files,
  change: (d: Locator) => files(d).setInputFiles(WORKBOOK),
  kept: (d: Locator) => expect.poll(() => files(d).evaluate((el) => (el as HTMLInputElement).files?.length)).toBe(1),
};
const typed = (field: (d: Locator) => Locator, text: string) => ({
  ready: field,
  change: (d: Locator) => field(d).fill(text),
  kept: (d: Locator) => expect(field(d)).toHaveValue(text),
});
const serviceTitle = (d: Locator) => d.getByTestId("create-supply-sheet").getByRole("textbox");
/** The labels of the stored choices: the form for a new one has the same field and is there before the list loads. */
const choiceLabels = (d: Locator) => d.getByRole("listitem").getByLabel("English label");
const openSheet = async (d: Locator) => {
  await d.getByTestId("need-unmatched").first().getByRole("button", { name: "Create service" }).click();
};

const REST: Rest[] = [
  { name: "price setup workbook", path: "/pricing/workbench", open: button("Import workbook"), dialog: named("Import price setup workbook"), ...picked, cancel: "Cancel" },
  { name: "activity sheet", path: "/add-ons", open: button("Import activities"), dialog: named("Import activities"), ...picked, cancel: "Cancel" },
  { name: "supplier pack", path: "/suppliers", open: button("Import supplier pack"), dialog: named("Import supplier pack"), ...picked, cancel: "Cancel" },
  { name: "DMC list", path: "/suppliers", open: button("Import DMC list"), dialog: named("Import DMC list"), ...picked, cancel: "Close" },
  {
    name: "supplier profile choice, a label", path: "/suppliers", open: button("Profile choices"), dialog: named("Supplier profile choices"),
    ...typed((d) => choiceLabels(d).first(), "Invented desk"),
  },
  {
    name: "supplier profile choice, a new one", path: "/suppliers", open: button("Profile choices"), dialog: named("Supplier profile choices"),
    ...typed((d) => d.getByLabel("New code").first(), "invented_code"),
  },
  {
    name: "sale exception, a rule box", path: "/pricing/workbench", open: button("Allow sale…"), dialog: named("Sale exception"),
    ready: (d) => d.getByRole("checkbox").first(),
    change: (d) => d.getByRole("checkbox").first().uncheck(),
    kept: (d) => expect(d.getByRole("checkbox").first()).not.toBeChecked(),
    cancel: "Cancel", permissions: ["operable_exception.approve"],
  },
  {
    name: "create sheet in the hotels and services drawer", path: COMPONENTS, dialog: (page) => page.getByRole("dialog").filter({ has: page.getByTestId("components-drawer") }),
    ready: (d) => d.getByTestId("need-unmatched").first(),
    change: async (d) => {
      await openSheet(d);
      await serviceTitle(d).fill("Invented harbour transfer");
    },
    kept: (d) => expect(serviceTitle(d)).toHaveValue("Invented harbour transfer"),
    cancel: "Cancel",
  },
  {
    name: "nights that need no hotel", path: COMPONENTS, dialog: (page) => page.getByRole("dialog").filter({ has: page.getByTestId("components-drawer") }),
    ready: (d) => d.getByRole("button", { name: "Mark nights that need no hotel" }),
    change: async (d) => {
      await d.getByRole("button", { name: "Mark nights that need no hotel" }).click();
      await d.getByLabel("Night 2", { exact: true }).check();
    },
    kept: (d) => expect(d.getByLabel("Night 2", { exact: true })).toBeChecked(),
    cancel: "Cancel",
  },
];

for (const width of [1440, 390]) {
  test.describe(`closing at ${width} px`, () => {
    test.use({ viewport: { width, height: 900 } });
    for (const e of REST) {
      test(`${e.name}: every way to close asks only when something would be lost`, async ({ page, baseURL }) => {
        const seen = await prepare(page, baseURL!, undefined, e.permissions);
        const dialog = e.dialog(page);
        const footer = (name: string) => dialog.getByRole("button", { name, exact: true }).last();
        const ways: [string, () => Promise<void>][] = [
          ["Escape", () => page.keyboard.press("Escape")],
          ["x", () => dialog.getByRole("button", { name: "Close", exact: true }).first().click()],
          ...(e.cancel ? [[e.cancel, () => footer(e.cancel!).click()] as [string, () => Promise<void>]] : []),
          // on a phone the drawer covers the page: there is no outside
          ...(width > 1000 ? [["outside", () => page.mouse.click(5, 450)] as [string, () => Promise<void>]] : []),
        ];
        const show = async () => {
          if (!e.open) await page.goto(e.path, { waitUntil: "domcontentloaded" });
          await e.open?.(page);
          await expect(e.ready(dialog)).toBeVisible({ timeout: 15_000 });
        };
        if (e.open) await page.goto(e.path, { waitUntil: "domcontentloaded" });

        for (const [way, close] of ways) {
          await test.step(`untouched, ${way}`, async () => {
            await show();
            await close();
            await expect(dialog).toHaveCount(0);
            await expect(question(page)).toHaveCount(0);
          });
        }
        await show();
        await e.change(dialog);
        for (const [way, close] of ways) {
          await test.step(`changed, ${way}`, async () => {
            await close();
            await expect(question(page)).toHaveCount(1);
            await stay(page).click();
            await expect(question(page)).toHaveCount(0);
            await e.kept(dialog);
          });
        }
        await page.keyboard.press("Escape");
        await leave(page).click();
        await expect(dialog).toHaveCount(0);
        await expect(question(page)).toHaveCount(0);
        expect(seen).toEqual({ writes: [], nativeDialogs: [], pageErrors: [] });
      });
    }
  });
}

test("create sheet: its own Cancel, another choice, the Versions tab and Save ask before the typed text goes", async ({ page, baseURL }) => {
  let finish = () => {};
  const gate = new Promise<void>((resolve) => { finish = resolve; });
  const seen = await prepare(page, baseURL!, async (method, p) => {
    if (method === "PUT") return { trip_plan_id: "tp-0001", source_id: "tour-1", items: [] };
    if (method !== "POST" || p !== "services") return null;
    await gate;
    return { id: "svc-0900", code: "SVC-000900", title: "Invented harbour transfer", service_type: "transfer", unit: "vehicle", status: "active" };
  });
  await page.goto(COMPONENTS, { waitUntil: "domcontentloaded" });
  const drawer = page.getByRole("dialog").filter({ has: page.getByTestId("components-drawer") });
  const need = drawer.getByTestId("need-unmatched").first();
  const sheet = drawer.getByTestId("create-supply-sheet");

  await openSheet(drawer);
  await sheet.getByRole("button", { name: "Cancel" }).click(); // untouched
  await expect(sheet).toHaveCount(0);
  await openSheet(drawer);
  await serviceTitle(drawer).fill("Invented harbour transfer");
  await drawer.getByRole("button", { name: "Accept", exact: true }).first().click();
  const asks = [
    sheet.getByRole("button", { name: "Cancel" }),
    need.getByRole("button", { name: "Choose existing" }),
    need.getByRole("button", { name: "Create service" }),
    drawer.getByRole("tab", { name: /Versions/ }),
    drawer.getByRole("button", { name: "Save 1 change" }),
  ];
  for (const control of asks) {
    await control.click();
    await expect(question(page)).toHaveCount(1);
    await stay(page).click();
    await expect(serviceTitle(drawer)).toHaveValue("Invented harbour transfer");
  }
  expect(seen.writes).toEqual([]);
  await sheet.getByRole("button", { name: "Cancel" }).click();
  await leave(page).click();
  await expect(sheet).toHaveCount(0);

  // While the service is being created nothing closes; then it is an item of the drawer and Save asks nothing.
  await openSheet(drawer);
  await sheet.locator("select").filter({ has: page.locator("option", { hasText: "Pick a supplier" }) }).selectOption({ index: 1 });
  await serviceTitle(drawer).fill("Invented harbour transfer");
  await sheet.getByRole("button", { name: "Create and add" }).click();
  await expect.poll(() => seen.writes).toEqual(["POST services"]);
  await page.keyboard.press("Escape");
  await expect(drawer).toBeVisible();
  await expect(question(page)).toHaveCount(0);
  finish();
  await expect(drawer.getByTestId("need-resolved")).toHaveCount(1);
  await drawer.getByRole("button", { name: "Save 2 changes" }).click();
  await expect(drawer).toHaveCount(0);
  await expect(question(page)).toHaveCount(0);
  expect(seen.writes).toHaveLength(2);
  expect(seen.pageErrors).toEqual([]);
});

test("supplier profile choices: a saved label is no longer a change, another row still is", async ({ page, baseURL }) => {
  const option = { id: "o-1", kind: "contact_role", code: "reservations", label_en: "Invented desk", label_vi: "Reservations", position: 10, active: true, updated_at: null, updated_by: null };
  let saved = false;
  const seen = await prepare(page, baseURL!, (method, p) => {
    if (method === "PATCH") {
      saved = true;
      return option;
    }
    if (!saved || p !== "supplier-profile-options") return null;
    const kinds = (answer("GET", p, new URLSearchParams())!.body as { kinds: Record<string, Json[]> }).kinds;
    return { kinds: { ...kinds, contact_role: [option, ...kinds.contact_role!.slice(1)] } };
  });
  await page.goto("/suppliers", { waitUntil: "domcontentloaded" });
  const drawer = page.getByRole("dialog", { name: "Supplier profile choices" });
  const label = choiceLabels(drawer);
  await button("Profile choices")(page);
  await label.nth(0).fill("Invented desk ");
  await label.nth(1).fill("Invented ledger");
  await drawer.getByRole("button", { name: "Save", exact: true }).first().click();
  await expect(page.getByText("Choice saved")).toBeVisible();
  await page.keyboard.press("Escape");
  await stay(page).click();
  await expect(label.nth(1)).toHaveValue("Invented ledger");
  await label.nth(1).fill("Accounts");
  await page.keyboard.press("Escape");
  await expect(drawer).toHaveCount(0);
  await expect(question(page)).toHaveCount(0);
  expect(seen.writes).toEqual(["PATCH supplier-profile-options/contact_role/reservations"]);
});

const QUOTE = {
  channel: "b2b", currency: "USD", peak: false, priced_on: "2026-10-23", fx_rates: [], margin_applied: "0.2000",
  rule: { channel: "b2b", target_margin: "0.2000", floor_margin: "0.1000", peak_uplift_pts: "0.0000", card_fee_pct: "0.0000", valid_from: "2026-10-01" },
  net_total_usd: "80.00", subtotal: "100.00", rounding_increment: "1", total: "100.00", override_total: "4321.00",
  final_total: "4321.00", effective_margin: "0.9000", floor_margin: "0.1000", below_floor: false,
};

for (const thenSave of [false, true]) {
test(`proposal builder: a price override asks until it is applied${thenSave ? ", and again once a save of the items clears the price" : ""}`, async ({ page, baseURL }) => {
  const stored = caseAnswer("GET", `trip-cases/${CUSTOM_CASE}/versions/3/items`)!.body as { items: Json[] };
  let priced = false;
  const seen = await prepare(page, baseURL!, async (method, p, route) => {
    if (p === "pricing/quote-preview") {
      const { items } = route.request().postDataJSON() as { items: Json[] };
      return {
        ...QUOTE, lines: items.map((i) => ({ ...i, net_usd: "80.00", sell_usd: "100.00", sell_amount: "100.00" })),
      };
    }
    if (method === "POST" && p.endsWith("/versions/3/price")) {
      priced = true;
      return { version: { total_price: "4321.00", currency: "USD" } };
    }
    if (method === "GET" && priced && p.endsWith("/versions/3/items")) return { ...stored, total_price: "4321.00" };
    if (method === "PUT" && p.endsWith("/versions/3/items")) return { ...stored, total_price: null };
    return null;
  });
  const proposal = `/cases/${CUSTOM_CASE}/proposals/3`;
  await page.goto(proposal, { waitUntil: "domcontentloaded" });
  const main = page.locator("main");
  const override = main.getByLabel(/^Override total/);
  const preview = main.getByRole("button", { name: "Preview" }).first();
  await preview.click({ timeout: 15_000 }); // untouched
  await expect(page).toHaveURL(/\/preview$/);

  await page.goto(proposal, { waitUntil: "domcontentloaded" });
  await override.fill("4321");
  for (const way of [preview, main.getByRole("button", { name: "Back to the case" })]) {
    await way.click();
    await expect(question(page)).toBeVisible();
    await stay(page).click();
    await expect(override).toHaveValue("4321");
  }
  await main.getByRole("button", { name: "Apply price to this version" }).click();
  await expect(page.getByText(/^V3 priced at/)).toBeVisible();
  if (thenSave) {
    // saving items clears the applied price: the override is again only in the form
    await main.getByRole("button", { name: /^Add item on day/ }).first().click();
    const drawer = page.getByRole("dialog", { name: "Add item" });
    await drawer.getByLabel(/^Title/).fill("Invented lagoon boat");
    await drawer.getByRole("button", { name: "Add item" }).click();
    await main.getByRole("button", { name: "Save", exact: true }).click();
    await expect(page.getByText(/apply the price again before sending/)).toBeVisible();
    await expect(override).toHaveValue("4321");
    await preview.click();
    await leave(page).click();
  } else await preview.click();
  await expect(page).toHaveURL(/\/preview$/);
  await expect(question(page)).toHaveCount(0);
  expect(seen.writes.filter((w) => !w.includes("quote-preview"))).toHaveLength(thenSave ? 2 : 1);
  expect(seen.nativeDialogs).toEqual([]);
});
}
