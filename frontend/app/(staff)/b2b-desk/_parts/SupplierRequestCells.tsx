"use client";
// app/(staff)/b2b-desk/_parts/SupplierRequestCells.tsx — the parts of a supplier request row the "Supplier requests" tab
// and the "Record answer" drawer share (B2B desk UX, phase 1): what is asked in one line ("Lotus Garden Hotel - Deluxe ·
// 12 Mar 2027 · 3 nights · 2 travellers · +1 more"), the due chip ("in 5 h", "2 h late") with the due time in the ops
// time zone, and the state pill in the desk's one vocabulary (lib/deskLabels.ts).

import { Fragment } from "react";
import { DESK_STATE, askedParts, dueChip, requestState, type DeskState } from "@/lib/deskLabels";
import type { SupplierRequestRow } from "@/lib/api/supplierRequests";
import { DateText, Pill, type BookingTone } from "@/ui";
import { zonedDateTime } from "@/ui/booking/dates";
import { useLang, useT } from "@/ui/core/useI18n";
import { MSG } from "./SupplierRequestsTab.messages";
import { useNow } from "./useNow";

export const STATE_TONE: Record<DeskState, BookingTone> = {
  waiting: "warning",
  overdue: "danger",
  confirmed: "success",
  newPrice: "info",
  declined: "danger",
  notAsked: "neutral",
  withdrawn: "neutral",
  agency: "info",
};

/** What the request asks, in one line. */
export function AskedLine({ r }: { r: SupplierRequestRow }) {
  const t = useT(MSG);
  const a = askedParts(r);
  const parts = [
    a.title && <span key="title" className="font-medium text-ink">{a.title}</span>,
    r.start_date && <DateText key="date" value={r.start_date} />,
    a.nights && <span key="nights">{t("{0} night(s)", a.nights)}</span>,
    a.party && <span key="party">{t("{0} traveller(s)", a.party)}</span>,
    a.more > 0 && <span key="more">{t("+{0} more", a.more)}</span>,
  ].filter(Boolean);
  return (
    <span className="flex flex-wrap items-center gap-x-1 text-type-small text-body [overflow-wrap:anywhere]" data-testid="supplier-request-asked">
      {parts.map((p, i) => (
        <Fragment key={i}>
          {i > 0 && <span aria-hidden="true" className="text-muted2">·</span>}
          {p}
        </Fragment>
      ))}
    </span>
  );
}

/** "in 5 h" (amber) / "2 h late" (red) with the due time in the ops zone under it; the time alone once answered. */
export function DueChip({ r, timeZone }: { r: SupplierRequestRow; timeZone: string | undefined }) {
  const t = useT(MSG);
  const lang = useLang();
  const now = useNow();
  const chip = now ? dueChip(r.status, r.due_at, now) : null;
  const due = zonedDateTime(r.due_at, timeZone, lang);
  const unit = (n: number, u: "min" | "h" | "d") => (u === "min" ? t("{0} min", n) : u === "h" ? t("{0} h", n) : t("{0} d", n));
  return (
    <span className="flex flex-col items-start gap-1">
      {chip && (
        <Pill tone={chip.late ? "danger" : "warning"}>{chip.late ? t("{0} late", unit(chip.amount, chip.unit)) : t("in {0}", unit(chip.amount, chip.unit))}</Pill>
      )}
      {due && (
        <time suppressHydrationWarning dateTime={due.iso} title={timeZone} className="text-xs text-muted">
          {due.text} {due.zone}
        </time>
      )}
    </span>
  );
}

/** The request's state in the desk's one vocabulary. */
export function StatePill({ r }: { r: SupplierRequestRow }) {
  const t = useT(MSG);
  const now = useNow();
  const state = requestState(r.status, r.due_at, now);
  return <Pill tone={STATE_TONE[state]}>{t(DESK_STATE[state])}</Pill>;
}
