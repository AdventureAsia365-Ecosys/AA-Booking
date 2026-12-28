"use client";
// app/(staff)/agency-billing/invoices/[ref]/_parts/InvoiceConfirms.tsx — the Issue button and the confirms of a draft
// agency invoice (AA-1216, AA-1219; moved out of page.tsx by AA-1321, unchanged).

import { KIND_LABEL, type AgencyInvoiceDetail, type AgencyInvoiceLine } from "@/lib/api/agencyBilling";
import { Button, ConfirmDialog, DateText, Money } from "@/ui";
import { currencyNotEnabled } from "@/ui/core/currency";
import { useEnabledCurrencies } from "@/ui/core/useEnabledCurrencies";
import { useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { MSG } from "../page.messages";

/** AA-1219: a draft in a currency the platform has not enabled is not issued (the API refuses it too). */
export function IssueButton({ currency, busy, onIssue }: { currency: string; busy: boolean; onIssue: () => void }) {
  const t = useT(MSG);
  const closed = currencyNotEnabled(currency, useEnabledCurrencies());
  const why = closed ? t("{0} is not an enabled currency: this draft cannot be issued.", currency) : undefined;
  return (
    <Button variant="primary" disabled={busy || closed} title={why} onClick={onIssue}>
      {t("Issue invoice")}
    </Button>
  );
}

/** AA-1216: Issue takes the next gap-free number and freezes the document; the confirm names the agency, total, due. */
export function IssueConfirm({ inv, due, open, busy, onClose, onConfirm }: {
  inv: AgencyInvoiceDetail;
  due: string;
  open: boolean;
  busy: boolean;
  onClose: () => void;
  onConfirm: () => void;
}) {
  const t = useT(MSG);
  const tx = useTx();
  return (
    <ConfirmDialog
      open={open}
      onClose={onClose}
      onConfirm={onConfirm}
      title={t("Issue {0} to {1}", tx(KIND_LABEL[inv.invoice_kind]).toLowerCase(), inv.agency_name)}
      message={
        <>
          <span className="block">
            {t("Total")} <Money amount={inv.total} currency={inv.currency} strong />
            {" · "}
            {due ? <>{t("Due")} <DateText value={due} /></> : t("Due date from the agency's payment terms")}
          </span>
          <span className="mt-2 block">
            {t("Issuing takes the next gap-free invoice number and freezes the issuer, bill-to and tax rule. It cannot be undone: a mistake can only be voided, and the number stays used.")}
          </span>
        </>
      }
      confirmLabel={t("Issue invoice")}
      busy={busy}
      testId="confirm-issue-invoice"
    />
  );
}

/** AA-1216: Remove drops a line from the draft; the confirm names the line and its amount. */
export function RemoveLineConfirm({ inv, line, busy, onClose, onConfirm }: {
  inv: AgencyInvoiceDetail;
  line: AgencyInvoiceLine | null;
  busy: boolean;
  onClose: () => void;
  onConfirm: (lineNo: number) => void;
}) {
  const t = useT(MSG);
  return (
    <ConfirmDialog
      open={line !== null}
      onClose={onClose}
      onConfirm={() => line && onConfirm(line.line_no)}
      title={t("Remove line {0}", line?.line_no ?? "")}
      message={
        line ? (
          <>
            <span className="block">
              “{line.description}” · <Money amount={line.amount} currency={inv.currency} />
            </span>
            <span className="mt-2 block">
              {t("The line leaves this draft. A billed item comes back on the next draft run; an adjustment is gone and must be added again.")}
            </span>
          </>
        ) : null
      }
      confirmLabel={t("Remove line")}
      destructive
      busy={busy}
      testId="confirm-remove-line"
    />
  );
}
