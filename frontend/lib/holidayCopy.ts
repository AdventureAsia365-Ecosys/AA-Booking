// lib/holidayCopy.ts — AA-1320: the rules of "Copy last year" on Pricing > Holiday events. The events in use last year
// become proposals for the target year, one per event; a second person approves each (backend seasons_admin.py).
// Many holidays move every year and the data does not say which, so a date is never guessed: a row starts with last
// year's days only when the same country and code had the same days in the two years before; otherwise it starts empty.
// Days are "YYYY-MM-DD" text and are moved by their parts, never through a local Date (time zones). Import-free.

export interface CopyEvent {
  id: string;
  country_iso2: string;
  code: string;
  name: string;
  year: number;
  date_from: string;
  /** The last day, included. */
  date_to: string;
  state: string;
}

export interface CopyDays {
  first: string;
  last: string;
}

/** One event of last year, and what the page starts its row with. */
export interface CopyRow extends CopyDays {
  /** The target year too, so that what was typed for one year never shows for another. */
  key: string;
  country: string;
  code: string;
  /** Last year's name and days. */
  was: CopyDays & { name: string };
  /** Last year's days in the target year; "" for an end that does not exist there (29 February). */
  sameDays: CopyDays;
  /** The event has a live row in the target year already: nothing to propose. */
  taken: boolean;
  included: boolean;
  name: string;
  same: boolean;
}

export type CopyEdit = Partial<Pick<CopyRow, "included" | "name" | "first" | "last" | "same">>;

/** The states that hold the one live row of a country, code and year (bk-055 holiday_events_live_uq). */
const LIVE = ["pending", "approved", "ending"];

/** The day `by` years later, or "" when that year does not have it (29 February). */
export function moveDay(day: string, by: number): string {
  const [y, m, d] = day.split("-").map(Number);
  const year = y + by;
  if (d > new Date(Date.UTC(year, m, 0)).getUTCDate()) return "";
  return `${String(year).padStart(4, "0")}${day.slice(4)}`;
}

function moveDays(e: CopyEvent, by: number): CopyDays {
  return { first: moveDay(e.date_from, by), last: moveDay(e.date_to, by) };
}

/** The name with the years moved on: "Tet 2027" copied to 2028 is "Tet 2028". Only whole words, only these two years
 *  ("New Year 2026/2027" copied from 2026 is "New Year 2027/2028"). */
export function nameForYear(name: string, target: number): string {
  return name.replace(/(?<![\p{L}\p{N}_])\d{4}(?![\p{L}\p{N}_])/gu, (word) =>
    Number(word) === target - 1 || Number(word) === target ? String(Number(word) + 1) : word);
}

/** The rows of a target year: the events in use (approved) the year before, of one country or of all (""). */
export function copyRows(events: CopyEvent[], target: number, country: string): CopyRow[] {
  const find = (e: CopyEvent, year: number, states: string[]) =>
    events.find((o) => o.year === year && o.country_iso2 === e.country_iso2 && o.code === e.code && states.includes(o.state));
  return events
    .filter((e) => e.year === target - 1 && e.state === "approved" && (!country || e.country_iso2 === country))
    .sort((a, b) => a.date_from.localeCompare(b.date_from) || a.country_iso2.localeCompare(b.country_iso2) || a.code.localeCompare(b.code))
    .map((e) => {
      const before = find(e, target - 2, ["approved"]);
      const fixed = before ? moveDays(before, 1) : null;
      const same = !!fixed && fixed.first === e.date_from && fixed.last === e.date_to;
      const sameDays = moveDays(e, 1);
      return {
        key: `${target}-${e.country_iso2}-${e.code}`,
        country: e.country_iso2,
        code: e.code,
        was: { name: e.name, first: e.date_from, last: e.date_to },
        sameDays,
        taken: !!find(e, target, LIVE),
        included: true,
        name: nameForYear(e.name, target),
        same,
        ...(same ? sameDays : { first: "", last: "" }),
      };
    });
}

/** Tick or untick "Same days as last year": unticked, the days are unknown again. */
export function setSameDays(row: CopyRow, same: boolean): CopyEdit {
  return { same, ...(same ? row.sameDays : { first: "", last: "" }) };
}

/** A typed day. "Same days" stays ticked only while each end that exists this year is still last year's. */
export function setDay(row: CopyRow, end: keyof CopyDays, day: string): CopyEdit {
  const next = { first: row.first, last: row.last, [end]: day };
  const kept = (e: keyof CopyDays) => !row.sameDays[e] || next[e] === row.sameDays[e];
  return { ...next, same: row.same && kept("first") && kept("last") };
}

export type CopyProblem = { field: "name" | "first" | "last"; kind: "nameMissing" | "dayMissing" | "wrongYear" | "wrongOrder" };

/** Why a row cannot be sent, or null. The API files an event under the year of its first day, so that day must be in
 *  the target year; the last day may run into the next one. */
export function rowProblem(row: CopyRow, target: number): CopyProblem | null {
  if (!row.name.trim()) return { field: "name", kind: "nameMissing" };
  if (!row.first) return { field: "first", kind: "dayMissing" };
  if (Number(row.first.slice(0, 4)) !== target) return { field: "first", kind: "wrongYear" };
  if (!row.last) return { field: "last", kind: "dayMissing" };
  return row.last < row.first ? { field: "last", kind: "wrongOrder" } : null;
}

/** True for an end that is empty because last year's day, 29 February, does not exist in the target year. */
export function leapDayMissing(row: CopyRow, end: keyof CopyDays): boolean {
  return row.same && !row.sameDays[end] && !row[end];
}
