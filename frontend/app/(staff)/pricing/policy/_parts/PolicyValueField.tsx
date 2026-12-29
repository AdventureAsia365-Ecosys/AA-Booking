"use client";
// app/(staff)/pricing/policy/_parts/PolicyValueField.tsx — AA-1320: one typed editor per parameter type in the Change
// drawer of Pricing → Policy (before it: a text box with a comma format for every number, list and map).
//
// Every editor reads and writes the drawer's one text, in the encoding of valueToText / textToValue, so the dirty check,
// the preview and the request stay as they were. A row that is not complete is written so that textToValue refuses it
// (lib/policyValueEdit.ts). EDITORS is exhaustive over ParamType: a new type does not compile without an editor.

import { useEffect, useRef, useState, type ComponentType, type FormEvent, type KeyboardEvent, type ReactNode } from "react";
import { X } from "lucide-react";
import type { ParamType, PolicyParam } from "@/lib/api/policyParams";
import {
  addBand, addItem, bandStarts, closedCurrencies, dayText, decimalPoint, EVERY_OTHER, keyedByCurrency, readBands, readList,
  readPairs, removeBand, setAmount, setBand, shownDay, toggleCode, writeList, writePairs, type ItemProblem, type ListType, type Pair,
} from "@/lib/policyValueEdit";
import {
  Button, Checkbox, COUNTRY_CODES, countryName, CountrySelect, CurrencyNotEnabled, CurrencySelect, daysInMonth, defaultCurrency,
  Field, IconButton, Input, isCurrencyEnabled, MonthDayField, NumberStepper, PercentField, Select, useEnabledCurrencies, useLang, useT,
  type NumberStepperProps,
} from "@/ui";
import { M } from "./messages";
import { choiceText, unitText, type T } from "./policyUi";

export interface EditorProps {
  param: PolicyParam;
  text: string;
  setText: (text: string) => void;
}

// ── One value ────────────────────────────────────────────────────────────────────────────────────────────────────

function YesNoEditor({ text, setText }: EditorProps) {
  const t = useT(M);
  const options = [{ value: "true", label: t("yes") }, { value: "false", label: t("no") }];
  return <Select value={text} onChange={(e) => setText(e.target.value)} options={options} data-testid="policy-value" />;
}

function CodeEditor({ param, text, setText }: EditorProps) {
  const t = useT(M);
  const options = param.choices.map((c) => ({ value: c, label: choiceText(t, c) }));
  return <Select value={text} onChange={(e) => setText(e.target.value)} options={options} data-testid="policy-value" />;
}

function IntegerEditor({ param, text, setText }: EditorProps) {
  const t = useT(M);
  return (
    <NumberStepper value={text} onChange={setText} min={param.minimum} max={param.maximum}
      unit={unitText(t, param.unit) ?? undefined} data-testid="policy-value" />
  );
}

/** A number of at most 2 decimals with the parameter's range and unit; a decimal comma is read as a point. */
function AmountField({ param, onChange, ...rest }: { param: PolicyParam; "data-testid"?: string } & Pick<NumberStepperProps, "value" | "onChange">) {
  const t = useT(M);
  const props = { ...rest, min: param.minimum, max: param.maximum, onChange: (v: string) => onChange(decimalPoint(v)) };
  if (param.unit === "%") return <PercentField {...props} />;
  return <NumberStepper {...props} decimals={2} unit={unitText(t, param.unit) ?? undefined} />;
}

function DecimalEditor({ param, text, setText }: EditorProps) {
  return <AmountField param={param} value={text} onChange={setText} data-testid="policy-value" />;
}

/** The kit day field. It reports nothing while one of its two parts is missing, so the wrapper reads the two pickers and
 *  marks the text as not complete: the day chosen before is then never sent in place of what the screen shows. */
function DayInput({ value, onChange, label }: { value: string; onChange: (text: string) => void; label?: string }) {
  const kept = shownDay(value);
  const onPick = (e: FormEvent<HTMLSpanElement>) => {
    const [month, day] = e.currentTarget.querySelectorAll("select");
    onChange(dayText(month.value, day.value, kept, daysInMonth));
  };
  return (
    <span className="min-w-0 grow" onChange={onPick}>
      <MonthDayField value={kept} onChange={onChange} aria-label={label} />
    </span>
  );
}

