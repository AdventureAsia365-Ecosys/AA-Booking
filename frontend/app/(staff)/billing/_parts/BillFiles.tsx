"use client";
// app/(staff)/billing/_parts/BillFiles.tsx — the supplier bill's and the payout's files (list with download and a final,
// reasoned removal; add one), moved out of BillDrawer.tsx unchanged (AA-1362 kept that file under its line budget).

import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { Download, FileUp } from "lucide-react";
import type { OpsFile } from "@/lib/api/supplierBookings";
import { supplierBillsApi } from "@/lib/api/supplierBills";
import { Button, ConfirmDialog, LinkButton, useToast } from "@/ui";
import { useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { errorText, prepareEvidence } from "./evidence";
import { MSG } from "./BillDrawer.messages";

export async function uploadFor(kind: "bill" | "payout", entityId: string, file: File): Promise<OpsFile> {
  const doc = await prepareEvidence(file);
  const body = { entity_id: entityId, file_name: file.name, ...doc };
  return kind === "bill" ? supplierBillsApi.uploadDocument(body) : supplierBillsApi.uploadPayoutEvidence(body);
}

export function Files({
  files,
  current,
  canRemove,
  onChanged,
}: {
  files: OpsFile[];
  current: string | null;
  canRemove: boolean;
  onChanged: () => void;
}) {
  const t = useT(MSG);
  const toast = useToast();
  const open = useMutation({
    mutationFn: (f: OpsFile) => supplierBillsApi.download(f.id),
    onSuccess: (r) => window.open(r.url, "_blank", "noopener"),
    onError: (e) => toast.error(errorText(e)),
  });
  // Removal is final (bk-026) and goes into the audit log with the reason the user types (as Cancel / Void).
  const [removing, setRemoving] = useState<OpsFile | null>(null);
  const remove = useMutation({
    mutationFn: ({ f, reason }: { f: OpsFile; reason: string }) => supplierBillsApi.removeFile(f.id, reason),
    onSuccess: () => {
      toast.success(t("File removed"));
      setRemoving(null);
      onChanged();
    },
  });
  if (files.length === 0) return <p className="text-type-small text-muted">{t("No file yet.")}</p>;
  return (
    <>
    <ul className="flex flex-col gap-1">
      {files.map((f) => (
        <li key={f.id} className="flex min-w-0 items-center gap-2">
          <LinkButton
            weight="regular"
            onClick={() => open.mutate(f)}
            className="min-w-0 overflow-hidden"
            title={t("Download (link valid 5 minutes)")}
          >
            <Download size={13} className="shrink-0" />
            <span className="truncate">{f.file_name}</span>
            {f.id === current && <span className="text-xs text-muted">{t("(current)")}</span>}
          </LinkButton>
          {canRemove && f.id !== current && (
            <LinkButton tone="muted" size="sm" weight="regular" onClick={() => setRemoving(f)} disabled={remove.isPending}>
              {t("Remove")}
            </LinkButton>
          )}
        </li>
      ))}
    </ul>
    <ConfirmDialog
      open={!!removing}
      onClose={() => {
        setRemoving(null);
        remove.reset();
      }}
      onConfirm={(reason) => removing && remove.mutate({ f: removing, reason })}
      title={removing ? t("Remove {0}", removing.file_name) : t("Remove file")}
      confirmLabel={t("Remove file")}
      danger
      busy={remove.isPending}
      error={remove.isError ? errorText(remove.error) : null}
      reason={{ label: t("Why is it removed?"), required: true, placeholder: t("e.g. wrong file, replaced by a clearer scan") }}
      message={t("The file leaves this record for good (a removal is final); the reason goes into the audit log.")}
    />
    </>
  );
}

export function AddFile({ label, onUpload }: { label: string; onUpload: (f: File) => Promise<unknown> }) {
  const t = useT(MSG);
  const tx = useTx();
  const toast = useToast();
  const [file, setFile] = useState<File | null>(null);
  const add = useMutation({
    mutationFn: (f: File) => onUpload(f),
    onSuccess: () => {
      toast.success(t("File added"));
      setFile(null);
    },
  });
  return (
    <div className="flex flex-wrap items-center gap-2">
      <input type="file" accept="application/pdf,image/jpeg,image/png,image/webp" onChange={(e) => setFile(e.target.files?.[0] ?? null)} className="min-w-0 max-w-full text-xs" />
      <Button size="sm" disabled={!file || add.isPending} onClick={() => file && add.mutate(file)}>
        <FileUp size={13} /> {add.isPending ? t("Uploading…") : label}
      </Button>
      {add.isError && <span className="text-xs text-danger">{tx(errorText(add.error))}</span>}
    </div>
  );
}
