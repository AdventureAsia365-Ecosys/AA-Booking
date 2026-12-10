// lib/kitAdoption.test.mjs — S310 Booking adoption of the S300 UI audit kit patterns (CIS canonical kit, synced in #458):
//   - AA-1237: the local saved-filter tab component is folded into the kit Tabs (ui/booking/listTabs.tsx keeps only
//     the Booking strip look and the count slot); no page imports it any more.
//   - AA-1236: the trip case list's phone card shows the case code and at most four labelled fields (column
//     `meta.priority`), read through the kit's own phoneCardColumns rule.
//   - AA-1242: no native date input outside the kit core; kit lint rule 16 `no-native-date-input` is on.
//   - AA-1239: the 404 is the kit PageNotFound (one h1, one sentence, the start page) in the UI language.
// Run: node --test lib/kitAdoption.test.mjs (`npm run test:unit` runs every lib/*.test.mjs).
import assert from "node:assert/strict";
import { existsSync, readFileSync, readdirSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { fileURLToPath } from "node:url";
import { test } from "node:test";
import { ESLint } from "eslint";

const FRONTEND = fileURLToPath(new URL("..", import.meta.url));
const read = (rel) => readFileSync(join(FRONTEND, rel), "utf8");

const { phoneCardColumns } = await import(new URL("../ui/core/dataTableView.ts", import.meta.url).href);

/** Every .ts / .tsx file under `dir` (relative to frontend/), skipping the kit core copy. */
function sources(dir) {
  const out = [];
  const walk = (abs) => {
    for (const name of readdirSync(abs)) {
      const p = join(abs, name);
      if (statSync(p).isDirectory()) {
        if (name !== "node_modules" && name !== ".next") walk(p);
      } else if (/\.(ts|tsx)$/.test(name)) out.push(relative(FRONTEND, p));
    }
  };
  walk(join(FRONTEND, dir));
  return out.filter((f) => !f.startsWith(join("ui", "core")));
}

// The pages that carried a saved-filter tab strip before the fold (AA-683 ... S309).
const TAB_PAGES = [
  "app/(staff)/agency-billing/_parts/AgencyBillingView.tsx",
  "app/(staff)/audit-log/AuditLogView.tsx",
  "app/(staff)/b2b-desk/_parts/B2BDeskView.tsx",
  "app/(staff)/cases/page.tsx",
  "app/(staff)/catalog/trip-plans/_parts/TripPlansView.tsx",
  "app/(staff)/finance/_parts/FinanceView.tsx",
  "app/(staff)/pricing/agency-tiers/_parts/AgencyTiersView.tsx",
  "app/(staff)/pricing/policy/_parts/PolicyView.tsx",
  "app/(staff)/pricing/rules/_parts/PricingRulesView.tsx",
  "app/(staff)/settings/page.tsx",
  "app/(staff)/trip-checks/_parts/ReadinessBoard.tsx",
  "app/(staff)/trip-checks/page.tsx",
];

test("AA-1237: the local saved-filter tab component is gone and nothing imports it", () => {
  assert.equal(existsSync(join(FRONTEND, "app", "(staff)", "_parts", "SavedTabs.tsx")), false);
  const users = [...sources("app"), ...sources("ui")].filter((f) => /\bSavedTabs\b/.test(read(f)));
  assert.deepEqual(users, []);
});

test("AA-1237: each former saved-filter strip is the kit Tabs with the Booking list look, active key and URL handler", () => {
  for (const file of TAB_PAGES) {
    const src = read(file);
    const strip = src.match(/<Tabs\s+\{\.\.\.LIST_TABS(?:_WRAP)?\}[\s\S]*?\/>/);
    assert.ok(strip, `${file}: <Tabs {...LIST_TABS} ...>`);
    assert.match(strip[0], /\bariaLabel=/, `${file}: the strip is named for screen readers`);
    assert.match(strip[0], /\bactive=\{/, `${file}: the page passes the active key`);
    assert.match(strip[0], /\bonChange=\{/, `${file}: the page passes its URL handler`);
    assert.match(src, /from "@\/ui\/booking\/listTabs"/, `${file}: imports the Booking strip look`);
  }
});

test("AA-1237: the Booking strip look keeps the underline variant, the strip classes and a count slot", () => {
  const src = read("ui/booking/listTabs.tsx");
  assert.match(src, /variant: "underline"/);
  assert.match(src, /className: "bk-tabstrip bk-tabstrip-line"/);
  assert.match(src, /bk-tabstrip-wrap/);
  // AA-910: a count (and a pending count) keeps a 2-character slot so the tabs do not move when counts arrive.
  assert.equal((src.match(/min-w-\[2ch\]/g) ?? []).length, 2);
  const css = read("app/globals.css");
  for (const cls of ["bk-tabstrip", "bk-tabstrip-line", "bk-tabstrip-wrap"]) assert.match(css, new RegExp(`\\.${cls}\\s*\\{`), `globals.css .${cls}`);
});

/** The column defs of CASE_COLUMNS in cases/page.tsx as { id, meta } (meta parsed from its object literal). */
function caseColumns() {
  const src = read("app/(staff)/cases/page.tsx");
  const block = src.slice(src.indexOf("const CASE_COLUMNS"));
  const cols = [];
  const re = /\bid: "([a-z_]+)",([\s\S]*?)(?=\bid: "|\n\];)/g;
  for (const m of block.matchAll(re)) {
    const metaSrc = m[2].match(/\bmeta: (\{[^}]*\})/)?.[1];
    const meta = metaSrc ? Function(`"use strict"; return (${metaSrc});`)() : undefined;
    cols.push({ id: m[1], meta });
  }
  return cols;
}

test("AA-1236: the trip case phone card shows the code, then status, trip, dates, customer, then the open button", () => {
  const cols = caseColumns();
  assert.deepEqual(cols.map((c) => c.id), ["code", "customer", "trip", "dates", "status", "sales", "open"]);
  const order = phoneCardColumns(cols, cols[0].id);
  assert.deepEqual(order, ["status", "trip", "dates", "customer", "open"]);
  const labelled = order.filter((id) => !cols.find((c) => c.id === id).meta?.hideLabelOnCard);
  assert.ok(labelled.length <= 4, `at most 4 labelled fields on a phone card, got ${labelled.length}`);
  const sales = cols.find((c) => c.id === "sales");
  assert.equal(sales.meta?.priority, undefined, "Sales stays on the wide table only");
  assert.equal(sales.meta?.compact, "drawer", "Sales still folds into the details drawer in compact density");
});

const DATE_RULE = "aa-kit/no-native-date-input";

test("AA-1242: no native date input in page code, the Booking components or the shell", () => {
  const hits = [...sources("app"), ...sources("ui")].filter((f) => /type=["{]+\s*["']?date["']/.test(read(f)));
  assert.deepEqual(hits, [], "a day field is the kit DateField (\"@/ui\"), never type=\"date\"");
});

test("AA-1242: rule 16 no-native-date-input is an error on pages, Booking components and the shell, with nothing frozen", async () => {
  const eslint = new ESLint({ cwd: FRONTEND });
  for (const file of [join("app", "(staff)", "example", "page.tsx"), join("ui", "booking", "Example.tsx"), join("ui", "local", "Example.tsx")]) {
    const cfg = await eslint.calculateConfigForFile(join(FRONTEND, file));
    assert.deepEqual(cfg.rules[DATE_RULE], [2], `${DATE_RULE} is error on ${file}`);
  }
  const suppressions = JSON.parse(read("eslint-suppressions.json"));
  const frozen = Object.entries(suppressions).filter(([, rules]) => DATE_RULE in rules).map(([f]) => f);
  assert.deepEqual(frozen, [], "no native date input is frozen in the baseline");
});

test("AA-1242: a native date input in new page code fails lint; the kit DateField passes", async () => {
  const eslint = new ESLint({ cwd: FRONTEND });
  const filePath = join(FRONTEND, "app", "(staff)", "s310-proof", "page.tsx");
  const [bad] = await eslint.lintText(
    `import { Input } from "@/ui";\nexport default function Page() {\n  return <Input type="date" value="" onChange={() => {}} />;\n}\n`,
    { filePath },
  );
  assert.equal(bad.messages.filter((m) => m.ruleId === DATE_RULE).length, 1);
  const [good] = await eslint.lintText(
    `import { DateField } from "@/ui";\nexport default function Page() {\n  return <DateField value="" onChange={() => {}} />;\n}\n`,
    { filePath },
  );
  assert.deepEqual(good.messages.filter((m) => m.ruleId === DATE_RULE), []);
});

test("AA-1239: the 404 is the kit PageNotFound in the language provider, with Today as the start page", () => {
  const server = read("app/not-found.tsx");
  assert.doesNotMatch(server, /^["']use client["']/m, "not-found.tsx stays a server file (it exports metadata)");
  assert.match(server, /title: "Page not found"/);
  assert.match(server, /<NotFoundView initialLang=\{lang\} \/>/);
  assert.doesNotMatch(server, /<h1|langStore=|store=\{langStore\}/, "no hand-built heading; the store (functions) never crosses to the client");
  const view = read("app/NotFoundView.tsx");
  assert.match(view, /^"use client";/);
  assert.match(view, /<I18nProvider store=\{langStore\} initialLang=\{initialLang\}>/);
  assert.match(view, /<PageNotFound homeHref="\/today" \/>/);
  assert.doesNotMatch(view, /<h1/);
  assert.match(read("ui/index.ts"), /export \{ PageNotFound, type PageNotFoundProps \} from "\.\/core\/PageNotFound";/);
});