function MonthDayEditor({ text, setText }: EditorProps) {
  return (
    <span className="flex" data-testid="policy-value">
      <DayInput value={text} onChange={setText} />
    </span>
  );
}

// ── Lists ────────────────────────────────────────────────────────────────────────────────────────────────────────

function CodesEditor({ param, text, setText }: EditorProps) {
  const t = useT(M);
  const on = readList(text).items;
  // A stored code the parameter no longer offers stays visible, so it can be taken out.
  const codes = [...param.choices, ...on.filter((c) => !param.choices.includes(c))];
  return (
    <div className="flex flex-wrap gap-x-5 gap-y-2" data-testid="policy-value">
      {codes.map((c) => (
        <Checkbox key={c} label={choiceText(t, c)} checked={on.includes(c)} onChange={(e) => setText(toggleCode(text, c, e.target.checked))} />
      ))}
    </div>
  );
}

const SHAPE_PROBLEM = { month_days: "itemNotDay", integers: "itemNotNumber", domains: "itemNotDomain" } as const;

function itemProblem(t: T, param: PolicyParam, problem: ItemProblem): string {
  if (problem === "min") return t("errMin", param.minimum ?? "") as string;
  if (problem === "max") return t("errMax", param.maximum ?? "") as string;
  if (problem === "duplicate") return t("itemDuplicate") as string;
  return t(SHAPE_PROBLEM[param.type as ListType]) as string;
}

/** The items as buttons that take them out, and one control to add the next. What is typed there and not added yet
 *  blocks the send. */
function ListEditor({ param, text, setText, control }: EditorProps & { control: (draft: string, setDraft: (d: string) => void) => ReactNode }) {
  const t = useT(M);
  const box = useRef<HTMLDivElement>(null);
  const { items, draft } = readList(text);
  const added = draft.trim() ? addItem(param.type as ListType, items, draft, param) : null;
  const add = () => {
    if (added && "items" in added) setText(writeList(added.items));
  };
  const remove = (item: string) => {
    setText(writeList(items.filter((i) => i !== item), draft));
    box.current?.querySelector<HTMLElement>("[data-add-row] input, [data-add-row] select")?.focus();
  };
  // Enter adds the item; it does not send the form.
  const onKeyDown = (e: KeyboardEvent) => {
    if (e.key !== "Enter" || e.target instanceof HTMLButtonElement) return;
    e.preventDefault();
    add();
  };
  return (
    <div ref={box} className="flex flex-col gap-2" data-testid="policy-value">
      {items.length ? (
        <div className="flex flex-wrap gap-2" data-testid="policy-items">
          {items.map((item) => (
            <Button key={item} size="sm" variant="secondary" ariaLabel={t("itemRemove", item) as string} onClick={() => remove(item)}>
              {item}
              <X size={12} aria-hidden="true" />
            </Button>
          ))}
        </div>
      ) : (
        <span className="text-type-small text-muted">{t("none")}</span>
      )}
      <div className="flex items-center gap-2" data-add-row="" onKeyDown={onKeyDown}>
        {control(draft, (d) => setText(writeList(items, d)))}
        <Button variant="secondary" onClick={add} testId="policy-add">{t("itemAdd")}</Button>
      </div>
      <span role="status" className="text-xs text-danger empty:hidden">
        {added && "problem" in added ? itemProblem(t, param, added.problem) : null}
      </span>
    </div>
  );
}

function MonthDaysEditor(props: EditorProps) {
  const t = useT(M);
  return <ListEditor {...props} control={(draft, setDraft) => <DayInput value={draft} onChange={setDraft} label={t("itemNewDay") as string} />} />;
}

function IntegersEditor(props: EditorProps) {
  const t = useT(M);
  const { minimum, maximum, unit } = props.param;
  return (
    <ListEditor {...props} control={(draft, setDraft) => (
      <NumberStepper value={draft} onChange={setDraft} min={minimum} max={maximum} unit={unitText(t, unit) ?? undefined}
        aria-label={t("itemNewNumber") as string} wrapperClassName="grow" />
    )} />
  );
}

