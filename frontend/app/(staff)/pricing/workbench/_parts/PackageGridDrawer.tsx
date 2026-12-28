"use client";
// app/(staff)/pricing/workbench/_parts/PackageGridDrawer.tsx — AA-1379: Price setup › DMC package prices. Pick a DMC,
// download its package grid (GET suppliers/{code}/package-grid: one row per tour of the DMC, a net per person per group
// size, the single supplement, the child price, a currency list), fill it, "Check the grid" runs the rate-sheet import
// as a DRY RUN (nothing written; every problem by sheet, row and column) and "Import as draft" creates the DMC's draft
// contract (POST suppliers/{code}/rate-sheets, the same import as Suppliers › Rates). Importing the same grid again
// replaces that draft. AA-1380: a second person publishes it under Suppliers; the publish switches the packages on.
// PackageGridButton is the Price setup action: it shows for supply.write holders only, with its own state, so the
// page component gains no branch.

import { useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, FileSpreadsheet, Package } from "lucide-react";
import { ApiError } from "@/lib/api/client";
import { suppliersApi, type RateSheetProblem, type RateSheetResult } from "@/lib/api/suppliers";
import { Button, Field, FormDrawer, LinkButton, Select, useCan, useToast } from "@/ui";
import { useChanged } from "@/ui/booking/useChanged";
import type { Translator } from "@/ui/core/i18n";
import { useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { Packages } from "../../../suppliers/_parts/RateSheetDrawer";
import { SheetReview } from "../../../suppliers/_parts/RateReview";
import { MSG } from "./PackageGridDrawer.messages";

const MAX_FILE_BYTES = 2 * 1024 * 1024;

function toBase64(file: File, failed: string): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).replace(/^data:[^,]*,/, ""));
    reader.onerror = () => reject(new Error(failed));
    reader.readAsDataURL(file);
  });
}

function problemsOf(err: unknown): RateSheetProblem[] {
  if (!(err instanceof ApiError)) return [];
  const list = err.body.errors;
  return Array.isArray(list) ? (list as RateSheetProblem[]) : [];
}

function save({ blob, filename }: { blob: Blob; filename: string }) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

function GridProblems({ problems }: { problems: RateSheetProblem[] }) {
  const t = useT(MSG);
  const tx = useTx();
  if (!problems.length) return null;
  return (
    <ul className="flex flex-col gap-1 rounded-md border border-danger-border p-3 text-xs text-danger" aria-label={t("Problems in the grid")}>
      {problems.map((p, i) => (
        <li key={i}>
          {p.sheet}
          {p.row ? t(" row {0}", p.row) : ""}
          {p.column ? ` · ${p.column}` : ""}: {tx(p.message)}
        </li>
      ))}
    </ul>
  );
}

/** The Check's one-line summary: the contract, its currency, the prices and tours ready. */
function GridSummary({ preview }: { preview: RateSheetResult | null }) {
  const t = useT(MSG);
  const tx = useTx();
  if (!preview) return null;
  return (
    <div className="flex flex-col gap-1 rounded-md border border-line p-3 text-xs text-body" data-testid="package-grid-preview">
      <p className="font-medium text-ink">
        {t("{0} · {1} · {2} prices for {3} tour(s)", tx(preview.contract.title ?? ""), preview.contract.currency ?? "", preview.rates.length, preview.packages?.length ?? 0)}
      </p>
      {preview.replaces_draft_id && <p className="text-muted">{t("Importing replaces the draft of the same title and start date (nothing is duplicated).")}</p>}
    </div>
  );
}

/** The hint under the DMC picker: loading, nothing to pick, or a truncated list. */
function dmcHint(t: Translator<typeof MSG.en>, q: { isPending: boolean; data?: { items: unknown[]; truncated: boolean } }) {
  if (q.isPending) return t("Loading the DMCs…");
  if (q.data && !q.data.items.length) return t("No active DMC yet. Activate one under Suppliers first.");
  return q.data?.truncated ? t("Showing the first {0} DMCs.", q.data.items.length) : undefined;
}

function DmcField({ value, onChange }: { value: string; onChange: (code: string) => void }) {
  const t = useT(MSG);
  const dmcs = useQuery({
    queryKey: ["suppliers", "dmc", "all-active"],
    queryFn: () => suppliersApi.listAll({ category: "dmc", status: "active", sort: "company_name" }),
  });
  return (
    <Field label={t("DMC")} error={dmcs.isError ? t("The DMCs could not be loaded.") : undefined} hint={dmcHint(t, dmcs)}>
      <Select
        value={value}
        onChange={(e) => onChange(e.target.value)}
        options={[
          { value: "", label: t("Pick a DMC") },
          ...(dmcs.data?.items ?? []).map((s) => ({ value: s.code, label: `${s.company_name} (${s.code})` })),
        ]}
      />
    </Field>
  );
}

