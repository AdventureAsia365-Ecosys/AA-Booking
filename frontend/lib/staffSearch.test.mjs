// lib/staffSearch.test.mjs — AA-1293 / AA-1294: the command palette of the staff admin: a page is found by its English and
// its Vietnamese name; a role without /cases has no trip cases source, so no request; the rows of a trip case; and the
// shell keeps no second palette and no `[` listener of its own. All names are invented.
// Run: node --test lib/staffSearch.test.mjs (`npm run test:unit` runs every lib/*.test.mjs).
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { test } from "node:test";
import { canSeePage } from "./rbac.ts";
import { caseSources, pageRow, SEARCH_DEBOUNCE_MS, SEARCH_MIN_CHARS } from "./staffSearch.ts";

const MATRIX = JSON.parse(readFileSync(new URL("./rbac.permissions.fixture.json", import.meta.url), "utf8"));
const read = (rel) => readFileSync(new URL(rel, import.meta.url), "utf8");
const HITS = [
  { code: "TC-000001", status: "discovery", trip_title: "Quillmoor walk", channel: "b2b", party_agency_name: "Fernley Trips" },
  { code: "TC/2", status: "won", trip_title: null, channel: "b2b", party_agency_name: null },
];
const words = {
  title: "Trip cases", customTrip: "Custom trip", status: (s) => s.toUpperCase(), party: (c) => c.party_agency_name ?? "B2B agency",
};

test("a page shows its name in the UI language and carries both names to be found by", () => {
  const row = pageRow({ href: "/cases", label: "Trip cases", icon: null }, "Hồ sơ chuyến đi", "Hồ sơ chuyến đi");
  assert.deepEqual(row, {
    key: "/cases", href: "/cases", icon: null, label: "Hồ sơ chuyến đi", keywords: ["Trip cases", "Hồ sơ chuyến đi"],
  });
});

test("trip cases are a source only for a person who sees /cases", () => {
  const seen = new Set();
  for (const [role, permissions] of Object.entries(MATRIX.builtin)) {
    const mayRead = canSeePage(permissions, "/cases", null);
    seen.add(mayRead);
    assert.equal(caseSources({ mayRead, find: () => assert.fail("asked"), words }).length, mayRead ? 1 : 0, role);
    // A tab list without the cases tab hides them too (AA-1432).
    assert.equal(canSeePage(permissions, "/cases", ["suppliers"]), false, role);
  }
  assert.ok(seen.has(true), "some role reads trip cases");
  assert.equal(canSeePage([], "/cases", null), false);
});

test("a trip case row: code, agency, title and status in words, and a safe link", async () => {
  const asked = [];
  const [source] = caseSources({
    mayRead: true, words, icon: "i",
    find: async (term, signal) => { asked.push([term, signal]); return { items: HITS }; },
  });
  const { signal } = new AbortController();
  assert.deepEqual(await source.search("quill", signal), { rows: [
    { key: "TC-000001", label: "TC-000001 · Fernley Trips", sub: "Quillmoor walk · DISCOVERY", href: "/cases/TC-000001", icon: "i" },
    { key: "TC/2", label: "TC/2 · B2B agency", sub: "Custom trip · WON", href: "/cases/TC%2F2", icon: "i" },
  ] });
  assert.deepEqual(asked, [["quill", signal]]);
});

test("2 letters and 200 ms, as before the kit palette", () => {
  assert.deepEqual([SEARCH_MIN_CHARS, SEARCH_DEBOUNCE_MS], [2, 200]);
});

test("the shell has no palette or `[` listener of its own", () => {
  assert.ok(!readdirSync(new URL("../ui/local/", import.meta.url)).some((f) => f.startsWith("CommandPalette")));
  assert.match(read("../ui/local/StaffPalette.tsx"), /from "\.\.\/core\/CommandPalette"/);
  for (const f of ["useBookingShell.tsx", "AdminShell.tsx", "StaffPalette.tsx"]) {
    assert.doesNotMatch(read(`../ui/local/${f}`), /addEventListener/, f);
  }
  assert.match(read("../ui/local/AdminShell.tsx"), /^ +forceRail$/m);   // the kit turns `[` off in the compact window
});