function DomainsEditor(props: EditorProps) {
  const t = useT(M);
  return (
    <ListEditor {...props} control={(draft, setDraft) => (
      <Input value={draft} onChange={(e) => setDraft(e.target.value)} aria-label={t("itemNewDomain") as string} placeholder="example.com"
        inputMode="url" autoCapitalize="none" autoComplete="off" spellCheck={false} className="grow" />
    )} />
  );
}

// ── Rows ─────────────────────────────────────────────────────────────────────────────────────────────────────────

/** The rows of an editor with "add" under them. */
function Rows({ addLabel, onAdd, children }: { addLabel: string; onAdd: () => void; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-2" data-testid="policy-value">
      {children}
      <span>
        <Button size="sm" variant="secondary" onClick={onAdd} testId="policy-add">{addLabel}</Button>
      </span>
    </div>
  );
}

/** Takes a row out; the focus goes to "add", because the pressed button leaves with its row. */
function RemoveRow({ name, onRemove }: { name: string; onRemove: () => void }) {
  const t = useT(M);
  return (
    <IconButton label={t("itemRemove", name) as string} tone="danger" onClick={(e) => {
      e.currentTarget.closest('[data-testid="policy-value"]')?.querySelector<HTMLElement>('[data-testid="policy-add"]')?.focus();
      onRemove();
    }}>
      <X size={14} aria-hidden="true" />
    </IconButton>
  );
}

function PaxBandsEditor({ param, text, setText }: EditorProps) {
  const t = useT(M);
  const rows = readBands(text);
  const starts = bandStarts(rows);
  return (
    <Rows addLabel={t("bandAdd") as string} onAdd={() => setText(addBand(text))}>
      {rows.map((row, i) => (
        <div key={i} role="group" aria-label={t("bandRow", i + 1) as string} className="flex flex-wrap items-center gap-2" data-testid="policy-band">
          <span className="w-16 shrink-0 text-type-small text-body tabular-nums">{t("bandFirst")} {starts[i] ?? "—"}</span>
          {!row.open && (
            <NumberStepper value={row.last} onChange={(last) => setText(setBand(text, i, { last }))} min={starts[i]} max={param.maximum}
              aria-label={t("bandLast", i + 1) as string} wrapperClassName="grow basis-36" />
          )}
          {i === rows.length - 1 && (
            <Checkbox label={t("bandOpen")} checked={row.open} onChange={(e) => setText(setBand(text, i, { open: e.target.checked }))} />
          )}
          {rows.length > 1 && (
            <RemoveRow name={t("bandRow", i + 1) as string} onRemove={() => setText(removeBand(text, i))} />
          )}
        </div>
      ))}
    </Rows>
  );
}

/** One amount per choice. Amounts in a currency that is not enabled are not offered: they go back as they are stored,
 *  because the API wants every choice, and the line under the fields says so. */
function AmountMapEditor({ param, text, setText }: EditorProps) {
  const t = useT(M);
  const enabled = useEnabledCurrencies();
  const amounts = new Map(readPairs(text));
  const byCurrency = keyedByCurrency(param.choices);
  // A choice without a stored amount has nothing to keep: it is asked for, or the value could never be complete.
  const [unset] = useState(() => param.choices.filter((c) => !amounts.get(c)));
  const kept = byCurrency ? param.choices.filter((c) => !isCurrencyEnabled(c, enabled) && !unset.includes(c)) : [];
  return (
    <div className="flex flex-col gap-2" data-testid="policy-value">
      {param.choices.filter((c) => !kept.includes(c)).map((c) => (
        <Field key={c} label={choiceText(t, c)}>
          <AmountField param={param} value={amounts.get(c) ?? ""} onChange={(v) => setText(setAmount(text, param.choices, c, v))} />
        </Field>
      ))}
      {kept.length > 0 && (
        <p className="text-type-small text-muted" data-testid="policy-amounts-kept">
          {t("amountsKept", kept.map((c) => `${c} ${amounts.get(c)}`).join(", "))}
        </p>
      )}
    </div>
  );
}

/** Country rows, then the row of every other country, which is always there. A stored currency that is not enabled stays
 *  on screen with its mark until the user changes it or takes the row out; the drawer blocks the send meanwhile. */
