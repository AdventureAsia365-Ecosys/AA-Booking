"use client";
// app/(staff)/b2b-desk/_parts/DeskHeader.tsx — the B2B desk's tab list (B2B desk UX, phase 1). Every badge comes from
// GET /b2b-desk/summary, which reads each one with its list's own query and the same test-data filter, so a badge and
// the list below agree. AA-1434: the six counter tiles above the tabs (On request, Waiting for supplier, Supplier
// overdue, Due soon, Open incidents, Departures at risk) are gone: each repeated a tab badge or a list's own chips, and
// what is late is in the Inbox, longest wait first.

import type { DeskSummary } from "@/lib/api/b2bDesk";
import type { Translator } from "@/ui/core/i18n";
import type { MSG } from "./B2BDeskView.messages";

type DeskT = Translator<typeof MSG.en>;

/** The desk's tabs; each badge is the default list's own count (the summary reads the list's query, desk UX). */
/** AA-1322: the Inbox is first (the default tab; its count is the inbox's own total, once read); Agency bookings is a
 *  page of its own (/agency-bookings). */
export function deskTabs(t: DeskT, s: DeskSummary | undefined, inboxTotal?: number) {
  return [
    { key: "inbox", label: t("Inbox"), count: inboxTotal },
    { key: "on-request", label: t("On request"), count: s?.on_request.open },
    { key: "departures", label: t("Departures & incidents"), count: s ? s.open_incidents + (s.departures_at_risk ?? 0) : undefined },
    { key: "supplier-requests", label: t("Supplier requests"), count: s?.supplier_requests?.open },
    { key: "supplier-gate", label: t("Waiting for suppliers"), count: s?.supplier_gate?.waiting },
    // AA-1394: the lists behind the business owner's B2B funnel (quotes priced, holds placed); no badge (a period list).
    { key: "quotes", label: t("Quotes") },
    { key: "holds", label: t("Holds") },
  ];
}
