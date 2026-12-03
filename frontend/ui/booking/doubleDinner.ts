// ui/booking/doubleDinner.ts — AA-1369: the double-dinner warnings of an agency booking's lines as quoted (staff-only
// `line_warnings` of GET /booking/b2b-desk/bookings/{code}/confirmation), as rows for the case's notice.

export interface LineWarning {
  code: "double_dinner";
  date: string;
  meal_plan: string;
}

/** The warnings as (line ref, warning) pairs, lines in their order, each line's warnings by date; an unknown code is
 *  left out (a later warning kind is shown only once the page knows its words). */
export function warningRows(found: Record<string, LineWarning[]> | null | undefined): [string, LineWarning][] {
  return Object.entries(found ?? {}).flatMap(([ref, list]) =>
    [...list]
      .filter((w) => w.code === "double_dinner")
      .sort((a, b) => a.date.localeCompare(b.date))
      .map((w) => [ref, w] as [string, LineWarning]),
  );
}
