// lib/contractCommercialRules.ts — AA-1355 (root ADR 0024, bk-087): the pure part of the DMC commercial rules form of
// a supplier contract (app/(staff)/suppliers/_parts/ContractCommercialRules.tsx): read the stored rules into text
// fields, check them like the API does (app/terms/registry.py parse_value), build the PUT body (every rule; an empty
// field = the AA default) and show a resolved value. Tested by lib/contractCommercialRules.test.mjs.
import type { CommercialRuleKey, CommercialRules, ContractRulesAnswer, ResolvedRule } from "./api/suppliers";

/** The text form: numbers as typed, the auto-accept as "" (the AA default), "yes" or "no". */
export interface RulesForm {
  request_answer_hours: string;
  auto_accept_full_confirm: "" | "yes" | "no";
  price_hold_hours: string;
  surcharge_notice_days: string;
  surcharge_free_cancel_pct: string;
}
export const RULE_KEYS = [
  "request_answer_hours",
  "auto_accept_full_confirm",
  "price_hold_hours",
  "surcharge_notice_days",
  "surcharge_free_cancel_pct",
] as const satisfies readonly CommercialRuleKey[];

export const EMPTY_RULES: CommercialRules = {
  request_answer_hours: null,
  auto_accept_full_confirm: null,
  price_hold_hours: null,
  surcharge_notice_days: null,
  surcharge_free_cancel_pct: null,
};

const text = (v: number | string | null): string => (v === null ? "" : String(v));

export function rulesForm(rules: CommercialRules | null): RulesForm {
  const r = rules ?? EMPTY_RULES;
  return {
    request_answer_hours: text(r.request_answer_hours),
    auto_accept_full_confirm: r.auto_accept_full_confirm === null ? "" : r.auto_accept_full_confirm ? "yes" : "no",
    price_hold_hours: text(r.price_hold_hours),
    surcharge_notice_days: text(r.surcharge_notice_days),
    surcharge_free_cancel_pct: text(r.surcharge_free_cancel_pct),
  };
}

/** Whether the typed form differs from the rules read (blanks around a value do not count). */
export function rulesChanged(edit: RulesForm, read: RulesForm): boolean {
  return RULE_KEYS.some((k) => edit[k].trim() !== read[k]);
}

export type RulesProblem =
  | "Hours are whole numbers from 1 to 720."
  | "Notice days are whole numbers from 0 to 365."
  | "The surcharge % is above 0, at most 100, with at most 2 decimals.";

const WHOLE = /^\d{1,4}$/;
const PCT = /^\d{1,3}(\.\d{1,2})?$/;

/** The first problem of the form as a message key, or null (the API checks the same, this only answers sooner). */
export function rulesProblem(f: RulesForm): RulesProblem | null {
  const hours = [f.request_answer_hours, f.price_hold_hours].map((v) => v.trim());
  if (hours.some((v) => v && (!WHOLE.test(v) || Number(v) < 1 || Number(v) > 720))) return "Hours are whole numbers from 1 to 720.";
  const notice = f.surcharge_notice_days.trim();
  if (notice && (!WHOLE.test(notice) || Number(notice) > 365)) return "Notice days are whole numbers from 0 to 365.";
  const pct = f.surcharge_free_cancel_pct.trim();
  if (pct && (!PCT.test(pct) || Number(pct) <= 0 || Number(pct) > 100)) {
    return "The surcharge % is above 0, at most 100, with at most 2 decimals.";
  }
  return null;
}

/** The PUT body: every rule from the form, an empty field null (= the AA default). */
export function rulesBody(f: RulesForm): CommercialRules {
  const num = (v: string) => (v.trim() === "" ? null : Number(v.trim()));
  return {
    request_answer_hours: num(f.request_answer_hours),
    auto_accept_full_confirm: f.auto_accept_full_confirm === "" ? null : f.auto_accept_full_confirm === "yes",
    price_hold_hours: num(f.price_hold_hours),
    surcharge_notice_days: num(f.surcharge_notice_days),
    surcharge_free_cancel_pct: f.surcharge_free_cancel_pct.trim() || null,
  };
}

/** A rule value for display without its unit: a yes/no for the auto-accept, a number otherwise, "" when none. */
export function valueText(key: CommercialRuleKey, value: ResolvedRule["value"]): string {
  if (value === null) return "";
  if (key === "auto_accept_full_confirm") return value ? "yes" : "no";
  if (key === "surcharge_free_cancel_pct") return String(Number(value));
  return String(value);
}

/** The hours an agency keeps its hold after a price change (the Pricing > Policy value the API answers), as text for
 * the price-hold hint, or "" when the answer has none: the hint then names no number (never one of its own). */
export function agencyHoldAfterChange(answer: Pick<ContractRulesAnswer, "agency_defaults"> | undefined): string {
  const v = answer?.agency_defaults?.b2b_hold_after_price_change_hours;
  return typeof v === "number" && Number.isFinite(v) ? String(v) : "";
}
