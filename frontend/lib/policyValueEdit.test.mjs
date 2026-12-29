// lib/policyValueEdit.test.mjs — AA-1320: the typed editors of Pricing > Policy write the text the drawer already reads.
// Every type goes round without a change, an unfinished row is refused (never dropped), and every ParamType has an editor.
// Run: npm run test:unit. lib/api/policyParams.ts has extension-less imports, so a small resolve hook maps them.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { register } from "node:module";
import { test } from "node:test";

const HOOKS = `
import { existsSync } from "node:fs";
import { fileURLToPath } from "node:url";
export async function resolve(specifier, context, next) {
  if (/^\\.\\.?\\//.test(specifier) && !/\\.(ts|mjs|js)$/.test(specifier) && context.parentURL) {
    const url = new URL(specifier + ".ts", context.parentURL).href;
    if (existsSync(fileURLToPath(url))) return next(url, context);
  }
  return next(specifier, context);
}
`;
register(`data:text/javascript,${encodeURIComponent(HOOKS)}`);

const { textToValue, valueToText } = await import("./api/policyParams.ts");
const {
  addBand, addItem, allAmountsTyped, withEveryOther, bandStarts, closedCurrencies, dayText, decimalPoint, keyedByCurrency, readBands, readList, readPairs,
  removeBand, setAmount, setBand, shownDay, toggleCode, writeBands, writeList, writePairs,
} = await import("./policyValueEdit.ts");
const { daysInMonth } = await import("../ui/core/numberFields.ts");

const ANY = { minimum: null, maximum: null };
const SERVICE_PCT = { activity: "75", entrance: "50", guide: "100" };
const BANDS = "1, 2, 3-4, 5-7, 8+";

test("every type goes from its value to the text and back unchanged", () => {
  const values = {
    integer: 14, decimal: "12.5", boolean: false, month_day: "02-29", month_days: ["12-24", "12-31"], codes: ["fx", "tax"],
    domains: ["mail.example", "post.example"], code: "BB", currency_map: { "*": "USD", VN: "VND" }, integers: [1, 7, 14],
    amount_map: SERVICE_PCT, pax_bands: [[1, 1], [2, 2], [3, 4], [5, null]],
  };
  for (const [type, value] of Object.entries(values)) assert.deepEqual(textToValue(valueToText(value, type), type), value, type);
});

test("the readers and writers of an untouched value give the same text", () => {
  for (const text of ["", "12-24, 12-31", "mail.example"]) {
    const { items, draft } = readList(text);
    assert.equal(writeList(items, draft), text);
  }
  assert.equal(writeBands(readBands(BANDS)), BANDS);
  for (const text of ["*=USD, VN=VND", "activity=75, guide=100"]) assert.equal(writePairs(readPairs(text)), text);
});

