// lib/supplierTabs.test.mjs — AA-1393: the supplier detail page shows Bills only with bill.read and Bank accounts only
// with bill.read or a supplier bank capability (the API's LIST_NEEDS_ANY). Run: npm run test:unit.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import { BANK_LIST_NEEDS_ANY, supplierTabAllowed } from "./supplierTabs.ts";

const DESK = ["supply.read", "trip_case.read", "b2b_desk.read", "billing.read"]; // Sales without bill.read (excerpt)

test("the B2B desk sees the supplier but neither money tab", () => {
  for (const key of ["profile", "contracts", "rates", "bookings"]) assert.equal(supplierTabAllowed(key, DESK), true);
  assert.equal(supplierTabAllowed("bills", DESK), false);
  assert.equal(supplierTabAllowed("bank", DESK), false);
});

test("bill.read opens both; a bank capability alone opens the bank tab only", () => {
  assert.equal(supplierTabAllowed("bills", [...DESK, "bill.read"]), true);
  assert.equal(supplierTabAllowed("bank", [...DESK, "bill.read"]), true);
  assert.equal(supplierTabAllowed("bank", ["supply.read", "supplier_bank.write"]), true);
  assert.equal(supplierTabAllowed("bills", ["supply.read", "supplier_bank.write"]), false);
});

test("the list of capabilities equals the API's", () => {
  const api = readFileSync(new URL("../../backend/app/suppliers/bank_accounts.py", import.meta.url), "utf8");
  const m = api.match(/^LIST_NEEDS_ANY = \(([^)]*)\)/m);
  assert.ok(m, "LIST_NEEDS_ANY not found in bank_accounts.py");
  assert.deepEqual([...m[1].matchAll(/"([a-z_.]+)"/g)].map((x) => x[1]), [...BANK_LIST_NEEDS_ANY]);
});

test("the supplier detail page filters its tabs with the rule", () => {
  const view = readFileSync(new URL("../app/(staff)/suppliers/_parts/SupplierDetailView.tsx", import.meta.url), "utf8");
  assert.match(view, /supplierTabAllowed\(tab\.key, me\.permissions\)/);
});
