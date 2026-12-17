// ui/booking/tripPlans.test.mjs — AA-996 audit slice 2: trip plan list text and the price matrix editor rules.
// Run: node --test ui/booking/tripPlans.test.mjs (`npm run test:unit` runs every ui/booking/*.test.mjs).
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  PLAN_SEGMENTS, daysNights, draftsFrom, draftsToBody, marginLabel, newDraft, paxBandLabel, planSegment, planSubtitle, segmentCount,
  segmentQuery,
} from "./tripPlans.ts";

test("daysNights formats the Figma 'N Days / N-1 Nights' duration", () => {
  assert.equal(daysNights(7), "7 days / 6 nights");
  assert.equal(daysNights(2), "2 days / 1 night");
  assert.equal(daysNights(1), "1 day");
  assert.equal(daysNights(0), null);
  assert.equal(daysNights(null), null);
  assert.equal(daysNights(undefined), null);
});

test("planSubtitle prefers places, then the SKU, then a short CIS id", () => {
  assert.equal(planSubtitle({ destinations: ["Hanoi", " ", "Ha Giang"], sku: "VN-5D", source_id: "x" }), "Hanoi · Ha Giang");
  assert.equal(planSubtitle({ destinations: [], sku: "VN-5D", source_id: "x" }), "VN-5D");
  assert.equal(planSubtitle({ sku: null, source_id: "aa996032-0000-4000" }), "CIS aa996032");
});

test("paxBandLabel and marginLabel", () => {
  assert.equal(paxBandLabel(2, 2), "2 pax");
  assert.equal(paxBandLabel(3, 4), "3–4 pax");
  assert.equal(paxBandLabel(11, null), "11+ pax");
  assert.equal(marginLabel("0.2850"), "28.5 %");
  assert.equal(marginLabel("0.3319"), "33.2 %");
  assert.equal(marginLabel(null), null);
  assert.equal(marginLabel("x"), null);
});

const row = (over = {}) => ({ ...newDraft(undefined, "2026-10-28"), amount: "1450", ...over });

test("a fresh row is next year's 2-pax b2b USD row; the next row copies band and channel", () => {
  const first = newDraft(undefined, "2026-10-28");
  assert.equal(first.valid_from, "2027-01-01");
  assert.equal(first.valid_to, "2027-12-31");
  assert.equal(first.pax_min, "2");
  assert.equal(first.channel, "b2b"); // the B2C channels are retired (root ADR 0019)
  assert.equal(first.computed, false);
  const next = newDraft({ ...first, channel: "fixed_departure", amount: "9", season: "Low", computed: true });
  assert.equal(next.channel, "fixed_departure");
  assert.equal(next.computed, false);
  assert.equal(next.amount, "");
  assert.equal(next.season, "");
  assert.notEqual(next.key, first.key);
});

test("the next row starts the next season, so it never overlaps the last one", () => {
  const first = row({ valid_from: "2027-01-01", valid_to: "2027-04-30" });
  const next = { ...newDraft(first), amount: "1500" };
  assert.equal(next.valid_from, "2027-05-01");
  assert.equal(next.valid_to, "2027-08-28"); // same 120-day window
  assert.equal(next.pax_min, "2");
  assert.deepEqual(draftsToBody([first, next]).errors, []);
  const third = { ...newDraft(next), amount: "1500" };
  assert.deepEqual(draftsToBody([first, next, third]).errors, []);
  // Dates not usable yet: the next pax band on the same (blank) dates instead.
  const band = newDraft(row({ valid_from: "", pax_min: "2", pax_max: "4" }));
  assert.equal(band.pax_min, "5");
  assert.equal(band.pax_max, "");
});

test("draftsToBody builds the PUT rows", () => {
  const { items, errors } = draftsToBody([
    row({ season: " Low ", pax_max: "" }),
    row({ channel: "fixed_departure", amount: "", net_amount: "670", net_currency: "VND", computed: true }),
  ]);
  assert.deepEqual(errors, []);
  assert.equal(items[0].season, "Low");
  assert.equal(items[0].pax_max, null);
  assert.equal(items[0].amount, "1450");
  assert.equal(items[0].net_currency, null);
  assert.equal(items[1].amount, null);
  assert.equal(items[1].net_amount, "670");
  assert.equal(items[1].net_currency, "VND");
  assert.equal(items[0].computed, false);
  assert.equal(items[1].computed, true); // a cost sheet row with its net cost stays one
  assert.equal(draftsToBody([row({ computed: true })]).items[0].computed, false); // without a net cost it cannot
});

