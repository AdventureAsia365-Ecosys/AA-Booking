// frontend/lib/shellA11y.test.mjs
// What stays the kit's and must not grow back in the Booking shell: the three bars (AA-1297) and the PageHeader layout
// rules (AA-1131, ui/core/PageHeaderStyles.tsx PAGE_HEADER_CSS). How the shell behaves: e2e/layout/shell.spec.ts.
// Run: npm run test:unit. Source checks (no DOM).
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { test } from "node:test";

const read = (p) => readFileSync(new URL(`../${p}`, import.meta.url), "utf8");

test("the kit draws the shell: no sidebar, top bar or bottom bar of the app, and no CSS for one (AA-1297)", () => {
  const files = readdirSync(new URL("../ui/local/", import.meta.url));
  assert.deepEqual(files.filter((f) => /^(Sidebar|Topbar|BottomNav)/.test(f)), []);
  assert.match(read("ui/local/AdminShell.tsx"), /<AppShell\b/);
  for (const css of ["ui/local/shell.css", "app/globals.css"]) {
    assert.doesNotMatch(read(css), /\.aa-(shell-sidebar|admin-sidebar|sidebar-|topbar|bottom-nav)/, css);
  }
});

test("the PageHeader layout comes from the kit, not from a shell.css copy", () => {
  const css = read("ui/local/shell.css");
  assert.doesNotMatch(css, /^\.aa-page-header-text\s*\{/m);
  assert.match(read("ui/core/PageHeaderStyles.tsx"), /PAGE_HEADER_CSS/);
  assert.match(read("ui/core/primitives.tsx"), /<PageHeaderStyles \/>/);
});
