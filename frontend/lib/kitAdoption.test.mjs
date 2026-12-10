// lib/kitAdoption.test.mjs — S310 Booking adoption of the S300 UI audit kit patterns (CIS canonical kit, synced in #458):
//   - AA-1237: the local saved-filter tab component is folded into the kit Tabs (ui/booking/listTabs.tsx keeps only
//     the Booking strip look and the count slot); no page imports it any more.
// Run: node --test lib/kitAdoption.test.mjs (`npm run test:unit` runs every lib/*.test.mjs).
import assert from "node:assert/strict";
import { existsSync, readFileSync, readdirSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { fileURLToPath } from "node:url";
import { test } from "node:test";

const FRONTEND = fileURLToPath(new URL("..", import.meta.url));
const read = (rel) => readFileSync(join(FRONTEND, rel), "utf8");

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
