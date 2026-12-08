// lib/deskInbox.test.mjs — the B2B desk inbox: every kind and action has a label and a place, where a row opens, how
// long the agency has waited, the two orders and the kind filter. Run: npm run test:unit.
import assert from "node:assert/strict";
import { test } from "node:test";

import {
  INBOX_ACTION_LABEL,
  INBOX_KINDS,
  INBOX_KIND_LABEL,
  filterRows,
  inboxLink,
  isLate,
  kindParam,
  orderRows,
  waitedFor,
} from "./deskInbox.ts";

const NOW = Date.parse("2026-12-08T08:00:00Z");
const ACTIONS = Object.keys(INBOX_ACTION_LABEL);

function row(over = {}) {
  return {
    key: "k",
    kind: "quote_requested",
    action: "chase_supplier",
    waiting_since: null,
    due_at: null,
    case_code: null,
    request_code: null,
    invoice_id: null,
    invoice_number: null,
    ...over,
  };
}

test("every kind has a label and the API's six kinds are known", () => {
  assert.deepEqual([...INBOX_KINDS], [
    "quote_requested",
    "supplier_answered",
    "price_changed",
    "agency_confirmed",
    "payment_received",
    "hold_ends_soon",
  ]);
  for (const k of INBOX_KINDS) assert.ok(INBOX_KIND_LABEL[k], k);
  assert.equal(ACTIONS.length, 13);
  for (const a of ACTIONS) assert.ok(inboxLink(row({ action: a, case_code: "TC-000001", invoice_id: "i" })).href.startsWith("/"), a);
});

test("each row opens where AA makes its move", () => {
  assert.deepEqual(inboxLink(row({ request_code: "SR-000123" })), { href: "/b2b-desk?tab=supplier-requests&q=SR-000123", place: "requests" });
  assert.equal(inboxLink(row()).href, "/b2b-desk?tab=supplier-requests");
  for (const a of ["ask_suppliers", "ask_again", "offer_alternative", "follow_up_price", "chase_suppliers_hold", "remind_agency"]) {
    assert.deepEqual(inboxLink(row({ action: a })), { href: "/b2b-desk?tab=supplier-gate&gate=all", place: "gate" });
    assert.deepEqual(inboxLink(row({ action: a, hold_id: "h 1", on_gate: true })), { href: "/b2b-desk?tab=supplier-gate&gate=all&hold=h%201", place: "gate" });
  }
  assert.deepEqual(inboxLink(row({ action: "approve_price" })), { href: "/agency-bookings?entry=awaiting_approval", place: "agencyBookings" });
  assert.deepEqual(inboxLink(row({ action: "answer_line", case_code: "TC-000040" })), { href: "/b2b-desk?tab=on-request", place: "onRequest" });
  assert.deepEqual(inboxLink(row({ action: "send_supplier_booking", case_code: "TC-000040" })), { href: "/cases/TC-000040?tab=suppliers", place: "suppliers" });
  assert.equal(inboxLink(row({ action: "answer_on_suppliers_tab" })).place, "onRequest"); // no case code: the On request tab
  assert.equal(inboxLink(row({ action: "approve_payment", invoice_id: "abc", invoice_number: "AAT-2026-000004" })).href, "/agency-billing/invoices/AAT-2026-000004");
  assert.equal(inboxLink(row({ action: "issue_invoice", invoice_id: "abc" })).href, "/agency-billing/invoices/abc");
});

test("how long the agency has waited reads in minutes, hours, then days", () => {
  assert.equal(waitedFor(null, NOW), null);
  assert.equal(waitedFor("2026-12-08T07:00:00Z", 0), null); // the clock is not read yet
  assert.deepEqual(waitedFor("2026-12-08T07:35:00Z", NOW), { amount: 25, unit: "min" });
  assert.deepEqual(waitedFor("2026-12-08T09:00:00Z", NOW), { amount: 0, unit: "min" }); // never negative
  assert.deepEqual(waitedFor("2026-12-07T05:00:00Z", NOW), { amount: 27, unit: "h" });
  assert.deepEqual(waitedFor("2026-12-04T08:00:00Z", NOW), { amount: 4, unit: "d" });
});

