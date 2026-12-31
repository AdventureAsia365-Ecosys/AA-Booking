"use client";
// ui/local/StaffPalette.tsx
// AA-683 / AA-1293 — what the Booking staff admin gives the kit command palette (Ctrl K / ⌘K, core/CommandPalette.tsx):
// the pages the person may open (nav.tsx, found by their English and Vietnamese names) and, only for a person who sees
// /cases, the trip cases (lib/staffSearch.ts). No "New" action: staff do not create cases (AA-1046). The API decides
// every call. AdminShell renders it in the ShellFrame's palette slot, inside the frame.

import { useRouter } from "next/navigation";
import { Briefcase } from "lucide-react";
import { api } from "@/lib/api/client";
import { canSeePage } from "@/lib/rbac";
import { caseSources, pageRow, SEARCH_CASE_ROWS, SEARCH_DEBOUNCE_MS, SEARCH_MAX_CHARS, SEARCH_MIN_CHARS } from "@/lib/staffSearch";
import { casePartyLabel } from "../booking/caseFacts";
import { TRIP_CASE_STATUS_META } from "../booking/StatusBadge";
import { CommandPalette } from "../core/CommandPalette";
import { useT } from "../core/useI18n";
import { allEntries } from "./nav";
import { phrase } from "./phrasebook";
import { useStaff } from "./StaffContext";
import { MSG } from "./StaffPalette.messages";
import { useTx } from "./useTx";

export function StaffPalette({ open, onClose }: { open: boolean; onClose: () => void }) {
  const t = useT(MSG);
  const tx = useTx();
  const router = useRouter();
  const { permissions, tabs } = useStaff();
  const mayRead = canSeePage(permissions, "/cases", tabs);

  const pages = allEntries(permissions, tabs).map((e) => pageRow(e, tx(e.label), phrase(e.label, "vi")));
  const sources = caseSources({
    mayRead,
    find: (q, signal) => api.tripCases.list({ q, limit: SEARCH_CASE_ROWS }, signal),
    words: {
      title: t("Trip cases"), customTrip: t("Custom trip"), party: (c) => tx(casePartyLabel(c)),
      status: (s) => tx(TRIP_CASE_STATUS_META[s]?.label ?? s),
    },
    icon: <Briefcase size={16} />,
  });

  return (
    <CommandPalette
      open={open} onClose={onClose} pages={pages} sources={sources}
      minChars={SEARCH_MIN_CHARS} maxLength={SEARCH_MAX_CHARS} debounceMs={SEARCH_DEBOUNCE_MS}
      words={{ placeholder: mayRead ? t("Search pages and trip cases…") : t("Search pages…"), label: t("Global search") }}
      onNavigate={(row) => router.push(row.href)}
    />
  );
}