export function PackageGridDrawer({ onClose }: { onClose: () => void }) {
  const t = useT(MSG);
  const qc = useQueryClient();
  const toast = useToast();
  const [dmc, setDmc] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<RateSheetResult | null>(null);
  const [localError, setLocalError] = useState<string | null>(null);
  const changed = useChanged({ dmc, file });

  const send = useMutation({
    mutationFn: async (dryRun: boolean) => {
      if (!dmc) throw new Error(t("Pick the DMC first."));
      if (!file) throw new Error(t("Pick the filled package grid first."));
      if (file.size > MAX_FILE_BYTES) throw new Error(t("A package grid is at most 2 MB."));
      return suppliersApi.importRateSheet(dmc, await toBase64(file, t("The file could not be read.")), file.name, dryRun);
    },
    onSuccess: (out) => {
      if (out.dry_run) {
        setPreview(out);
        return;
      }
      qc.invalidateQueries({ queryKey: ["supplier", dmc] });
      toast.success(t("Draft contract saved with {0} prices. A second person publishes it under Suppliers.", out.imported ?? 0));
      onClose();
    },
  });

  async function download() {
    setLocalError(null);
    try {
      save(await suppliersApi.packageGrid(dmc));
    } catch (e) {
      setLocalError(e instanceof Error ? e.message : t("The package grid could not be downloaded."));
    }
  }

  const reset = () => {
    setPreview(null);
    send.reset();
  };
  const problems = problemsOf(send.error);
  const problemsText = problems.length ? t("{0} problem(s) in the grid: nothing was imported.", problems.length) : null;
  return (
    <FormDrawer
      open
      onClose={onClose}
      title={t("DMC package prices")}
      submitLabel={t("Import as draft")}
      onSubmit={() => {
        setLocalError(null);
        send.mutate(false);
      }}
      busy={send.isPending}
      dirty={changed}
      error={localError ?? problemsText ?? (send.error instanceof Error ? send.error.message : null)}
      width={560}
    >
      <p className="text-sm text-muted">
        {t("One row per tour: the DMC's net price per person for the whole tour, by group size, with the single supplement and the child price. Pick the DMC, download its grid (its tours are listed already), fill the tours it sells, then Check and Import. A second person publishes the draft contract; the publish switches the packages on and the tours price from them at once.")}
      </p>
      <DmcField
        value={dmc}
        onChange={(code) => {
          setDmc(code);
          reset();
        }}
      />
      <div className="flex flex-wrap items-center gap-3">
        <LinkButton onClick={download} disabled={!dmc}>
          <Download size={14} /> {t("Download the DMC's package grid")}
        </LinkButton>
        {dmc && (
          <Link className="text-xs text-muted underline" href={`/suppliers/${encodeURIComponent(dmc)}`}>
            {t("Open the DMC")}
          </Link>
        )}
      </div>
      <label className="flex flex-col gap-1.5 text-sm font-medium text-ink">
        {t("Filled package grid (.xlsx)")}
        <input
          type="file"
          accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
          className="min-w-0 max-w-full text-xs font-normal"
          onChange={(e) => {
            setFile(e.target.files?.[0] ?? null);
            reset();
          }}
        />
      </label>
      <Button className="self-start" variant="secondary" disabled={!file || !dmc || send.isPending} onClick={() => send.mutate(true)}>
        <FileSpreadsheet size={14} /> {t("Check the grid")}
      </Button>
      <GridProblems problems={problems} />
      <GridSummary preview={preview} />
      <Packages preview={preview} />
      <SheetReview preview={preview} />
    </FormDrawer>
  );
}

/** The Price setup action (supply.write: entering supplier prices is contracting's work). */
export function PackageGridButton() {
  const t = useT(MSG);
  const canWrite = useCan("supply.write");
  const [open, setOpen] = useState(false);
  if (!canWrite) return null;
  return (
    <>
      <Button variant="secondary" size="sm" onClick={() => setOpen(true)} testId="package-grid-open">
        <Package size={13} /> {t("DMC package prices")}
      </Button>
      {open && <PackageGridDrawer onClose={() => setOpen(false)} />}
    </>
  );
}
