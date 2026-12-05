"use client";
// app/(staff)/billing/_parts/PayoutGateNotice.tsx — AA-1362 (bk-086; Jira PR-33 steps 6 and 8): the payout gate of a
// supplier bill in its drawer. AA pays a supplier only after the matching agency payment (a deposit bill after the
// agency's deposit, a balance or full bill after its whole payment); the drawer says why Pay is off and names the
// agency invoices of each case. The business owner may still pay a DMC early on purpose: one admin asks with a reason,
// another approves (maker-checker; the business owner's own approval is flagged), and the request is fixed once
// approved. Below, the supplier's payment schedule from its contract terms (deposit and balance due days).

import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { supplierBillsApi, type BillSchedule, type EarlyPayout, type PayoutGate, type SupplierBillDetail } from "@/lib/api/supplierBills";
import { Button, ConfirmDialog, Money, useToast } from "@/ui";
import { useT } from "@/ui/core/useI18n";
import { useBookingFormat } from "@/ui/local/useBookingFormat";
import { errorText } from "./evidence";
import { MSG } from "./PayoutGateNotice.messages";

type Ask = "ask" | "withdraw" | null;
type Invoice = PayoutGate["holds"][number]["invoices"][number];

const KIND_TEXT = { deposit: "Deposit bill", balance: "Balance bill", full: "Full amount bill" } as const;

function useInvoiceText(): (i: Invoice) => string {
  const t = useT(MSG);
  const { formatDay } = useBookingFormat();
  return (i) => {
    if (!i.number) return t("draft invoice");
    if (i.status === "paid") return t("{0} paid", i.number);
    return t("{0} unpaid, due {1}", i.number, i.due_date ? formatDay(i.due_date) : "—");
  };
}

function GateText({ gate }: { gate: PayoutGate }) {
  const t = useT(MSG);
  const invoiceText = useInvoiceText();
  if (gate.state !== "blocked" && gate.state !== "released") return null;
  const unpaid = gate.holds.filter((h) => !h.paid);
  const head =
    gate.reason === "agency_cancellation_fee_unpaid"
      ? t("The agency has not settled the cancellation fee yet: AA pays the supplier after it.")
      : gate.need === "deposit"
        ? t("The agency has not paid its deposit yet: AA pays the supplier deposit after it.")
        : t("The agency has not paid in full yet: AA pays the supplier balance after it.");
  return (
    <div className={gate.state === "blocked" ? "text-xs text-warning" : "text-xs text-muted"} data-testid="payout-gate">
      <p>{gate.state === "blocked" ? head : t("An early payout was approved: this bill can be paid before the agency pays.")}</p>
      <ul className="mt-1 list-disc pl-5">
        {unpaid.map((h) => (
          <li key={h.hold_id}>
            {h.trip_case_code ?? t("Agency booking")}
            {h.cancelled ? ` (${t("cancelled")})` : ""}:{" "}
            {h.invoices.length === 0 ? t("no agency invoice yet") : h.invoices.map(invoiceText).join("; ")}
          </li>
        ))}
      </ul>
    </div>
  );
}

/** "Admin One", else the staff id, else a dash. */
function who(p: { id: string | null; name: string | null } | null | undefined): string {
  return p?.name ?? p?.id ?? "—";
}

function useScheduleText(): (s: BillSchedule) => string {
  const t = useT(MSG);
  const { formatDay } = useBookingFormat();
  return (s) => {
    const parts: string[] = [];
    if (s.deposit_due) parts.push(t("deposit {0} % due {1}", s.deposit_pct ?? "", formatDay(s.deposit_due)));
    const balance = s.balance_due ? formatDay(s.balance_due) : null;
    if (balance) parts.push(s.balance_rule === "credit_after" ? t("paid on credit by {0}", balance) : t("balance due {0}", balance));
    return parts.join(" · ") || t("no due date yet (the supplier has not confirmed)");
  };
}

function ScheduleAmounts({ s }: { s: BillSchedule }) {
  if (!s.deposit_amount || !s.currency) return null;
  return (
    <span className="text-muted">
      {" "}
      (<Money amount={s.deposit_amount} currency={s.currency} /> + <Money amount={s.balance_amount} currency={s.currency} />)
    </span>
  );
}

function ScheduleLine({ s }: { s: BillSchedule }) {
  const t = useT(MSG);
  const text = useScheduleText();
  const label = s.trip_case_code ?? t("Bookings");
  if (s.source === "none") return <li>{t("{0}: no contract payment terms", label)}</li>;
  return (
    <li>
      {label}: {text(s)}
      <ScheduleAmounts s={s} />
    </li>
  );
}