function CurrencyMapEditor({ text, setText }: EditorProps) {
  const t = useT(M);
  const lang = useLang();
  const enabled = useEnabledCurrencies();
  const pairs = readPairs(text);
  const others = pairs.findIndex(([k]) => k === EVERY_OTHER);
  const countries = pairs.flatMap(([country, code], index) => (index === others ? [] : [{ country, code, index }]));
  // The row of every other country is always on screen, so the text must hold it: a parameter without a value yet would
  // show a currency that nothing stores, and picking that same one reports no change.
  useEffect(() => {
    if (others < 0) setText(writePairs([...readPairs(text), [EVERY_OTHER, defaultCurrency(enabled)]]));
  }, [others, text, setText, enabled]);
  const set = (index: number, pair: Pair) => setText(writePairs(index < 0 ? [...pairs, pair] : pairs.map((p, i) => (i === index ? pair : p))));
  const currency = (country: string, value: string, onChange: (code: string) => void) => (
    <span className="flex shrink-0 items-center">
      <CurrencySelect aria-label={t("mapCurrencyOf", country) as string} value={value} onChange={(e) => onChange(e.target.value)} />
      <CurrencyNotEnabled code={value} />
    </span>
  );
  const row = "flex flex-wrap items-center gap-2";
  return (
    <Rows addLabel={t("mapAdd") as string} onAdd={() => setText(writePairs([...pairs, ["", defaultCurrency(enabled)]]))}>
      {countries.map(({ country, code, index }, n) => {
        const name = country ? countryName(country, lang) : (t("mapNoCountry") as string);
        const taken = countries.filter((c) => c.index !== index).map((c) => c.country);
        return (
          <div key={index} className={row} data-testid="policy-country">
            <CountrySelect aria-label={t("mapCountry", n + 1) as string} value={country} onChange={(e) => set(index, [e.target.value, code])}
              allowed={COUNTRY_CODES.filter((c) => !taken.includes(c))} className="grow basis-40" />
            {currency(name, code, (c) => set(index, [country, c]))}
            <RemoveRow name={name} onRemove={() => setText(writePairs(pairs.filter((_, j) => j !== index)))} />
          </div>
        );
      })}
      <div className={row} data-testid="policy-others">
        <span className="grow basis-40 text-type-small text-body">{t("mapOthers")}</span>
        {currency(t("mapOthers") as string, pairs[others]?.[1] ?? "", (c) => set(others, [EVERY_OTHER, c]))}
      </div>
    </Rows>
  );
}

// ── The editor of each type ──────────────────────────────────────────────────────────────────────────────────────

/** `group`: several controls under one label. `optional`: an empty list is a value the API takes. */
const EDITORS: Record<ParamType, { Editor: ComponentType<EditorProps>; group?: true; optional?: true }> = {
  integer: { Editor: IntegerEditor },
  decimal: { Editor: DecimalEditor },
  boolean: { Editor: YesNoEditor },
  month_day: { Editor: MonthDayEditor, group: true },
  month_days: { Editor: MonthDaysEditor, group: true, optional: true },
  codes: { Editor: CodesEditor, group: true, optional: true },
  domains: { Editor: DomainsEditor, group: true, optional: true },
  code: { Editor: CodeEditor },
  currency_map: { Editor: CurrencyMapEditor, group: true },
  integers: { Editor: IntegersEditor, group: true },
  amount_map: { Editor: AmountMapEditor, group: true },
  pax_bands: { Editor: PaxBandsEditor, group: true },
};

/** The "New value" field of the drawer: the label, the editor of the parameter's type, the hint. */
export function PolicyValueField({ hint, ...props }: EditorProps & { hint?: string }) {
  const t = useT(M);
  const { Editor, group, optional } = EDITORS[props.param.type];
  return (
    <Field as={group ? "div" : "label"} label={t("fieldValue")} required={!optional} hint={hint}>
      <Editor {...props} />
    </Field>
  );
}

/** The currencies of the typed value that are not enabled; the drawer does not send while there is one. */
export function useClosedCurrencies(): (param: PolicyParam, value: unknown) => string[] {
  const enabled = useEnabledCurrencies();
  return (param, value) => (param.type === "currency_map" ? closedCurrencies(value, (c) => isCurrencyEnabled(c, enabled)) : []);
}
