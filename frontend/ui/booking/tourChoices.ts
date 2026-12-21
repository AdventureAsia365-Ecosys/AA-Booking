// ui/booking/tourChoices.ts — AA-1455: the pure rules of the tour page's DMCs and Hotels panels (no React), so a node
// test pins them (tourChoices.test.mjs).
//
// - nightRows: one row per night of the tour (night N = the night after day N, 1 .. duration_days - 1) with the DMC
//   hotel the tour's components name on that night and the AA hotel assigned to it; an assigned night outside that range
//   (or one the API flags as off the itinerary) is added and flagged, so staff see it before the tour sync drops it.
// - dmcShown: whether agencies see a DMC under the tour's choice (one = the chosen DMC only, all = every DMC).
// - operatorBlock: the N3 reason of the operating DMC (trip_plans.supplier_id): null while it is active or unset.
// - hotelReasonText / offItineraryText: the English text of the API's reason codes (app/catalog/tour_hotels.py).

export type NightComponent = { kind: string; day_no: number; label: string; active: boolean };
export type AssignedNight = { night_no: number; off_itinerary: string | null };

export type NightRow<N extends AssignedNight> = {
  night: number;
  /** The DMC hotel the tour's components name on this night ("" = none). */
  dmcHotel: string;
  assigned: N | null;
  /** Why this night is not (or soon not) in the itinerary; null = it is. */
  offItinerary: string | null;
};

export const ROOM_KIND = "hotel_room";
const PAST_LAST_DAY = "night_after_the_last_day";

export function nightRows<N extends AssignedNight>(
  durationDays: number | null | undefined,
  components: readonly NightComponent[],
  assigned: readonly N[],
): NightRow<N>[] {
  const last = durationDays && durationDays > 1 ? durationDays - 1 : 0;
  const byNight = new Map(assigned.map((a) => [a.night_no, a]));
  const nights = new Set<number>(Array.from({ length: last }, (_, i) => i + 1));
  for (const a of assigned) nights.add(a.night_no);
  return [...nights]
    .sort((a, b) => a - b)
    .map((night) => {
      const a = byNight.get(night) ?? null;
      const dmcHotel = components
        .filter((c) => c.kind === ROOM_KIND && c.day_no === night)
        .map((c) => c.label)
        .join(", ");
      const offItinerary = a?.off_itinerary ?? (a && durationDays && night > last ? PAST_LAST_DAY : null);
      return { night, dmcHotel, assigned: a, offItinerary };
    });
}

export type DmcDisplayMode = "one" | "all";

export function dmcShown(dmc: { chosen: boolean }, display: DmcDisplayMode): boolean {
  return display === "all" || dmc.chosen;
}

export function operatorBlock(supplier: { status: string | null } | null | undefined): string | null {
  if (!supplier) return null;
  return supplier.status === "active" ? null : supplier.status || "missing";
}

const HOTEL_REASONS: Record<string, string> = {
  night_not_in_itinerary: "This night is not in the tour's itinerary.",
  hotel_part_not_separate: "The DMC price does not list this night's hotel separately, so it cannot be swapped.",
  night_destination_unknown: "The itinerary names no overnight destination for this night.",
  hotel_not_at_night_destination: "The hotel is not at this night's destination.",
  hotel_class_unknown: "The star rating of this hotel or of the DMC hotel is not set.",
  hotel_class_mismatch: "The hotel's star rating differs from the DMC hotel's.",
  same_hotel: "This is the DMC's own hotel for the night.",
  inactive: "The hotel or its room type is not active.",
};

export function hotelReasonText(code: string | null | undefined): string {
  if (!code) return "";
  return HOTEL_REASONS[code] ?? code.replace(/_/g, " ");
}

const OFF_ITINERARY: Record<string, string> = {
  night_after_the_last_day: "Left the itinerary: the tour now ends before this night.",
  night_destination_changed: "Left the itinerary: the tour now sleeps at another destination this night.",
};

export function offItineraryText(code: string | null | undefined): string {
  if (!code) return "";
  return OFF_ITINERARY[code] ?? "Left the itinerary.";
}
