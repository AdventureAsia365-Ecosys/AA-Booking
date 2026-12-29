// lib/seasonTimeline.ts — AA-1320: the year timeline on Pricing > Seasons. Where a range sits on the bar of a year, which
// calendars go under which country, and which calendars the list keeps in view. The seasons themselves come from the API
// (backend app/pricing/season_timeline.py); nothing here decides a season. Days are "YYYY-MM-DD" text, last day
// included, counted in UTC, so a time zone never moves them. Import-free.

export interface DaySpan {
  from: string;
  /** The last day, included. */
  to: string;
}

export interface SeasonSpan extends DaySpan {
  season: string;
}

export interface FestiveSpan extends DaySpan {
  country: string;
  code: string;
  name: string;
}

/** What the timeline needs of a calendar of the API answer. */
export interface TimelineRow {
  name: string;
  owner_kind: string;
  country_iso2: string | null;
  country_name: string | null;
  segments: SeasonSpan[];
  festive: FestiveSpan[];
}

/** The midnight (UTC) `by` days after `day`. */
function at(day: string, by = 0): number {
  const [y, m, d] = day.split("-").map(Number);
  return Date.UTC(y, m - 1, d + by);
}

/** How far into `year` a midnight is, in percent of that year (365 or 366 days). */
function percent(year: number, time: number): number {
  const start = Date.UTC(year, 0, 1);
  const share = (time - start) / (Date.UTC(year + 1, 0, 1) - start);
  return Math.min(1, Math.max(0, share)) * 100;
}

/** Where a range sits on the bar of `year`: 1 Jan starts at 0, 31 Dec ends at 100, a day outside the year is cut. */
export function barOf(year: number, span: DaySpan): { left: number; width: number } {
  const left = percent(year, at(span.from));
  return { left, width: percent(year, at(span.to, 1)) - left };
}

/** The first day of each month on the bar of `year`. */
export function monthStarts(year: number): { month: number; left: number }[] {
  return Array.from({ length: 12 }, (_, i) => ({ month: i + 1, left: percent(year, Date.UTC(year, i, 1)) }));
}

/** Stop-sale ranges may touch or overlap: joined, so that no day is drawn or read twice. */
export function joinSpans(spans: DaySpan[]): DaySpan[] {
  const out: DaySpan[] = [];
  for (const s of [...spans].sort((a, b) => a.from.localeCompare(b.from))) {
    const last = out.at(-1);
    if (last && at(s.from) <= at(last.to, 1)) last.to = s.to > last.to ? s.to : last.to;
    else out.push({ from: s.from, to: s.to });
  }
  return out;
}

/** What a calendar says about its year: every range that is not low, with the holiday events behind a festive one, and
 *  whether the rest of the year is low ("some"), all of it is ("all") or none of it ("none"). */
export function yearOf(row: Pick<TimelineRow, "segments" | "festive">): {
  ranges: (SeasonSpan & { events: string[] })[];
  low: "all" | "some" | "none";
} {
  const ranges = row.segments
    .filter((s) => s.season !== "low")
    .map((s) => ({
      ...s,
      events: s.season === "festive"
        ? [...new Set(row.festive.filter((f) => f.from <= s.to && s.from <= f.to).map((f) => f.name))]
        : [],
    }));
  if (!ranges.length) return { ranges, low: "all" };
  return { ranges, low: ranges.length < row.segments.length ? "some" : "none" };
}

export interface TimelineGroup<T> {
  kind: "country" | "contract" | "unknown";
  /** The country's name; its code when the catalog gives no name; "" for the other two kinds. */
  country: string;
  rows: T[];
}

/** The calendars by country (by name: a country outside `booking.countries` has a name and no code, and still belongs
 *  under it), then the supplier contracts, then the places whose country is not known. */
export function groupRows<T extends TimelineRow>(rows: T[]): TimelineGroup<T>[] {
  const countries = new Map<string, T[]>();
  const contracts: T[] = [];
  const unknown: T[] = [];
  for (const row of [...rows].sort((a, b) => a.name.localeCompare(b.name))) {
    const country = row.country_name || row.country_iso2;
    if (row.owner_kind === "supplier_contract") contracts.push(row);
    else if (!country) unknown.push(row);
    else countries.set(country, [...(countries.get(country) ?? []), row]);
  }
  const groups: TimelineGroup<T>[] = [...countries.keys()]
    .sort((a, b) => a.localeCompare(b))
    .map((country) => ({ kind: "country", country, rows: countries.get(country)! }));
  groups.push({ kind: "contract", country: "", rows: contracts }, { kind: "unknown", country: "", rows: unknown });
  return groups.filter((g) => g.rows.length);
}

/** What the list needs of a calendar. `ranges` counts the approved ones only. */
export interface ListedCalendar {
  ranges: number;
  waiting: number;
  default_season: string;
  pending_default_season: string | null;
  plans: number;
}

/** The list in two parts: the calendars that say something or wait for a person, and the empty ones, most tours first. */
export function splitCalendars<T extends ListedCalendar>(items: T[]): { used: T[]; empty: T[] } {
  const says = (c: T) => c.ranges > 0 || c.waiting > 0 || !!c.pending_default_season || c.default_season !== "low";
  return {
    used: items.filter(says),
    empty: items.filter((c) => !says(c)).sort((a, b) => b.plans - a.plans),
  };
}
