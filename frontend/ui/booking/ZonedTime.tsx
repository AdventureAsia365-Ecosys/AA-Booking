"use client";
// ui/booking/ZonedTime.tsx — AA-1355 (S307 finding): an instant shown in one named time zone with its offset label
// ("9 Dec 2026, 10:00 GMT+7"). The B2B desk shows hold ends, price holds and answer due times in the ops time zone the
// API sends (`time_zone`, setting b2b_ops_timezone), so every staff member reads the same clock whatever the browser's
// zone. A page sets the zone once with <OpsZone>; a <ZonedTime> inside reads it (or takes its own `timeZone`). No zone
// (an older API answer): the browser's own zone, still labelled (zonedDateTime in ./dates.ts).

import { createContext, useContext, type ReactNode } from "react";
import { useLang } from "@/ui/core/useI18n";
import { zonedDateTime } from "./dates";

const ZoneContext = createContext<string | undefined>(undefined);

/** The time zone every <ZonedTime> inside shows its instant in. */
export function OpsZone({ zone, children }: { zone: string | null | undefined; children: ReactNode }) {
  return <ZoneContext.Provider value={zone ?? undefined}>{children}</ZoneContext.Provider>;
}

/** The zone a <ZonedTime> uses: its own, else the nearest <OpsZone>'s. */
export function useOpsZone(timeZone?: string | null): string | undefined {
  const fromPage = useContext(ZoneContext);
  return timeZone ?? fromPage;
}

export function ZonedTime({ value, timeZone, className }: { value: string | null | undefined; timeZone?: string | null; className?: string }) {
  const lang = useLang();
  const zone = useOpsZone(timeZone);
  const z = zonedDateTime(value, zone, lang);
  if (!z) return <span className={className}>—</span>;
  return (
    <time suppressHydrationWarning dateTime={z.iso} title={zone} className={className}>
      {z.text} {z.zone}
    </time>
  );
}