function EarlyStatus({ early }: { early: EarlyPayout | null | undefined }) {
  const t = useT(MSG);
  if (!early) return null;
  if (!early.approved_by) {
    return <p className="text-xs text-muted">{t("Early payout asked by {0}: {1}", who(early.requested_by), early.reason ?? "")}</p>;
  }
  const flag = early.owner_self ? ` ${t("(business-owner self-approval)")}` : "";
  return <p className="text-xs text-muted">{t("Early payout approved by {0}", who(early.approved_by)) + flag}</p>;
}

function Schedule({ items }: { items: BillSchedule[] }) {
  const t = useT(MSG);
  if (items.length === 0) return null;
  return (
    <div className="text-xs text-body" data-testid="contract-schedule">
      <p className="font-semibold uppercase tracking-wide text-muted">{t("Contract payment terms")}</p>
      <ul className="mt-1 flex flex-col gap-0.5">
        {items.map((s) => (
          <ScheduleLine key={`${s.hold_id ?? "none"}-${s.supplier_id}`} s={s} />
        ))}
      </ul>
    </div>
  );
}

function AskDialog({
  ask,
  onClose,
  onConfirm,
  busy,
  error,
}: {
  ask: Ask;
  onClose: () => void;
  onConfirm: (reason: string) => void;
  busy: boolean;
  error: string | null;
}) {
  const t = useT(MSG);
  const asking = ask === "ask";
  return (
    <ConfirmDialog
      open={ask !== null}
      onClose={onClose}
      onConfirm={onConfirm}
      title={asking ? t("Ask for an early payout") : t("Withdraw request")}
      confirmLabel={asking ? t("Ask") : t("Withdraw request")}
      busy={busy}
      error={error}
      reason={{ label: t("Why?"), required: true, placeholder: t("e.g. season deal agreed with the DMC") }}
      message={
        asking
          ? t("Another admin approves it; once approved the bill can be paid before the agency pays, and it stays recorded. From now on the bill's kind, amount and lines are fixed: withdraw the request to change them.")
          : t("The bill waits for the agency payment again.")
      }
    />
  );
}

function firstError(...errors: unknown[]): string | null {
  const e = errors.find((x) => x != null);
  return e == null ? null : errorText(e);
}

function EarlyActions({ bill, onChanged }: { bill: SupplierBillDetail; onChanged: () => void }) {
  const t = useT(MSG);
  const toast = useToast();
  const [ask, setAsk] = useState<Ask>(null);
  const done = (text: string) => () => {
    toast.success(text);
    setAsk(null);
    onChanged();
  };
  const request = useMutation({ mutationFn: (reason: string) => supplierBillsApi.askEarlyPayout(bill.id, reason), onSuccess: done(t("Early payout asked: another admin approves it")) });
  const approve = useMutation({ mutationFn: () => supplierBillsApi.approveEarlyPayout(bill.id), onSuccess: done(t("Early payout approved")) });
  const withdraw = useMutation({ mutationFn: (reason: string) => supplierBillsApi.withdrawEarlyPayout(bill.id, reason), onSuccess: done(t("Early payout request withdrawn")) });
  const a = bill.actions;
  const pending = request.isPending || approve.isPending || withdraw.isPending;
  return (
    <>
      <div className="flex flex-wrap gap-2">
        {a.early_payout_request && (
          <Button size="sm" variant="ghost" disabled={pending} onClick={() => setAsk("ask")}>
            {t("Ask for an early payout")}
          </Button>
        )}
        {a.early_payout_approve && (
          <Button size="sm" variant="primary" disabled={pending} onClick={() => approve.mutate()}>
            {t("Approve early payout")}
          </Button>
        )}
        {a.early_payout_withdraw && (
          <Button size="sm" variant="ghost" disabled={pending} onClick={() => setAsk("withdraw")}>
            {t("Withdraw request")}
          </Button>
        )}
      </div>
      {approve.isError && <p className="text-xs text-danger">{errorText(approve.error)}</p>}
      <AskDialog
        ask={ask}
        onClose={() => setAsk(null)}
        onConfirm={(reason) => (ask === "ask" ? request.mutate(reason) : withdraw.mutate(reason))}
        busy={pending}
        error={firstError(request.error, withdraw.error)}
      />
    </>
  );
}

export function PayoutGateNotice({ bill, onChanged }: { bill: SupplierBillDetail; onChanged: () => void }) {
  const t = useT(MSG);
  return (
    <section className="flex flex-col gap-2" data-testid="payout-gate-section">
      <p className="text-xs text-muted">{t(KIND_TEXT[bill.bill_kind ?? "full"])}</p>
      {bill.payout_gate && <GateText gate={bill.payout_gate} />}
      <EarlyStatus early={bill.early_payout} />
      <EarlyActions bill={bill} onChanged={onChanged} />
      <Schedule items={bill.schedule ?? []} />
    </section>
  );
}
