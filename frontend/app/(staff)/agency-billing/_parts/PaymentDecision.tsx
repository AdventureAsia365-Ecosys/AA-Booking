"use client";
// app/(staff)/agency-billing/_parts/PaymentDecision.tsx — AA-1321: one payment to an agency invoice, shared by the
// Payments to approve tab and the invoice page, so both follow the same rules and say who did what:
//   - usePaymentDecision() + <PaymentDecision>: approve / reject by a second person. The recorder sees "Another person
//     approves"; AA-1158: the business owner may approve a payment she recorded (flagged) while the policy switch is
//     on; a rejection is always two-person. No agency_payment.approve = no buttons. The API checks all of it again.
//     The hook owns the mutations and the reject dialog: a table cell may remount and must hold no state.
//   - <PaymentRecordedBy> / <PaymentDecidedBy>: names (lib/agencyInvoices staffLabel) and times, never a raw sign-in id.

import { useState, type ReactNode } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { staffLabel } from "@/lib/agencyInvoices";
import { agencyBillingApi, type AgencyPayment } from "@/lib/api/agencyBilling";
import { useSelfApproval } from "@/lib/useSelfApproval";
import { Button, ConfirmDialog, DateText, useCan, useStaff, useToast } from "@/ui";
import { useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { errorText } from "./shared";
import { MSG } from "./PaymentDecision.messages";

interface Decisions {
  /** The signed-in person may approve payments at all. */
  allowed: boolean;
  me: string;
  selfApprove: boolean;
  busy: boolean;
  approve: (p: AgencyPayment) => void;
  reject: (p: AgencyPayment) => void;
}

export function usePaymentDecision(): { decisions: Decisions; dialog: ReactNode } {
  const t = useT(MSG);
  const toast = useToast();
  const qc = useQueryClient();
  const me = useStaff();
  const self = useSelfApproval(); // AA-1158
  const allowed = useCan("agency_payment.approve");
  const [rejecting, setRejecting] = useState<AgencyPayment | null>(null);
  const refresh = () => qc.invalidateQueries({ queryKey: ["agency-billing"] });
  const approve = useMutation({
    mutationFn: (p: AgencyPayment) => agencyBillingApi.approve(p.id),
    onSuccess: () => {
      toast.success(t("Payment approved"));
      refresh();
    },
    onError: (e) => toast.error(errorText(e)),
  });
  const reject = useMutation({
    mutationFn: ({ p, reason }: { p: AgencyPayment; reason: string }) => agencyBillingApi.reject(p.id, reason),
    onSuccess: () => {
      toast.success(t("Payment rejected"));
      setRejecting(null);
      refresh();
    },
    onError: (e) => toast.error(errorText(e)),
  });
  return {
    decisions: {
      allowed,
      me: me.cis_user_id,
      selfApprove: self.approve,
      busy: approve.isPending,
      approve: approve.mutate,
      reject: setRejecting,
    },
    dialog: (
      <ConfirmDialog
        open={rejecting !== null}
        onClose={() => setRejecting(null)}
        onConfirm={(reason) => rejecting && reject.mutate({ p: rejecting, reason })}
        title={t("Reject payment")}
        message={t("The payment will not count. Say why (for example: not on the bank statement).")}
        confirmLabel={t("Reject")}
        destructive
        reason={{ label: t("Reason"), required: true, maxLength: 500 }}
        busy={reject.isPending}
      />
    ),
  };
}

export function PaymentDecision({ payment: p, on }: { payment: AgencyPayment; on: Decisions }) {
  const t = useT(MSG);
  if (!on.allowed || p.status !== "recorded") return null;
  const own = p.recorded_by === on.me;
  if (own && !on.selfApprove) return <span className="text-type-caption text-muted">{t("Another person approves")}</span>;
  return (
    <span className="flex flex-wrap gap-2">
      <Button
        size="sm"
        variant="primary"
        disabled={on.busy}
        title={own ? t("Recorded as a business-owner self-approval") : undefined}
        onClick={() => on.approve(p)}
      >
        {t("Approve")}
      </Button>
      {!own && <Button size="sm" variant="ghost" onClick={() => on.reject(p)}>{t("Reject")}</Button>}
    </span>
  );
}

/** "Invented Clerk · 12 Oct 2026, 09:30". */
export function PersonAndTime({ person, name, at }: { person: string | null; name: string | null | undefined; at: string | null }) {
  const tx = useTx();
  return (
    <>
      <span className="[overflow-wrap:anywhere]">{tx(staffLabel(person, name))}</span>
      {at && <span className="text-muted"> · <DateText value={at} withTime /></span>}
    </>
  );
}

export function PaymentRecordedBy({ payment: p }: { payment: AgencyPayment }) {
  return <PersonAndTime person={p.recorded_by} name={p.recorded_by_name} at={p.recorded_at} />;
}

/** "Approved by … · time" with the self-approval flag, or "Rejected by … · time" with the reason; nothing while the
 * payment waits. */
export function PaymentDecidedBy({ payment: p }: { payment: AgencyPayment }) {
  const t = useT(MSG);
  if (p.status === "approved") {
    return (
      <span className="block text-type-caption" data-testid="payment-approved-by">
        <span className="text-muted">{t("Approved by")}</span> <PersonAndTime person={p.approved_by} name={p.approved_by_name} at={p.approved_at} />
        {p.owner_self_approved && <span className="block text-muted">{t("Business-owner self-approval")}</span>}
      </span>
    );
  }
  if (p.status === "rejected") {
    return (
      <span className="block text-type-caption" data-testid="payment-rejected-by">
        <span className="text-muted">{t("Rejected by")}</span> <PersonAndTime person={p.rejected_by} name={p.rejected_by_name} at={p.rejected_at} />
        {p.reject_reason && <span className="block [overflow-wrap:anywhere]">{t("Reason: {0}", p.reject_reason)}</span>}
      </span>
    );
  }
  return null;
}
