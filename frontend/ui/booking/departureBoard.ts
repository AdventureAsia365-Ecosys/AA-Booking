// ui/booking/departureBoard.ts
// AA-1073 rest (bk-048) — pure helpers of the departure board page: the weeks of a month calendar (Monday first), month
// moves and ranges, the label of a price adjustment and the occupancy of a departure for a bar.
//
// Import-free on purpose: departureBoard.test.mjs loads this file with Node's type stripping (`npm run test:unit`).

/** "-10 %" / "+25 EUR per traveller" of an adjustment (pct is a fraction). */
export function adjustmentLabel(a: { adjust_pct: string | null; amount: string | null; currency: string | null }): string {
  if (a.adjust_pct !== null) {
    const pct = Math.round(Number(a.adjust_pct) * 10000) / 100;
    return `${pct > 0 ? "+" : ""}${pct} %`;
  }
  const amount = Number(a.amount ?? 0);
  return `${amount > 0 ? "+" : ""}${amount} ${a.currency ?? ""} per traveller`.trim();
}

/** Occupancy as a whole number 0..100 for a bar (null without capacity). */
export function occupancy(d: { occupancy_pct: string | null }): number | null {
  if (d.occupancy_pct === null) return null;
  const n = Number(d.occupancy_pct);
  return Number.isFinite(n) ? Math.max(0, Math.min(100, n)) : null;
}

/** The weeks of a month calendar (Monday first): each week 7 ISO days or null outside the month. */
export function monthWeeks(month: string): (string | null)[][] {
  const [y, m] = month.split("-").map((x) => Number.parseInt(x, 10));
  const first = new Date(Date.UTC(y, m - 1, 1));
  const days = new Date(Date.UTC(y, m, 0)).getUTCDate();
  const lead = (first.getUTCDay() + 6) % 7; // Monday = 0
  const cells: (string | null)[] = Array.from({ length: lead }, () => null);
  for (let d = 1; d <= days; d++) cells.push(`${month}-${String(d).padStart(2, "0")}`);
  while (cells.length % 7) cells.push(null);
  const weeks: (string | null)[][] = [];
  for (let i = 0; i < cells.length; i += 7) weeks.push(cells.slice(i, i + 7));
  return weeks;
}

/** "YYYY-MM" moved by `delta` months. */
export function shiftMonth(month: string, delta: number): string {
  const [y, m] = month.split("-").map((x) => Number.parseInt(x, 10));
  const d = new Date(Date.UTC(y, m - 1 + delta, 1));
  return `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, "0")}`;
}

/** First and last ISO day of a "YYYY-MM" month. */
export function monthRange(month: string): { from: string; to: string } {
  const [y, m] = month.split("-").map((x) => Number.parseInt(x, 10));
  const last = new Date(Date.UTC(y, m, 0)).getUTCDate();
  return { from: `${month}-01`, to: `${month}-${String(last).padStart(2, "0")}` };
}

/** Every ISO day of a "YYYY-MM" month, in order (the timeline's day columns, AA-1323). */
export function monthDays(month: string): string[] {
  const { to } = monthRange(month);
  const last = Number.parseInt(to.slice(8), 10);
  return Array.from({ length: last }, (_, i) => `${month}-${String(i + 1).padStart(2, "0")}`);
}

/** One timeline row (AA-1323): a trip plan and its departures of the month by start day. */
export interface TimelineRow<D> {
  source_id: string;
  title: string | null;
  country: string | null;
  byDay: Record<string, D[]>;
  count: number;
}

/** The departures grouped into one row per trip plan, rows by title (then source id), departures by start day. */
export function timelineRows<D extends { source_id: string; tour_title: string | null; country: string | null; start_date: string }>(
  items: readonly D[],
): TimelineRow<D>[] {
  const rows = new Map<string, TimelineRow<D>>();
  for (const d of items) {
    let row = rows.get(d.source_id);
    if (!row) {
      row = { source_id: d.source_id, title: d.tour_title, country: d.country, byDay: {}, count: 0 };
      rows.set(d.source_id, row);
    }
    (row.byDay[d.start_date] ??= []).push(d);
    row.count += 1;
  }
  return [...rows.values()].sort(
    (a, b) => (a.title ?? "￿").localeCompare(b.title ?? "￿") || a.source_id.localeCompare(b.source_id),
  );
}

/** The next cell a grid arrow key moves to (AA-1323 timeline): `cells` are the [row, column] of each focusable
 *  departure in reading order; Left / Right step within the row, Up / Down go to the nearest column of the row above
 *  or below that has one, Home / End to the row's first or last. Null when there is nowhere to go. */
export function gridMove(cells: readonly [number, number][], from: number, key: string): number | null {
  const cell = cells[from];
  if (!cell) return null;
  if (key === "ArrowDown" || key === "ArrowUp") return columnMove(cells, cell, key === "ArrowDown" ? 1 : -1);
  return rowMove(cells, cell[0], from, key);
}

/** The indexes of the cells of one row, in reading order. */
function rowIndexes(cells: readonly [number, number][], row: number): number[] {
  return cells.flatMap((cell, i) => (cell[0] === row ? [i] : []));
}

/** Left / Right / Home / End within the row. */
function rowMove(cells: readonly [number, number][], row: number, from: number, key: string): number | null {
  const same = rowIndexes(cells, row);
  const at = same.indexOf(from);
  const target = { ArrowRight: same[at + 1], ArrowLeft: same[at - 1], Home: same[0], End: same[same.length - 1] }[key];
  return target === undefined || target === from ? null : target;
}

/** Up / Down: the nearest column of the next row (that has a cell) above or below. */
function columnMove(cells: readonly [number, number][], [row, col]: readonly [number, number], step: 1 | -1): number | null {
  const rows = [...new Set(cells.map((cell) => cell[0]))].sort((a, b) => a - b);
  const next = rows[rows.indexOf(row) + step];
  if (next === undefined) return null;
  const distance = (i: number) => Math.abs(cells[i][1] - col);
  return rowIndexes(cells, next).sort((a, b) => distance(a) - distance(b) || cells[a][1] - cells[b][1])[0];
}
