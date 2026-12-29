// lib/policyValueEdit.ts — AA-1320: the pure list, map and band helpers of the typed editors in the Change drawer of
// Pricing > Policy (app/(staff)/pricing/policy/_parts/PolicyValueField.tsx). Type-only imports, so
// lib/policyValueEdit.test.mjs runs them under node.
//
// The drawer keeps one text per value, in the encoding of valueToText / textToValue (lib/api/policyParams.ts). An editor
// reads its rows out of that text and writes them back. A part that is not complete yet is written behind PENDING, which
// textToValue refuses for every type: an unfinished row blocks the send, it is never dropped from the value.

import type { ParamType } from "./api/policyParams";

/** Marks a part that is typed but not usable yet; no complete value holds this character. */
export const PENDING = "?";

const parts = (text: string): string[] => text.split(",").map((p) => p.trim()).filter(Boolean);

/** A decimal comma reads as a point (AA-1096 l23); nothing else of the typed text changes. */
export function decimalPoint(text: string): string {
  return text.replace(/,/g, ".");
}

// ── A list with an "add one" control (month_days, integers, domains) ─────────────────────────────────────────────

/** The items of the list, and what the add control holds but was not added. */
export function readList(text: string): { items: string[]; draft: string } {
  const at = text.indexOf(PENDING);
  return at < 0 ? { items: parts(text), draft: "" } : { items: parts(text.slice(0, at)), draft: text.slice(at + 1) };
}

export function writeList(items: string[], draft = ""): string {
  return [...items, ...(draft.trim() ? [`${PENDING}${draft}`] : [])].join(", ");
}

