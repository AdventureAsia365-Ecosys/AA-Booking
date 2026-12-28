"use client";
// app/(staff)/agency-billing/invoices/[ref]/_parts/RecordPaymentDrawer.tsx — records a payment on an issued agency
// invoice (maker; a second person approves it). One Idempotency-Key per payment: a retry after a lost answer is a
// replay (AA-1238). Moved out of page.tsx by AA-1321, unchanged.

import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import {
  AGENCY_PAYMENT_METHOD_LABEL,
  agencyBillingApi,
  type AgencyInvoiceDetail,
  type AgencyPaymentMethod,
} from "@/lib/api/agencyBilling";
import { ApiError } from "@/lib/api/client";
import { DateField, Field, FormDrawer, Input, Select, Textarea, useToast } from "@/ui";
import { useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { errorText, newKey } from "../../../_parts/shared";
import { MSG } from "../page.messages";

export function RecordPaymentDrawer({ inv, open, onClose, onDone }: { inv: AgencyInvoiceDetail; open: boolean; onClose: () => void; onDone: () => void }) {
  const t = useT(MSG);
  const tx = useTx();
  const toast = useToast();
  const left = (Number(inv.balance) - Number(inv.waiting)).toFixed(2);
  const empty = { amount: left, method: "bank_transfer" as AgencyPaymentMethod, received_on: new Date().toISOString().slice(0, 10), reference: "", document_ref: "", note: "" };
  // AA-1238: null until something is typed, so each opening starts from the invoice as it is now.
  const [typed, setForm] = useState<typeof empty | null>(null);
  const form = typed ?? empty;
  const [key, setKey] = useState(newKey);
  const save = useMutation({
    mutationFn: () =>
      agencyBillingApi.recordPayment(
        inv.id,
        {
          amount: form.amount,
          method: form.method,
          received_on: form.received_on,
          reference: form.reference.trim() || undefined,
          document_ref: form.document_ref.trim(),
          note: form.note.trim() || undefined,
        },
        key,
      ),
    onSuccess: () => {
      toast.success(t("Payment recorded; a second person approves it"));
      setForm(null);
      setKey(newKey());
      onDone();
      onClose();
    },
    onError: (e) => {
      // The answer of an earlier try may have been lost after it was recorded: show the invoice as it is now. The key
      // stays (an exact retry is a replay) until the server says it belongs to another payment.
      onDone();
      if (e instanceof ApiError && e.code === "idempotency_conflict") setKey(newKey());
    },
  });
  const conflict = save.error instanceof ApiError && save.error.code === "idempotency_conflict";
  const failed = save.isError ? errorText(save.error) : null;
  return (
    <FormDrawer
      open={open}
      onClose={() => {
        setForm(null);
        save.reset();
        onClose();
      }}
      title={t("Record payment · {0}", inv.number ?? "")}
      onSubmit={() => save.mutate()}
      submitLabel={t("Record payment")}
      busy={save.isPending}
      dirty={typed !== null && JSON.stringify(typed) !== JSON.stringify(empty)}
      error={conflict ? t("An earlier payment from this form was recorded. Check the payments of this invoice before you record this one too.") : failed}
    >
      <div className="flex flex-col gap-3">
        <Field label={t("Amount ({0})", inv.currency)} required hint={t("At most {0} is left to record", left)}>
          <Input type="number" min={0.01} step="0.01" value={form.amount} onChange={(e) => setForm({ ...form, amount: e.target.value })} />
        </Field>
        <Field label={t("Method")} required>
          <Select
            value={form.method}
            onChange={(e) => setForm({ ...form, method: e.target.value as AgencyPaymentMethod })}
            options={Object.entries(AGENCY_PAYMENT_METHOD_LABEL).map(([value, label]) => ({ value, label: tx(label) }))}
          />
        </Field>
        <Field label={t("Received on")} required>
          <DateField value={form.received_on} onChange={(received_on) => setForm({ ...form, received_on })} />
        </Field>
        <Field label={t("Bank or receipt reference")}>
          <Input value={form.reference} onChange={(e) => setForm({ ...form, reference: e.target.value })} />
        </Field>
        <Field label={t("Evidence")} required hint={t("Bank statement line, slip or receipt number; never a card number")}>
          <Input value={form.document_ref} onChange={(e) => setForm({ ...form, document_ref: e.target.value })} />
        </Field>
        <Field label={t("Note")}>
          <Textarea value={form.note} onChange={(e) => setForm({ ...form, note: e.target.value })} />
        </Field>
      </div>
    </FormDrawer>
  );
}
