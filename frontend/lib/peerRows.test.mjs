// lib/peerRows.test.mjs — AA-1390: what Booking Today and the Apps menu show from GET /booking/today/peers.
// Run: node --test lib/peerRows.test.mjs (`npm run test:unit` runs every lib/*.test.mjs).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const load = (rel) => import(new URL(rel, import.meta.url).href);
const { CIS_QUEUES, OWNER_QUEUES, cisIsKnown, cisRows, cisSource, cisStatus, contentCount, shownQueues } = await load("./peerRows.ts");
const { kitBand } = await load("./todayRows.ts");
const { needsTotal } = await load("../ui/core/needsYouNow.ts");

const REGISTRY = JSON.parse(readFileSync(new URL("../../docs/contracts/rules/workqueue.registry.v1.json", import.meta.url), "utf8"));
const AT = "2026-12-08T01:12:00Z";
const queue = (key, counted, extra = {}) => ({
  key, band: REGISTRY.apps.cis.queues[key]?.band ?? "do", counted, late: null, due_today: null, available: counted !== null, ...extra,
});
const read = (state, queues = [], extra = {}) => ({
  data: { peers: [{ app: "cis", state, checked_at: ["ok", "partial", "stale"].includes(state) ? AT : null, age_s: 5, queues, ...extra }] },
  isError: false,
  isFetching: false,
});
const LOADING = { data: undefined, isError: false, isFetching: true };
const FAILED = { data: undefined, isError: true, isFetching: false };
const WORDS = {
  label: (s) => `CIS: ${s}`, blocked: (s) => `blocked ${s}`, open: "Open", href: (p) => `https://cis.test${p}`,
  blockedPath: "/admin/my-work", band: kitBand,
};
const retry = () => undefined;
const summary = (r, viewer = null) => needsTotal(cisRows(r, viewer, WORDS), cisSource(r, viewer, retry));

test("the CIS queues equal the registry, in its order", () => {
  const expected = Object.entries(REGISTRY.apps.cis.queues).map(([key, q]) => {
    const query = new URLSearchParams(q.query).toString();
    return [key, { label: q.label, href: q.path + (query ? `?${query}` : ""), countsTowardTotal: q.counts_toward_total }];
  });
  assert.deepEqual(Object.entries(CIS_QUEUES), expected);
  for (const key of OWNER_QUEUES) assert.equal(REGISTRY.apps.cis.queues[key].band, "decide");
});

test("the CRM has no queue yet: when its keys arrive, the CRM becomes a source here too", () => {
  assert.deepEqual(REGISTRY.apps.partner?.queues ?? {}, {});
});

test("every registry label has its Vietnamese text", () => {
  const messages = readFileSync(new URL("../app/(staff)/today/_parts/TodayInbox.messages.ts", import.meta.url), "utf8");
  for (const { label } of Object.values(CIS_QUEUES)) assert.equal(messages.split(`"${label}": `).length - 1, 2, label);
});

test("each answer becomes one state; only none and disabled are silent", () => {
  const states = {
    ok: "fresh", partial: "fresh", stale: "old", unavailable: "failed", rate_limited: "failed", none: "hidden",
    disabled: "hidden", link_required: "blocked", mfa_required: "blocked", view_as: "blocked", something_new: "failed",
  };
  for (const [state, status] of Object.entries(states)) {
    const r = read(state);
    assert.equal(cisStatus(r), status, state);
    assert.equal(cisSource(r, null, retry).length, status === "hidden" ? 0 : 1, state);
    if (status !== "hidden" && status !== "fresh") assert.equal(summary(r).allClear, false, state);
  }
  assert.equal(cisStatus(read("rate_limited", [], { checked_at: AT })), "old");
  assert.equal(cisStatus({ ...LOADING, data: { peers: [] } }), "failed");
});