test("every ParamType has an editor, and no editor is a plain text box but the one-domain field", () => {
  const types = readFileSync(new URL("./api/policyParams.ts", import.meta.url), "utf8");
  const union = /export type ParamType =([\s\S]*?);\n/.exec(types)[1].replace(/\/\/.*$/gm, "");
  const members = [...union.matchAll(/"([a-z_]+)"/g)].map((m) => m[1]).sort();
  assert.ok(members.length >= 12);
  const field = readFileSync(new URL("../app/(staff)/pricing/policy/_parts/PolicyValueField.tsx", import.meta.url), "utf8");
  const map = /const EDITORS: Record<ParamType,[\s\S]*?= \{\n([\s\S]*?)\n\};/.exec(field)[1];
  assert.deepEqual([...map.matchAll(/^ {2}([a-z_]+): \{ Editor: \w+/gm)].map((m) => m[1]).sort(), members);
  assert.equal(field.match(/<Input\b/g).length, 1);
  assert.equal(field.match(/<Textarea\b/g), null);
});

test("an item typed but not added blocks the send, for every list type", () => {
  for (const [type, items, draft] of [["integers", ["1", "7"], "21"], ["domains", ["mail.example"], "a.example, b.example"], ["month_days", [], "12-26"]]) {
    const text = writeList(items, draft);
    assert.equal(textToValue(text, type), null, text);
    assert.deepEqual(readList(text), { items, draft });
  }
  assert.equal(writeList(["1"], "  "), "1");
});

test("an added item is cleaned, sorted and never twice; a bad one says why", () => {
  assert.deepEqual(addItem("integers", ["1", "14"], " 07", ANY), { items: ["1", "7", "14"] });
  assert.deepEqual(addItem("integers", ["7"], "07", ANY), { problem: "duplicate" });
  assert.deepEqual(addItem("integers", [], "7.5", ANY), { problem: "shape" });
  assert.deepEqual(addItem("integers", [], "0", { minimum: "1", maximum: "60" }), { problem: "min" });
  assert.deepEqual(addItem("integers", [], "61", { minimum: "1", maximum: "60" }), { problem: "max" });
  assert.deepEqual(addItem("month_days", ["12-31"], "02-29", ANY), { items: ["02-29", "12-31"] });
  assert.deepEqual(addItem("month_days", [], "?", ANY), { problem: "shape" });
  assert.deepEqual(addItem("domains", ["mail.example"], " @Alpha.Example ", ANY), { items: ["alpha.example", "mail.example"] });
  for (const bad of ["alpha", "a b.example", "-a.example", "a.example, b.example", "x@a.example"]) {
    assert.deepEqual(addItem("domains", [], bad, ANY), { problem: "shape" }, bad);
  }
  assert.equal(toggleCode("fx, tax", "fuel", true), "fuel, fx, tax");
  assert.equal(toggleCode("fx", "fx", false), "");
  assert.deepEqual(textToValue("", "codes"), []);
});

test("a day with one part missing is refused and keeps the last complete day on screen", () => {
  assert.equal(dayText("2", "29", "11-01", daysInMonth), "02-29");
  for (const [m, d] of [["3", ""], ["", "4"], ["2", "31"], ["02-30", "5"]]) {
    const text = dayText(m, d, "11-01", daysInMonth);
    assert.equal(textToValue(text, "month_day"), null);
    assert.equal(shownDay(text), "11-01");
  }
  assert.equal(dayText("", "", "11-01", daysInMonth), "");
});

test("traveller bands: the first number follows the band before, only the last can be open", () => {
  assert.deepEqual(bandStarts(readBands(BANDS)), [1, 2, 3, 5, 8]);
  assert.equal(setBand(BANDS, 2, { last: "5" }), "1, 2, 3-5, 6-7, 8+");
  assert.equal(removeBand(BANDS, 2), "1, 2, 3-7, 8+");
  assert.equal(addBand(BANDS), "1, 2, 3-4, 5-7, 8, 9+");
  assert.equal(addBand("1, 2-6"), "1, 2-6, 7");
  assert.equal(setBand(BANDS, 4, { open: false }), "1, 2, 3-4, 5-7, 8");
  assert.equal(setBand("1, 2-6", 1, { open: true }), "1, 2+");
  // A band without a usable last number, and every band after it, is refused; the typed digits stay.
  for (const last of ["", "2", "x", "5,7", "5-7"]) {
    const text = setBand(BANDS, 2, { last });
    assert.equal(textToValue(text, "pax_bands"), null, last);
    assert.equal(readBands(text).length, 5);
    assert.equal(setBand(text, 2, { last: "4" }), BANDS);
  }
  assert.equal(textToValue(writeBands(readBands("")), "pax_bands"), null);
});

test("amounts: lower-case keys stay, the others are kept, a comma is a point, a missing one is refused", () => {
  const text = valueToText({ AUD: "5", EUR: "7", USD: "5" }, "amount_map");
  const choices = ["AUD", "EUR", "USD"];
  assert.deepEqual(textToValue(setAmount(text, choices, "USD", "2,5"), "amount_map"), { AUD: "5", EUR: "7", USD: "2.5" });
  assert.deepEqual(textToValue(setAmount(valueToText(SERVICE_PCT, "amount_map"), Object.keys(SERVICE_PCT), "guide", "90"), "amount_map"),
    { activity: "75", entrance: "50", guide: "90" });
  for (const bad of ["", "5=6", "1,000", "a", "-1"]) assert.equal(textToValue(setAmount(text, choices, "USD", bad), "amount_map"), null, bad);
  assert.equal(textToValue(setAmount("", choices, "USD", "5"), "amount_map"), null);
  assert.equal(textToValue(decimalPoint("2,5"), "decimal"), "2.5");
  // the drawer says "wrong form" when every amount is typed, "not complete" when one is missing
  assert.ok(allAmountsTyped(setAmount(text, choices, "USD", "2.555"), choices));
  assert.ok(!allAmountsTyped(setAmount(text, choices, "USD", ""), choices));
  assert.ok(!allAmountsTyped("", choices));
  assert.ok(keyedByCurrency(choices));
  assert.ok(!keyedByCurrency(Object.keys(SERVICE_PCT)));
});

test("a country map: no country twice, no row without a country, closed currencies are named", () => {
  assert.equal(textToValue("*=USD, =USD", "currency_map"), null);
  assert.equal(textToValue("*=USD, VN=VND, VN=USD", "currency_map"), null);
  assert.deepEqual(textToValue("*=usd, vn=vnd", "currency_map"), { "*": "USD", VN: "VND" });
  const usd = (c) => c === "USD";
  assert.deepEqual(closedCurrencies({ "*": "USD", VN: "VND", LA: "VND" }, usd), ["VND"]);
  assert.deepEqual(closedCurrencies(null, usd), []);
});

test("a country map always holds its row of every other country (AA-1320)", () => {
  assert.equal(withEveryOther("", "USD"), "*=USD");
  assert.equal(withEveryOther("VN=VND", "USD"), "VN=VND, *=USD");
  assert.equal(withEveryOther("*=EUR, VN=VND", "USD"), "*=EUR, VN=VND"); // a stored row stays as it is
});
