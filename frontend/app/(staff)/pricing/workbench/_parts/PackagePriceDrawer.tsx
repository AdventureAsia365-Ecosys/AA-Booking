"use client";
// app/(staff)/pricing/workbench/_parts/PackagePriceDrawer.tsx — AA-1381: Price setup › a tour › "Package price": the DMC's
// net price per person for this one tour, typed instead of an Excel file (the package grid with one row). Pick the DMC
// (active, or waiting for activation after Quick add DMC), the drawer loads GET suppliers/{code}/package-price: the group
// sizes in force (one cell each), the single supplement, the child price and its ages, the dates, and the DMC's open
// package draft (its currency is fixed; without one the save creates it in the picked currency). "Save draft" posts
// the form; a 422 puts each problem on its cell. A second person publishes the draft under Suppliers (AA-1380: the
// publish switches the package on and the tour prices from it at once).
// PackagePriceLink is the row action (supply.write only) and PackagePriceHost the drawer slot, so the page component
// gains no branch.

import { useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError } from "@/lib/api/client";
import { packagePriceApi, type PackageBand, type PackagePriceForm, type PackagePriceProblem } from "@/lib/api/packagePrice";
import { suppliersApi } from "@/lib/api/suppliers";
import { errorLine, initialState, splitProblems, toBody, type PackageFormState } from "@/lib/packagePriceForm";
import { DateField, Field, FormDrawer, Input, LinkButton, Select, useCan, useToast } from "@/ui";
import type { Translator } from "@/ui/core/i18n";
import { useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { MSG } from "./PackagePriceDrawer.messages";

type T = Translator<typeof MSG.en>;
type Errors = Record<string, string[]>;

function problemsOf(err: unknown): PackagePriceProblem[] {
  if (!(err instanceof ApiError)) return [];
  const list = err.body.errors;
  return Array.isArray(list) ? (list as PackagePriceProblem[]) : [];
}

function bandLabel(t: T, b: PackageBand): string {
  if (b.pax_max === null) return t("{0}+ travellers", b.pax_min);
  if (b.pax_max !== b.pax_min) return t("{0}-{1} travellers", b.pax_min, b.pax_max);
  return b.pax_min === 1 ? t("{0} traveller", 1) : t("{0} travellers", b.pax_min);
}

function DmcField({ value, onChange }: { value: string; onChange: (code: string) => void }) {
  const t = useT(MSG);
  const dmcs = useQuery({
    queryKey: ["suppliers", "dmc", "all-open"],
    queryFn: () => suppliersApi.listAll({ category: "dmc", sort: "company_name" }),
  });
  const open = (dmcs.data?.items ?? []).filter((s) => s.status !== "inactive");
  const hint = dmcs.isPending ? t("Loading the DMCs…") : dmcs.data && !open.length ? t("No DMC yet. Use Quick add DMC first.") : undefined;
  return (
    <Field label={t("DMC")} error={dmcs.isError ? t("The DMCs could not be loaded.") : undefined} hint={hint}>
      <Select
        value={value}
        onChange={(e) => onChange(e.target.value)}
        options={[
          { value: "", label: t("Pick a DMC") },
          ...open.map((s) => ({
            value: s.code,
            label: `${s.company_name} (${s.code})${s.status === "pending" ? t(" (waiting for activation)") : ""}`,
          })),
        ]}
      />
    </Field>
  );
}

/** Where the save goes and where the values came from. */
function DraftLine({ form }: { form: PackagePriceForm }) {
  const t = useT(MSG);
  const tx = useTx();
  const lines = [
    form.draft
      ? t("Saves into the draft “{0}” ({1}) that waits for a second person.", tx(form.draft.title), form.draft.currency)
      : t("Creates the draft “{0}” from {1}.", tx(form.new_draft.title), form.new_draft.valid_from),
  ];
  if (form.source) lines.push(form.source === "draft" ? t("Prefilled from the DMC's draft.") : t("Prefilled from the price in force."));
  if ((form.values?.periods ?? 0) > 1) lines.push(t("This tour has {0} date ranges in that contract; saving keeps only the one shown.", form.values?.periods));
  if (form.supplier.status === "pending") lines.push(t("The DMC is waiting for activation: a second person activates it, then publishes the draft."));
  return (
    <div className="flex flex-col gap-1 rounded-md border border-line p-3 text-xs text-body" data-testid="package-price-draft">
      {lines.map((l) => (
        <p key={l}>{l}</p>
      ))}
    </div>
  );
}

const err = (errors: Errors, field: string, tx: (s: string) => string) => (errors[field] ? errors[field].map(tx).join(" ") : undefined);

function Amount({ label, field, value, errors, hint, onChange }: { label: string; field: string; value: string; errors: Errors; hint?: string; onChange: (v: string) => void }) {
  const tx = useTx();
  return (
    <Field label={label} error={err(errors, field, tx)} hint={hint}>
      <Input inputMode="decimal" value={value} invalid={!!errors[field]} onChange={(e) => onChange(e.target.value)} data-testid={`package-price-${field}`} />
    </Field>
  );
}

function PriceFields({ form, state, set, errors }: { form: PackagePriceForm; state: PackageFormState; set: (patch: Partial<PackageFormState>) => void; errors: Errors }) {
  const t = useT(MSG);
  const tx = useTx();
  return (
    <>
      {!form.draft && (
        <Field label={t("Currency")} hint={t("Every price of the draft is in this currency.")} error={err(errors, "currency", tx)}>
          <Select value={state.currency} onChange={(e) => set({ currency: e.target.value })} options={form.currencies.map((c) => ({ value: c, label: c }))} />
        </Field>
      )}
      <fieldset className="flex flex-col gap-2">
        <legend className="text-sm font-medium text-ink">{t("Net per person by group size")}</legend>
        <p className="text-xs text-muted">{t("Fill at least one group size; an empty cell is not priced.")}</p>
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4" data-testid="package-price-bands">
          {form.bands.map((b) => (
            <Amount key={b.field} label={bandLabel(t, b)} field={b.field} value={state.nets[b.field] ?? ""} errors={errors} onChange={(v) => set({ nets: { ...state.nets, [b.field]: v } })} />
          ))}
        </div>
      </fieldset>
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Amount label={t("Single supplement")} hint={t("Extra per traveller in a single room.")} field="single_supplement" value={state.single_supplement} errors={errors} onChange={(v) => set({ single_supplement: v })} />
        <Amount label={t("Child net")} field="child_net" value={state.child_net} errors={errors} onChange={(v) => set({ child_net: v })} />
        <Amount label={t("Child age min")} field="child_age_min" value={state.child_age_min} errors={errors} onChange={(v) => set({ child_age_min: v })} />
        <Amount label={t("Child age max")} field="child_age_max" value={state.child_age_max} errors={errors} onChange={(v) => set({ child_age_max: v })} />
      </div>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <Field label={t("Valid from")} hint={t("Empty = the draft's dates.")} error={err(errors, "valid_from", tx)}>
          <DateField value={state.valid_from} onChange={(v) => set({ valid_from: v })} aria-label={t("Valid from")} />
        </Field>
        <Field label={t("Valid to")} error={err(errors, "valid_to", tx)}>
          <DateField value={state.valid_to} min={state.valid_from || undefined} onChange={(v) => set({ valid_to: v })} aria-label={t("Valid to")} />
        </Field>
      </div>
      <Field label={t("Notes")} error={err(errors, "notes", tx)}>
        <Input maxLength={2000} value={state.notes} onChange={(e) => set({ notes: e.target.value })} />
      </Field>
    </>
  );
}

/** The form of one DMC once its answer is loaded (keyed by DMC, so a new pick starts from its own values). */
function useSave(dmc: string, tourKey: string, form: PackagePriceForm | undefined, state: PackageFormState | null, onClose: () => void) {
  const t = useT(MSG);
  const qc = useQueryClient();
  const toast = useToast();
  const tx = useTx();
  return useMutation({
    mutationFn: () => {
      if (!form || !state) throw new Error(t("Pick a DMC"));
      return packagePriceApi.save(dmc, toBody(tourKey, state, form.bands, !!form.draft));
    },
    onSuccess: (out) => {
      qc.invalidateQueries({ queryKey: ["price-workbench"] });
      qc.invalidateQueries({ queryKey: ["supplier", dmc] });
      qc.invalidateQueries({ queryKey: ["package-price", dmc] });
      toast.success(t("Saved {0} prices in the draft “{1}”. A second person publishes it under Suppliers.", out.rates, tx(out.contract.title)));
      onClose();
    },
  });
}

/** The DMC's form answer and the drawer state, started from it each time a new answer arrives. */
function useFormState(dmc: string, tourKey: string) {
  const [state, setState] = useState<PackageFormState | null>(null);
  const [loadedFor, setLoadedFor] = useState("");
  const q = useQuery({ queryKey: ["package-price", dmc, tourKey], queryFn: () => packagePriceApi.form(dmc, tourKey), enabled: !!dmc });
  const stamp = `${dmc}|${q.dataUpdatedAt}`;
  if (q.data && loadedFor !== stamp) {
    setLoadedFor(stamp);
    setState(initialState(q.data));
  }
  return { q, state, setState };
}

/** The save's problems by cell and the drawer's error line. */
function useSaveErrors(error: unknown, loadError: unknown) {
  const t = useT(MSG);
  const problems = problemsOf(error);
  const { byField, general } = splitProblems(problems);
  const summary = problems.length ? t("{0} problem(s): nothing was saved.", problems.length) : null;
  const failed = error instanceof Error && !problems.length ? error.message : null;
  const loadFailed = loadError instanceof Error ? loadError.message : null;
  return { byField, line: errorLine([summary, ...general, failed, loadFailed]) };
}

export function PackagePriceDrawer({ tourKey, title, onClose }: { tourKey: string; title: string | null; onClose: () => void }) {
  const t = useT(MSG);
  const [dmc, setDmc] = useState("");
  const { q, state, setState } = useFormState(dmc, tourKey);
  const save = useSave(dmc, tourKey, q.data, state, onClose);
  const { byField, line } = useSaveErrors(save.error, q.error);
  return (
    <FormDrawer
      open
      onClose={onClose}
      title={`${t("DMC package price")} · ${title ?? tourKey}`}
      submitLabel={t("Save draft")}
      onSubmit={() => save.mutate()}
      busy={save.isPending}
      dirty={!!q.data && !!state && JSON.stringify(state) !== JSON.stringify(initialState(q.data))}
      error={line}
      width={640}
    >
      {(ifClean) => (
        <>
          <p className="text-sm text-muted">
            {t("The DMC's net price per person for this whole tour, by group size, sharing a twin room, with the single supplement and the child price. Saving puts it in the DMC's draft of package prices; a second person publishes that draft under Suppliers and the tour prices from it at once.")}
          </p>
          <DmcField
            value={dmc}
            onChange={(code) =>
              ifClean(() => {
                setDmc(code);
                setState(null);
                save.reset();
              })
            }
          />
          {dmc && (
            <Link className="self-start text-xs text-muted underline" href={`/suppliers/${encodeURIComponent(dmc)}`}>
              {t("Open the DMC")}
            </Link>
          )}
          {dmc && q.isPending && <p className="text-xs text-muted">{t("Loading the tour's prices…")}</p>}
          {q.data && state && (
            <>
              <DraftLine form={q.data} />
              <PriceFields form={q.data} state={state} set={(patch) => setState({ ...state, ...patch })} errors={byField} />
            </>
          )}
        </>
      )}
    </FormDrawer>
  );
}

/** The row action on Price setup: shown to supply.write holders only (entering supplier prices is contracting's work). */
export function PackagePriceLink({ tourKey, onOpen }: { tourKey: string; onOpen: (tourKey: string) => void }) {
  const t = useT(MSG);
  const canWrite = useCan("supply.write");
  if (!canWrite) return null;
  return (
    <LinkButton
      onClick={(e) => {
        e.stopPropagation();
        onOpen(tourKey);
      }}
      testId="package-price-open"
    >
      {t("Package price")}
    </LinkButton>
  );
}

/** The drawer slot of the page: nothing until a tour is picked. */
export function PackagePriceHost({ tourKey, titleOf, onClose }: { tourKey: string | null; titleOf: (tourKey: string) => string | null; onClose: () => void }) {
  if (!tourKey) return null;
  return <PackagePriceDrawer key={tourKey} tourKey={tourKey} title={titleOf(tourKey)} onClose={onClose} />;
}
