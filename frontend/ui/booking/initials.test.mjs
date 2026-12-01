// ui/booking/initials.test.mjs — AA-1200 (S300 Q10): avatar initials take letters only.
import assert from "node:assert/strict";
import { test } from "node:test";
import { initialsOf } from "./initials.ts";

test("two words give two initials", () => {
  assert.equal(initialsOf("Nguyen Thi Lan"), "NT");
  assert.equal(initialsOf("  ana  "), "A");
});

test("punctuation and digits are skipped", () => {
  assert.equal(initialsOf("Traveller (B2C history)"), "TB");
  assert.equal(initialsOf("(read-only) staff"), "RS");
  assert.equal(initialsOf("123 Đặng"), "Đ");
});

test("no letter gives a question mark", () => {
  assert.equal(initialsOf(""), "?");
  assert.equal(initialsOf(null), "?");
  assert.equal(initialsOf("— 42"), "?");
});
