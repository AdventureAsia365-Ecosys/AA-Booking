"use client";
// app/(staff)/suppliers/_parts/ContractPaymentTerms.tsx — AA-1361 (business owner decision D4c: the deposit deadline
// follows the DMC and AA applies it again to the agency): the structured payment terms of a draft contract in the
// contract drawer (bk-060 booking.supplier_contract_terms, PUT /booking/contracts/{id}/terms, supply.write).
//
// - Deposit % with the days after the supplier confirms it is due (both or neither);
// - then either the balance N days before the service, or the whole amount on credit N days after it (never both).
//
// For every booking priced by this contract, the agency invoices take the deposit %, its due day and the balance date
// from these fields (the strictest when several contracts); empty fields leave the AA default (the agency's terms,
// Pricing > Policy). The PUT replaces the whole terms, so the cancellation tiers and child % read with the form are
// sent back unchanged. The free-text "Payment terms" field of the contract stays the supplier's wording.

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { suppliersApi } from "@/lib/api/suppliers";
import { payChanged, payForm, type PayForm } from "@/lib/contractPaymentTerms";
import { Input } from "@/ui";
import { FormField, errorFor, inputCls } from "@/app/(staff)/_parts/FormField";
import { useT } from "@/ui/core/useI18n";
import { MSG } from "./ContractPaymentTerms.messages";

type FieldErrors = Parameters<typeof errorFor>[0];

export type PaymentTerms = ReturnType<typeof usePaymentTerms>;

/** The payment form of a contract (a new contract starts empty): the values, a setter, whether it changed. */
export function usePaymentTerms(contract: { id: string } | undefined) {
  const contractId = contract?.id;
  const q = useQuery({
    queryKey: ["contract-terms", contractId],
    queryFn: () => suppliersApi.contractTerms(contractId as string),
    enabled: Boolean(contractId),
  });
  const read = q.data?.terms ?? null;
  const [edit, setEdit] = useState<PayForm | null>(null);
  const form = edit ?? payForm(read);
  const initial = payForm(read);
  const dirty = edit !== null && payChanged(edit, initial);
  const set = (k: keyof PayForm) => (v: string) => setEdit({ ...form, [k]: v });
  return { form, set, dirty, read, ready: !contractId || q.isSuccess };
}

/** The four fields; while the stored terms load, a note instead (typing before they arrive would send the tiers and
 * child % back empty). */
export function PaymentTermsFields({ pay, fe }: { pay: Pick<PaymentTerms, "form" | "set" | "ready">; fe: FieldErrors }) {
  const t = useT(MSG);
  const { form, set } = pay;
  if (!pay.ready) return <p className="text-type-small text-muted">{t("Loading the payment terms…")}</p>;
  return (
    <div className="flex flex-col gap-2" data-testid="contract-payment-terms">
      <p className="text-type-small text-muted">
        {t("When this contract prices a booking, the agency's deposit and balance dates follow these fields (the strictest when several suppliers). Empty: the AA default.")}
      </p>
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <FormField label={t("Deposit %")} error={errorFor(fe, "deposit_pct")}>
          <Input className={inputCls} inputMode="decimal" value={form.deposit_pct} onChange={(e) => set("deposit_pct")(e.target.value)} placeholder="30" />
        </FormField>
        <FormField label={t("Deposit due (days after the supplier confirms)")} error={errorFor(fe, "deposit_due_days")}>
          <Input className={inputCls} inputMode="numeric" value={form.deposit_due_days} onChange={(e) => set("deposit_due_days")(e.target.value)} placeholder="7" />
        </FormField>
        <FormField label={t("Balance due (days before the service)")} error={errorFor(fe, "balance_due_days_before")}>
          <Input className={inputCls} inputMode="numeric" value={form.balance_due_days_before} onChange={(e) => set("balance_due_days_before")(e.target.value)} placeholder="30" />
        </FormField>
        <FormField label={t("Or on credit (days after the service)")} error={errorFor(fe, "credit_days_after")}>
          <Input className={inputCls} inputMode="numeric" value={form.credit_days_after} onChange={(e) => set("credit_days_after")(e.target.value)} />
        </FormField>
      </div>
    </div>
  );
}
