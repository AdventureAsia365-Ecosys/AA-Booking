"use client";
// app/(staff)/pricing/policy/_parts/ChangeDrawer.tsx — the "Change" drawer of Pricing → Policy (AA-1091; moved out of
// PolicyView.tsx in S280). New value, effective day, required reason, submit now or save a draft.
//
// S280 (AA-1096 settings UI audit): the API compares a proposal with the value in force on its effective day, so the
// drawer shows and pre-fills that value (the version in force or a scheduled one starting by then), lists the
// scheduled changes and warns when one starts later and will replace this change. The allowed range carries its unit,
// the bound against another parameter is written out with that parameter's label and value on the day, and both are
// checked before sending; every API error is shown in the page's language.
// AA-1241 (S300 UI audit P2-08, decision D4): the Booking ProposeFormDrawer, the one maker-checker style of Pricing.
// The old "Save" button with a "submit now" checkbox is now two buttons: "Submit for approval" (submit) and "Save as
// draft" (no submit), the reason is the drawer's required reason field, and "What changes" shows the value on the day
// against the typed one. Same API call (POST /pricing/policy with `submit`), no contract change.
// AA-1320: the new value has one typed editor per parameter type (PolicyValueField.tsx); no list or map is typed as text.

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { policyParamsApi, textToValue, valueToText, type ParamValue, type PolicyParam } from "@/lib/api/policyParams";
import { allAmountsTyped, withEveryOther } from "@/lib/policyValueEdit";
import { boundProblem, crossHolds, scheduledAfter, valueOn } from "@/lib/policyEdit";
import { DateField, defaultCurrency, Field, ProposeFormDrawer, useEnabledCurrencies, useT, useToast } from "@/ui";
import { M, type MessageKey } from "./messages";
import { GuideDetails } from "./PolicyGuide";
import { PolicyValueField, useClosedCurrencies } from "./PolicyValueField";
import { crossText, errorText, rangeText, useLabel, useShow, type T } from "./policyUi";

function todayUtc(): string {
  return new Date().toISOString().slice(0, 10);
}

/** The types typed into one box: their text reads as typed while it is not a value yet. */
const ONE_BOX: ReadonlySet<PolicyParam["type"]> = new Set(["integer", "decimal"]);

/** The field hint: the allowed range with its unit, then the cross bound. */
function valueHint(t: T, p: PolicyParam, cross: string | null): string | undefined {
  const range = p.type === "amount_map" ? rangeText(t, { ...p, choices: [] }) : rangeText(t, p);
  const parts: string[] = [];
  if (range && p.type !== "currency_map") parts.push(t("fieldValueHint", range) as string);
  if (cross) parts.push(t("crossHint", cross) as string);
  return parts.length ? parts.join(" ") : undefined;
}

/** The refusal of a number outside the allowed range; null when inside. */
function rangeProblem(t: T, p: PolicyParam, value: ParamValue): string | null {
  const bound = boundProblem(p, value);
  if (!bound) return null;
  return (bound === "min" ? t("errMin", p.minimum ?? "") : t("errMax", p.maximum ?? "")) as string;
}

/** Why the typed text is no value: one box in the wrong form, amounts all filled in but not all numbers, or a row that
 *  is not finished. */
function shapeProblem(p: PolicyParam, text: string): MessageKey {
  if (ONE_BOX.has(p.type)) return "invalidValue";
  return p.type === "amount_map" && allAmountsTyped(text, p.choices) ? "invalidAmount" : "incompleteValue";
}

/** The local refusal of a typed value (shape, closed currency, range, cross bound), in the page's language; null when it
 *  may be sent. */
function localProblem(t: T, p: PolicyParam, text: string, value: ParamValue | null, closed: string[], other: ParamValue | null | undefined,
  cross: string | null): string | null {
  if (value === null) return t(shapeProblem(p, text)) as string;
  if (closed.length) return t("errCurrencyClosed", closed.join(", ")) as string;
  const outside = rangeProblem(t, p, value);
  if (outside) return outside;
  if (p.cross_bound && cross && !crossHolds(p.cross_bound.relation, value, other)) return t("errCross", cross) as string;
  return null;
}

function ScheduledNotes({ param, day }: { param: PolicyParam; day: string }) {
  const t = useT(M);
  const show = useShow();
  if (!param.scheduled.length) return null;
  const later = scheduledAfter(param, day)[0];
  return (
    <div className="flex flex-col gap-1 text-type-small" data-testid="policy-change-scheduled">
      <span className="font-medium text-ink">{t("scheduledListTitle")}</span>
      <ul className="flex flex-col gap-0.5 text-body">
        {scheduledAfter(param, "").map((v) => (
          <li key={v.id}>{t("scheduledChange", show(param, v.value), v.effective_from)}</li>
        ))}
      </ul>
      {later && <p className="text-warning">{t("scheduledLater", show(param, later.value), later.effective_from)}</p>}
    </div>
  );
}

