"use client";
// ui/booking/useChanged.ts
// AA-1238 — "changed" as useUnsavedClose and FormDrawer want it: different from what the editor was opened with, not
// "touched" and not "has something in it". `useChanged({ from, to, note })` in an editor that is mounted while it is
// shown; an editor that stays mounted passes `open`, and the comparison starts again at each opening. Values are
// compared as JSON (a picked File counts as a change).

import { useLayoutEffect, useState } from "react";

export function useChanged(value: unknown, open = true): boolean {
  const now = JSON.stringify(value);
  const [start, setStart] = useState<string | null>(open ? now : null);
  if (open && start === null) setStart(now);
  if (!open && start !== null) setStart(null);
  return open && start !== null && now !== start;
}

/** A section with its own form state tells the drawer around it whether it holds unsaved changes (before the next key). */
export function useReportChanged(changed: boolean, report: (changed: boolean) => void): void {
  useLayoutEffect(() => report(changed), [changed, report]);
}
