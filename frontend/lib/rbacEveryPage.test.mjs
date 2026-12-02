// lib/rbacEveryPage.test.mjs — AA-1189 (S300): every staff page has a page rule.
// The page rules are an allow-list (canSeePage denies an unknown path), so a page.tsx under app/(staff) without a rule
// opens for nobody: the D2 Commercial panel (/pricing/agency-tiers/commercial) shipped that way and answered "You do
// not have access to this page" to the administrator too. This test walks app/(staff) and asks for a rule per route.
// S301 (AA-1225, UI audit P0-15): the other way round too: a rule with no page behind it (`/cases/new` and
// `/suppliers/rate-sheets/*` outlived their pages) let an allowed role type the path and get a bare 404, or the case
// workspace read a case called "new". Every rule must be the first match of at least one page.
// Run: node --test lib/rbacEveryPage.test.mjs (`npm run test:unit` runs every lib/*.test.mjs).
import assert from "node:assert/strict";
import { readdirSync } from "node:fs";
import { join, relative, sep } from "node:path";
import { fileURLToPath } from "node:url";
import { test } from "node:test";

const { PAGE_RULES, canSeePage, pageRule } = await import(new URL("./rbac.ts", import.meta.url).href);
const { readFileSync } = await import("node:fs");
const MATRIX = JSON.parse(readFileSync(new URL("./rbac.permissions.fixture.json", import.meta.url), "utf8"));

const STAFF = fileURLToPath(new URL("../app/(staff)", import.meta.url));

/** Every page.tsx below `dir`, as a route path (a `[param]` segment takes an invented value). */
function routes(dir) {
  const out = [];
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const full = join(dir, entry.name);
    if (entry.isDirectory()) out.push(...routes(full));
    else if (entry.name === "page.tsx") {
      const segs = relative(STAFF, dir).split(sep).filter(Boolean)
        .filter((s) => !(s.startsWith("(") && s.endsWith(")")))
        .map((s) => (s.startsWith("[") ? "X-000001" : s));
      out.push(`/${segs.join("/")}`);
    }
  }
  return out;
}

const ROUTES = routes(STAFF);

test("the walk finds the staff pages", () => {
  assert.ok(ROUTES.length > 30, `${ROUTES.length} pages`);
  assert.ok(ROUTES.includes("/pricing/agency-tiers/commercial"));
});

test("every staff page has a page rule", () => {
  const missing = ROUTES.filter((r) => pageRule(r) === null);
  assert.deepEqual(missing, [], `pages without a rule in lib/rbac.ts PAGE_RULES: ${missing.join(", ")}`);
});

test("the administrator opens every staff page", () => {
  const closed = ROUTES.filter((r) => !canSeePage(MATRIX.builtin.admin, r));
  assert.deepEqual(closed, []);
});

test("every page rule serves a page (no rule outlives its page)", () => {
  const served = new Set(ROUTES.map((r) => pageRule(r)?.pattern).filter(Boolean));
  const orphans = PAGE_RULES.map((r) => r.pattern).filter((p) => !served.has(p));
  assert.deepEqual(orphans, [], `page rules in lib/rbac.ts PAGE_RULES that no page.tsx under app/(staff) uses: ${orphans.join(", ")}`);
});
