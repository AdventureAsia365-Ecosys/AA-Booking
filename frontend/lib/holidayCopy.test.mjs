// lib/holidayCopy.test.mjs — AA-1320: "Copy last year" never proposes a day nobody confirmed, and never files an event
// under another year. Run: npm run test:unit (TZ=America/Los_Angeles: a local Date would shift the days).
import assert from "node:assert/strict";
import { test } from "node:test";
import { copyRows, leapDayMissing, moveDay, nameForYear, rowProblem, setDay, setSameDays } from "./holidayCopy.ts";

const event = (date_from, date_to, more = {}) => ({
  id: `${date_from}-${more.code ?? "lantern_day"}-${more.state ?? "approved"}`, country_iso2: "VN", code: "lantern_day", name: "Lantern day",
  year: Number(date_from.slice(0, 4)), date_from, date_to, state: "approved", ...more,
});
const only = (events, target = 2028, country = "") => {
  const rows = copyRows(events, target, country);
  assert.equal(rows.length, 1);
  return rows[0];
};
const days = (r) => [r.same, r.first, r.last];

test("the same days in the two years before: filled in", () => {
  assert.deepEqual(days(only([event("2026-04-30", "2026-05-01"), event("2027-04-30", "2027-05-01")])), [true, "2028-04-30", "2028-05-01"]);
});

test("one year only, moved days, one moved end or an unapproved year before: the days start empty", () => {
  const last = event("2027-02-06", "2027-02-10");
  for (const before of [[], [event("2026-02-17", "2026-02-21")], [event("2026-02-06", "2026-02-11")],
    [event("2026-02-06", "2026-02-10", { state: "rejected" })], [event("2026-02-06", "2026-02-10", { country_iso2: "TH", state: "ended" })],
    [event("2025-02-06", "2025-02-10")]]) {
    const row = copyRows([last, ...before], 2028, "VN")[0];
    assert.deepEqual(days(row), [false, "", ""], JSON.stringify(before));
    assert.deepEqual(row.was, { name: "Lantern day", first: "2027-02-06", last: "2027-02-10" });
  }
});

test("an event over New Year keeps its year step", () => {
  const row = only([event("2026-12-30", "2027-01-02"), event("2027-12-30", "2028-01-02")]);
  assert.deepEqual(days(row), [true, "2028-12-30", "2029-01-02"]);
  assert.equal(rowProblem(row, 2028), null);
});

test("29 February is never replaced by another day", () => {
  assert.equal(moveDay("2028-02-29", 1), "");
  assert.equal(moveDay("2028-02-29", 4), "2032-02-29");
  assert.equal(moveDay("2096-02-29", 4), ""); // 2100 is not a leap year
  assert.equal(moveDay("1999-02-28", 1), "2000-02-28");

  // the last day falls away, the first stays
  const row = only([event("2028-02-27", "2028-02-29")], 2029);
  assert.deepEqual(days(row), [false, "", ""]);
  assert.equal(leapDayMissing(row, "last"), true); // said at once, before the days are ticked or typed
  const ticked = { ...row, ...setSameDays(row, true) };
  assert.deepEqual(days(ticked), [true, "2029-02-27", ""]);
  assert.equal(leapDayMissing(ticked, "last"), true);
  assert.equal(leapDayMissing(ticked, "first"), false);
  assert.deepEqual(rowProblem(ticked, 2029), { field: "last", kind: "dayMissing" });
  const typed = { ...ticked, ...setDay(ticked, "last", "2029-03-01") };
  assert.deepEqual(days(typed), [true, "2029-02-27", "2029-03-01"]);
  assert.equal(rowProblem(typed, 2029), null);

  // one day, 29 February itself: both ends empty
  const one = only([event("2028-02-29", "2028-02-29")], 2029);
  assert.deepEqual(days({ ...one, ...setSameDays(one, true) }), [true, "", ""]);
});

test("an event that ends on 28 February stays there in a leap year", () => {
  assert.deepEqual(days(only([event("2026-02-26", "2026-02-28"), event("2027-02-26", "2027-02-28")])), [true, "2028-02-26", "2028-02-28"]);
});

test("only events in use are copied, of the chosen country, by date", () => {
  const events = [
    ...["pending", "rejected", "withdrawn", "ended", "ending"].map((state) => event("2027-03-01", "2027-03-02", { code: `is_${state}`, state })),
    event("2027-09-02", "2027-09-02", { code: "late_day" }),
    event("2027-04-13", "2027-04-15", { code: "water_day", country_iso2: "TH" }),
    event("2026-05-01", "2026-05-01", { code: "older_day" }),
  ];
  assert.deepEqual(copyRows(events, 2028, "").map((r) => r.code), ["water_day", "late_day"]);
  assert.deepEqual(copyRows(events, 2028, "VN").map((r) => r.code), ["late_day"]);
  assert.deepEqual(copyRows(events, 2030, ""), []);
});

test("a live row of the target year is taken; a rejected, withdrawn or removed one is not", () => {
  for (const [state, taken] of Object.entries({ pending: true, approved: true, ending: true, rejected: false, withdrawn: false, ended: false })) {
    const row = only([event("2027-05-01", "2027-05-01"), event("2028-05-01", "2028-05-01", { state })]);
    assert.equal(row.taken, taken, state);
  }
  // the same code in another country does not count
  assert.equal(only([event("2027-05-01", "2027-05-01"), event("2028-05-01", "2028-05-01", { country_iso2: "TH" })]).taken, false);
});

test("the year in the name moves on, as a whole word only", () => {
  assert.equal(nameForYear("Tết 2027", 2028), "Tết 2028");
  assert.equal(nameForYear("New Year 2027/2028", 2028), "New Year 2028/2029");
  assert.equal(nameForYear("Since 1975, plan 20271 and A2027", 2028), "Since 1975, plan 20271 and A2027");
});

test("the first day must be in the target year; the last day may run over", () => {
  const row = { ...only([event("2027-02-06", "2027-02-10")]), first: "2028-12-31", last: "2029-01-02" };
  assert.equal(rowProblem(row, 2028), null);
  assert.deepEqual(rowProblem({ ...row, first: "2029-01-01" }, 2028), { field: "first", kind: "wrongYear" });
  assert.deepEqual(rowProblem({ ...row, first: "2027-12-31" }, 2028), { field: "first", kind: "wrongYear" });
  assert.deepEqual(rowProblem({ ...row, last: "2028-12-30" }, 2028), { field: "last", kind: "wrongOrder" });
  assert.deepEqual(rowProblem({ ...row, first: "" }, 2028), { field: "first", kind: "dayMissing" });
  assert.deepEqual(rowProblem({ ...row, name: " " }, 2028), { field: "name", kind: "nameMissing" });
});

test("typing another day unticks Same days; unticking empties both", () => {
  const row = only([event("2026-04-30", "2026-05-01"), event("2027-04-30", "2027-05-01")]);
  assert.deepEqual(setDay(row, "last", "2028-05-02"), { first: "2028-04-30", last: "2028-05-02", same: false });
  assert.deepEqual(setSameDays(row, false), { same: false, first: "", last: "" });
});
