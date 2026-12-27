"use client";
// app/(staff)/suppliers/_parts/ContractDrawer.tsx — New contract / Edit draft contract (AA-822, bk-008; ADR 0005
// decision 2). A contract holds a supplier's terms for a period: validity (open-ended when "valid to" is empty), the
// supplier currency (rates under it convert with the AA-810 FX rates), payment terms and cancellation policy. A new
// contract is a draft; only drafts are edited. Publishing is a separate step by a second person (maker-checker).
// AA-1361 (decision D4c): the structured payment terms (deposit %, deposit due days, balance or credit days) are edited
// here too (ContractPaymentTerms.tsx); the agency invoices of the bookings this contract prices follow them.
// AA-1355 (root ADR 0024): the DMC commercial rules (answer time, auto-accept, price hold, surcharge clause) too
// (ContractCommercialRules.tsx); an empty rule uses the AA default of Pricing > Policy.

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ApiError } from "@/lib/api/client";
import { suppliersApi, type ContractBody, type SupplierContract } from "@/lib/api/suppliers";
import { Input, Textarea, FormDrawer, useToast, DateField } from "@/ui";
import { FormField, errorFor, inputCls } from "@/app/(staff)/_parts/FormField";
import { textareaCls } from "@/app/(staff)/cases/_parts/fields";
import { supplierError } from "./shared";
import { useT } from "@/ui/core/useI18n";
import { MSG } from "./ContractDrawer.messages";
import { PaymentTermsFields, usePaymentTerms, type PaymentTerms } from "./ContractPaymentTerms";
import { payProblem, termsBody, type PayForm } from "@/lib/contractPaymentTerms";
import { MSG as PAY_MSG } from "./ContractPaymentTerms.messages";
import { CommercialRulesFields, useCommercialRules, type CommercialRulesState } from "./ContractCommercialRules";
import { MSG as RULES_MSG } from "./ContractCommercialRules.messages";
import { rulesBody, rulesProblem, type RulesForm } from "@/lib/contractCommercialRules";

interface ContractForm {
  title: string;
  valid_from: string;
  valid_to: string;
}

/** The first thing to fix before saving (the contract fields, the payment terms, then the commercial rules), in the UI
 * language. */
function useFirstProblem(): (form: ContractForm, currency: string, payf: PayForm, rulesf: RulesForm) => string | null {
  const t = useT(MSG);
  const tp = useT(PAY_MSG);
  const tr = useT(RULES_MSG);
  return (form, currency, payf, rulesf) => {
    if (!form.title.trim()) return t("Give the contract a title, for example “2027 rates”.");
    if (!form.valid_from) return t("Pick the first day the contract is valid.");
    if (form.valid_to && form.valid_to < form.valid_from) return t("“Valid to” is on or after “valid from”.");
    if (!/^[A-Z]{3}$/.test(currency)) return t("Currency is a 3-letter ISO code, e.g. VND, THB, USD.");
    const pay = payProblem(payf);
    if (pay) return tp(pay);
    const rules = rulesProblem(rulesf);
    return rules ? tr(rules) : null;
  };
}

/** Whether the contract form differs from the draft (a new contract: anything typed), or its payment terms changed. */
function formDirty(form: Record<string, string>, contract: SupplierContract | undefined, payDirty: boolean): boolean {
  if (payDirty) return true;
  if (!contract) return Object.values(form).some((v) => v.trim() !== "");
  return Object.entries(form).some(([k, v]) => v !== ((contract as unknown as Record<string, string | null>)[k] ?? ""));
}

/** Save the contract, then its payment terms when they changed (AA-1361), then its commercial rules when they changed
 * (AA-1355). The terms PUT replaces every structured field: the cancellation tiers and child % read with the form go
 * back unchanged; the rules PUT names the five rules only. */
async function saveContract(
  supplierRef: string,
  contract: SupplierContract | undefined,
  body: ContractBody,
  pay: Pick<PaymentTerms, "dirty" | "read" | "form">,
  rules: Pick<CommercialRulesState, "dirty" | "form">,
): Promise<SupplierContract> {
  const k = contract ? await suppliersApi.updateContract(contract.id, body) : await suppliersApi.createContract(supplierRef, body);
  if (pay.dirty) await suppliersApi.putContractTerms(k.id, termsBody(pay.read, pay.form));
  if (rules.dirty) await suppliersApi.putContractRules(k.id, rulesBody(rules.form));
  return k;
}

