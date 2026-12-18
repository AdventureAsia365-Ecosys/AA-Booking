"use client";
// app/(staff)/suppliers/_parts/DmcListBatches.tsx — AA-1430 (tech lead 18/12): the latest DMC list imports in the
// import drawer, each with "Undo this batch": the field changes go back, the suppliers it hid are shown again and the
// suppliers it created are hidden (never deleted). The API refuses an undo once a supplier changed after the import.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { supplierListApi, type ListBatch } from "@/lib/api/supplierList";
import { Button, DateText, LightTable, Pill, useToast, type LightColumn } from "@/ui";
import { useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { MSG } from "./DmcListDrawer.messages";

const SHOWN = 5;

export function DmcListBatches({ canApply }: { canApply: boolean }) {
  const t = useT(MSG);
  const tx = useTx();
  const qc = useQueryClient();
  const toast = useToast();
  const q = useQuery({ queryKey: ["supplier-list-batches"], queryFn: () => supplierListApi.batches() });
  const undo = useMutation({
    mutationFn: (id: string) => supplierListApi.undo(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["supplier-list-batches"] });
      qc.invalidateQueries({ queryKey: ["suppliers"] });
      qc.invalidateQueries({ queryKey: ["supplier"] });
      toast.success(t("Import undone."));
    },
    onError: (e) => toast.error(tx(e instanceof Error ? e.message : t("The import could not be undone."))),
  });
  const items = (q.data?.items ?? []).slice(0, SHOWN);
  if (!items.length) return null;
  const columns: LightColumn<ListBatch>[] = [
    {
      id: "when",
      header: t("Imported"),
      width: "minmax(0,1.6fr)",
      cell: (b) => (
        <span className="flex min-w-0 flex-col">
          <DateText value={b.created_at} />
          <span className="break-words text-xs text-muted">{b.filename ?? "—"}</span>
        </span>
      ),
    },
    { id: "changes", header: t("Changes"), width: "minmax(0,0.8fr)", cell: (b) => <span>{b.changes}</span> },
    {
      id: "undo",
      header: t("Undo"),
      width: "minmax(0,1.4fr)",
      phoneLabel: false,
      cell: (b) =>
        b.undone_at ? (
          <Pill tone="neutral">{t("Undone")}</Pill>
        ) : (
          <Button size="sm" variant="secondary" disabled={!canApply || !b.changes || undo.isPending} onClick={() => undo.mutate(b.id)}>
            {t("Undo this batch")}
          </Button>
        ),
    },
  ];
  return (
    <div className="flex min-w-0 flex-col gap-2" data-testid="dmc-list-batches">
      <p className="text-type-small font-medium text-ink">{t("Recent imports")}</p>
      <LightTable rows={items} columns={columns} rowKey={(b) => b.id} label={t("Recent imports")} />
    </div>
  );
}
