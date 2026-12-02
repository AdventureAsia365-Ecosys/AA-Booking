// lib/aa1219Currencies.test.mjs
// AA-1219 — no page keeps a currency list of its own (kit ui/core/check-currency-literals.mjs reports 0 here), and a
// field's own list from GET /booking/currencies keeps only the currencies that can price today. Run: npm run test:unit.

import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

import { costCurrencies, usableToday } from "../ui/booking/fxInForce.ts";
import { currencyChoices } from "../ui/core/currency.ts";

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

test("a supplier net cost offers USD, the FX rates in force and its own stored currency (not the enabled rule)", () => {
  assert.deepEqual(costCurrencies(["VND", "THB"], "USD"), ["USD", "VND", "THB"]);
  assert.deepEqual(costCurrencies(null, "vnd"), ["USD", "VND"]);
  assert.deepEqual(costCurrencies(["VND"], "VND"), ["USD", "VND"]);
  assert.deepEqual(costCurrencies(null, ""), ["USD"]);
  // as the CurrencySelect enabled list: the stored supplier currency stays selectable, never "(not enabled)"
  assert.deepEqual(currencyChoices(costCurrencies(null, "KHR"), { current: "KHR" }), [
    { code: "USD", selectable: true },
    { code: "KHR", selectable: true },
  ]);
});

test("a selling currency enabled but without an FX rate today is 'not offered', not 'not enabled'", () => {
  assert.deepEqual(currencyChoices(["USD", "EUR"], { allowed: usableToday(["USD", "EUR"], []), current: "EUR" }), [
    { code: "USD", selectable: true },
    { code: "EUR", selectable: false, reason: "not_offered" },
  ]);
});
