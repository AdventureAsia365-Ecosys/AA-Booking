"use client";
// app/(staff)/suppliers/_parts/QuickAddDmcDrawer.tsx — AA-1381: "Quick add DMC", a new DMC from five fields (company
// name, country, contact e-mail, currency, payment terms) instead of the full supplier form or the supplier pack.
// POST suppliers/quick-add creates the DMC waiting for activation (category dmc) and its draft of package prices in the
// currency, with the payment terms on that draft (GET suppliers/quick-add/options: the supplier cost currencies and the
// active payment bases the contract terms take; their labels come from the administrator's profile choices). A second
// person activates the DMC and publishes the draft. QuickAddDmcButton is the page action (supply.write only).

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import { DEPOSIT_BASIS, packagePriceApi, type QuickAddBody } from "@/lib/api/packagePrice";
import { Button, Field, FormDrawer, Input, Select, fieldName, useCan, useToast, useChanged } from "@/ui";
import { useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { ApiError } from "@/lib/api/client";
import { useCountries } from "@/app/(staff)/cases/_parts/CountryPicker";
import { useProfileOptions } from "./SupplierLegalTerms";
import { MSG } from "./QuickAddDmcDrawer.messages";

interface QuickState {
  company_name: string;
  country_code: string;
  contact_email: string;
  currency: string;
  basis: string;
  deposit_percent: string;
  due_days: string;
}

const EMPTY: QuickState = { company_name: "", country_code: "", contact_email: "", currency: "", basis: "", deposit_percent: "", due_days: "" };

const num = (s: string) => (s.trim() === "" ? null : Number(s));

/** The POST body; null when one of the five fields is empty. */
export function quickBody(s: QuickState, fallbackCurrency: string): QuickAddBody | null {
  const currency = s.currency || fallbackCurrency;
  if (!s.company_name.trim() || !s.country_code || !s.contact_email.trim() || !currency || !s.basis) return null;
  return {
    company_name: s.company_name.trim(),
    country_code: s.country_code,
    contact_email: s.contact_email.trim(),
    currency,
    payment_terms: { basis: s.basis, deposit_percent: s.basis === DEPOSIT_BASIS ? num(s.deposit_percent) : null, due_days: num(s.due_days) },
  };
}

function TermsFields({ s, set, bases }: { s: QuickState; set: (p: Partial<QuickState>) => void; bases: string[] }) {
  const t = useT(MSG);
  const { label } = useProfileOptions();
  return (
    <>
      <Field label={t("Payment terms")}>
        <Select
          value={s.basis}
          onChange={(e) => set({ basis: e.target.value })}
          options={[{ value: "", label: t("Pick the payment terms") }, ...bases.map((b) => ({ value: b, label: label("terms_basis", b) }))]}
        />
      </Field>
      <div className="grid grid-cols-2 gap-3">
        {s.basis === DEPOSIT_BASIS && (
          <Field label={t("Deposit %")}>
            <Input inputMode="decimal" value={s.deposit_percent} onChange={(e) => set({ deposit_percent: e.target.value })} />
          </Field>
        )}
        <Field label={t("Due days")} hint={t("Days before the service (prepayment, deposit) or after it (after service, statement).")}>
          <Input inputMode="numeric" value={s.due_days} onChange={(e) => set({ due_days: e.target.value })} />
        </Field>
      </div>
    </>
  );
}

function useQuickAdd(s: QuickState, currency: string, onClose: () => void, onAdded?: (code: string) => void) {
  const t = useT(MSG);
  const tx = useTx();
  const qc = useQueryClient();
  const toast = useToast();
  return useMutation({
    mutationFn: () => {
      const body = quickBody(s, currency);
      if (!body) throw new Error(t("Fill the five fields."));
      return packagePriceApi.quickAdd(body);
    },
    onSuccess: (out) => {
      qc.invalidateQueries({ queryKey: ["suppliers"] });
      toast.success(t("DMC {0} added, waiting for activation, with its draft “{1}”.", out.supplier.code, tx(out.contract.title)));
      onAdded?.(out.supplier.code);
      onClose();
    },
  });
}

function errorsOf(error: unknown) {
  return {
    message: error instanceof Error ? error.message : null,
    fields: error instanceof ApiError ? error.fieldErrors.filter((f) => fieldName(f)) : [],
  };
}

export function QuickAddDmcDrawer({ onClose, onAdded }: { onClose: () => void; onAdded?: (code: string) => void }) {
  const t = useT(MSG);
  const countries = useCountries();
  const options = useQuery({ queryKey: ["suppliers", "quick-add", "options"], queryFn: packagePriceApi.quickAddOptions, staleTime: 60_000 });
  const [s, setS] = useState<QuickState>(EMPTY);
  const changed = useChanged(s);
  const set = (p: Partial<QuickState>) => setS({ ...s, ...p });
  const currencies = options.data?.currencies ?? [];
  const currency = s.currency || currencies[0] || "";
  const add = useQuickAdd(s, currency, onClose, onAdded);
  const errors = errorsOf(add.error);
  return (
    <FormDrawer
      open
      onClose={onClose}
      title={t("Quick add DMC")}
      submitLabel={t("Add DMC")}
      onSubmit={() => add.mutate()}
      busy={add.isPending}
      dirty={changed}
      error={errors.message}
      fieldErrors={errors.fields}
      width={520}
    >
      <p className="text-sm text-muted">
        {t("Five fields for a new DMC. It is created waiting for activation (a second person activates it), with a draft of package prices in its currency and payment terms, ready for the tours' package prices.")}
      </p>
      <Field label={t("Company name")}>
        <Input maxLength={200} value={s.company_name} onChange={(e) => set({ company_name: e.target.value })} data-testid="quick-add-name" />
      </Field>
      <Field label={t("Country")}>
        <Select
          value={s.country_code}
          onChange={(e) => set({ country_code: e.target.value })}
          options={[{ value: "", label: t("Pick a country") }, ...(countries.data?.items ?? []).map((c) => ({ value: c.iso2, label: c.name }))]}
        />
      </Field>
      <Field label={t("Contact e-mail")}>
        <Input type="email" maxLength={254} value={s.contact_email} onChange={(e) => set({ contact_email: e.target.value })} />
      </Field>
      <Field label={t("Currency")} hint={t("The currency of the DMC's prices.")}>
        <Select value={currency} onChange={(e) => set({ currency: e.target.value })} options={currencies.map((c) => ({ value: c, label: c }))} />
      </Field>
      <TermsFields s={s} set={set} bases={options.data?.bases ?? []} />
    </FormDrawer>
  );
}

/** The page action (supply.write: adding a supplier is contracting's work); `onAdded` gets the new DMC's code. */
export function QuickAddDmcButton({ onAdded, size }: { onAdded?: (code: string) => void; size?: "sm" | "md" }) {
  const t = useT(MSG);
  const canWrite = useCan("supply.write");
  const router = useRouter();
  const [open, setOpen] = useState(false);
  if (!canWrite) return null;
  return (
    <>
      <Button variant="secondary" size={size} onClick={() => setOpen(true)} testId="quick-add-dmc-open">
        <Plus size={size === "sm" ? 13 : 15} /> {t("Quick add DMC")}
      </Button>
      {open && <QuickAddDmcDrawer onClose={() => setOpen(false)} onAdded={onAdded ?? ((code) => router.push(`/suppliers/${encodeURIComponent(code)}`))} />}
    </>
  );
}
