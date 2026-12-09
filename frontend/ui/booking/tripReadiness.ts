// ui/booking/tripReadiness.ts
// AA-1323 — pure helpers of the /trip-checks readiness board (GET /booking/trip-checks/readiness): which view the URL
// opens, and how far a trip is from departure.
//
// Import-free on purpose: tripReadiness.test.mjs loads this file with Node's type stripping (`npm run test:unit`).

/** The list filters of the "All checks" view. A link that carries one (the Today page's overdue tiles open
 *  `/trip-checks?due=overdue&owner=me`) opens that view, so every old link keeps landing on the check list. */
export const CHECK_LIST_KEYS = ["status", "due", "owner", "check"] as const;

export type TripChecksView = "trips" | "checks";

/** The view the URL asks for: `view=checks|trips` wins; otherwise a check-list filter opens "checks", else "trips". */
export function tripChecksView(get: (key: string) => string): TripChecksView {
  const view = get("view");
  if (view === "checks" || view === "trips") return view;
  return CHECK_LIST_KEYS.some((key) => get(key) !== "") ? "checks" : "trips";
}

/** Whole calendar days from `today` to `day` (both "YYYY-MM-DD"); null without a day. */
export function daysUntil(day: string | null | undefined, today: string): number | null {
  if (!day) return null;
  const a = Date.parse(`${today}T00:00:00Z`);
  const b = Date.parse(`${day}T00:00:00Z`);
  if (!Number.isFinite(a) || !Number.isFinite(b)) return null;
  return Math.round((b - a) / 86_400_000);
}
