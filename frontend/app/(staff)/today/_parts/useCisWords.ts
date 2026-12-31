"use client";
// app/(staff)/today/_parts/useCisWords.ts
// AA-1390 — the words and links of the CIS rows (lib/peerRows.ts) in the UI language, for the ordinary list
// (TodayInbox) and the business owner's band (OwnerDecisions).

import { CIS_ADMIN_URL, CIS_MY_WORK_PATH } from "@/lib/config";
import type { PeerWords } from "@/lib/peerRows";
import { kitBand } from "@/lib/todayRows";
import { useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { MSG } from "./TodayInbox.messages";

export function useCisWords(): PeerWords {
  const tr = useT(MSG);
  const tx = useTx();
  const blocked: Record<string, string> = {
    view_as: tr("CIS: no count in this view"),
    link_required: tr("CIS: link your account"),
    mfa_required: tr("CIS: use 2-step sign-in"),
  };
  return {
    label: (english) => tr("CIS: {0}", tx(english)),
    blocked: (state) => blocked[state] ?? "CIS",
    open: tr("Open"),
    href: (path) => `${CIS_ADMIN_URL}${path}`,
    blockedPath: CIS_MY_WORK_PATH,
    band: kitBand,
  };
}