test("draftsToBody refuses what the API refuses", () => {
  const fields = (drafts) => draftsToBody(drafts).errors.map((e) => `${e.row}:${e.field}`);
  assert.deepEqual(fields([row({ valid_to: "2026-12-31" })]), ["0:valid_to"]);
  assert.deepEqual(fields([row({ pax_min: "0" })]), ["0:pax_min"]);
  assert.deepEqual(fields([row({ pax_min: "4", pax_max: "3" })]), ["0:pax_max"]);
  assert.deepEqual(fields([row({ amount: "" })]), ["0:amount"]);
  assert.deepEqual(fields([row({ amount: "0" })]), ["0:amount"]);
  assert.deepEqual(fields([row({ amount: "12.345" })]), ["0:amount"]);
  assert.deepEqual(fields([row({ amount: "", net_amount: "0" })]), ["0:net_amount"]); // prices to 0
  assert.deepEqual(fields([row({ amount: "500", net_amount: "0" })]), []); // a price over a zero cost is fine
  assert.deepEqual(fields([row({ valid_from: "" })]), ["0:valid_from"]);
  assert.deepEqual(fields([row(), row({ pax_min: "1", pax_max: "2" })]), ["1:row"]);
  assert.deepEqual(fields([row(), row({ pax_min: "3", pax_max: "" })]), []);
  assert.deepEqual(fields([row(), row({ currency: "EUR" })]), []);
  assert.deepEqual(fields([row(), row({ valid_from: "2028-01-01", valid_to: "2028-12-31" })]), []);
});

test("draftsFrom blanks a computed price (computed again on save) and keeps an override", () => {
  const base = { position: 1, channel: "b2c_tailor_made", season: null, peak: false, valid_from: "2027-01-01", valid_to: "2027-04-30", pax_min: 2, pax_max: null, currency: "USD" };
  const [hand, priced, override] = draftsFrom([
    { ...base, amount: "1450.00", net_amount: null, net_currency: null, priced: false },
    { ...base, position: 2, amount: "1000.00", net_amount: "670.00", net_currency: "USD", priced: true, overridden: false },
    { ...base, position: 3, amount: "950.00", net_amount: "670.00", net_currency: "USD", priced: true, overridden: true },
  ]);
  assert.equal(override.amount, "950.00");
  assert.equal(hand.amount, "1450.00");
  assert.equal(hand.pax_max, "");
  assert.equal(hand.season, "");
  assert.equal(priced.amount, "");
  assert.equal(priced.net_amount, "670.00");
  const [sheet] = draftsFrom([{ ...base, amount: "185.00", net_amount: "150.00", net_currency: "USD", priced: true, computed: true }]);
  assert.equal(sheet.computed, true);
  assert.equal(hand.computed, false);
});

test("AA-1075: child / infant / single values ride through the editor unchanged", () => {
  const api = {
    position: 1, channel: "b2b", season: null, peak: false, valid_from: "2027-01-01", valid_to: "2027-12-31",
    pax_min: 2, pax_max: 2, currency: "USD", amount: "500.00", net_amount: "400.00", net_currency: "USD",
    priced: true, computed: true, child_amount: "375.00", infant_amount: null, single_supplement_amount: "90.00",
    child_net_amount: "300.00",
  };
  const [draft] = draftsFrom([api]);
  assert.deepEqual(draft.pax_prices, { child_amount: "375.00", single_supplement_amount: "90.00", child_net_amount: "300.00" });
  const [body] = draftsToBody([draft]).items;
  assert.equal(body.child_amount, "375.00");
  assert.equal(body.child_net_amount, "300.00");
  // A hand row without a net cost keeps the sell amounts only (the API keeps nets on priced rows only).
  const [hand] = draftsToBody([{ ...draft, net_amount: "", amount: "520", computed: false }]).items;
  assert.equal(hand.child_amount, "375.00");
  assert.equal(hand.child_net_amount, undefined);
  // A row without any keeps the old shape.
  assert.equal("pax_prices" in draftsFrom([{ ...api, child_amount: null, single_supplement_amount: null, child_net_amount: null }])[0], false);
});

