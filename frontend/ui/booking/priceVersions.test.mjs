// ui/booking/priceVersions.test.mjs — AA-1091: price versions, seasons and holiday events helpers (which buttons a
// person sees: the maker never approves their own change; diff text; event codes).
// Run: node --test ui/booking/priceVersions.test.mjs (`npm run test:unit` runs every ui/booking/*.test.mjs).
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  BATCH_CHUNK,
  SHEET_REASONS,
  batchChunks,
  batchSelection,
  canSubmitFile,
  changeActions,
  changeText,
  eligibleIds,
  eventCode,
  needsReason,
  personText,
  sheetReasonKey,
  selectedRows,
  versionActions,
  versionBandFlags,
} from "./priceVersions.ts";

const who = (id, name = null) => ({ id, name });

test("version buttons follow maker-checker", () => {
  const draft = { status: "draft", created_by: who("maker") };
  assert.deepEqual(versionActions(draft, "maker", true, true), ["edit", "submit", "withdraw"]);
  assert.deepEqual(versionActions(draft, "checker", true, true), []);
  const pending = { status: "pending", created_by: who("maker") };
  assert.deepEqual(versionActions(pending, "maker", true, true), ["withdraw"]);
  assert.deepEqual(versionActions(pending, "checker", true, true), ["approve", "reject"]);
  assert.deepEqual(versionActions(pending, "checker", true, false), []);
  const published = { status: "published", created_by: who("maker") };
  assert.deepEqual(versionActions(published, "maker", true, true), []);
  assert.deepEqual(versionActions(published, "checker", false, true), ["withdraw"]);
  assert.deepEqual(versionActions({ status: "superseded", created_by: who("maker") }, "checker", true, true), []);
});

test("range and event buttons follow maker-checker", () => {
  const item = (state, by = "maker", end = null) => ({ state, created_by: who(by), end_requested_by: end && who(end) });
  assert.deepEqual(changeActions(item("pending"), "maker", true, true), ["withdraw"]);
  assert.deepEqual(changeActions(item("pending"), "checker", true, true), ["approve", "reject"]);
  assert.deepEqual(changeActions(item("approved"), "anyone", true, false), ["end"]);
  assert.deepEqual(changeActions(item("ending", "maker", "asker"), "asker", true, true), []);
  assert.deepEqual(changeActions(item("ending", "maker", "asker"), "checker", true, true), ["end_approve", "end_reject"]);
  assert.deepEqual(changeActions(item("ended"), "checker", true, true), []);
});

test("diff text and event codes", () => {
  assert.equal(changeText({ kind: "added", change_pct: null }), "new");
  assert.equal(changeText({ kind: "changed", change_pct: "12.0" }), "+12.0 %");
  assert.equal(changeText({ kind: "changed", change_pct: "-3.5" }), "-3.5 %");
  assert.equal(changeText({ kind: "unchanged", change_pct: "0.0" }), "same");
  assert.equal(eventCode("Invented Lantern Night"), "invented_lantern_night");
  assert.equal(eventCode("Fête des lumières"), "fete_des_lumieres");
  assert.equal(eventCode("2027 gala"), "e_2027_gala");
});

test("people are shown by name, markers by a label, the id only as a fallback", () => {
  const labels = { migration: "Migrated prices", system: "Catalog sync", seed: "Initial value", nobody: "—" };
  assert.equal(personText(who("u-1", "Invented Person"), labels), "Invented Person");
  assert.equal(personText(who("migration:bk-054"), labels), "Migrated prices");
  assert.equal(personText(who("system:bk_trip_plan_sync"), labels), "Catalog sync");
  assert.equal(personText(who("seed:bk-050"), labels), "Initial value");
  assert.equal(personText(who("u-9"), labels), "u-9");
  assert.equal(personText(null, labels), "—");
});

test("every decision but an approval needs a reason", () => {
  assert.deepEqual(
    ["approve", "reject", "withdraw", "end", "end_approve", "end_reject"].filter(needsReason),
    ["reject", "withdraw", "end", "end_reject"],
  );
  assert.equal(needsReason("approve_plan_calendar"), false);
});

