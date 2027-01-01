"use client";
// ui/booking/useThisYear.ts: the year on the viewer's clock for what shows as a page opens (a year filter, a year's
// timeline). The server may be in another year (New Year's Eve, another time zone), so it renders none.

import { useSyncExternalStore } from "react";

const noSubscribe = () => () => {};
const thisYear = () => new Date().getFullYear();

/** This year in the browser; null while the server renders and the page hydrates. */
export function useThisYear(): number | null {
  return useSyncExternalStore(noSubscribe, thisYear, () => null);
}

/** Last year to two years ahead, the years staff choose from; none while the year is not known. */
export function yearChoices(year: number | null): number[] {
  return year === null ? [] : [year - 1, year, year + 1, year + 2];
}
