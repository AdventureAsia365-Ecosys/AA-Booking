// lib/aa1219Currencies.test.mjs
// AA-1219 — no page keeps a currency list of its own (kit ui/core/check-currency-literals.mjs reports 0 here), and a
// field's own list from GET /booking/currencies keeps only the currencies that can price today. Run: npm run test:unit.

import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

import { usableToday } from "../ui/booking/fxInForce.ts";

const FRONTEND = fileURLToPath(new URL("..", import.meta.url));

test("the staff app holds no literal currency list (the kit core and tests excepted)", () => {
  const out = execFileSync(process.execPath, ["ui/core/check-currency-literals.mjs", "app", "lib", "ui"], {
    cwd: FRONTEND, encoding: "utf8", stdio: ["ignore", "pipe", "pipe"],
  });
  assert.match(out, /0 literal currency lists/);
});

test("usableToday keeps USD and the codes with an FX rate in force; unknown stays unknown", () => {
  assert.deepEqual(usableToday(["USD", "EUR", "GBP"], ["EUR"]), ["USD", "EUR"]);
  assert.deepEqual(usableToday(["USD", "EUR"], null), ["USD", "EUR"]);
  assert.equal(usableToday(null, ["EUR"]), null);
});
