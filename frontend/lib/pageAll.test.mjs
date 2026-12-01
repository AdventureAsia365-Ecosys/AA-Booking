// lib/pageAll.test.mjs — AA-1214: pickers asked GET /booking/suppliers for `limit=200` while the API caps `limit` at
// 100, got HTTP 422 and showed an empty supplier list (activity import drawer, departure costs). The pager reads every
// row at the cap; the guard below keeps every caller of the two capped list calls within the backend caps.
// Run: node --test lib/pageAll.test.mjs (`npm run test:unit` runs every lib/*.test.mjs).
import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { test } from "node:test";

const { fetchAllPages } = await import(new URL("./pageAll.ts", import.meta.url).href);

const read = (rel) => readFileSync(new URL(rel, import.meta.url), "utf8");

/** A fake capped list API: 422-like throw above `cap`, like FastAPI `Query(le=cap)`. */
function cappedApi(rows, cap) {
  const calls = [];
  const fetchPage = async (limit, offset) => {
    calls.push({ limit, offset });
    if (limit > cap) throw new Error(`422: limit ${limit} > ${cap}`);
    return { items: rows.slice(offset, offset + limit), total: rows.length };
  };
  return { calls, fetchPage };
}

const rows = (n) => Array.from({ length: n }, (_, i) => ({ id: i }));

test("reads every row in pages at the cap, never above it", async () => {
  const api = cappedApi(rows(250), 100);
  const out = await fetchAllPages(api.fetchPage, { pageSize: 100 });
  assert.equal(out.items.length, 250);
  assert.equal(out.total, 250);
  assert.equal(out.truncated, false);
  assert.deepEqual(api.calls, [
    { limit: 100, offset: 0 },
    { limit: 100, offset: 100 },
    { limit: 100, offset: 200 },
  ]);
  assert.deepEqual(out.items.map((r) => r.id), rows(250).map((r) => r.id));
});

test("one request when the list fits in one page; an exact multiple stops without an extra call", async () => {
  const small = cappedApi(rows(7), 100);
  assert.equal((await fetchAllPages(small.fetchPage, { pageSize: 100 })).items.length, 7);
  assert.equal(small.calls.length, 1);
  const exact = cappedApi(rows(200), 100);
  assert.equal((await fetchAllPages(exact.fetchPage, { pageSize: 100 })).items.length, 200);
  assert.equal(exact.calls.length, 2);
  const none = cappedApi([], 100);
  const empty = await fetchAllPages(none.fetchPage, { pageSize: 100 });
  assert.deepEqual(empty, { items: [], total: 0, truncated: false });
});

test("stops after maxPages and says the list is truncated", async () => {
  const api = cappedApi(rows(1000), 100);
  const out = await fetchAllPages(api.fetchPage, { pageSize: 100, maxPages: 3 });
  assert.equal(api.calls.length, 3);
  assert.equal(out.items.length, 300);
  assert.equal(out.total, 1000);
  assert.equal(out.truncated, true);
});

test("a failed page rejects (the picker shows the error, not an empty list)", async () => {
  const api = cappedApi(rows(10), 100);
  await assert.rejects(fetchAllPages(api.fetchPage, { pageSize: 200 }), /422/);
  await assert.rejects(fetchAllPages(api.fetchPage, { pageSize: 0 }), /pageSize/);
});

// ── Guard: the frontend caps match the backend, and no caller asks above them ─────────────────────────────────

const SUPPLIER_LIST_MAX = Number(/export const SUPPLIER_LIST_MAX = (\d+);/.exec(read("./api/suppliers.ts"))?.[1]);
const SUPPLY_OPTIONS_MAX = Number(/export const SUPPLY_OPTIONS_MAX = (\d+);/.exec(read("./api/supply.ts"))?.[1]);

test("SUPPLIER_LIST_MAX is the le= cap of GET /booking/suppliers limit", () => {
  const src = read("../../backend/app/routers/suppliers.py");
  const head = src.slice(src.indexOf('@router.get("/suppliers")'));
  const cap = /limit: Annotated\[int, Query\(ge=1, le=(\d+)\)\]/.exec(head.slice(0, head.indexOf("@router.", 1)));
  assert.ok(cap, "limit parameter of GET /suppliers not found in backend app/routers/suppliers.py");
  assert.equal(SUPPLIER_LIST_MAX, Number(cap[1]));
});

test("SUPPLY_OPTIONS_MAX is MAX_OPTIONS of GET /booking/supply/options", () => {
  const cap = /^MAX_OPTIONS = (\d+)$/m.exec(read("../../backend/app/supply/records.py"));
  assert.ok(cap, "MAX_OPTIONS not found in backend app/supply/records.py");
  assert.equal(SUPPLY_OPTIONS_MAX, Number(cap[1]));
  assert.match(read("../../backend/app/routers/supply.py"), /le=records\.MAX_OPTIONS/);
});

function sourceFiles(dir) {
  const out = [];
  for (const name of readdirSync(dir)) {
    if (name === "node_modules" || name.startsWith(".")) continue;
    const path = join(dir, name);
    if (statSync(path).isDirectory()) out.push(...sourceFiles(path));
    else if (/\.(tsx?|mjs)$/.test(name) && !name.endsWith(".test.mjs")) out.push(path);
  }
  return out;
}

test("no caller asks suppliersApi.list or supplyApi.options for more than the API cap", () => {
  const app = fileURLToPath(new URL("../app", import.meta.url));
  const over = [];
  let seen = 0;
  for (const file of sourceFiles(app)) {
    const src = readFileSync(file, "utf8");
    for (const [call, cap] of [
      ["suppliersApi.list(", SUPPLIER_LIST_MAX],
      ["supplyApi.options(", SUPPLY_OPTIONS_MAX],
    ]) {
      let at = src.indexOf(call);
      while (at !== -1) {
        seen++;
        const args = src.slice(at, src.indexOf(")", at) + 1);
        const limit = /\blimit:\s*(\d+)/.exec(args);
        if (limit && Number(limit[1]) > cap) over.push(`${file.slice(app.length)}: ${args}`);
        at = src.indexOf(call, at + call.length);
      }
    }
  }
  assert.ok(seen >= 5, "the caller scan found too few calls: check the scan still matches the code");
  assert.deepEqual(over, [], "limit above the API cap (the API answers 422)");
});
