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
    view_as: tr("CIS: not counted while you view as someone else"),
    link_required: tr("CIS: link your sign-in to see your work there"),
    mfa_required: tr("CIS: sign in with your second step to see your work there"),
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
