"use client";
// app/(staff)/suppliers/_parts/SupplierPackDrawer.tsx — AA-1187 step 2: "Import supplier pack" on the supplier list.
// One workbook per supplier (sheets Supplier, Hotels & room types, Services, Rates, Terms). Download the blank pack,
// fill it, pick it: "Check" runs the whole import as a DRY RUN (nothing is written) and lists every problem by sheet,
// row and column, or what each row would do; "Import" (after a Check of the same file passed) writes it in one
// transaction: the supplier pending activation, its hotels, room types and services, a draft contract with its rates
// and terms. A second person activates the supplier and publishes the contract (unchanged). supply.write only.

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Download, FileSpreadsheet } from "lucide-react";
import { ApiError } from "@/lib/api/client";
import { supplierPackApi, type PackAction, type PackProblem, type PackResult, type PackResultRow } from "@/lib/api/supplierPack";
import { Button, Drawer, LightTable, LinkButton, Pill, useToast, useUnsavedClose, type LightColumn } from "@/ui";
import { AdvancedTemplateNote } from "@/app/(staff)/_parts/AdvancedTemplateNote";
import { useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { supplierHref } from "./shared";
import { MSG } from "./SupplierPackDrawer.messages";

const MAX_FILE_BYTES = 2 * 1024 * 1024;
const MAX_PROBLEMS_SHOWN = 80;

const ACTION_LABEL: Record<PackAction, string> = {
  created: "New",
  updated: "Updated",
  unchanged: "Unchanged",
  linked: "Linked",
  matched: "Already there",
  added: "New",
  replaced: "Replaced",
};
const ACTION_TONE: Record<PackAction, "success" | "info" | "neutral" | "warning"> = {
  created: "success",
  added: "success",
  linked: "info",
  updated: "warning",
  replaced: "warning",
  unchanged: "neutral",
  matched: "neutral",
};
const KIND_LABEL: Record<PackResultRow["kind"], string> = {
  supplier: "Supplier",
  hotel: "Hotel",
  room_type: "Room type",
  service: "Service",
};

function toBase64(file: File, failed: string): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).replace(/^data:[^,]*,/, ""));
    reader.onerror = () => reject(new Error(failed));
    reader.readAsDataURL(file);
  });
}

function problemsOf(err: unknown): PackProblem[] {
  if (!(err instanceof ApiError)) return [];
  const list = err.body.errors;
  return Array.isArray(list) ? (list as PackProblem[]) : [];
}

export function SupplierPackDrawer({ onClose }: { onClose: () => void }) {
  const t = useT(MSG);
  const tx = useTx();
  const router = useRouter();
  const qc = useQueryClient();
  const toast = useToast();
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<PackResult | null>(null);
  const [localError, setLocalError] = useState<string | null>(null);

  const send = useMutation({
    mutationFn: async (dryRun: boolean) => {
      if (!file) throw new Error(t("Pick the filled supplier pack first."));
      if (file.size > MAX_FILE_BYTES) throw new Error(t("A supplier pack is at most 2 MB."));
      return supplierPackApi.importPack(await toBase64(file, t("The file could not be read.")), file.name, dryRun);
    },
    onSuccess: (out) => {
      if (out.dry_run) {
        setPreview(out);
        return;
      }
      qc.invalidateQueries({ queryKey: ["suppliers"] });
      qc.invalidateQueries({ queryKey: ["supplier"] });
      toast.success(t("Supplier pack imported. A second person activates the supplier and publishes the contract."));
      onClose();
      if (out.supplier.code) router.push(supplierHref({ code: out.supplier.code }));
    },
  });

  // AA-1484: closing with a picked pack that is not imported asks first.
  const { ifClean, unsavedDialog } = useUnsavedClose(!!file, { saving: send.isPending });
  const close = () => {
    if (!send.isPending) ifClean(onClose);
  };

  async function downloadTemplate() {
    setLocalError(null);
    try {
      const url = URL.createObjectURL(await supplierPackApi.template());
      const a = document.createElement("a");
      a.href = url;
      a.download = "aa-supplier-pack-template.xlsx";
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      setLocalError(e instanceof Error ? e.message : t("The template could not be downloaded."));
    }
  }

  const columns: LightColumn<PackResultRow>[] = [
    {
      id: "where",
      header: t("Sheet"),
      width: "minmax(0,1.3fr)",
      cell: (r) => <span className="text-xs text-muted">{r.row ? t("{0} row {1}", r.sheet, r.row) : r.sheet}</span>,
    },
    {
      id: "item",
      header: t("Item"),
      width: "minmax(0,2.4fr)",
      phoneLabel: false,
      cell: (r) => (
        <span className="flex min-w-0 flex-col">
          <span className="min-w-0 break-words font-medium text-ink">{tx(r.item)}</span>
          <span className="text-xs text-muted">
            {tx(KIND_LABEL[r.kind])}
            {r.code ? ` · ${r.code}` : ""}
          </span>
        </span>
      ),
    },
    {
      id: "action",
      header: t("Result"),
      width: "minmax(0,1fr)",
      cell: (r) => <Pill tone={ACTION_TONE[r.action]}>{tx(ACTION_LABEL[r.action])}</Pill>,
    },
  ];

  const problems = problemsOf(send.error);
  const error = localError ?? (send.error && !problems.length ? (send.error as Error).message : null);
  return (
    <>
    <Drawer
      open
      onClose={close}
      title={t("Import supplier pack")}
      width={720}
      footer={
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={close} disabled={send.isPending}>
            {t("Cancel")}
          </Button>
          <Button variant="secondary" disabled={!file || send.isPending} onClick={() => send.mutate(true)}>
            <FileSpreadsheet size={14} /> {t("Check")}
          </Button>
          <Button variant="primary" disabled={!file || !preview || send.isPending} onClick={() => send.mutate(false)}>
            {send.isPending ? t("Working…") : t("Import")}
          </Button>
        </div>
      }
    >
      <div className="flex min-w-0 flex-col gap-4" data-testid="supplier-pack-drawer">
        <AdvancedTemplateNote />
        <p className="text-type-small text-muted">
          {t("One workbook per supplier: Supplier, Hotels & room types, Services, Rates and Terms. Check first: nothing is saved and every problem is listed by sheet and row. Import then creates the supplier pending activation, its hotels, room types and services, and a draft contract with its rates. A second person activates the supplier and publishes the contract.")}
        </p>
        <p className="text-type-small text-muted">
          {t("Importing the same file again duplicates nothing. Bank details are never imported: enter them on the supplier's Bank tab.")}
        </p>
        <LinkButton className="self-start" onClick={downloadTemplate}>
          <Download size={14} /> {t("Download the blank pack")}
        </LinkButton>
        <label className="flex flex-col gap-1.5 text-type-small font-medium text-ink">
          {t("Filled supplier pack (.xlsx)")}
          <input
            type="file"
            accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            className="min-w-0 max-w-full text-xs font-normal"
            onChange={(e) => {
              setFile(e.target.files?.[0] ?? null);
              setPreview(null);
              send.reset();
            }}
          />
        </label>
        {error && (
          <p className="rounded-md border border-danger-border bg-danger-soft px-3 py-2 text-type-small text-body" role="alert">
            {tx(error)}
          </p>
        )}
        <PackProblems problems={problems} />
        {preview && <PackPreview preview={preview} columns={columns} />}
      </div>
    </Drawer>
    {unsavedDialog}
    </>
  );
}

