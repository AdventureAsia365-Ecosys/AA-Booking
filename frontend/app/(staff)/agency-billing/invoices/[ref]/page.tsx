"use client";
// app/(staff)/agency-billing/invoices/[ref]/page.tsx — one agency invoice (AA-1037 R4, bk-041 / bk-042). AA-1321: the
// document as the agency reads it (InvoiceDocument) with the money beside it (MoneyRail; above it on a phone).
// Draft: lines (remove; add an adjustment such as a contract price or a credit), Issue (the next gap-free number, the
// issuer and bill-to copies, the tax rule in force, the due date), Delete. Issued: the legal VAT e-invoice number the
// accountant issued in the e-invoice software (recorded once), Record payment (maker; a document reference is required),
// Void (no approved payment). Payments: approve / reject by a second person (_parts/PaymentDecision.tsx). The money state is
// derived by the database: the invoice turns paid when approved payments cover it. Reminders (AA-1037 extras G4): the
// overdue e-mails the daily job sent (or skipped) for this invoice, one per step.

import { useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { KIND_LABEL, agencyBillingApi, invoiceScope, type AgencyInvoiceDetail, type AgencyInvoiceLine } from "@/lib/api/agencyBilling";
import { Button, ConfirmDialog, PageFrame, useCan, useToast } from "@/ui";
import { useLang, useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { errorText } from "../../_parts/shared";
import { IssueButton, IssueConfirm, RemoveLineConfirm } from "./_parts/InvoiceConfirms";
import { InvoiceDocument } from "./_parts/InvoiceDocument";
import { MoneyRail } from "./_parts/MoneyRail";
import { RecordPaymentDrawer } from "./_parts/RecordPaymentDrawer";
import { RemindersSection } from "./_parts/RemindersSection";
import { DraftSection, StaffDetails } from "./_parts/StaffSections";
import { MSG } from "./page.messages";

export default function AgencyInvoicePage() {
  const t = useT(MSG);
  const { ref } = useParams<{ ref: string }>();
  const q = useQuery({ queryKey: ["agency-billing", "invoice", ref], queryFn: () => agencyBillingApi.invoice(ref) });
  if (q.isLoading) return <PageFrame title={t("Agency invoice")}><p className="text-type-small">{t("Loading…")}</p></PageFrame>;
  // A failed reload keeps the invoice on screen: an open payment form holds the key of its retry.
  if (!q.data) {
    return (
      <PageFrame title={t("Agency invoice")} breadcrumbs={[{ label: t("Agency billing"), href: "/agency-billing" }]}>
        <p className="text-type-small">{q.isError ? errorText(q.error) : t("Not found")}</p>
      </PageFrame>
    );
  }
  return <InvoiceView inv={q.data} />;
}

type OpenDialog = "void" | "delete" | "pay" | "issue" | null;

function InvoiceView({ inv }: { inv: AgencyInvoiceDetail }) {
  const t = useT(MSG);
  const tx = useTx();
  const lang = useLang();
  const router = useRouter();
  const toast = useToast();
  const qc = useQueryClient();
  const canWrite = useCan("agency_billing.write");
  const ref = inv.id;
  // AA-1216: Issue takes the next gap-free legal number and Remove drops a line; both stop at a confirm that names them.
  const [dialog, setDialog] = useState<OpenDialog>(null);
  const [removing, setRemoving] = useState<AgencyInvoiceLine | null>(null);
  const [due, setDue] = useState("");
  const close = () => setDialog(null);
  const refresh = () => qc.invalidateQueries({ queryKey: ["agency-billing"] });
  const done = (msg: string) => {
    toast.success(msg);
    refresh();
  };
  const fail = (e: unknown) => toast.error(errorText(e));
  const issue = useMutation({ mutationFn: () => agencyBillingApi.issue(ref, due || undefined), onSettled: close, onSuccess: (r) => {
    done(t("Issued as {0}", r.number));
    if (r.number) router.replace(`/agency-billing/invoices/${r.number}`);
  }, onError: fail });
  const voidIt = useMutation({ mutationFn: (reason: string) => agencyBillingApi.void(ref, reason), onSuccess: () => {
    close();
    done(t("Invoice voided"));
  }, onError: fail });
  const remove = useMutation({ mutationFn: () => agencyBillingApi.deleteDraft(ref), onSuccess: () => {
    done(t("Draft deleted"));
    router.replace("/agency-billing");
  }, onError: fail });
  const removeLine = useMutation({
    mutationFn: (n: number) => agencyBillingApi.removeLine(ref, n),
    onSettled: () => setRemoving(null),
    onSuccess: () => done(t("Line removed")),
    onError: fail,
  });
  const draft = inv.status === "draft";
  const editable = draft && canWrite;
  const title = inv.number ?? t("Draft {0}", tx(KIND_LABEL[inv.invoice_kind]).toLowerCase());
  return (
    <PageFrame
      title={tx(title)}
      description={`${inv.agency_name} · ${tx(KIND_LABEL[inv.invoice_kind])} · ${invoiceScope(inv, tx, lang)}`}
      breadcrumbs={[{ label: t("Agency billing"), href: "/agency-billing" }, { label: tx(title) }]}
      actions={
        canWrite ? (
          <span className="flex flex-wrap gap-2">
            {draft && <Button variant="ghost" onClick={() => setDialog("delete")}>{t("Delete draft")}</Button>}
            {draft && <IssueButton currency={inv.currency} busy={issue.isPending} onIssue={() => setDialog("issue")} />}
            {inv.status === "issued" && <Button variant="primary" onClick={() => setDialog("pay")}>{t("Record payment")}</Button>}
            {inv.status === "issued" && <Button variant="ghost" onClick={() => setDialog("void")}>{t("Void")}</Button>}
          </span>
        ) : undefined
      }
    >
      {/* The money comes first in the page, so a phone shows status and left to pay before the lines; from xl it is the
          right column. */}
      <div className="grid items-start gap-5 xl:grid-cols-[minmax(0,1fr)_340px]">
        <div className="flex min-w-0 flex-col gap-5 xl:col-start-2 xl:row-start-1" data-testid="invoice-rail">
          <MoneyRail inv={inv} />
        </div>
        <div className="flex min-w-0 flex-col gap-5 xl:col-start-1 xl:row-start-1">
          <InvoiceDocument inv={inv} onRemoveLine={editable ? setRemoving : null} />
          {editable && <DraftSection inv={inv} due={due} onDue={setDue} onChange={refresh} />}
          <StaffDetails inv={inv} canWrite={canWrite} onChange={refresh} />
          {(inv.reminders?.length ?? 0) > 0 && <RemindersSection reminders={inv.reminders ?? []} />}
        </div>
      </div>
      <ConfirmDialog
        open={dialog === "void"}
        onClose={close}
        onConfirm={(reason) => voidIt.mutate(reason)}
        title={t("Void {0}", inv.number ?? t("invoice"))}
        message={t("The number stays used; the billed items can be drafted again. Only an invoice without an approved payment is voided.")}
        confirmLabel={t("Void invoice")}
        destructive
        reason={{ label: t("Reason"), required: true, maxLength: 500 }}
        busy={voidIt.isPending}
      />
      <ConfirmDialog
        open={dialog === "delete"}
        onClose={close}
        onConfirm={() => remove.mutate()}
        title={t("Delete draft")}
        message={t("The draft holds no number; the next draft run can create it again.")}
        confirmLabel={t("Delete")}
        destructive
        busy={remove.isPending}
      />
      <IssueConfirm inv={inv} due={due} open={dialog === "issue"} busy={issue.isPending} onClose={close} onConfirm={() => issue.mutate()} />
      <RemoveLineConfirm inv={inv} line={removing} busy={removeLine.isPending} onClose={() => setRemoving(null)} onConfirm={(n) => removeLine.mutate(n)} />
      <RecordPaymentDrawer inv={inv} open={dialog === "pay"} onClose={close} onDone={refresh} />
    </PageFrame>
  );
}
