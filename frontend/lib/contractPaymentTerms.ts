// lib/contractPaymentTerms.ts — AA-1361 (business owner decision D4c): the pure part of the payment terms form of a
// supplier contract (app/(staff)/suppliers/_parts/ContractPaymentTerms.tsx): read the bk-060 terms into text fields,
// check them like the API does (app/supply/contract_terms.py parse) and build the PUT body, which replaces every
// structured field, so the cancellation tiers and child % read with the form go back unchanged. Tested by
// lib/contractPaymentTerms.test.mjs.
import type { ContractTerms } from "./api/suppliers";

export interface PayForm {
  deposit_pct: string;
  deposit_due_days: string;
  balance_due_days_before: string;
  credit_days_after: string;
}
const KEYS = ["deposit_pct", "deposit_due_days", "balance_due_days_before", "credit_days_after"] as const;

/** Whether the typed form differs from the terms read (blanks around a value do not count). */
export function payChanged(edit: PayForm, read: PayForm): boolean {
  return KEYS.some((k) => edit[k].trim() !== read[k]);
}
export const EMPTY_TERMS: ContractTerms = {
  cancellation_tiers: null,
  deposit_pct: null,
  deposit_due_days: null,
  balance_due_days_before: null,
  credit_days_after: null,
  child_pct: null,
};

const text = (v: string | number | null): string => (v === null ? "" : String(v));

export function payForm(terms: ContractTerms | null): PayForm {
  const t = terms ?? EMPTY_TERMS;
  return {
    deposit_pct: text(t.deposit_pct),
    deposit_due_days: text(t.deposit_due_days),
    balance_due_days_before: text(t.balance_due_days_before),
    credit_days_after: text(t.credit_days_after),
  };
}

const DAYS = /^\d{1,3}$/;
const PCT = /^\d{1,3}(\.\d{1,2})?$/;

export type PayProblem =
  | "Days are whole numbers from 0 to 365."
  | "The deposit is a % above 0, at most 100."
  | "A deposit needs both its % and the days after confirmation it is due."
  | "Fill either the balance before the service or the credit after it, not both.";

/** The first problem of the form as a message key, or null (the API checks the same, this only answers sooner). */
export function payProblem(f: PayForm): PayProblem | null {
  const days = [f.deposit_due_days, f.balance_due_days_before, f.credit_days_after].map((v) => v.trim());
  if (days.some((v) => v && (!DAYS.test(v) || Number(v) > 365))) return "Days are whole numbers from 0 to 365.";
  const pct = f.deposit_pct.trim();
  if (pct && (!PCT.test(pct) || Number(pct) <= 0 || Number(pct) > 100)) return "The deposit is a % above 0, at most 100.";
  if (!pct !== !days[0]) return "A deposit needs both its % and the days after confirmation it is due.";
  if (days[1] && days[2]) return "Fill either the balance before the service or the credit after it, not both.";
  return null;
}

/** The PUT body: the terms read with the form, the four payment fields from the form. */
export function termsBody(read: ContractTerms | null, f: PayForm): ContractTerms {
  const num = (v: string) => (v.trim() === "" ? null : Number(v.trim()));
  return {
    ...(read ?? EMPTY_TERMS),
    deposit_pct: f.deposit_pct.trim() || null,
    deposit_due_days: num(f.deposit_due_days),
    balance_due_days_before: num(f.balance_due_days_before),
    credit_days_after: num(f.credit_days_after),
  };
}
