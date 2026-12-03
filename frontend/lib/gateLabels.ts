// lib/gateLabels.ts — AA-1358 (S303 polish): how the B2B desk's "Waiting for suppliers" tab names a hold and its lines.
// The tab leads with what the booking is (the tour, hotel or service title and the travel dates, from the API) and
// keeps the agency's own keys only as a short secondary reference: a CRM key "crm-line:<uuid>" or
// "crm-proposal:<uuid>" reads "crm-line · 72ed25fd", the full key stays in the tooltip.
// No imports, so lib/gateLabels.test.mjs runs it under node.

/** Longest reference shown as is; a longer one that is not a keyed id is cut with an ellipsis. */
const MAX_REF = 24; // technical-constant: one line of secondary text in the card

const UUID = "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}";
const KEYED = new RegExp(`^([a-z][a-z0-9_-]{0,31}):(${UUID})$`, "i");
const BARE = new RegExp(`^${UUID}$`, "i");

/** A short reference for secondary text: "crm-line · 72ed25fd", "72ed25fd" for a bare id, else the text (cut). */
export function shortRef(ref: string | null | undefined): string {
  const text = (ref ?? "").trim();
  const keyed = KEYED.exec(text);
  if (keyed) return `${keyed[1]} · ${keyed[2].slice(0, 8).toLowerCase()}`;
  if (BARE.test(text)) return text.slice(0, 8).toLowerCase();
  return text.length > MAX_REF ? `${text.slice(0, MAX_REF - 1)}…` : text;
}

/** How long a line runs: a room or service its nights, a tour its days; null when neither is known. */
export function lineLength(line: { nights: number | null; days: number | null }): { unit: "nights" | "days"; n: number } | null {
  if (line.nights != null && line.nights > 0) return { unit: "nights", n: line.nights };
  if (line.days != null && line.days > 0) return { unit: "days", n: line.days };
  return null;
}

/** How many lines still wait for a supplier (the status pill's count). */
export function waitingLines(lines: { blocking: boolean }[]): number {
  return lines.filter((l) => l.blocking).length;
}
