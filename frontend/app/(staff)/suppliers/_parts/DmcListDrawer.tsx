"use client";
// app/(staff)/suppliers/_parts/DmcListDrawer.tsx — AA-1430: "Import DMC list" on the supplier list. Many suppliers in
// one sheet (one row each, the current template only). "Count" runs the import without writing anything and shows,
// row by row, whether it is new, adds to a supplier, may duplicate one, conflicts or is invalid; the rows left out
// download as a CSV error report. "Apply" (after a count of the same file; supply.write) always opens the confirmation
// dialog first (DmcListConfirm: new suppliers, old -> new per supplier with per-field boxes, Update all, Skip, the
// suppliers hidden or re-pointed, possible duplicates linked or created; each decision says what was shown, so apply
// refuses a row that changed since the count) and then writes everything in one transaction, one import batch that "Undo this batch" reverts
// (DmcListBatches). Bank columns are never read. A reader (supply.read) may count.

import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Download, FileSpreadsheet } from "lucide-react";
import { supplierListApi, type ListDecision, type ListResult, type ListRow, type ListRowStatus } from "@/lib/api/supplierList";
import { decisionsFrom, initialChoices, reportLines, rowsToConfirm, withNames, type Choices, type ReportLine } from "@/lib/dmcList";
import { Button, Drawer, LightTable, LinkButton, Pill, downloadCsv, toCsv, useToast, useUnsavedClose, type LightColumn } from "@/ui";
import { useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { DmcListBatches } from "./DmcListBatches";
import { DmcListConfirm, NoteLines } from "./DmcListConfirm";
import { MSG } from "./DmcListDrawer.messages";

const MAX_FILE_BYTES = 2 * 1024 * 1024;
type Tr = ReturnType<typeof useT<typeof MSG.en>>;

const STATUS_LABEL: Record<ListRowStatus, string> = {
  new: "New",
  matched: "Adds to a supplier",
  unchanged: "Already there",
  possible_duplicate: "Possible duplicate",
  conflicting: "Conflict",
  invalid: "Invalid",
};
const STATUS_TONE: Record<ListRowStatus, "success" | "info" | "neutral" | "warning" | "danger"> = {
  new: "success",
  matched: "info",
  unchanged: "neutral",
  possible_duplicate: "warning",
  conflicting: "warning",
  invalid: "danger",
};
const COUNT_ORDER: ListRowStatus[] = ["new", "matched", "unchanged", "possible_duplicate", "conflicting", "invalid"];

function toBase64(file: File, failed: string): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).replace(/^data:[^,]*,/, ""));
    reader.onerror = () => reject(new Error(failed));
    reader.readAsDataURL(file);
  });
}

function rowLine(r: ListRow, t: Tr): string {
  const parts = [
    r.supplier_code,
    r.country_code,
    r.changes.length ? t("changes {0}", r.changes.join(", ")) : null,
    r.replaces.length ? t("replaces {0}", withNames(r, r.replaces)) : null,
    r.candidates.length ? t("may be {0}", r.candidates.map((c) => `${c.code} ${c.company_name}`).join(", ")) : null,
  ];
  return parts.filter(Boolean).join(" · ");
}

function useColumns(): LightColumn<ListRow>[] {
  const t = useT(MSG);
  const tx = useTx();
  return [
    { id: "row", header: t("Row"), width: "minmax(0,0.5fr)", cell: (r) => <span className="text-xs text-muted">{r.row}</span> },
    {
      id: "supplier",
      header: t("Supplier"),
      width: "minmax(0,2.4fr)",
      phoneLabel: false,
      cell: (r) => (
        <span className="flex min-w-0 flex-col">
          <span className="min-w-0 break-words font-medium text-ink">{r.company_name ?? "—"}</span>
          <span className="text-xs text-muted">{rowLine(r, t)}</span>
          <NoteLines row={r} />
          {[...r.problems, ...r.notes, ...(r.create_blocked ? [r.create_blocked] : [])].map((p, i) => (
            <span key={i} className="break-words text-xs text-warning">
              {tx(p)}
            </span>
          ))}
        </span>
      ),
    },
    { id: "status", header: t("Result"), width: "minmax(0,1.2fr)", cell: (r) => <Pill tone={STATUS_TONE[r.status]}>{tx(STATUS_LABEL[r.status])}</Pill> },
  ];
}

