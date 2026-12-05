// lib/deskLabels.test.mjs — B2B desk UX, phase 1: one name per state on every tab, the due chip, what a request asks,
// the price preview line, the bulk reminder's reasons and "Save & next". Run: npm run test:unit.
import assert from "node:assert/strict";
import { test } from "node:test";

import {
  DESK_STATE,
  askedParts,
  countsAgree,
  dueChip,
  groupDigits,
  lineState,
  nextOverdue,
  previewNumbers,
  requestState,
  skippedReasons,
} from "./deskLabels.ts";

const NOW = Date.parse("2026-12-05T08:00:00Z");

test("a request and a hold line in the same state read the same label", () => {
  assert.equal(DESK_STATE[requestState("open", "2026-12-05T13:00:00Z", NOW)], "Waiting for supplier");
  assert.equal(DESK_STATE[lineState("waiting")], "Waiting for supplier");
  assert.equal(DESK_STATE[requestState("open", "2026-12-05T06:00:00Z", NOW)], "Supplier overdue");
  assert.equal(DESK_STATE[requestState("confirmed", "2026-12-05T06:00:00Z", NOW)], DESK_STATE[lineState("confirmed")]);
  assert.equal(DESK_STATE[requestState("confirmed_new_net", "x", NOW)], DESK_STATE[lineState("price_changed")]);
  assert.equal(DESK_STATE[requestState("declined", "x", NOW)], DESK_STATE[lineState("declined")]);
  assert.equal(DESK_STATE[requestState("cancelled", "x", NOW)], "Withdrawn");
  assert.equal(DESK_STATE[lineState(null)], "Supplier not asked");
  assert.equal(new Set(Object.values(DESK_STATE)).size, Object.keys(DESK_STATE).length, "every state has its own name");
});

test("the due chip says how long is left or how late", () => {
  assert.deepEqual(dueChip("open", "2026-12-05T13:00:00Z", NOW), { late: false, amount: 5, unit: "h" });
  assert.deepEqual(dueChip("open", "2026-12-05T06:00:00Z", NOW), { late: true, amount: 2, unit: "h" });
  assert.deepEqual(dueChip("open", "2026-12-05T08:20:00Z", NOW), { late: false, amount: 20, unit: "min" });
  assert.deepEqual(dueChip("open", "2026-12-09T08:00:00Z", NOW), { late: false, amount: 4, unit: "d" });
  assert.equal(dueChip("confirmed", "2026-12-05T06:00:00Z", NOW), null);
});

test("what a request asks", () => {
  assert.deepEqual(askedParts({ first_item: "Lotus Garden Hotel - Deluxe", item_count: 3, nights: 3, party_size: 2 }), {
    title: "Lotus Garden Hotel - Deluxe", more: 2, nights: 3, party: 2,
  });
  assert.deepEqual(askedParts({ first_item: null, item_count: 0, nights: null, party_size: 0 }), {
    title: null, more: 0, nights: null, party: null,
  });
});

test("the preview line shows both totals, the change and its percentage", () => {
  assert.equal(groupDigits("1240.00"), "1,240.00");
  assert.equal(groupDigits("-40"), "-40");
  assert.equal(groupDigits("1234567"), "1,234,567");
  const up = { currency: "USD", current_total: "1240.00", new_total: "1310.00", change: "70.00", change_pct: "5.6" };
  assert.equal(previewNumbers(up), "1,240.00 → 1,310.00 USD (+70.00, +5.6 %)");
  const down = { currency: "USD", current_total: "1290.00", new_total: "1250.00", change: "-40.00", change_pct: "-3.1" };
  assert.equal(previewNumbers(down), "1,290.00 → 1,250.00 USD (-40.00, -3.1 %)");
  assert.equal(previewNumbers({ ...up, current_total: "0", change_pct: null }), "0 → 1,310.00 USD (+70.00)");
});

test("the bulk result groups the skipped reasons", () => {
  const results = [
    { outcome: "reminded", reason: null },
    { outcome: "skipped", reason: "closed" },
    { outcome: "skipped", reason: "reminder_limit" },
    { outcome: "skipped", reason: "closed" },
  ];
  assert.deepEqual(skippedReasons(results), [{ reason: "closed", count: 2 }, { reason: "reminder_limit", count: 1 }]);
  assert.deepEqual(skippedReasons([{ outcome: "reminded", reason: null }]), []);
});

test("Save & next opens the next overdue request, wrapping to the first", () => {
  const rows = [
    { code: "SR-1", status: "open", due_at: "2026-12-05T06:00:00Z" },
    { code: "SR-2", status: "open", due_at: "2026-12-05T13:00:00Z" },
    { code: "SR-3", status: "open", due_at: "2026-12-05T07:00:00Z" },
    { code: "SR-4", status: "confirmed", due_at: "2026-12-05T05:00:00Z" },
  ];
  assert.equal(nextOverdue(rows, "SR-1", NOW)?.code, "SR-3");
  assert.equal(nextOverdue(rows, "SR-3", NOW)?.code, "SR-1");
  assert.equal(nextOverdue(rows, "SR-2", NOW)?.code, "SR-3");
  assert.equal(nextOverdue([rows[0]], "SR-1", NOW), null);
});

test("a tile, its tab badge and the list length must be the same number", () => {
  assert.equal(countsAgree(3, 3, 3), true);
  assert.equal(countsAgree(3, 3, 2), false);
  assert.equal(countsAgree(undefined, undefined, undefined), false);
});
