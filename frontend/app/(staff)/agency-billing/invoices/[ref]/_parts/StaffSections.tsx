"use client";
// app/(staff)/agency-billing/invoices/[ref]/_parts/StaffSections.tsx — AA-1321: what only AA staff see and do on an
// agency invoice, under the document: the due date and adjustment lines of a draft, the legal VAT e-invoice number the
// accountant issued (recorded once), the payment terms basis, the void reason. The fields and rules are those of the
// former single page (AA-1037 R4).

import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { agencyBillingApi, type AgencyInvoiceDetail } from "@/lib/api/agencyBilling";
import { Button, DateField, Field, Input, Section, useToast } from "@/ui";
import { useT } from "@/ui/core/useI18n";
import { TermsBasisNote } from "../../../_parts/TermsBasisNote";
import { errorText } from "../../../_parts/shared";
import { MSG } from "../page.messages";

/** A draft's own inputs: an adjustment line (a contract price, a credit) and the due date Issue will send. */
export function DraftSection({ inv, due, onDue, onChange }: {
  inv: AgencyInvoiceDetail;
  due: string;
  onDue: (v: string) => void;
  onChange: () => void;
}) {
  const t = useT(MSG);
  const toast = useToast();
  const [line, setLine] = useState({ description: "", quantity: "1", unit_price: "" });
  const addLine = useMutation({
    mutationFn: () =>
      agencyBillingApi.addLine(inv.id, { description: line.description.trim(), quantity: line.quantity || "1", unit_price: line.unit_price }),
    onSuccess: () => {
      setLine({ description: "", quantity: "1", unit_price: "" });
      toast.success(t("Line added"));
      onChange();
    },
    onError: (e) => toast.error(errorText(e)),
  });
  return (
    <Section title={t("Before you issue")}>
      <div className="flex flex-wrap items-end gap-3">
        <Field label={t("Adjustment")}>
          <Input value={line.description} placeholder={t("Contract price, credit…")} onChange={(e) => setLine({ ...line, description: e.target.value })} />
        </Field>
        <Field label={t("Qty")}>
          <Input type="number" min={0.01} step="0.01" value={line.quantity} onChange={(e) => setLine({ ...line, quantity: e.target.value })} />
        </Field>
        <Field label={t("Unit price ({0})", inv.currency)} hint={t("Negative for a credit")}>
          <Input type="number" step="0.01" value={line.unit_price} onChange={(e) => setLine({ ...line, unit_price: e.target.value })} />
        </Field>
        <Button disabled={!line.description.trim() || line.unit_price === "" || addLine.isPending} onClick={() => addLine.mutate()}>
          {t("Add line")}
        </Button>
      </div>
      <div className="mt-3 flex flex-wrap items-end gap-3">
        <Field label={t("Due date (optional)")} hint={t("Empty: the agency's terms decide")}>
          <DateField value={due} onChange={onDue} />
        </Field>
      </div>
    </Section>
  );
}

function EInvoiceField({ inv, onChange }: { inv: AgencyInvoiceDetail; onChange: () => void }) {
  const t = useT(MSG);
  const toast = useToast();
  const [no, setNo] = useState("");
  const save = useMutation({
    mutationFn: () => agencyBillingApi.patch(inv.id, { e_invoice_no: no.trim() }),
    onSuccess: () => {
      toast.success(t("E-invoice number recorded"));
      onChange();
    },
    onError: (e) => toast.error(errorText(e)),
  });
  return (
    <div className="flex flex-wrap items-end gap-3">
      <Field label={t("VAT e-invoice number")} hint={t("The number from the e-invoice software; recorded once")}>
        <Input value={no} onChange={(e) => setNo(e.target.value)} />
      </Field>
      <Button disabled={!no.trim() || save.isPending} onClick={() => save.mutate()}>{t("Record")}</Button>
    </div>
  );
}

/** The recorded number, or the field that records it once. */
function EInvoiceNumber({ inv, canRecord, onChange }: { inv: AgencyInvoiceDetail; canRecord: boolean; onChange: () => void }) {
  const t = useT(MSG);
  if (canRecord && !inv.e_invoice_no) return <EInvoiceField inv={inv} onChange={onChange} />;
  return <p className="text-type-small">{t("VAT e-invoice no.")} <span className="font-semibold">{inv.e_invoice_no ?? "—"}</span></p>;
}

/** Staff-only facts of the invoice; nothing when there is none to show. */
export function StaffDetails({ inv, canWrite, onChange }: { inv: AgencyInvoiceDetail; canWrite: boolean; onChange: () => void }) {
  const t = useT(MSG);
  const numbered = inv.status === "issued" || inv.status === "paid";
  if (!numbered && ![inv.terms_basis, inv.void_reason, inv.e_invoice_no].some(Boolean)) return null;
  return (
    <Section title={t("Staff details")} description={t("Not on the invoice the agency sees.")} testId="invoice-staff-details">
      <div className="flex flex-col gap-3">
        {inv.void_reason && <p className="text-type-small">{t("Voided: {0}", inv.void_reason)}</p>}
        <EInvoiceNumber inv={inv} canRecord={numbered && canWrite} onChange={onChange} />
        <TermsBasisNote basis={inv.terms_basis} />
      </div>
    </Section>
  );
}
