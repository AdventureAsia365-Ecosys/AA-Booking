"use client";
// app/(staff)/suppliers/_parts/ContractCommercialRules.tsx — AA-1355 (root ADR 0024, bk-087): the DMC commercial rules
// of a supplier contract (GET / PUT /booking/contracts/{id}/commercial-rules; supply.read / supply.write).
//
// - CommercialRulesFields: the five rules in the contract drawer of a draft. An empty field means the AA default of
//   Pricing > Policy (shown as the field's hint); the price hold has no default (the DMC must state it; its hint names
//   the agency hold after a price change that the API answers from Pricing > Policy).
// - CommercialRulesSummary: each rule as it applies (the contract's value or the AA default, with its source) and the
//   back-to-back warnings (the DMC gives AA less than AA gives an agency). Read only: the publish dialog and the
//   "Commercial rules" drawer of any contract. Warnings never block a publish.
//
// A draft's rules are saved with the contract (ContractDrawer); a second person publishes them with it, and a published
// contract's rules are fixed (new rules are a new contract).

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  suppliersApi,
  type CommercialRuleKey,
  type ContractRulesAnswer,
  type RuleSource,
  type RuleWarning,
} from "@/lib/api/suppliers";
import { RULE_KEYS, agencyHoldAfterChange, rulesChanged, rulesForm, valueText, type RulesForm } from "@/lib/contractCommercialRules";
import { Drawer, Input, Pill, Select, Skeleton } from "@/ui";
import { FormField, errorFor, inputCls } from "@/app/(staff)/_parts/FormField";
import type { Translator } from "@/ui/core/i18n";
import { useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { MSG } from "./ContractCommercialRules.messages";

type FieldErrors = Parameters<typeof errorFor>[0];
type T = Translator<(typeof MSG)["en"]>;

export type CommercialRulesState = ReturnType<typeof useCommercialRules>;

const LABEL: Record<CommercialRuleKey, keyof (typeof MSG)["en"]> = {
  request_answer_hours: "Answers a booking request within (hours)",
  auto_accept_full_confirm: "Accept a line when the DMC confirms every item",
  price_hold_hours: "Holds a new net it confirms for (hours)",
  surcharge_notice_days: "Announces a surcharge at least (days before the service)",
  surcharge_free_cancel_pct: "AA may cancel free above a surcharge of (%)",
};
const WARNING: Record<RuleWarning["code"], keyof (typeof MSG)["en"]> = {
  price_hold_not_stated: "No price hold stated: ask the DMC how long it holds a new net it confirms.",
  price_hold_short:
    "The DMC holds a new net for less time than an agency keeps its hold after a price change: the agency's hold ends with the DMC's.",
  answer_after_hold: "The DMC may answer after an agency's hold has ended.",
  surcharge_notice_short: "The DMC's surcharge notice is shorter than the notice AA owes an agency.",
  surcharge_free_cancel_above_agency:
    "AA may cancel this DMC free only above a higher surcharge than the agency's free cancel: a surcharge in between costs AA.",
};
const SOURCE: Record<RuleSource, { label: keyof (typeof MSG)["en"]; tone: "info" | "neutral" | "warning" }> = {
  contract: { label: "Contract", tone: "info" },
  default: { label: "AA default", tone: "neutral" },
  not_stated: { label: "Not stated", tone: "warning" },
};

/** A value with its unit, in the UI language ("—" when none). */
function shown(t: T, key: CommercialRuleKey, value: ContractRulesAnswer["resolved"][CommercialRuleKey]["value"]): string {
  const v = valueText(key, value);
  if (!v) return "—";
  if (key === "auto_accept_full_confirm") return v === "yes" ? t("Yes") : t("No");
  if (key === "surcharge_notice_days") return t("{0} days", v);
  if (key === "surcharge_free_cancel_pct") return t("{0} %", v);
  return t("{0} h", v);
}

/** The rules form of a contract (a new contract starts empty = every AA default). */
export function useCommercialRules(contract: { id: string } | undefined) {
  const contractId = contract?.id;
  const q = useQuery({
    queryKey: ["contract-rules", contractId],
    queryFn: () => suppliersApi.contractRules(contractId as string),
    enabled: Boolean(contractId),
  });
  const read = q.data?.rules ?? null;
  const [edit, setEdit] = useState<RulesForm | null>(null);
  const initial = rulesForm(read);
  const form = edit ?? initial;
  const dirty = edit !== null && rulesChanged(edit, initial);
  const set = (k: keyof RulesForm) => (v: string) => setEdit({ ...form, [k]: v });
  return { form, set, dirty, answer: q.data, ready: !contractId || q.isSuccess };
}

/** The five fields of a draft; the hint of each names the AA default it falls back to. */
export function CommercialRulesFields({ rules, fe }: { rules: Pick<CommercialRulesState, "form" | "set" | "ready" | "answer">; fe: FieldErrors }) {
  const t = useT(MSG);
  const { form, set, answer } = rules;
  if (!rules.ready) return <p className="text-type-small text-muted">{t("Loading the commercial rules…")}</p>;
  const hint = (key: CommercialRuleKey) => {
    const d = answer?.resolved[key]?.default ?? null;
    if (key === "price_hold_hours") {
      // The agency-side hold is a Pricing > Policy value (administrator-editable): name the one in force, never a literal.
      const after = agencyHoldAfterChange(answer);
      return after
        ? t("No AA default: the DMC must state it (agencies keep a hold {0} h after a price change).", after)
        : t("No AA default: the DMC must state it.");
    }
    return d === null ? t("Empty: the AA default (Pricing > Policy).") : t("Empty: the AA default, {0}.", shown(t, key, d));
  };
  const num = (key: Exclude<CommercialRuleKey, "auto_accept_full_confirm">, mode: "numeric" | "decimal") => (
    <FormField key={key} label={t(LABEL[key])} hint={hint(key)} error={errorFor(fe, key)}>
      <Input className={inputCls} inputMode={mode} value={form[key]} onChange={(e) => set(key)(e.target.value)} />
    </FormField>
  );
  return (
    <div className="flex flex-col gap-3" data-testid="contract-commercial-rules">
      <div>
        <p className="text-type-body font-medium text-ink">{t("Commercial rules")}</p>
        <p className="text-type-small text-muted">
          {t("What this DMC signed for answers, price changes and surcharges. Empty fields use the AA default; a second person publishes them with the contract.")}
        </p>
      </div>
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        {num("request_answer_hours", "numeric")}
        <FormField label={t(LABEL.auto_accept_full_confirm)} hint={hint("auto_accept_full_confirm")} error={errorFor(fe, "auto_accept_full_confirm")}>
          <Select className={inputCls} value={form.auto_accept_full_confirm} onChange={(e) => set("auto_accept_full_confirm")(e.target.value)}>
            <option value="">{t("AA default")}</option>
            <option value="yes">{t("Yes")}</option>
            <option value="no">{t("No, staff accept it")}</option>
          </Select>
        </FormField>
        {num("price_hold_hours", "numeric")}
        {num("surcharge_notice_days", "numeric")}
        {num("surcharge_free_cancel_pct", "decimal")}
      </div>
      {answer && answer.warnings.length > 0 && <RuleWarnings warnings={answer.warnings} />}
    </div>
  );
}

export function RuleWarnings({ warnings }: { warnings: RuleWarning[] }) {
  const t = useT(MSG);
  return (
    <ul className="flex flex-col gap-1 rounded-md border border-line p-3 text-xs text-body" aria-label={t("Back-to-back warnings")} data-testid="rule-warnings">
      {warnings.map((w) => (
        <li key={w.code} className="flex flex-wrap items-center gap-1.5">
          <Pill tone="warning" dot={false}>
            {t("Warning")}
          </Pill>
          <span className="min-w-0 break-words">{t(WARNING[w.code])}</span>
        </li>
      ))}
    </ul>
  );
}

/** Each rule as it applies to this contract, with its source, and the warnings (read only). */
export function CommercialRulesSummary({ contract }: { contract: { id: string } | null | undefined }) {
  const t = useT(MSG);
  const contractId = contract?.id;
  const q = useQuery({
    queryKey: ["contract-rules", contractId],
    queryFn: () => suppliersApi.contractRules(contractId as string),
    enabled: Boolean(contractId),
  });
  if (!contractId) return null;
  if (q.isLoading) return <Skeleton h={60} />;
  if (q.isError || !q.data) return <p className="text-xs text-muted">{t("The commercial rules could not be loaded.")}</p>;
  const r = q.data;
  return (
    <div className="mt-3 flex flex-col gap-2" data-testid="commercial-rules-summary">
      <p className="text-type-small font-medium text-ink">{t("Commercial rules")}</p>
      <dl className="grid grid-cols-1 gap-x-4 gap-y-1.5 rounded-md border border-line p-3 text-xs sm:grid-cols-[1fr_auto]">
        {RULE_KEYS.map((key) => {
          const rule = r.resolved[key];
          const src = SOURCE[rule.source];
          return (
            <div key={key} className="contents">
              <dt className="text-muted">{t(LABEL[key])}</dt>
              <dd className="flex items-center gap-1.5 text-body">
                <span className="tabular-nums">{shown(t, key, rule.value)}</span>
                <Pill tone={src.tone} dot={false}>
                  {t(src.label)}
                </Pill>
              </dd>
            </div>
          );
        })}
      </dl>
      {r.warnings.length > 0 ? (
        <RuleWarnings warnings={r.warnings} />
      ) : (
        <p className="text-xs text-muted">{t("The DMC covers what AA grants agencies by default.")}</p>
      )}
    </div>
  );
}

/** The read-only "Commercial rules" drawer of any contract (row menu of the Contracts table); nothing without one. */
export function CommercialRulesDrawer({ contract, onClose }: { contract: { id: string; title: string } | null; onClose: () => void }) {
  const t = useT(MSG);
  const tx = useTx();
  if (!contract) return null;
  return (
    <Drawer open onClose={onClose} title={t("Commercial rules: {0}", tx(contract.title))} testId="commercial-rules-drawer">
      <p className="text-type-small text-muted">
        {t("The rules that apply to booking requests sent to this DMC under this contract. A request keeps the rules it was sent under.")}
      </p>
      <CommercialRulesSummary contract={contract} />
    </Drawer>
  );
}
