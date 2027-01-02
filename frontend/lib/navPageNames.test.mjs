// lib/navPageNames.test.mjs — AA-1328 (S300 UI audit J-16, M5): one name per page. The sidebar entry, the breadcrumb (the
// top bar reads the entry's label, ui/local/nav.tsx pageTitle) and the page's h1 (its PageFrame title) say the same
// words, and no route has two entries. The test reads the nav source (it imports React, so it is parsed, not loaded)
// and the page's own files (page.tsx and the files next to it or in its _parts folder, not the nested routes).
// Run: node --test lib/navPageNames.test.mjs (`npm run test:unit` runs every lib/*.test.mjs).
import assert from "node:assert/strict";
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { test } from "node:test";

const FRONTEND = fileURLToPath(new URL("..", import.meta.url));
const STAFF = join(FRONTEND, "app", "(staff)");
const NAV = readFileSync(join(FRONTEND, "ui", "local", "nav.tsx"), "utf8");

const escape = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

/** Every nav entry: [route path, label]. */
const ENTRIES = [...NAV.matchAll(/\{ href: "(\/[^"?]*)(?:\?[^"]*)?", label: "([^"]+)"/g)].map((m) => [m[1], m[2]]);

/** The page's own files: page.tsx, the files beside it and in its _parts folder (`ext` ".tsx" code, ".ts" the rest). */
function pageFiles(route, ext) {
  const dir = join(STAFF, ...route.split("/").filter(Boolean));
  const files = [];
  for (const d of [dir, join(dir, "_parts")]) {
    if (!existsSync(d)) continue;
    for (const f of readdirSync(d)) if (f.endsWith(ext) && !(ext === ".ts" && f.endsWith(".d.ts"))) files.push(join(d, f));
  }
  return files;
}

function pageSource(route) {
  return pageFiles(route, ".tsx").map((f) => readFileSync(f, "utf8")).join("\n");
}

/** The page's message catalogues: its own .ts files and the relative modules its code imports (a page may share the
 *  catalogue of a sibling route: Holiday events reads the Seasons messages). */
function pageMessages(route) {
  const files = new Set(pageFiles(route, ".ts"));
  for (const code of pageFiles(route, ".tsx")) {
    for (const [, spec] of readFileSync(code, "utf8").matchAll(/from "(\.\.?\/[^"]+)"/g)) {
      const target = join(dirname(code), `${spec}.ts`);
      if (existsSync(target)) files.add(target);
    }
  }
  return [...files].map((f) => readFileSync(f, "utf8")).join("\n");
}

/** True when the page's PageFrame title is the label: the English text as the key (`t("Trip cases")`), or a named
 *  key whose English message is the label (`t("title")` with `title: "Price setup"` in the page's messages). */
function h1Is(route, label) {
  const src = pageSource(route);
  if (new RegExp(`title=\\{t[rx]?\\("${escape(label)}"\\)`).test(src)) return true;
  const messages = pageMessages(route);
  return [...src.matchAll(/title=\{t[rx]?\("([A-Za-z]+)"\)/g)].some(([, key]) =>
    new RegExp(`(^|[\\s{,])"?${key}"?: "${escape(label)}"`, "m").test(messages),
  );
}

test("the nav has entries and each route has one", () => {
  assert.ok(ENTRIES.length > 20, `parsed ${ENTRIES.length} entries`);
  const routes = ENTRIES.map(([route]) => route);
  assert.deepEqual(routes.filter((r, i) => routes.indexOf(r) !== i), [], "a route named by two nav entries");
});

test("every nav entry's page has an h1 with the same words", () => {
  const wrong = [];
  for (const [route, label] of ENTRIES) {
    const src = pageSource(route);
    assert.ok(src, `${route}: no page source`);
    if (!h1Is(route, label)) wrong.push(`${route}: no PageFrame title "${label}"`);
    // The browser tab title (metadata), when the page sets one, says the same.
    const meta = /export const metadata[^=]*= \{ title: "([^"]+)" \}/.exec(src);
    if (meta && meta[1] !== label) wrong.push(`${route}: metadata title "${meta[1]}" is not "${label}"`);
  }
  assert.deepEqual(wrong, []);
});
