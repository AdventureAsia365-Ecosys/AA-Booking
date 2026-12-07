// lib/packagePriceForm.ts — AA-1381: the pure part of the one-tour DMC package price drawer (no React): the form state
// from the GET answer, the POST body from the state, and the 422 problems split by form cell. Tested by
// lib/packagePriceForm.test.mjs.

import type { PackageBand, PackagePriceBody, PackagePriceForm, PackagePriceProblem, PackageValues } from "./api/packagePrice";

export interface PackageFormState {
  currency: string;
  valid_from: string;
  valid_to: string;
  /** the net per person by band field ("net:5-7") */
  nets: Record<string, string>;
  single_supplement: string;
  child_net: string;
  child_age_min: string;
  child_age_max: string;
  notes: string;
}

const text = (v: string | number | null | undefined) => (v === null || v === undefined ? "" : String(v));

/** The band field of a group size, as the backend names it (`net:5-7`, `net:11-`). */
export function bandField(min: number, max: number | null): string {
  return `net:${min}-${max === null ? "" : max}`;
}

const NO_VALUES: PackageValues = {
  nets: [],
  single_supplement: null,
  child_net: null,
  child_age_min: null,
  child_age_max: null,
  valid_from: null,
  valid_to: null,
  notes: null,
  periods: 0,
};

/** The drawer's first state: the tour's values (draft, else the published price), else empty in the draft's currency. */
export function initialState(form: PackagePriceForm): PackageFormState {
  const v = form.values ?? NO_VALUES;
  const nets: Record<string, string> = {};
  for (const n of v.nets) nets[bandField(n.pax_min, n.pax_max)] = text(n.net);
  return {
    currency: form.draft ? form.draft.currency : form.default_currency,
    valid_from: text(v.valid_from),
    valid_to: text(v.valid_to),
    nets,
    single_supplement: text(v.single_supplement),
    child_net: text(v.child_net),
    child_age_min: text(v.child_age_min),
    child_age_max: text(v.child_age_max),
    notes: text(v.notes),
  };
}

/** The drawer's error line: the problem count, the problems of the whole form, any other failure. */
export function errorLine(parts: (string | null | undefined)[]): string | null {
  return parts.filter(Boolean).join(" ") || null;
}

const orNull = (s: string) => (s.trim() === "" ? null : s.trim());

/** The POST body: one net per band in force (empty = not priced), the currency only for a new draft. */
export function toBody(tourKey: string, state: PackageFormState, bands: PackageBand[], hasDraft: boolean): PackagePriceBody {
  return {
    tour_key: tourKey,
    currency: hasDraft ? null : orNull(state.currency),
    valid_from: orNull(state.valid_from),
    valid_to: orNull(state.valid_to),
    nets: bands.map((b) => ({ pax_min: b.pax_min, pax_max: b.pax_max, net: orNull(state.nets[b.field] ?? "") })),
    single_supplement: orNull(state.single_supplement),
    child_net: orNull(state.child_net),
    child_age_min: orNull(state.child_age_min),
    child_age_max: orNull(state.child_age_max),
    notes: orNull(state.notes),
  };
}

/** The problems by form cell (`byField`) and those of the whole form (`general`), each a message. */
export function splitProblems(problems: PackagePriceProblem[]): { byField: Record<string, string[]>; general: string[] } {
  const byField: Record<string, string[]> = {};
  const general: string[] = [];
  for (const p of problems) {
    if (p.field) (byField[p.field] ??= []).push(p.message);
    else general.push(p.message);
  }
  return { byField, general };
}
