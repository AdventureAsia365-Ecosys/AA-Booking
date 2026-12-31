"use client";
// ui/booking/AppsMenu.tsx
// AA-1390 (root ADR 0025 decision 6) — the "Apps" menu of the top bar: this app and the CIS console, with what waits for
// the signed-in person there. It took the place of the lone "CIS console" link (AA-883), which is now a row of the menu.
// The number is the kit total of the same rows Today shows (lib/peerRows.ts, one query), never a second sum, and it is
// asked only once the menu opens. "–" while it is loading, not known, only partly known, in a view as someone else and in
// the tech lead's preview of the business owner's Today; never a 0 that CIS did not say. This app has no number: it would
// need the My work read on every page. The CRM staff console joins when its registry block has queues.

import { useEffect, useRef, useState } from "react";
import { usePathname, useSearchParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { ExternalLink, LayoutGrid } from "lucide-react";
import { ownerTodayApi } from "@/lib/api/ownerToday";
import { CIS_ADMIN_URL, CIS_CONSOLE_URL } from "@/lib/config";
import { wantsOwnerPreview } from "@/lib/ownerDecisions";
import { cisIsKnown, cisRows, cisStatus, type PeerViewer, type PeerWords } from "@/lib/peerRows";
import { kitBand } from "@/lib/todayRows";
import { ownerTodayKey, useTodayPeers } from "./useTodayPeers";
import { Button } from "../core/Buttons";
import { needsTotal } from "../core/needsYouNow";
import { useT } from "../core/useI18n";
import { MSG } from "./AppsMenu.messages";

/** Only the counts are used here, so the rows need no words. */
const NO_WORDS: PeerWords = {
  label: (english) => english,
  blocked: (state) => state,
  open: "",
  href: (path) => `${CIS_ADMIN_URL}${path}`,
  blockedPath: "",
  band: kitBand,
};

/** What waits in CIS: a number, null when it is not known, undefined when CIS is no source for this person. */
function useCisTotal(): number | null | undefined {
  const search = useSearchParams();
  const preview = usePathname() === "/today" && wantsOwnerPreview(search);
  // Whose Today it is decides which rows count (the business owner's page leaves most CIS queues out).
  const owner = useQuery({ queryKey: ownerTodayKey(false), queryFn: () => ownerTodayApi.get(false), enabled: !preview });
  const peers = useTodayPeers(!preview && owner.isSuccess);
  if (preview || !owner.isSuccess) return null;
  if (cisStatus(peers) === "hidden") return undefined;
  const viewer: PeerViewer = owner.data.viewer;
  return cisIsKnown(peers, viewer) ? needsTotal(cisRows(peers, viewer, NO_WORDS)).total : null;
}

const ROW = "flex min-h-10 items-center gap-2 px-4 py-2 text-type-small";

function AppRows() {
  const t = useT(MSG);
  const total = useCisTotal();
  return (
    <ul>
      <li className={ROW} data-testid="topbar-apps-booking">
        <span className="flex-1 font-semibold text-ink">{t("Booking")}</span>
        <span className="text-type-caption text-muted">{t("You are here")}</span>
      </li>
      <li className="border-t border-line">
        <a
          href={CIS_CONSOLE_URL}
          target="_blank"
          rel="noopener noreferrer"
          title={t("CIS console: content, tenants, staff and platform (opens in a new tab)")}
          data-testid="topbar-cis-console"
          className={`${ROW} text-ink3 hover:bg-panel`}
        >
          <span className="flex-1">{t("CIS console")}</span>
          {total === undefined ? null : (
            <>
              <span aria-hidden="true" data-testid="topbar-cis-count" className="font-semibold tabular-nums text-ink">
                {total ?? "–"}
              </span>
              <span className="sr-only">{total === null ? t("Number waiting: not known") : t("{0} waiting for you", total)}</span>
            </>
          )}
          <ExternalLink size={14} aria-hidden="true" className="shrink-0 text-muted2" />
          <span className="sr-only">{t("opens in a new tab")}</span>
        </a>
      </li>
    </ul>
  );
}

export function AppsMenu() {
  const t = useT(MSG);
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (!ref.current?.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      setOpen(false);
      ref.current?.querySelector("button")?.focus();
    };
    window.addEventListener("mousedown", onDown);
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("mousedown", onDown);
      window.removeEventListener("keydown", onKey);
    };
  }, [open]);

  return (
    <div ref={ref} className="relative">
      <Button variant="ghost" size="sm" onClick={() => setOpen((v) => !v)} aria-expanded={open} aria-label={t("Apps")} testId="topbar-apps">
        <span className="inline-flex items-center gap-1.5">
          <LayoutGrid size={15} aria-hidden="true" />
          <span className="aa-topbar-apps-label">{t("Apps")}</span>
        </span>
      </Button>
      {open && (
        <div
          data-testid="topbar-apps-panel"
          className="absolute left-1/2 top-full z-50 mt-2 w-[230px] -translate-x-1/2 overflow-hidden rounded-lg border border-line bg-card shadow-kit-lg md:left-auto md:right-0 md:translate-x-0"
        >
          <AppRows />
        </div>
      )}
    </div>
  );
}