export function ContractDrawer({
  supplierRef,
  contract,
  onClose,
}: {
  supplierRef: string;
  /** A draft to edit; omitted for a new contract. */
  contract?: SupplierContract;
  onClose: () => void;
}) {
  const t = useT(MSG);
  const firstProblem = useFirstProblem();
  const pay = usePaymentTerms(contract);
  const rules = useCommercialRules(contract);
  const qc = useQueryClient();
  const toast = useToast();
  const [form, setForm] = useState({
    title: contract?.title ?? "",
    reference: contract?.reference ?? "",
    valid_from: contract?.valid_from ?? "",
    valid_to: contract?.valid_to ?? "",
    currency: contract?.currency ?? "",
    payment_terms: contract?.payment_terms ?? "",
    cancellation_policy: contract?.cancellation_policy ?? "",
    notes: contract?.notes ?? "",
  });
  const [localError, setLocalError] = useState<string | null>(null);
  const set = (k: keyof typeof form) => (v: string) => setForm((f) => ({ ...f, [k]: v }));
  const dirty = formDirty(form, contract, pay.dirty || rules.dirty);

  const save = useMutation({
    mutationFn: (body: ContractBody) => saveContract(supplierRef, contract, body, pay, rules),
    onSuccess: (k) => {
      qc.invalidateQueries({ queryKey: ["contract-terms"] });
      qc.invalidateQueries({ queryKey: ["contract-rules"] });
      qc.invalidateQueries({ queryKey: ["supplier"] });
      qc.invalidateQueries({ queryKey: ["suppliers"] });
      toast.success(contract ? t("Draft {0} saved.", k.title) : t("Contract {0} saved as a draft. A second person publishes it.", k.title));
      onClose();
    },
  });

  function submit() {
    const currency = form.currency.trim().toUpperCase();
    const problem = firstProblem(form, currency, pay.form, rules.form);
    if (problem) return setLocalError(problem);
    setLocalError(null);
    const clean = (v: string) => v.trim() || null;
    save.mutate({
      title: form.title.trim(),
      reference: clean(form.reference),
      valid_from: form.valid_from,
      valid_to: form.valid_to || null,
      currency,
      payment_terms: clean(form.payment_terms),
      cancellation_policy: clean(form.cancellation_policy),
      notes: clean(form.notes),
    });
  }

  const fe = save.error instanceof ApiError ? save.error.fieldErrors : [];
  return (
    <FormDrawer
      open
      onClose={onClose}
      title={contract ? t("Edit draft contract") : t("New contract")}
      submitLabel={contract ? t("Save draft") : t("Save as draft")}
      onSubmit={submit}
      busy={save.isPending}
      dirty={dirty}
      error={localError ?? (fe.length ? null : supplierError(save.error))}
      fieldErrors={fe}
    >
      <p className="text-type-small text-muted">
        {t("The supplier's terms for a period. It stays a draft until a second person publishes it; once published it is fixed, so new terms are a new contract.")}
      </p>
      <FormField label={t("Title")} required error={errorFor(fe, "title")}>
        <Input className={inputCls} maxLength={200} value={form.title} onChange={(e) => set("title")(e.target.value)} placeholder={t("e.g. 2027 rates")} />
      </FormField>
      <FormField label={t("Supplier reference")} hint={t("Their contract number or document name (no upload yet).")} error={errorFor(fe, "reference")}>
        <Input className={inputCls} maxLength={120} value={form.reference} onChange={(e) => set("reference")(e.target.value)} />
      </FormField>
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
        <FormField label={t("Valid from")} required error={errorFor(fe, "valid_from")}>
          <DateField className={inputCls} value={form.valid_from} onChange={(v) => set("valid_from")(v)} />
        </FormField>
        <FormField label={t("Valid to")} hint={t("Empty = open-ended.")} error={errorFor(fe, "valid_to")}>
          <DateField className={inputCls} value={form.valid_to} onChange={(v) => set("valid_to")(v)} />
        </FormField>
        <FormField label={t("Currency")} required hint={t("The supplier's currency.")} error={errorFor(fe, "currency")}>
          <Input
            className={`${inputCls} font-mono uppercase`}
            maxLength={3}
            value={form.currency}
            onChange={(e) => set("currency")(e.target.value.toUpperCase())}
            placeholder="VND"
          />
        </FormField>
      </div>
      <FormField label={t("Payment terms")} hint={t("Deposit, balance due, method.")} error={errorFor(fe, "payment_terms")}>
        <Textarea className={textareaCls} maxLength={2000} value={form.payment_terms} onChange={(e) => set("payment_terms")(e.target.value)} placeholder={t("e.g. 30% deposit on booking, balance 30 days before arrival")} />
      </FormField>
      <PaymentTermsFields pay={pay} fe={fe} />
      <FormField label={t("Cancellation policy")} error={errorFor(fe, "cancellation_policy")}>
        <Textarea className={textareaCls} maxLength={5000} value={form.cancellation_policy} onChange={(e) => set("cancellation_policy")(e.target.value)} placeholder={t("e.g. free until 30 days, 50% until 7 days, then 100%")} />
      </FormField>
      <CommercialRulesFields rules={rules} fe={fe} />
      <FormField label={t("Internal notes")} hint={t("Staff only.")} error={errorFor(fe, "notes")}>
        <Textarea className={textareaCls} maxLength={5000} value={form.notes} onChange={(e) => set("notes")(e.target.value)} />
      </FormField>
    </FormDrawer>
  );
}
