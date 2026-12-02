// lib/figmaCoverage.test.mjs — S301 (AA-1225, UI audit P0-15): docs/figma-coverage.md stays true to the code.
// The matrix maps each of the 120 Figma frames to the Booking route or dialog that answers it. After the B2C half was
// retired (root ADR 0019 d8, AA-1046) it kept pointing at pages that no longer exist (`/customers`, the customer
// invoice and payment pages, `/cases/new`, the case Billing tab). This test reads the table and the page files:
//   - every row has a known status, and the 120 frames each have one row;
//   - a live row: every route in backticks (Booking route column and note) is a page.tsx under app/ (route groups
//     dropped, `[param]` folders written as in the folder name), and a `?tab=` key appears quoted in that page's folder;
//   - a retired row ("retired (ADR 0019)"): the route column is "—", and every "Was `…`" route of its note is gone
//     (no page, or for a `?tab=` the key is no longer in the page's folder); other routes it names must exist;
//   - lib/retiredRoutes.ts: no redirect source has a page, every destination has one.
// Run: node --test lib/figmaCoverage.test.mjs (`npm run test:unit` runs every lib/*.test.mjs).
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { join, relative, sep } from "node:path";
import { fileURLToPath } from "node:url";
import { test } from "node:test";

const { RETIRED_ROUTES } = await import(new URL("./retiredRoutes.ts", import.meta.url).href);

const APP = fileURLToPath(new URL("../app", import.meta.url));
const MATRIX_FILE = fileURLToPath(new URL("../../docs/figma-coverage.md", import.meta.url));

const STATUSES = new Set([
  "built",
  "new (AA-996)",
  "replaced-by",
  "replaced-by (new (AA-996))",
  "duplicate / misfiled",
  "retired (ADR 0019)",
]);
const RETIRED = "retired (ADR 0019)";
const FRAMES = 120;

/** Route → its folder, for every page.tsx under app/ (route groups dropped). */
function pages(dir = APP, out = new Map()) {
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const full = join(dir, entry.name);
    if (entry.isDirectory()) pages(full, out);
    else if (entry.name === "page.tsx") {
      const segs = relative(APP, dir).split(sep).filter(Boolean).filter((s) => !(s.startsWith("(") && s.endsWith(")")));
      out.set(`/${segs.join("/")}`, dir);
    }
  }
  return out;
}
const PAGES = pages();

function filesUnder(dir) {
  return readdirSync(dir, { recursive: true, withFileTypes: true })
    .filter((e) => e.isFile() && /\.(tsx?|mjs)$/.test(e.name) && !e.name.endsWith(".test.mjs"))
    .map((e) => join(e.parentPath ?? e.path, e.name));
}

/** Does the page's folder name this tab key as a string literal? */
function hasTab(route, key) {
  const dir = PAGES.get(route);
  if (!dir) return false;
  const needle = new RegExp(`["'\`]${key.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}["'\`]`);
  return filesUnder(dir).some((f) => needle.test(readFileSync(f, "utf8")));
}

/** `/a/[b]?tab=c&x=y` → { path: "/a/[b]", tab: "c" }. */
function parseRoute(token) {
  const [path, query = ""] = token.split("?");
  const tab = new URLSearchParams(query).get("tab");
  return { path: path.length > 1 ? path.replace(/\/+$/, "") : path, tab };
}

/** The routes in backticks of a cell: [{ token, was }] (`was`: written as "Was `…`"). */
function routesIn(cell) {
  const out = [];
  for (const m of cell.matchAll(/`([^`]+)`/g)) {
    if (!m[1].startsWith("/")) continue;
    out.push({ token: m[1], was: /\bwas\s+$/i.test(cell.slice(0, m.index)) });
  }
  return out;
}

const ROWS = readFileSync(MATRIX_FILE, "utf8")
  .split("\n")
  .filter((l) => l.startsWith("| `"))
  .map((line) => {
    const cells = line.slice(1, -1).split(" | ").map((c) => c.trim());
    assert.equal(cells.length, 4, `a matrix row has 4 cells: ${line}`);
    const [frame, route, status, note] = cells;
    return { frame: frame.replace(/`/g, ""), route, status, note, line };
  });

test("the matrix has one row per Figma frame, each with a known status", () => {
  assert.equal(ROWS.length, FRAMES);
  assert.equal(new Set(ROWS.map((r) => r.frame)).size, FRAMES, "a frame is listed twice");
  const unknown = ROWS.filter((r) => !STATUSES.has(r.status)).map((r) => `${r.frame}: ${r.status}`);
  assert.deepEqual(unknown, []);
});

test("the walk finds the pages the matrix names", () => {
  assert.ok(PAGES.size > 30, `${PAGES.size} pages`);
  assert.ok(PAGES.has("/cases/[code]/proposals/[n]/preview"));
  assert.ok(PAGES.has("/login"));
});

test("every route a live row names is a real page (and its ?tab= exists)", () => {
  const bad = [];
  for (const r of ROWS.filter((x) => x.status !== RETIRED)) {
    for (const { token, was } of routesIn(`${r.route} | ${r.note}`)) {
      if (was) {
        bad.push(`${r.frame}: "Was ${token}" belongs on a retired row`);
        continue;
      }
      const { path, tab } = parseRoute(token);
      if (!PAGES.has(path)) bad.push(`${r.frame}: ${token} has no page`);
      else if (tab && !hasTab(path, tab)) bad.push(`${r.frame}: ${token}: no tab "${tab}" in ${path}`);
    }
  }
  assert.deepEqual(bad, []);
});

test("a retired row names no route and its old route is gone", () => {
  const bad = [];
  for (const r of ROWS.filter((x) => x.status === RETIRED)) {
    if (r.route !== "—") bad.push(`${r.frame}: a retired row's route column is "—", got ${r.route}`);
    if (!r.note) bad.push(`${r.frame}: a retired row says what it was and what replaced it`);
    for (const { token, was } of routesIn(r.note)) {
      const { path, tab } = parseRoute(token);
      if (was) {
        if (tab ? hasTab(path, tab) : PAGES.has(path)) bad.push(`${r.frame}: "Was ${token}" still exists`);
      } else if (!PAGES.has(path)) bad.push(`${r.frame}: ${token} has no page`);
      else if (tab && !hasTab(path, tab)) bad.push(`${r.frame}: ${token}: no tab "${tab}" in ${path}`);
    }
  }
  assert.deepEqual(bad, []);
});

test("a retired route redirects to a live page and has no page of its own", () => {
  assert.ok(RETIRED_ROUTES.length >= 2);
  for (const { source, destination } of RETIRED_ROUTES) {
    const prefix = source.replace(/\/:[^/]*\*?$/, "");
    const live = [...PAGES.keys()].filter((p) => p === prefix || (source !== prefix && p.startsWith(`${prefix}/`)));
    assert.deepEqual(live, [], `${source} is retired but has a page`);
    assert.ok(PAGES.has(destination), `${source} → ${destination}: no page`);
  }
});
