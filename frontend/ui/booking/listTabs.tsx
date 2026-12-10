// ui/booking/listTabs.tsx
// AA-1237 (S300 UI audit P2-04) — the Booking look of the kit Tabs above a list or a page's sections. The old local
// tab component (app/(staff)/_parts, AA-683) is folded into the kit Tabs: each page renders `<Tabs>` from "@/ui"
// itself, with its active key and its URL handler; this module keeps only the two Booking details the kit leaves to
// the app, so every strip still looks and measures the same:
//   - `LIST_TABS` / `LIST_TABS_WRAP`: the underline variant, a 20 px gap and the globals.css strip classes
//     (`bk-tabstrip`: no scrollbar; `bk-tabstrip-line`: the 1 px baseline; `bk-tabstrip-wrap`: the strip wraps below
//     640 px instead of scrolling its last tabs out of sight, S303 B2B desk at 390 px);
//   - `tabCount`: a count with a 2-character minimum width, and an empty slot of that width while it loads, so the
//     tabs do not move when the counts arrive (AA-910, the /cases CLS). The kit draws it after the label.
// The open tab stays in the page's URL (useUrlFilters: a switch also resets the page number), as before.

import type { ReactNode } from "react";
import { SPACE_STEPS } from "../core/tokens";

/** The props of a Booking list tab strip (spread on the kit `Tabs`). */
export const LIST_TABS = {
  variant: "underline",
  gap: SPACE_STEPS[5],
  className: "bk-tabstrip bk-tabstrip-line",
} as const;

/** As `LIST_TABS`, and below 640 px the tabs wrap to more lines (a strip whose labels do not fit a phone). */
export const LIST_TABS_WRAP = { ...LIST_TABS, className: `${LIST_TABS.className} bk-tabstrip-wrap` } as const;

/** The count after a tab's label: the number in a 2-character slot, an empty slot while it loads, or nothing. */
export function tabCount(count: number | null | undefined, pending = false): ReactNode {
  if (count !== undefined && count !== null) return <span className="inline-block min-w-[2ch] text-left">{count}</span>;
  return pending ? <span aria-hidden="true" className="inline-block min-w-[2ch]" /> : undefined;
}