function downloadReport(counted: ListResult, t: Tr) {
  const csv = toCsv<ReportLine>(reportLines(counted.rows), [
    { header: t("Row"), value: (l) => l.row },
    { header: t("Result"), value: (l) => STATUS_LABEL[l.status] },
    { header: t("Company name"), value: (l) => l.company },
    { header: t("Country"), value: (l) => l.country },
    { header: t("Supplier code"), value: (l) => l.supplier },
    { header: t("Reasons"), value: (l) => l.reasons },
  ]);
  downloadCsv(`${(counted.filename ?? "dmc-list").replace(/\.xlsx$/i, "")}-report.csv`, csv);
}

function CountPanel({ counted }: { counted: ListResult }) {
  const t = useT(MSG);
  const tx = useTx();
  const columns = useColumns();
  const reportable = reportLines(counted.rows).length > 0;
  return (
    <div className="flex min-w-0 flex-col gap-2 rounded-md border border-line" data-testid="dmc-list-counts">
      <div className="flex flex-wrap gap-2 px-5 pt-4 text-type-small text-body">
        {COUNT_ORDER.map((s) => (
          <Pill key={s} tone={STATUS_TONE[s]}>
            {tx(STATUS_LABEL[s])}: {counted.counts[s]}
          </Pill>
        ))}
        <Pill tone="neutral">{t("Old suppliers to hide: {0}", counted.counts.to_hide)}</Pill>
      </div>
      {counted.bank_headers.length > 0 && (
        <p className="px-5 text-xs text-warning">
          {t("Bank columns never imported (enter bank details on the supplier's bank-detail approval screen):")} {counted.bank_headers.join(", ")}
        </p>
      )}
      {counted.ignored_headers.length > 0 && (
        <p className="px-5 text-xs text-muted">
          {t("Columns not read:")} {counted.ignored_headers.join(", ")}
        </p>
      )}
      {reportable && (
        <LinkButton className="self-start px-5" onClick={() => downloadReport(counted, t)}>
          <Download size={14} /> {t("Download the error report (CSV)")}
        </LinkButton>
      )}
      <LightTable rows={counted.rows} columns={columns} rowKey={(r) => String(r.row)} label={t("What apply does")} />
    </div>
  );
}

function TemplateLink() {
  const t = useT(MSG);
  const tx = useTx();
  const [error, setError] = useState<string | null>(null);
  async function download() {
    setError(null);
    try {
      const url = URL.createObjectURL(await supplierListApi.template());
      const a = document.createElement("a");
      a.href = url;
      a.download = "aa-dmc-list-template.xlsx";
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      setError(e instanceof Error ? e.message : t("The template could not be downloaded."));
    }
  }
  return (
    <>
      <LinkButton className="self-start" onClick={download}>
        <Download size={14} /> {t("Download the blank DMC list")}
      </LinkButton>
      {error && <ErrorLine text={tx(error)} />}
    </>
  );
}

function ErrorLine({ text }: { text: string }) {
  return (
    <p className="rounded-md border border-danger-border bg-danger-soft px-3 py-2 text-type-small text-body" role="alert">
      {text}
    </p>
  );
}

function Footer(props: { busy: boolean; canCount: boolean; canApply: boolean; counted: boolean; onClose: () => void; onCount: () => void; onApply: () => void }) {
  const t = useT(MSG);
  const { busy } = props;
  return (
    <div className="flex justify-end gap-2">
      <Button variant="ghost" onClick={props.onClose} disabled={busy}>
        {t("Close")}
      </Button>
      <Button variant="secondary" disabled={!props.canCount || busy} onClick={props.onCount}>
        <FileSpreadsheet size={14} /> {t("Count")}
      </Button>
      {props.canApply && (
        <Button variant="primary" disabled={!props.canCount || !props.counted || busy} onClick={props.onApply}>
          {busy ? t("Working…") : t("Apply")}
        </Button>
      )}
    </div>
  );
}

