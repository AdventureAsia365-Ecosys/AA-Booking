// lib/deskLabels.ts — B2B desk UX, phase 1 (approval-UX advisory, 05/12/2026): the pure pieces the desk's tabs share.
//
// - One name per state (`DESK_STATE`): a supplier request, a hold's line and a hold say the same words for the same
//   state on every tab ("Waiting for supplier", "Supplier overdue", "Supplier confirmed", "Confirmed, new price",
//   "Supplier declined", "Waiting for the agency"). The tabs translate these English keys with their phrasebooks.
// - The due chip of a request ("in 5 h", "2 h late"), what a request asks in one line, the price preview line
//   ("Agency will see: 1,240 -> 1,310 USD (+70, +5.6 %)") and the per-item result of a bulk reminder.
// No imports, so lib/deskLabels.test.mjs runs it under node.

/** The one English label of each desk state (the keys the tabs' phrasebooks translate). */
export const DESK_STATE = {
  waiting: "Waiting for supplier",
  overdue: "Supplier overdue",
  confirmed: "Supplier confirmed",
  newPrice: "Confirmed, new price",
  declined: "Supplier declined",
  notAsked: "Supplier not asked",
  withdrawn: "Withdrawn",
  agency: "Waiting for the agency",
} as const;
export type DeskState = keyof typeof DESK_STATE;

/** A supplier request's state on the desk: an open one past its due time is overdue. */
export function requestState(status: string, dueAt: string, now: number): DeskState {
  if (status === "open") return new Date(dueAt).getTime() <= now ? "overdue" : "waiting";
  if (status === "confirmed") return "confirmed";
  if (status === "confirmed_new_net") return "newPrice";
  if (status === "declined") return "declined";
  return "withdrawn";
}

/** A hold line's supplier state (the gate's `supplier_state`) on the desk. */
export function lineState(state: string | null): DeskState {
  if (state === "waiting") return "waiting";
  if (state === "confirmed") return "confirmed";
  if (state === "price_changed") return "newPrice";
  if (state === "declined") return "declined";
  return "notAsked";
}

/** The due chip: how long is left ("in 5 h", "in 2 d") or how late ("2 h late"); null once answered. */
export function dueChip(status: string, dueAt: string, now: number): { late: boolean; amount: number; unit: "min" | "h" | "d" } | null {
  if (status !== "open") return null;
  const ms = new Date(dueAt).getTime() - now;
  const late = ms <= 0;
  const minutes = Math.max(1, Math.round(Math.abs(ms) / 60_000));
  if (minutes < 60) return { late, amount: minutes, unit: "min" };
  const hours = Math.round(minutes / 60);
  if (hours < 48) return { late, amount: hours, unit: "h" };
  return { late, amount: Math.round(hours / 24), unit: "d" };
}

export interface AskedSummary {
  first_item: string | null;
  item_count: number;
  nights: number | null;
  party_size: number | null;
}

/** What a request asks, in parts the row joins with " · " (dates are formatted by the caller). */
export function askedParts(r: AskedSummary): { title: string | null; more: number; nights: number | null; party: number | null } {
  return {
    title: r.first_item,
    more: Math.max(0, r.item_count - 1),
    nights: r.nights && r.nights > 0 ? r.nights : null,
    party: r.party_size && r.party_size > 0 ? r.party_size : null,
  };
}

/** A decimal string with thousands separators, kept to the amount's own decimals ("1240.00" -> "1,240.00"). */
export function groupDigits(amount: string): string {
  const [whole, frac] = amount.replace(/^-/, "").split(".");
  const grouped = whole.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  return `${amount.startsWith("-") ? "-" : ""}${grouped}${frac !== undefined ? `.${frac}` : ""}`;
}

export interface PreviewQuote {
  currency: string;
  current_total: string;
  new_total: string;
  change: string;
  change_pct: string | null;
}

/** The numbers of the preview line: "1,240.00 -> 1,310.00 USD (+70.00, +5.6 %)". No words: the caller adds them. */
export function previewNumbers(q: PreviewQuote): string {
  const sign = (v: string) => (v.startsWith("-") ? v : `+${v}`);
  const change = `${sign(groupDigits(q.change))}${q.change_pct !== null ? `, ${sign(q.change_pct)} %` : ""}`;
  return `${groupDigits(q.current_total)} → ${groupDigits(q.new_total)} ${q.currency} (${change})`;
}

export interface BulkResult {
  outcome: "reminded" | "skipped";
  reason: string | null;
}

/** The skipped reasons of a bulk reminder, most frequent first, with their counts. */
export function skippedReasons(results: BulkResult[]): { reason: string; count: number }[] {
  const counts = new Map<string, number>();
  for (const r of results) if (r.outcome === "skipped") counts.set(r.reason ?? "unavailable", (counts.get(r.reason ?? "unavailable") ?? 0) + 1);
  return [...counts.entries()].map(([reason, count]) => ({ reason, count })).sort((a, b) => b.count - a.count || a.reason.localeCompare(b.reason));
}

/** The request after `current` that a "Save & next" opens: the next overdue open one in list order, else none. */
export function nextOverdue<T extends { code: string; status: string; due_at: string }>(rows: T[], current: string, now: number): T | null {
  const open = rows.filter((r) => r.code !== current && requestState(r.status, r.due_at, now) === "overdue");
  if (!open.length) return null;
  const at = rows.findIndex((r) => r.code === current);
  return open.find((r) => rows.indexOf(r) > at) ?? open[0];
}

/** Whether a tile, its tab badge and the list below agree (the header and the lists read the same rows). */
export function countsAgree(tile: number | undefined, badge: number | undefined, listLength: number | undefined): boolean {
  return tile !== undefined && tile === badge && badge === listLength;
}
