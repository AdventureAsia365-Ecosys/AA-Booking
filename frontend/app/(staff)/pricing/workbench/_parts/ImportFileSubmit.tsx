"use client";
// app/(staff)/pricing/workbench/_parts/ImportFileSubmit.tsx — AA-1400: "Submit all drafts of this import file" on the
// maker's own workbook-import draft (Versions tab). The Pricing propose drawer lists the maker's open drafts of the
// same file (GET …/price-versions/{id}/import-file-drafts) and asks for one reason; each draft is then submitted on its
// own (POST …/submit-import-file). The drawer then closes and the panel shows the result of each draft (a clash with a
// pending version is reported for that draft only), from the list of drafts taken when the maker pressed Submit: the
// version itself turns pending and the live list shrinks, so neither may hide a result. The panel renders this
// component above its draft / pending branches, so the results stay after the opened draft becomes pending.
// A second person approves each version, from the review sheet or one by one.

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { priceVersionsApi, type BatchRowResult, type VersionDetail } from "@/lib/api/priceVersions";
import { Button, ProposeFormDrawer, useCan, useStaff, useT, useToast } from "@/ui";
import { canSubmitFile } from "@/ui/booking/priceVersions";
import { REASON_MAX } from "@/ui/booking/proposePricing";
import { errorText } from "./VersionDecisions";
import { R } from "./reviewSheet.messages";

type Draft = { id: string; source_id: string; version_no: number; label: string };
type Done = { drafts: Draft[]; results: Map<string, BatchRowResult> };

function DraftList({ drafts, results }: { drafts: Draft[]; results: Map<string, BatchRowResult> }) {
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

function FileResults({ done }: { done: Done }) {
  const t = useT(R);
  return (
    <section className="flex flex-col gap-1 rounded-md border border-line bg-bg px-4 py-3" data-testid="import-file-results">
      <h3 className="text-sm font-semibold text-ink">{t("fileResultsTitle")}</h3>
      <DraftList drafts={done.drafts} results={done.results} />
    </section>
  );
}

/** The submit of every draft of the file: on an answer, the per-draft results from the list taken at Submit (and any
 *  draft the server added since), the drawer closed, the lists reloaded. */
function useFileSubmit(detail: VersionDetail, onDone: (done: Done) => void, onFail: (message: string) => void) {
  const t = useT(R);
  const toast = useToast();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ reason }: { reason: string; snapshot: Draft[] }) => priceVersionsApi.submitImportFile(detail.id, reason),
    onSuccess: (out, { snapshot }) => {
      const known = new Set(snapshot.map((d) => d.id));
      const extra = out.items
        .filter((r) => !known.has(r.id))
        .map((r) => ({ id: r.id, source_id: r.source_id ?? "", version_no: r.version_no ?? 0, label: "—" }));
      onDone({ drafts: [...snapshot, ...extra], results: new Map(out.items.map((r) => [r.id, r])) });
      if (out.submitted < out.items.length) toast.error(t("filePartial", out.submitted, out.items.length));
      else toast.success(t("fileDone", out.submitted, out.items.length));
      qc.invalidateQueries({ queryKey: ["price-versions"] });
      qc.invalidateQueries({ queryKey: ["price-workbench"] });
    },
    onError: (err) => {
      onFail(errorText(err, t("failed")));
      // A failed request may still have submitted some drafts: reload what is still open.
      qc.invalidateQueries({ queryKey: ["price-versions"] });
    },
  });
}

/** The propose drawer: the maker's open drafts of the file (taken as the list when Submit is pressed) and one reason. */
function FileDrawer({ detail, onClose, onDone }: { detail: VersionDetail; onClose: () => void; onDone: (done: Done) => void }) {
  const t = useT(R);
  const [error, setError] = useState<string | null>(null);
  const drafts = useQuery({
    queryKey: ["price-versions", "import-file", detail.id],
    queryFn: () => priceVersionsApi.importFileDrafts(detail.id),
  });
  const list: Draft[] = drafts.data?.items ?? [];
  const submit = useFileSubmit(detail, onDone, setError);
  return (
    <ProposeFormDrawer
      testId="import-file-submit-drawer"
      onClose={onClose}
      title={t("fileTitle")}
      objectLabel={t("fileObject")}
      object={detail.label}
      intro={drafts.data ? t("fileIntro", list.length) : t("fileLoading")}
      preview={<DraftList drafts={list} results={new Map()} />}
      reason={{ required: true, label: t("reason"), maxLength: REASON_MAX }}
      whoCanApprove={t("fileWho")}
      busy={submit.isPending || !drafts.data}
      error={error}
      onSubmit={({ reason }) => {
        setError(null);
        submit.mutate({ reason, snapshot: list });
      }}
    />
  );
}

/** Rendered by the version panel above its draft / pending branches: the results of a submit stay shown (and the
 *  drawer stays mounted) whatever the version's status is now. */
export function ImportFileSubmit({ detail }: { detail: VersionDetail }) {
  const t = useT(R);
  const showButton = canSubmitFile(detail, useStaff().cis_user_id, useCan("price_version.write"));
  const [open, setOpen] = useState(false);
  const [done, setDone] = useState<Done | null>(null);
  if (!showButton && !open && !done) return null;
  return (
    <>
      {showButton && (
        <Button size="sm" variant="secondary" className="self-start" onClick={() => setOpen(true)} testId="import-file-submit">
          {t("fileSubmit")}
        </Button>
      )}
      {done && <FileResults done={done} />}
      {open && (
        <FileDrawer
          detail={detail}
          onClose={() => setOpen(false)}
          onDone={(d) => {
            setDone(d);
            setOpen(false);
          }}
        />
      )}
    </>
  );
}