function PackProblems({ problems }: { problems: PackProblem[] }) {
  const t = useT(MSG);
  const tx = useTx();
  if (!problems.length) return null;
  const more = problems.length - MAX_PROBLEMS_SHOWN;
  return (
    <div className="flex flex-col gap-2 rounded-md border border-danger-border p-3" role="alert" data-testid="supplier-pack-problems">
      <p className="text-type-small font-medium text-ink">{t("{0} problem(s) in the pack: nothing was imported.", problems.length)}</p>
      <ul className="flex flex-col gap-0.5 text-xs text-body">
        {problems.slice(0, MAX_PROBLEMS_SHOWN).map((p, i) => (
          <li key={i} className="break-words">
            {p.sheet}
            {p.row ? t(" row {0}", p.row) : ""}
            {p.column ? ` · ${p.column}` : ""}: {tx(p.message)}
          </li>
        ))}
      </ul>
      {more > 0 && <p className="text-xs text-muted">{t("… and {0} more", more)}</p>}
    </div>
  );
}

function PackPreview({ preview, columns }: { preview: PackResult; columns: LightColumn<PackResultRow>[] }) {
  const t = useT(MSG);
  const tx = useTx();
  const k = preview.contract;
  return (
    <div className="flex min-w-0 flex-col gap-2 rounded-md border border-line" data-testid="supplier-pack-preview">
      <div className="flex flex-col gap-1 px-5 pt-4 text-type-small text-body">
        <p className="font-medium text-ink">{t("Check passed: nothing was saved. Import does the following.")}</p>
        {k ? (
          <p>
            {t("Contract {0} ({1}, from {2}): {3}, {4} rate(s){5}.", tx(k.title), k.currency, k.valid_from, tx(ACTION_LABEL[k.action]).toLowerCase(), preview.rates, k.terms ? t(" and its terms") : "")}
          </p>
        ) : (
          <p className="text-muted">{t("No contract: the Terms sheet is empty and there is no rate.")}</p>
        )}
        {preview.notes.map((n, i) => (
          <p key={i} className="text-warning">
            {tx(n)}
          </p>
        ))}
        {preview.skipped_example_rows.length > 0 && (
          <p className="text-muted">
            {t("Example rows skipped:")} {preview.skipped_example_rows.map((e) => `${e.sheet} ${e.row}`).join(", ")}
          </p>
        )}
        {preview.ignored_sheets.length > 0 && (
          <p className="text-muted">
            {t("Not read:")} {preview.ignored_sheets.join(", ")}
          </p>
        )}
        {preview.checks.length > 0 && (
          <ul className="flex flex-col gap-0.5 text-xs text-muted">
            {preview.checks.map((c, i) => (
              <li key={i}>{tx(c.message)}</li>
            ))}
          </ul>
        )}
      </div>
      <LightTable rows={preview.results} columns={columns} rowKey={(r) => `${r.kind}-${r.sheet}-${r.row}-${r.item}`} label={t("What the import does")} />
    </div>
  );
}
