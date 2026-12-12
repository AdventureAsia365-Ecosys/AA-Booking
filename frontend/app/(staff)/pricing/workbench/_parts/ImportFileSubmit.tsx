"use client";
// app/(staff)/pricing/workbench/_parts/ImportFileSubmit.tsx — AA-1400: "Submit all drafts of this import file" on the
// maker's own workbook-import draft (Versions tab). The Pricing propose drawer lists the maker's open drafts of the
// same file (GET …/price-versions/{id}/import-file-drafts) and asks for one reason; each draft is then submitted on its
// own (POST …/submit-import-file) and the drawer shows the result of each (a clash with a pending version is reported
// for that draft only). A second person approves each version, from the review sheet or one by one.

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { priceVersionsApi, type BatchRowResult, type VersionDetail } from "@/lib/api/priceVersions";
import { Button, ProposeFormDrawer, useT, useToast } from "@/ui";
import { REASON_MAX } from "@/ui/booking/proposePricing";
import { errorText } from "./VersionDecisions";
import { R } from "./reviewSheet.messages";

function DraftList({ drafts, results }: { drafts: { id: string; source_id: string; version_no: number; label: string }[]; results: Map<string, BatchRowResult> }) {
  const t = useT(R);
  return (
    <ul className="flex flex-col gap-0.5 text-xs text-body" data-testid="import-file-drafts">
      {drafts.map((d) => {
        const r = results.get(d.id);
        return (
          <li key={d.id} className={`break-words ${r && !r.ok ? "text-danger" : ""}`}>
            {t("version", d.source_id, d.version_no, d.label)}
            {r ? ` · ${r.ok ? t("resultOk") : t("resultRefused", r.message ?? r.code ?? "")}` : ""}
          </li>
        );
      })}
    </ul>
  );
}

export function ImportFileSubmit({ detail }: { detail: VersionDetail }) {
  const t = useT(R);
  const toast = useToast();
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [results, setResults] = useState<Map<string, BatchRowResult>>(new Map());
  const drafts = useQuery({
    queryKey: ["price-versions", "import-file", detail.id],
    queryFn: () => priceVersionsApi.importFileDrafts(detail.id),
    enabled: open,
  });
  const submit = useMutation({
    mutationFn: (reason: string) => priceVersionsApi.submitImportFile(detail.id, reason),
    onSuccess: (out) => {
      setResults(new Map(out.items.map((r) => [r.id, r])));
      toast.success(t("fileDone", out.submitted, out.items.length));
      qc.invalidateQueries({ queryKey: ["price-versions"] });
      qc.invalidateQueries({ queryKey: ["price-workbench"] });
    },
    onError: (err) => setError(errorText(err, t("failed"))),
  });
  if (detail.source !== "import" || detail.status !== "draft") return null;
  const list = drafts.data?.items ?? [];
  return (
    <>
      <Button size="sm" variant="secondary" className="self-start" onClick={() => setOpen(true)} testId="import-file-submit">
        {t("fileSubmit")}
      </Button>
      {open && (
        <ProposeFormDrawer
          testId="import-file-submit-drawer"
          onClose={() => setOpen(false)}
          title={t("fileTitle")}
          objectLabel={t("fileObject")}
          object={detail.label}
          intro={drafts.data ? t("fileIntro", list.length) : t("fileLoading")}
          preview={<DraftList drafts={list} results={results} />}
          reason={{ required: true, label: t("reason"), maxLength: REASON_MAX }}
          whoCanApprove={t("fileWho")}
          busy={submit.isPending || !drafts.data}
          error={error}
          onSubmit={({ reason }) => {
            setError(null);
            submit.mutate(reason);
          }}
        />
      )}
    </>
  );
}
