// ui/booking/tourChoices.test.mjs — AA-1455: the tour page's DMCs and Hotels panels (rows per night, the nights that
// left the itinerary, which DMC agencies see, the N3 operating DMC reason).
// Run: node --test ui/booking/tourChoices.test.mjs (`npm run test:unit` runs every ui/booking/*.test.mjs).
import assert from "node:assert/strict";
import { test } from "node:test";
import { dmcShown, hotelReasonText, nightRows, offItineraryText, operatorBlock } from "./tourChoices.ts";

const room = (day, label) => ({ kind: "hotel_room", day_no: day, label, active: true });
const service = (day, label) => ({ kind: "transfer", day_no: day, label, active: true });
const aa = (n, off = null) => ({ night_no: n, off_itinerary: off });

test("one row per night of the tour, with the DMC hotel of that night and the AA hotel assigned to it", () => {
  const rows = nightRows(4, [room(1, "Invented Lake Lodge"), service(1, "Invented transfer"), room(3, "Invented Hill Inn")], [aa(3)]);
  assert.deepEqual(rows.map((r) => [r.night, r.dmcHotel, r.assigned?.night_no ?? null, r.offItinerary]), [
    [1, "Invented Lake Lodge", null, null],
    [2, "", null, null],
    [3, "Invented Hill Inn", 3, null],
  ]);
});

test("an assigned night past the last day is listed and flagged even before the API flags it", () => {
  const rows = nightRows(2, [], [aa(1), aa(3)]);
  assert.deepEqual(rows.map((r) => [r.night, r.offItinerary]), [[1, null], [3, "night_after_the_last_day"]]);
});

test("the API's off-itinerary reason wins (the night now sleeps elsewhere)", () => {
  const [row] = nightRows(3, [], [aa(1, "night_destination_changed")]).filter((r) => r.assigned);
  assert.equal(row.offItinerary, "night_destination_changed");
  assert.match(offItineraryText(row.offItinerary), /another destination/);
});

test("a one-day tour or an unknown length has no nights of its own", () => {
  assert.deepEqual(nightRows(1, [], []), []);
  assert.deepEqual(nightRows(null, [], [aa(2)]).map((r) => [r.night, r.offItinerary]), [[2, null]]);
});

test("mode one shows only the chosen DMC; mode all shows every DMC", () => {
  assert.equal(dmcShown({ chosen: true }, "one"), true);
  assert.equal(dmcShown({ chosen: false }, "one"), false);
  assert.equal(dmcShown({ chosen: false }, "all"), true);
});

test("N3: an operating DMC that is not active blocks selling; none set or active does not", () => {
  assert.equal(operatorBlock(null), null);
  assert.equal(operatorBlock({ status: "active" }), null);
  assert.equal(operatorBlock({ status: "pending" }), "pending");
  assert.equal(operatorBlock({ status: "inactive" }), "inactive");
});

test("every hotel refusal code of the API has a sentence; an unknown one stays readable", () => {
  for (const code of ["night_not_in_itinerary", "hotel_part_not_separate", "night_destination_unknown", "hotel_not_at_night_destination",
    "hotel_class_unknown", "hotel_class_mismatch", "same_hotel", "inactive"]) {
    assert.ok(hotelReasonText(code).endsWith("."), code);
  }
  assert.equal(hotelReasonText("brand_new_reason"), "brand new reason");
  assert.equal(hotelReasonText(null), "");
});
