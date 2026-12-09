"use client";
// app/(staff)/b2b-desk/_parts/DeskHeader.tsx — the B2B desk's tiles and tab list (B2B desk UX, phase 1). Every number
// comes from GET /b2b-desk/summary, which reads each one with its list's own query and the same test-data filter, so a
// tile, its tab badge and the list below agree. Tiles: On request (with its overdue count), Waiting for supplier,
// Supplier overdue, Due soon, Open incidents, Departures at risk.

import { AlarmClock, CircleAlert, ClipboardCheck, Hourglass, Siren, TriangleAlert } from "lucide-react";
import type { DeskSummary } from "@/lib/api/b2bDesk";
import { KpiTile } from "@/ui";
import { useT } from "@/ui/core/useI18n";
import { MSG } from "./B2BDeskView.messages";

type DeskT = ReturnType<typeof useDeskT>;
function useDeskT() {
  return useT(MSG);
}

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

export function OnRequestTile({ s }: { s: DeskSummary | undefined }) {
  const t = useDeskT();
  const overdue = s?.on_request.overdue ?? 0;
  return (
    <KpiTile
      label={t("On request")}
      value={s?.on_request.open}
      icon={<ClipboardCheck size={16} />}
      hint={s ? (overdue ? t("{0} overdue", overdue) : t("Waiting for an answer")) : undefined}
      hintTone={overdue ? "danger" : "neutral"}
    />
  );
}

/** Desk UX: the supplier requests still open and the overdue ones (the Supplier requests tab's own counts). */
export function SupplierTiles({ s }: { s: DeskSummary | undefined }) {
  const t = useDeskT();
  const counts = s?.supplier_requests;
  return (
    <>
      <KpiTile
        label={t("Waiting for supplier")}
        value={counts?.open}
        icon={<Hourglass size={16} />}
        hint={t("Supplier requests open")}
        hintTone="neutral"
        testId="desk-tile-supplier-waiting"
      />
      <KpiTile
        label={t("Supplier overdue")}
        value={counts?.overdue}
        icon={<CircleAlert size={16} />}
        hint={counts ? (counts.overdue ? t("Past the answer time") : t("None")) : undefined}
        hintTone={counts?.overdue ? "danger" : "neutral"}
        testId="desk-tile-supplier-overdue"
      />
    </>
  );
}

export function DueSoonTile({ s }: { s: DeskSummary | undefined }) {
  const t = useDeskT();
  return (
    <KpiTile
      label={t("Due soon")}
      value={s?.on_request.due_soon}
      icon={<AlarmClock size={16} />}
      hint={s ? t("Within {0} h", s.due_soon_hours) : undefined}
      hintTone={s?.on_request.due_soon ? "warning" : "neutral"}
    />
  );
}

export function DepartureTiles({ s }: { s: DeskSummary | undefined }) {
  return (
    <>
      <IncidentTile s={s} />
      <AtRiskTile s={s} />
    </>
  );
}

function IncidentTile({ s }: { s: DeskSummary | undefined }) {
  const t = useDeskT();
  return (
    <KpiTile
      label={t("Open incidents")}
      value={s?.open_incidents}
      icon={<Siren size={16} />}
      hint={s ? (s.open_incidents ? t("Agencies were told") : t("None")) : undefined}
      hintTone={s?.open_incidents ? "warning" : "neutral"}
    />
  );
}

function AtRiskTile({ s }: { s: DeskSummary | undefined }) {
  const t = useDeskT();
  return (
    <KpiTile
      label={t("Departures at risk")}
      value={s?.departures_at_risk}
      icon={<TriangleAlert size={16} />}
      hint={s ? (s.departures_at_risk ? t("Short of the minimum") : t("None")) : undefined}
      hintTone={s?.departures_at_risk ? "warning" : "neutral"}
    />
  );
}