test("a deadline is late once it has passed", () => {
  assert.equal(isLate(null, NOW), false);
  assert.equal(isLate("2026-12-08T07:59:00Z", NOW), true);
  assert.equal(isLate("2026-12-08T09:00:00Z", NOW), false);
});

test("longest wait first, or the nearest deadline first; missing values last", () => {
  const rows = [
    row({ key: "a", waiting_since: "2026-12-07T08:00:00Z", due_at: "2026-12-09T08:00:00Z" }),
    row({ key: "b", waiting_since: "2026-12-05T08:00:00Z" }),
    row({ key: "c", waiting_since: "2026-12-08T07:00:00Z", due_at: "2026-12-08T10:00:00Z" }),
    row({ key: "d" }),
  ];
  assert.deepEqual(orderRows(rows, "waited").map((r) => r.key), ["b", "a", "c", "d"]);
  assert.deepEqual(orderRows(rows, "due").map((r) => r.key), ["c", "a", "b", "d"]);
  assert.deepEqual(rows.map((r) => r.key), ["a", "b", "c", "d"]); // not sorted in place
});

test("the kind filter and its URL value", () => {
  const rows = [row({ key: "a" }), row({ key: "b", kind: "price_changed" })];
  assert.deepEqual(filterRows(rows, "all").map((r) => r.key), ["a", "b"]);
  assert.deepEqual(filterRows(rows, "price_changed").map((r) => r.key), ["b"]);
  assert.equal(kindParam("hold_ends_soon"), "hold_ends_soon");
  assert.equal(kindParam("nope"), "all");
  assert.equal(kindParam(null), "all");
});

test("a hold the Waiting for suppliers tab does not list opens no tab, or its open requests", () => {
  for (const a of ["follow_up_price", "remind_agency"]) assert.equal(inboxLink(row({ action: a, hold_id: "h", on_gate: false })), null);
  assert.equal(inboxLink(row({ action: "chase_suppliers_hold", hold_id: "h", on_gate: false })), null); // no reference
  assert.deepEqual(inboxLink(row({ action: "chase_suppliers_hold", hold_id: "h", on_gate: false, proposal_ref: "crm:1" })), {
    href: "/b2b-desk?tab=supplier-requests&q=crm%3A1",
    place: "requests",
  });
  assert.equal(inboxLink(row({ action: "approve_price", on_gate: false })).place, "agencyBookings"); // not a gate move
});

test("a desk link keeps Show test data; a case or an invoice page needs none", () => {
  assert.equal(inboxLink(row({ request_code: "SR-1" }), true).href, "/b2b-desk?tab=supplier-requests&q=SR-1&test=1");
  assert.equal(inboxLink(row({ action: "answer_line" }), true).href, "/b2b-desk?tab=on-request&test=1");
  assert.equal(inboxLink(row({ action: "approve_price" }), true).href, "/agency-bookings?entry=awaiting_approval&test=1");
  assert.equal(inboxLink(row({ action: "send_supplier_booking", case_code: "TC-1" }), true).href, "/cases/TC-1?tab=suppliers");
  assert.equal(inboxLink(row({ action: "issue_invoice", invoice_id: "i" }), true).href, "/agency-billing/invoices/i");
  assert.equal(inboxLink(row({ request_code: "SR-1" }), false).href, "/b2b-desk?tab=supplier-requests&q=SR-1");
});

test("Hold ends soon also keeps the rows of another kind whose hold ends soon", () => {
  const rows = [row({ key: "a", kind: "price_changed", hold_ends_soon: true }), row({ key: "b", kind: "hold_ends_soon" }), row({ key: "c" })];
  assert.deepEqual(filterRows(rows, "hold_ends_soon").map((r) => r.key), ["a", "b"]);
  assert.deepEqual(filterRows(rows, "price_changed").map((r) => r.key), ["a"]);
});