// AA-1327: the list's sell-ready segments.
test("the trip plan list opens on Sellable, never on Not for sale", () => {
  const url = (q) => (key) => new URLSearchParams(q).get(key) ?? "";
  assert.equal(planSegment(url(""), true), "sellable");
  assert.equal(planSegment(url("country=Laos"), true), "sellable");
  assert.equal(planSegment(url("seg=needs_prices"), true), "needs_prices");
  assert.equal(planSegment(url("seg=needs_prices"), false), "sellable"); // no pricing.read: no price segment
  assert.equal(planSegment(url("show=orphaned"), false), "left");
  assert.equal(planSegment(url("sellable=no"), true), "not_for_sale");
  assert.equal(planSegment(url("seg=bogus"), true), "sellable");
});

test("segment queries and counts", () => {
  assert.deepEqual(segmentQuery("sellable"), { sellable: true });
  assert.deepEqual(segmentQuery("not_for_sale"), { sellable: false });
  assert.deepEqual(segmentQuery("ready"), { stage: "ready_to_sell" });
  assert.deepEqual(segmentQuery("needs_prices"), { stage: "needs_prices" });
  assert.deepEqual(segmentQuery("all"), {});
  const f = { total: 844, sellable: 4, orphaned: 49, stages: { ready_to_sell: 12, needs_prices: 700 } };
  assert.deepEqual(PLAN_SEGMENTS.map((s) => segmentCount(s, f)), [4, 12, 700, 840, 49, 844]);
  assert.equal(segmentCount("ready", { ...f, stages: undefined }), null);
  assert.equal(segmentCount("all", undefined), null);
});

// S314: a price version of the 2026-11-01 tariff year refused its own default row (1 Jan to 31 Dec of the next year).
const TARIFF_YEAR = { from: "2026-11-01", to: "2027-10-31" };

test("a new row of a price version starts inside the version's travel dates", () => {
  const first = { ...newDraft(undefined, "2026-12-17", TARIFF_YEAR), amount: "10" };
  assert.deepEqual([first.valid_from, first.valid_to], ["2026-11-01", "2027-10-31"]);
  // The window is used up: the next pax band on the same dates.
  const band = { ...newDraft(first, "2026-12-17", TARIFF_YEAR), amount: "9" };
  assert.deepEqual([band.valid_from, band.valid_to, band.pax_min, band.pax_max], ["2026-11-01", "2027-10-31", "3", ""]);
  assert.deepEqual(draftsToBody([first, band], TARIFF_YEAR).errors, []);
  // A season in the middle: the next one ends with the window at the latest.
  const season = { ...first, valid_to: "2027-06-30" };
  const next = { ...newDraft(season, "2026-12-17", TARIFF_YEAR), amount: "8" };
  assert.deepEqual([next.valid_from, next.valid_to], ["2027-07-01", "2027-10-31"]);
  assert.deepEqual(draftsToBody([season, next], TARIFF_YEAR).errors, []);
  // A half-typed window is no window.
  assert.equal(newDraft(undefined, "2026-12-17", { from: "", to: "2027-10-31" }).valid_from, "2027-01-01");
});

test("a row date outside the version's travel dates is an error of its field", () => {
  const errors = (over) => draftsToBody([row(over)], TARIFF_YEAR).errors.map((e) => e.field);
  assert.deepEqual(errors({ valid_from: "2027-01-01", valid_to: "2027-12-31" }), ["valid_to"]);
  assert.deepEqual(errors({ valid_from: "2026-10-31", valid_to: "2027-10-31" }), ["valid_from"]);
  assert.deepEqual(errors({ valid_from: "2026-11-01", valid_to: "2027-10-31" }), []);
  // Without a version's window only the row's own order counts.
  assert.deepEqual(draftsToBody([row({ valid_from: "2027-01-01", valid_to: "2027-12-31" })]).errors, []);
});
