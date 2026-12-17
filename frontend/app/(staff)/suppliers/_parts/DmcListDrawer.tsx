"use client";
// app/(staff)/suppliers/_parts/DmcListDrawer.tsx — AA-1430: "Import DMC list" on the supplier list. Many suppliers in
// one sheet (one row each). "Count" runs the import without writing anything and shows how many rows are new, match a
// supplier, conflict with one or are invalid, row by row; "Apply" (after a count of the same file) creates the new
// suppliers pending activation, fills the matched ones and hides the old suppliers a row replaces (never deleted), in
// one transaction. Conflicting and invalid rows are skipped. supply.write only.

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Download, FileSpreadsheet } from "lucide-react";
import { supplierListApi, type ListResult, type ListRow, type ListRowStatus } from "@/lib/api/supplierList";
import { Button, Drawer, LightTable, LinkButton, Pill, useToast, type LightColumn } from "@/ui";
import { useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { MSG } from "./DmcListDrawer.messages";

const MAX_FILE_BYTES = 2 * 1024 * 1024;

const STATUS_LABEL: Record<ListRowStatus, string> = {
  new: "New",
  matched: "Adds to a supplier",
  unchanged: "Already there",
  conflicting: "Conflict",
  invalid: "Invalid",
};
const STATUS_TONE: Record<ListRowStatus, "success" | "info" | "neutral" | "warning" | "danger"> = {
  new: "success",
  matched: "info",
  unchanged: "neutral",
  conflicting: "warning",
  invalid: "danger",
};
const COUNT_ORDER: ListRowStatus[] = ["new", "matched", "unchanged", "conflicting", "invalid"];

function toBase64(file: File, failed: string): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).replace(/^data:[^,]*,/, ""));
    reader.onerror = () => reject(new Error(failed));
    reader.readAsDataURL(file);
  });
}

export function DmcListDrawer({ onClose }: { onClose: () => void }) {
  const t = useT(MSG);
  const tx = useTx();
  const qc = useQueryClient();
  const toast = useToast();
  const [file, setFile] = useState<File | null>(null);
  const [counted, setCounted] = useState<ListResult | null>(null);
  const [localError, setLocalError] = useState<string | null>(null);

  const send = useMutation({
    mutationFn: async (apply: boolean) => {
      if (!file) throw new Error(t("Pick the filled DMC list first."));
      if (file.size > MAX_FILE_BYTES) throw new Error(t("A DMC list is at most 2 MB."));
      const data = await toBase64(file, t("The file could not be read."));
      return supplierListApi.run(data, file.name, apply ? counted?.sha256 : undefined);
    },
    onSuccess: (out) => {
      if (out.dry_run) {
        setCounted(out);
        return;
      }
      qc.invalidateQueries({ queryKey: ["suppliers"] });
      qc.invalidateQueries({ queryKey: ["supplier"] });
      toast.success(t("DMC list applied: {0} new, {1} updated, {2} old suppliers hidden.", out.counts.new, out.counts.matched, out.counts.to_hide));
      onClose();
    },
  });

  async function downloadTemplate() {
    setLocalError(null);
    try {
      const url = URL.createObjectURL(await supplierListApi.template());
      const a = document.createElement("a");
      a.href = url;
      a.download = "aa-dmc-list-template.xlsx";
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      setLocalError(e instanceof Error ? e.message : t("The template could not be downloaded."));
    }
  }

  const columns: LightColumn<ListRow>[] = [
    { id: "row", header: t("Row"), width: "minmax(0,0.5fr)", cell: (r) => <span className="text-xs text-muted">{r.row}</span> },
    {
      id: "supplier",
      header: t("Supplier"),
      width: "minmax(0,2.4fr)",
      phoneLabel: false,
      cell: (r) => (
        <span className="flex min-w-0 flex-col">
          <span className="min-w-0 break-words font-medium text-ink">{r.company_name ?? "—"}</span>
          <span className="text-xs text-muted">
            {[r.supplier_code, r.country_code, r.changes.length ? t("adds {0}", r.changes.join(", ")) : null, r.replaces.length ? t("replaces {0}", r.replaces.join(", ")) : null]
              .filter(Boolean)
              .join(" · ")}
          </span>
          {[...r.problems, ...r.notes].map((p, i) => (
            <span key={i} className="break-words text-xs text-warning">
              {tx(p)}
            </span>
          ))}
        </span>
      ),
    },
    { id: "status", header: t("Result"), width: "minmax(0,1.2fr)", cell: (r) => <Pill tone={STATUS_TONE[r.status]}>{tx(STATUS_LABEL[r.status])}</Pill> },
  ];

  const error = localError ?? (send.error ? (send.error as Error).message : null);
  return (
    <Drawer
      open
      onClose={() => !send.isPending && onClose()}
      title={t("Import DMC list")}
      width={760}
      footer={
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={onClose} disabled={send.isPending}>
            {t("Cancel")}
          </Button>
          <Button variant="secondary" disabled={!file || send.isPending} onClick={() => send.mutate(false)}>
            <FileSpreadsheet size={14} /> {t("Count")}
          </Button>
          <Button variant="primary" disabled={!file || !counted || send.isPending} onClick={() => send.mutate(true)}>
            {send.isPending ? t("Working…") : t("Apply")}
          </Button>
        </div>
      }
    >
      <div className="flex min-w-0 flex-col gap-4" data-testid="dmc-list-drawer">
        <p className="text-type-small text-muted">
          {t("One row per supplier. Count first: nothing is saved, and every row shows whether it is new, adds to a supplier, conflicts with one or is invalid. Apply then creates the new suppliers pending activation, fills the empty fields of the matched ones and hides the old suppliers a row replaces. Hidden suppliers keep their history and are never deleted. Conflicting and invalid rows are skipped.")}
        </p>
        <LinkButton className="self-start" onClick={downloadTemplate}>
          <Download size={14} /> {t("Download the blank DMC list")}
        </LinkButton>
        <label className="flex flex-col gap-1.5 text-type-small font-medium text-ink">
          {t("Filled DMC list (.xlsx)")}
          <input
            type="file"
            accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            className="min-w-0 max-w-full text-xs font-normal"
            onChange={(e) => {
              setFile(e.target.files?.[0] ?? null);
              setCounted(null);
              send.reset();
            }}
          />
        </label>
        {error && (
          <p className="rounded-md border border-danger-border bg-danger-soft px-3 py-2 text-type-small text-body" role="alert">
            {tx(error)}
          </p>
        )}
        {counted && (
          <div className="flex min-w-0 flex-col gap-2 rounded-md border border-line" data-testid="dmc-list-counts">
            <div className="flex flex-wrap gap-2 px-5 pt-4 text-type-small text-body">
              {COUNT_ORDER.map((s) => (
                <Pill key={s} tone={STATUS_TONE[s]}>
                  {tx(STATUS_LABEL[s])}: {counted.counts[s]}
                </Pill>
              ))}
              <Pill tone="neutral">{t("Old suppliers to hide: {0}", counted.counts.to_hide)}</Pill>
            </div>
            {counted.ignored_headers.length > 0 && (
              <p className="px-5 text-xs text-muted">
                {t("Columns not read:")} {counted.ignored_headers.join(", ")}
              </p>
            )}
            <LightTable rows={counted.rows} columns={columns} rowKey={(r) => String(r.row)} label={t("What apply does")} />
          </div>
        )}
      </div>
    </Drawer>
  );
}