test("loading and a failed read are never an all clear", () => {
  assert.equal(cisSource(LOADING, null, retry)[0].state, "loading");
  assert.equal(cisSource(FAILED, null, retry)[0].state, "error");
  assert.equal(cisSource({ ...FAILED, isFetching: true }, null, retry)[0].state, "loading"); // the Retry is out
  assert.equal(cisStatus({ data: undefined, isError: false, isFetching: false }), "loading"); // not asked yet
  for (const r of [LOADING, FAILED]) {
    assert.equal(summary(r).allClear, false);
    assert.equal(cisIsKnown(r, null), false);
  }
});

test("rows: registry order, waiting only, no number is not 0, an unknown key is dropped", () => {
  const r = read("partial", [
    queue("tours_without_cover", 7), queue("review_waiting", 3), queue("supply_drafts", 0),
    queue("compliance_holds", null), queue("review_assigned_to_me", 2), queue("brand_new_key", 9),
  ]);
  const rows = cisRows(r, null, WORDS);
  assert.deepEqual(rows.map((x) => [x.id, x.count, x.available, x.band]), [
    ["cis:review_assigned_to_me", 2, true, "waiting"],
    ["cis:review_waiting", 3, true, "waiting"],
    ["cis:compliance_holds", null, false, "waiting"],
    ["cis:tours_without_cover", 7, true, "watch"],
  ]);
  assert.equal(rows[1].href, "https://cis.test/admin/review?policy=none");
  assert.equal(rows[1].label, "CIS: Review Queue: ready to review");
  assert.equal(needsTotal(rows).total, 3); // the assigned ones are in the waiting ones; watch never counts
  assert.equal(cisIsKnown(r, null), false); // one queue has no number
});

test("available false wins over a number that came with it", () => {
  const r = read("partial", [queue("review_waiting", 4, { available: false }), queue("content_to_publish", 0, { available: false })]);
  assert.deepEqual(cisRows(r, null, WORDS).map((x) => x.count), [null, null]);
  assert.equal(contentCount(r, "business_owner"), null);
});

test("a fresh answer with nothing waiting is an all clear; the last counts after a failure are not", () => {
  const fresh = read("ok", [queue("review_waiting", 0)]);
  assert.equal(summary(fresh).allClear, true);
  assert.equal(cisIsKnown(fresh, null), true);
  const old = read("stale", [queue("review_waiting", 0)]);
  assert.equal(summary(old).allClear, false);
  assert.equal(cisSource(old, null, retry)[0].checkedAt, AT);
  assert.equal(cisIsKnown(old, null), false);
  assert.equal(cisStatus({ ...fresh, isError: true }), "old"); // Booking's own refresh failed
});

test("a state that stops the count is one row without a number", () => {
  for (const state of ["link_required", "mfa_required", "view_as"]) {
    const [row, ...rest] = cisRows(read(state), null, WORDS);
    assert.equal(rest.length, 0);
    assert.deepEqual([row.label, row.available, row.count, row.href], [`blocked ${state}`, false, null, "https://cis.test/admin/my-work"]);
  }
});

test("the business owner sees the content-approval queues only", () => {
  const r = read("ok", [queue("settings_to_approve", 5), queue("content_to_publish", 4), queue("review_waiting", 1), queue("supply_drafts", 2)]);
  assert.deepEqual(shownQueues(r, "business_owner").map((q) => q.key), ["review_waiting", "content_to_publish"]);
  assert.equal(summary(r, "business_owner").total, 5);
  assert.equal(summary(r).total, 12);
  assert.equal(contentCount(r, "business_owner"), 4);
  assert.equal(contentCount(read("ok", [queue("content_to_publish", 0)]), "business_owner"), 0);
  assert.equal(contentCount(read("unavailable"), "business_owner"), null);
  // a queue she does not see does not make her answer unknown
  assert.equal(cisIsKnown(read("partial", [queue("supply_drafts", null), queue("content_to_publish", 1)]), "business_owner"), true);
});

test("the preview of her page shows no number and no source", () => {
  const r = read("ok", [queue("content_to_publish", 4)]);
  assert.deepEqual(cisRows(r, "preview", WORDS), []);
  assert.deepEqual(cisSource(r, "preview", retry), []);
  assert.equal(contentCount(r, "preview"), null);
  assert.equal(cisIsKnown(r, "preview"), false);
});