test("a pending version's band row: a second person approves or rejects, its maker withdraws, a past window is reject only", () => {
  const v = (by, to = "2027-10-31") => ({ status: "pending", created_by: who(by), travel_to: to });
  const checker = versionBandFlags(v("maker"), ["approve", "reject"], "checker", "2026-12-10");
  assert.deepEqual(checker, { mine: false, canApprove: true, canReject: true, selfApprove: false, canWithdraw: false, passed: false });
  const maker = versionBandFlags(v("maker"), ["withdraw"], "maker", "2026-12-10");
  assert.deepEqual(maker, { mine: true, canApprove: false, canReject: false, selfApprove: false, canWithdraw: true, passed: false });
  // AA-1158: the business owner approves her own version (flagged), never rejects it.
  const owner = versionBandFlags(v("owner"), ["approve", "withdraw"], "owner", "2026-12-10");
  assert.equal(owner.selfApprove, true);
  assert.equal(owner.canReject, false);
  // Every travel date is before today: the approval would price nothing, so Reject only.
  const past = versionBandFlags(v("maker", "2026-12-09"), ["approve", "reject"], "checker", "2026-12-10");
  assert.equal(past.passed, true);
  assert.equal(past.canApprove, false);
  assert.equal(past.canReject, true);
  assert.equal(versionBandFlags(v("owner", "2026-12-09"), ["approve", "withdraw"], "owner", "2026-12-10").selfApprove, false);
  // The last travel date itself is still sold.
  assert.equal(versionBandFlags(v("maker", "2026-12-10"), ["approve", "reject"], "checker", "2026-12-10").canApprove, true);
  // A version that is not pending has nothing to decide in the band.
  const published = { status: "published", created_by: who("maker"), travel_to: "2027-10-31" };
  const flags = versionBandFlags(published, ["withdraw"], "checker", "2026-12-10");
  assert.equal(flags.canApprove || flags.canReject, false);
  // No signed-in id: never "mine".
  assert.equal(versionBandFlags(v("maker"), [], undefined, "2026-12-10").mine, false);
});

test("AA-1158: the business owner approves her own pending work, never rejects it", () => {
  const pending = { status: "pending", created_by: who("owner") };
  assert.deepEqual(versionActions(pending, "owner", true, true, true), ["approve", "withdraw"]);
  assert.deepEqual(versionActions(pending, "owner", true, true, false), ["withdraw"]);
  assert.deepEqual(versionActions({ status: "published", created_by: who("owner") }, "owner", true, true, true), []);
  const range = { state: "pending", created_by: who("owner"), end_requested_by: null };
  assert.deepEqual(changeActions(range, "owner", true, true, true), ["approve", "withdraw"]);
  const ending = { state: "ending", created_by: who("x"), end_requested_by: who("owner") };
  assert.deepEqual(changeActions(ending, "owner", true, true, true), []);
});

// AA-1400: the review sheet.
test("every server reason has a message key; an unknown one reads as other", () => {
  for (const r of SHEET_REASONS) assert.equal(sheetReasonKey(r), `reason_${r}`);
  assert.equal(sheetReasonKey("a_newer_reason"), "reason_other");
});

test("a batch only ever sends ticked items the server marked eligible, with the sheet's SHA", () => {
  const items = [
    { id: "a", eligible: true, diff_sha256: "1".repeat(64) },
    { id: "b", eligible: false, diff_sha256: "2".repeat(64) },
    { id: "c", eligible: true, diff_sha256: "3".repeat(64) },
    { id: "d", eligible: true, diff_sha256: null },
  ];
  assert.deepEqual([...eligibleIds(items)], ["a", "c", "d"]);
  assert.deepEqual(batchSelection(items, new Set(["a", "b", "d"])), [{ id: "a", diff_sha256: "1".repeat(64) }]);
  assert.deepEqual(batchSelection(items, new Set(["b"])), []);
});

test("the review sheet sends its selection in chunks, in order, never one oversize request", () => {
  const ids = Array.from({ length: 23 }, (_, i) => `v${i}`);
  const parts = batchChunks(ids, 10);
  assert.deepEqual(parts.map((p) => p.length), [10, 10, 3]);
  assert.deepEqual(parts.flat(), ids);
  assert.deepEqual(batchChunks([], 10), []);
  assert.deepEqual(batchChunks(["a", "b"], 0), [["a"], ["b"]]);
  assert.ok(BATCH_CHUNK >= 1 && BATCH_CHUNK <= 50, "a chunk stays under the API bound (BATCH_MAX = 50)");
  assert.equal(batchChunks(ids).every((p) => p.length <= BATCH_CHUNK), true);
});

test("the confirm lists exactly the ticked versions, in sheet order", () => {
  const items = [{ id: "a", label: "A" }, { id: "b", label: "B" }, { id: "c", label: "C" }];
  assert.deepEqual(selectedRows(items, [{ id: "c" }, { id: "a" }]).map((i) => i.id), ["a", "c"]);
  assert.deepEqual(selectedRows(items, []), []);
});

test("submit-all-drafts shows only on the caller's own open import draft, with write rights", () => {
  const draft = { source: "import", status: "draft", created_by: who("maker") };
  assert.equal(canSubmitFile(draft, "maker", true), true);
  assert.equal(canSubmitFile(draft, "maker", false), false);
  assert.equal(canSubmitFile(draft, "someone-else", true), false);
  assert.equal(canSubmitFile({ ...draft, status: "pending" }, "maker", true), false);
  assert.equal(canSubmitFile({ ...draft, source: "manual" }, "maker", true), false);
});