// The shape the API accepts (backend app/pricing/policy_shapes.py DOMAIN_RE).
const DOMAIN = /^(?=.{4,253}$)[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$/;

export type ListType = Extract<ParamType, "month_days" | "integers" | "domains">;
export type ItemProblem = "shape" | "duplicate" | "min" | "max";

/** The typed item as the list stores it, or null when it is not one. */
function cleanItem(type: ListType, draft: string): string | null {
  const t = draft.trim();
  if (type === "integers") return /^\d+$/.test(t) ? String(Number(t)) : null;
  if (type === "month_days") return /^\d{2}-\d{2}$/.test(t) ? t : null;
  const domain = t.toLowerCase().replace(/^@+/, "");
  return DOMAIN.test(domain) ? domain : null;
}

/** The sorted list with the typed item in it, or why the item cannot be added. */
export function addItem(
  type: ListType, items: string[], draft: string, range: { minimum: string | null; maximum: string | null },
): { items: string[] } | { problem: ItemProblem } {
  const item = cleanItem(type, draft);
  if (item === null) return { problem: "shape" };
  if (items.includes(item)) return { problem: "duplicate" };
  if (type === "integers") {
    if (range.minimum !== null && Number(item) < Number(range.minimum)) return { problem: "min" };
    if (range.maximum !== null && Number(item) > Number(range.maximum)) return { problem: "max" };
  }
  const all = [...items, item];
  return { items: type === "integers" ? all.sort((a, b) => Number(a) - Number(b)) : all.sort() };
}

/** The codes text with one code on or off, sorted as the API stores it. */
export function toggleCode(text: string, code: string, on: boolean): string {
  const rest = parts(text).filter((c) => c !== code);
  return (on ? [...rest, code] : rest).sort().join(", ");
}

// ── A day of the year (month_day, and the add row of month_days) ─────────────────────────────────────────────────

/** The day the field shows: the last complete one while a part is missing. */
export function shownDay(text: string): string {
  return text.startsWith(PENDING) ? text.slice(1) : text;
}

/** The text of the two pickers ("" = not chosen). MonthDayField reports nothing while one part is missing, so that
 *  state is written as pending around the last complete day `kept`; `daysIn` = the days of a month. */
export function dayText(month: string, day: string, kept: string, daysIn: (month: number) => number): string {
  const m = /^\d{1,2}$/.test(month) ? month.padStart(2, "0") : "";
  if (!m && !day) return "";
  if (!m || !day || Number(day) > daysIn(Number(m))) return `${PENDING}${kept}`;
  return `${m}-${day.padStart(2, "0")}`;
}

// ── Traveller bands (pax_bands) ──────────────────────────────────────────────────────────────────────────────────

/** One band: the typed last number of travellers, or open ("and more"). The first number is never typed. */
export interface BandRow {
  last: string;
  open: boolean;
}

export function readBands(text: string): BandRow[] {
  return text.split(",").map((part) => {
    const p = part.trim().replace(PENDING, "");
    if (p.endsWith("+")) return { last: "", open: true };
    return { last: p.slice(p.indexOf("-") + 1).trim(), open: false };
  });
}

/** The first number of every band: the previous last + 1; null while the band before it has no usable last number. */
export function bandStarts(rows: BandRow[]): (number | null)[] {
  let next: number | null = 1;
  return rows.map((row) => {
    const low: number | null = next;
    next = low !== null && endsBand(row, low) ? Number(row.last) + 1 : null;
    return low;
  });
}

function endsBand(row: BandRow, low: number): boolean {
  return !row.open && /^\d+$/.test(row.last) && Number(row.last) >= low;
}

export function writeBands(rows: BandRow[]): string {
  const starts = bandStarts(rows);
  return rows.map((row, i) => {
    const low = starts[i];
    if (row.open) return low === null ? `${PENDING}+` : `${low}+`;
    if (low === null || !endsBand(row, low)) return `${PENDING}-${bandNumber(row.last)}`;
    return Number(row.last) === low ? String(low) : `${low}-${Number(row.last)}`;
  }).join(", ");
}

/** The characters that separate bands never get into a typed number. */
function bandNumber(text: string): string {
  return text.replace(/[,+?-]/g, " ").trim();
}

export function setBand(text: string, index: number, change: Partial<BandRow>): string {
  const rows = readBands(text);
  const row = { ...rows[index], ...change };
  // Closing the last band starts from its first number.
  if (change.open === false) row.last = String(bandStarts(rows)[index] ?? "");
  return writeBands(rows.map((r, i) => (i === index ? row : r)));
}

/** One more band after the last one; an open last band stays the last, so it is closed first. */
export function addBand(text: string): string {
  const rows = readBands(text);
  const last = rows[rows.length - 1];
  const low = bandStarts(rows)[rows.length - 1];
  if (last.open) return writeBands([...rows.slice(0, -1), { last: String(low ?? ""), open: false }, { last: "", open: true }]);
  const next = low !== null && endsBand(last, low) ? String(Number(last.last) + 1) : "";
  return writeBands([...rows, { last: next, open: false }]);
}

export function removeBand(text: string, index: number): string {
  return writeBands(readBands(text).filter((_, i) => i !== index));
}

// ── Maps (amount_map, currency_map) ──────────────────────────────────────────────────────────────────────────────

export type Pair = [key: string, value: string];

export function readPairs(text: string): Pair[] {
  return parts(text).map((part) => {
    const at = part.indexOf("=");
    return at < 0 ? [part, ""] : [part.slice(0, at).trim(), part.slice(at + 1).trim()];
  });
}

export function writePairs(pairs: Pair[]): string {
  return pairs.map(([k, v]) => `${k}=${v}`).join(", ");
}

/** The amounts with one of them typed. Every other stored amount is kept as it is; a choice without one is written
 *  empty, which textToValue refuses (the API wants exactly one amount per choice). */
export function setAmount(text: string, choices: string[], key: string, typed: string): string {
  const pairs = readPairs(text);
  for (const c of choices) if (!pairs.some(([k]) => k === c)) pairs.push([c, ""]);
  return writePairs(pairs.map(([k, v]) => [k, k === key ? decimalPoint(typed) : v]));
}

/** True when every choice has something typed: a refused amount map is then a wrong number, not a missing one. */
export function allAmountsTyped(text: string, choices: string[]): boolean {
  const amounts = new Map(readPairs(text));
  return choices.every((c) => Boolean(amounts.get(c)?.trim()));
}

/** True when the keys of an amount map are currencies (its choices are ISO codes), not service types. */
export function keyedByCurrency(choices: string[]): boolean {
  return choices.length > 0 && choices.every((c) => /^[A-Z]{3}$/.test(c));
}

export const EVERY_OTHER = "*";

/** A country map with its row of every other country, which the editor always shows: a map without one (a parameter
 *  that has no value yet) gets it with the given currency, so the text holds what is on screen. */
export function withEveryOther(text: string, currency: string): string {
  const pairs = readPairs(text);
  return pairs.some(([k]) => k === EVERY_OTHER) ? text : writePairs([...pairs, [EVERY_OTHER, currency]]);
}

/** The currencies of a country map that are not enabled, once each. */
export function closedCurrencies(value: unknown, isEnabled: (code: string) => boolean): string[] {
  if (typeof value !== "object" || value === null || Array.isArray(value)) return [];
  return [...new Set(Object.values(value).map(String))].filter((c) => !isEnabled(c));
}
