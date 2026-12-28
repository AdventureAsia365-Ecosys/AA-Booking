"use client";
// ui/booking/useCaseNote.ts — AA-1319: free text of a trip case in the reader's words, for the Activity tab and the
// cancelled banner. A status note loses the actor and hold ids the backend wrote into it (caseNotes.ts); any text shows
// staff ids as names, dates in the reader's format and stored status keys as labels (kit localizeText). No raw id is left.

import { useMemo } from "react";
import type { TripCaseDetail } from "@/lib/api/types";
import type { CancelReason } from "@/lib/api/agencyOps";
import { localizeText, useDiffFormat } from "@/ui/core/ChangeDiff";
import { useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { auditValueLabel } from "./auditLabels";
import { nameStaff, parseCaseNote, staffNames, type CaseFee } from "./caseNotes";
import { MSG } from "./useCaseNote.messages";

const CANCEL_REASON: Record<CancelReason, keyof typeof MSG.en> = {
  agency_cancelled: "Cancelled by the agency",
  client_cancelled: "Cancelled by the agency's client",
  departure_cancelled: "The departure was cancelled",
  other: "Agency booking cancelled (other reason)",
};

/** The words of a reason code; a code this build does not know yet says only that the booking was cancelled. */
const cancelText = (code: string) =>
  code in CANCEL_REASON ? CANCEL_REASON[code as CancelReason] : "Agency booking cancelled";

export interface CaseText {
  /** A stored text of a record type ("trip_case", "trip_case_version"). */
  text: (value: string, entityType: string) => string;
  /** A status change's note, or null when it says nothing beyond the status itself. */
  note: (value: string | null | undefined) => string | null;
}

export function useCaseText(c: Pick<TripCaseDetail, "assignments" | "assignees">): CaseText {
  const t = useT(MSG);
  const tx = useTx();
  const fmt = useDiffFormat();
  const { assignments, assignees } = c;
  return useMemo(() => {
    const names = staffNames([
      ...assignments.map((a) => ({ id: a.staff_user_id, name: a.staff_name })),
      ...assignees.map((a) => ({ id: a.cis_user_id, name: a.name })),
    ]);
    const text = (value: string, entityType: string) =>
      localizeText(nameStaff(value, names, t("a staff member")), fmt, {
        names,
        valueLabel: (field, v) => {
          const label = auditValueLabel(entityType, field, v);
          return label ? tx(label) : null;
        },
      });
    const fee = (f: CaseFee) =>
      f.passed
        ? t("Cancellation fee {0} {1} (schedule {2}% = {3}, supplier fees passed on {4})", f.amount, f.currency, f.pct, f.passed.policy, f.passed.suppliers)
        : t("Cancellation fee {0} {1} ({2}%)", f.amount, f.currency, f.pct);
    const note = (value: string | null | undefined) => {
      const n = parseCaseNote(value);
      if (!n) return null;
      const reason = n.cancelReason && t(cancelText(n.cancelReason));
      return [reason, n.fee && fee(n.fee), n.text && text(tx(n.text), "trip_case")].filter(Boolean).join(". ") || null;
    };
    return { text, note };
  }, [assignments, assignees, fmt, t, tx]);
}