/** The count-only run and the apply of the picked file; the count's rows and the confirmation choices. */
function useDmcListRun(file: File | null) {
  const t = useT(MSG);
  const qc = useQueryClient();
  const toast = useToast();
  const [counted, setCounted] = useState<ListResult | null>(null);
  const [choices, setChoices] = useState<Choices>({});
  const [confirming, setConfirming] = useState(false);
  const [applied, setApplied] = useState(false);
  const send = useMutation({
    mutationFn: async (decisions: ListDecision[] | null) => {
      if (!file) throw new Error(t("Pick the filled DMC list first."));
      if (file.size > MAX_FILE_BYTES) throw new Error(t("A DMC list is at most 2 MB."));
      const data = await toBase64(file, t("The file could not be read."));
      return supplierListApi.run(data, file.name, decisions ? counted?.sha256 : undefined, decisions ?? undefined);
    },
    onSuccess: (out) => {
      if (out.dry_run) {
        setCounted(out);
        setChoices(initialChoices(out.rows));
        return;
      }
      setConfirming(false);
      setCounted(null);
      setApplied(true);
      for (const key of ["suppliers", "supplier", "supplier-list-batches"]) qc.invalidateQueries({ queryKey: [key] });
      const a = out.counts.applied;
      toast.success(t("DMC list applied: {0} new, {1} updated, {2} old suppliers hidden.", a?.created ?? 0, a?.updated ?? 0, a?.hidden ?? 0));
    },
  });
  const apply = () => {
    if (counted) setConfirming(true); // always confirm what apply will do (review 18/12)
  };
  const reset = () => {
    setCounted(null);
    setApplied(false);
    send.reset();
  };
  return { send, applied, counted, choices, setChoices, confirming, setConfirming, apply, reset };
}

export function DmcListDrawer({ onClose, canApply = true }: { onClose: () => void; canApply?: boolean }) {
  const t = useT(MSG);
  const tx = useTx();
  const [file, setFile] = useState<File | null>(null);
  const run = useDmcListRun(file);
  const { send, counted } = run;
  // AA-1484: closing with a picked list that is not applied asks first.
  const { ifClean, unsavedDialog } = useUnsavedClose(!!file && !run.applied, { saving: send.isPending });
  const close = () => {
    if (!send.isPending) ifClean(onClose);
  };
  return (
    <>
    <Drawer
      open
      onClose={close}
      title={t("Import DMC list")}
      width={760}
      footer={
        <Footer
          busy={send.isPending}
          canCount={!!file}
          canApply={canApply}
          counted={!!counted}
          onClose={close}
          onCount={() => send.mutate(null)}
          onApply={run.apply}
        />
      }
    >
      <div className="flex min-w-0 flex-col gap-4" data-testid="dmc-list-drawer">
        <p className="text-type-small text-muted">
          {t("One row per supplier, in the current template. Count first: nothing is saved, and every row shows whether it is new, adds to a supplier, may duplicate one, conflicts or is invalid. Apply then asks you to confirm each change, creates the new suppliers pending activation and hides the old suppliers a row replaces. Hidden suppliers keep their history and are never deleted. Bank details are never imported.")}
        </p>
        <TemplateLink />
        <label className="flex flex-col gap-1.5 text-type-small font-medium text-ink">
          {t("Filled DMC list (.xlsx)")}
          <input
            type="file"
            accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            className="min-w-0 max-w-full text-xs font-normal"
            onChange={(e) => {
              setFile(e.target.files?.[0] ?? null);
              run.reset();
            }}
          />
        </label>
        {send.error && <ErrorLine text={tx((send.error as Error).message)} />}
        {counted && <CountPanel counted={counted} />}
        <DmcListBatches canApply={canApply} />
      </div>
      {run.confirming && counted && (
        <DmcListConfirm
          rows={rowsToConfirm(counted.rows)}
          choices={run.choices}
          setChoices={run.setChoices}
          busy={send.isPending}
          onCancel={() => run.setConfirming(false)}
          onConfirm={() => send.mutate(decisionsFrom(counted.rows, run.choices))}
        />
      )}
    </Drawer>
    {unsavedDialog}
    </>
  );
}
