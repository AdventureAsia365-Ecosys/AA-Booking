// ui/booking/zonedTime.test.mjs — S303 (AA-1357): the B2B desk's Supplier requests show the due time in the ops time
// zone with its label, whatever the browser's zone (npm run test:unit runs with TZ=America/Los_Angeles).
// Run: node --test ui/booking/zonedTime.test.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { zonedDateTime } from "./dates.ts";

const DUE = "2026-12-05T07:00:00Z";

test("a due time reads in the ops zone with its label", () => {
  assert.deepEqual(zonedDateTime(DUE, "Asia/Ho_Chi_Minh"), { text: "5 Dec 2026, 14:00", zone: "GMT+7", iso: "2026-12-05T07:00:00.000Z" });
  assert.equal(zonedDateTime(DUE, "Asia/Kolkata")?.zone, "GMT+5:30");
  assert.equal(zonedDateTime(DUE, "Asia/Ho_Chi_Minh", "vi")?.zone, "GMT+7");
  assert.match(zonedDateTime(DUE, "Asia/Ho_Chi_Minh", "vi")?.text ?? "", /14:00/);
});

test("no value is null; an unknown zone falls back to the browser's zone, still labelled", () => {
  assert.equal(zonedDateTime(null, "Asia/Ho_Chi_Minh"), null);
  assert.equal(zonedDateTime("", "Asia/Ho_Chi_Minh"), null);
  assert.equal(zonedDateTime("not a date", "Asia/Ho_Chi_Minh"), null);
  const local = zonedDateTime(DUE, "Mars/Olympus");
  assert.ok(local && local.zone.startsWith("GMT"));
  assert.deepEqual(zonedDateTime(DUE, null), zonedDateTime(DUE, undefined));
});

test("the Supplier requests tab shows the due time with the zone the API sends", () => {
  // B2B desk UX: the due cell is the shared DueChip (SupplierRequestCells.tsx), also used by the Record answer drawer.
  const tab = readFileSync(new URL("../../app/(staff)/b2b-desk/_parts/SupplierRequestsTab.tsx", import.meta.url), "utf8");
  assert.match(tab, /<DueChip r=\{row\.original\} timeZone=\{timeZone\} \/>/);
  assert.match(tab, /columnsFor\(t, canWrite \? actions : null, list\.data\?\.time_zone\)/);
  const cells = readFileSync(new URL("../../app/(staff)/b2b-desk/_parts/SupplierRequestCells.tsx", import.meta.url), "utf8");
  assert.match(cells, /zonedDateTime\(r\.due_at, timeZone, lang\)/);
  const api = readFileSync(new URL("../../lib/api/supplierRequests.ts", import.meta.url), "utf8");
  assert.match(api, /time_zone: string/);
});