/** "What changes": the value on the effective day against the typed one (as typed while it does not parse yet). */
function changePreview(t: T, show: ReturnType<typeof useShow>, param: PolicyParam, onDay: ParamValue | undefined,
  text: string, effective: string) {
  const typed = textToValue(text, param.type);
  const typing = ONE_BOX.has(param.type) ? text : (t("incompleteShort") as string);
  return {
    before: { value: show(param, onDay) },
    after: { value: typed === null ? typing : show(param, typed), effective_from: effective },
    fieldLabels: { value: t("fieldValue") as string, effective_from: t("fieldEffective") as string },
  };
}

export function ChangeDrawer({ param, items, onClose }: { param: PolicyParam; items: PolicyParam[]; onClose: () => void }) {
  const t = useT(M);
  const show = useShow();
  const label = useLabel()(param);
  const qc = useQueryClient();
  const toast = useToast();
  const closedCurrencies = useClosedCurrencies();
  const [effective, setEffective] = useState(todayUtc());
  const onDay = valueOn(param, effective);
  const dayValue = onDay?.value;
  const [otherCurrency] = useState(defaultCurrency(useEnabledCurrencies()));
  // The text the editor starts from on a day: a country map always holds its row of every other country.
  const startText = (value: ParamValue | undefined) => {
    const stored = valueToText(value, param.type);
    return param.type === "currency_map" ? withEveryOther(stored, otherCurrency) : stored;
  };
  const [text, setText] = useState(startText(dayValue));
  const [error, setError] = useState<string | null>(null);
  // A new day pre-fills the value on that day, unless the maker already typed another value.
  const changeDay = (day: string) => {
    if (text === startText(dayValue)) setText(startText(valueOn(param, day)?.value));
    setEffective(day);
  };
  const cross = crossText(t, show, param.cross_bound, items, effective);
  const other = param.cross_bound ? valueOn(items.find((i) => i.key === param.cross_bound?.key) ?? { current: null, scheduled: [] }, effective)?.value : null;
  const save = useMutation({
    mutationFn: ({ reason, submit }: { reason: string; submit: boolean }) => {
      const value = textToValue(text, param.type);
      const problem = localProblem(t, param, text, value, closedCurrencies(param, value), other, cross);
      if (problem || value === null) throw new Error(problem ?? (t("invalidValue") as string));
      return policyParamsApi.propose({ key: param.key, value, effective_from: effective, reason, submit });
    },
    onSuccess: (v) => {
      qc.invalidateQueries({ queryKey: ["pricing", "policy"] });
      toast.success(t("saved", t(`status_${v.status}` as MessageKey) as string) as string);
      onClose();
    },
    onError: (err) => setError(errorText(t, err, { param, step: "propose" })),
  });
  const send = (submit: boolean) => ({ reason }: { reason: string }) => {
    setError(null);
    save.mutate({ reason, submit });
  };
  return (
    <ProposeFormDrawer
      onClose={onClose}
      title={t("drawerTitle", label) as string}
      objectLabel={t("colParam") as string}
      object={label}
      change={changePreview(t, show, param, dayValue, text, effective)}
      reason={{ required: true, label: t("fieldReason") as string, placeholder: t("fieldReasonHint") as string, maxLength: 300 }}
      onSubmit={send(true)}
      onSaveDraft={send(false)}
      busy={save.isPending}
      dirty={text !== startText(dayValue)}
      error={error}
    >
      <div className="flex flex-col gap-4" data-testid="policy-change-drawer">
        <GuideDetails param={param} testId="policy-change-guide" />
        <p className="text-type-small text-body" data-testid="policy-change-current">
          {t("currentIs", show(param, param.current?.value))}
          {onDay && onDay.id !== param.current?.id ? ` · ${t("valueOnDay", effective, show(param, onDay.value))}` : ""}
        </p>
        <ScheduledNotes param={param} day={effective} />
        <PolicyValueField param={param} text={text} setText={setText} hint={valueHint(t, param, cross)} />
        <Field label={t("fieldEffective")} required hint={t("fieldEffectiveHint") as string}>
          <DateField value={effective} onChange={changeDay} min={todayUtc()} />
        </Field>
      </div>
    </ProposeFormDrawer>
  );
}
