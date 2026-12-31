// lib/staffSearch.ts — AA-1293: what the command palette (Ctrl K, ui/local/StaffPalette.tsx) offers a staff member: the
// pages of the menu, found by their name in either language, and the trip cases (GET /booking/trip-cases?q=) only when
// the person sees /cases, so nobody else sends that request. Pure, tested in lib/staffSearch.test.mjs.

import type { TripCaseListItem } from "./api/types";
import type { PaletteRow, PaletteSource } from "../ui/core/commandPalette";

/** From how many letters the trip cases are searched. */
// technical-constant: one letter matches nearly every case; UI only, the API has no minimum length
export const SEARCH_MIN_CHARS = 2;
/** The longest text the box takes. */
// technical-constant: the API's own bound on q (GET /booking/trip-cases); a longer text would be refused there
export const SEARCH_MAX_CHARS = 200;
/** Trip cases in one answer. */
// technical-constant: rows of a suggestion list, layout only
export const SEARCH_CASE_ROWS = 5;
/** How long the typing pauses before the trip cases are searched. */
// technical-constant: a typing pause, UI only
export const SEARCH_DEBOUNCE_MS = 200;

/** A page row: shown in the UI language (`shown`), found by both names. */
export function pageRow(entry: Pick<PaletteRow, "href" | "icon"> & { href: string; label: string }, shown: string, vi: string): PaletteRow {
  return { key: entry.href, label: shown, href: entry.href, icon: entry.icon, keywords: [entry.label, vi] };
}

type CaseHit = Pick<TripCaseListItem, "code" | "status" | "trip_title" | "channel" | "party_agency_name">;

export interface CaseWords {
  title: string;
  customTrip: string;
  /** The status in words. */
  status: (status: CaseHit["status"]) => string;
  /** Who the case is for. */
  party: (hit: CaseHit) => string;
}

/** The trip cases source, or none for a person who does not see /cases. */
export function caseSources({ mayRead, find, words, icon }: {
  mayRead: boolean;
  find: (term: string, signal: AbortSignal) => Promise<{ items: readonly CaseHit[] }>;
  words: CaseWords;
  icon?: PaletteRow["icon"];
}): PaletteSource[] {
  if (!mayRead) return [];
  return [{
    id: "booking.cases",
    title: words.title,
    async search(term, signal) {
      const { items } = await find(term, signal);
      return {
        rows: items.map((c) => ({
          key: c.code,
          label: `${c.code} · ${words.party(c)}`,
          sub: `${c.trip_title ?? words.customTrip} · ${words.status(c.status)}`,
          href: `/cases/${encodeURIComponent(c.code)}`,
          icon,
        })),
      };
    },
  }];
}
