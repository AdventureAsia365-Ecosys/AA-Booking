"use client";
// app/(staff)/pricing/workbench/_parts/ReviewSheet.tsx — AA-1400 (root ADR 0005b d8, d9 Note): the review sheet of
// price versions waiting for approval, opened from the pending list of Price setup (the My work tile "Price versions
// to approve"). One row per pending version (GET /booking/catalog/price-versions/review-sheet): tour, version, maker,
// the change range, the impact, and its FULL frozen diff inline (the same table as the Versions tab, so the diff is
// shown before approval). The server says which versions are clean (`eligible`, `reasons`); those are ticked, and a
// ticked row always shows its full diff (nothing is approved with its diff folded away), the others
// greyed with the reason and an Open link to the tour's Versions tab, where they are decided one by one. One
// "Approve N versions" action behind the kit confirm (which lists every ticked version) sends the ticked ones with the
// SHA-256 of the diff the sheet loaded (ui/booking/priceVersions.ts batchSelection), in requests of BATCH_CHUNK sent one
// after another with the progress on the button, so a large import never meets the gateway timeout; each version still
// gets its own approval and audit row, and the result of each row is shown (approved, or why not). When a request
// fails part way, the results so far are kept and the sheet reloads (some versions may already be approved). Only for
// `price_version.approve`.

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { priceVersionsApi, type BatchRowResult, type ReviewSheetItem } from "@/lib/api/priceVersions";
import { Button, Checkbox, ConfirmDialog, Drawer, LinkButton, Pill, useT, useToast } from "@/ui";
import { SimulatedPill } from "@/ui/booking/SimulatedPill";
import { batchChunks, batchSelection, eligibleIds, selectedRows, sheetReasonKey } from "@/ui/booking/priceVersions";
import { safeImpact } from "@/lib/versionDiff";
import { DiffView } from "./VersionsDrawer";
import { errorText, useWho } from "./VersionDecisions";
import { R } from "./reviewSheet.messages";

type T = ReturnType<typeof useT<(typeof R)["en"]>>;

function pct(value: string | null): string {
  return value === null ? "—" : `${Number(value) > 0 ? "+" : ""}${value} %`;
}

function summaryText(t: T, item: ReviewSheetItem): string {
  const s = item.summary;
  if (s.min_change_pct === null || s.max_change_pct === null) return t("summaryNoChange", s.rows) as string;
  return t("summary", s.rows, pct(s.min_change_pct), pct(s.max_change_pct)) as string;
}

function SheetRow({
  item,
  ticked,
  onTick,
  onOpen,
}: {
  item: ReviewSheetItem;
  ticked: boolean;
  onTick: (on: boolean) => void;
  onOpen: () => void;
}) {
  const t = useT(R);
  const who = useWho();
  // A ticked row always shows its full diff (the diff is shown before approval, d9); an unticked row may open it.
  const [expanded, setExpanded] = useState(false);
  const shown = ticked || expanded;
  const impact = safeImpact(item.impact);
  const title = t("version", item.source_id, item.version_no, item.label) as string;
  return (
    <li className={`flex flex-col gap-1.5 border-b border-line2 px-4 py-3 last:border-b-0 ${item.eligible ? "" : "opacity-70"}`}
      data-testid={`review-sheet-row-${item.id}`} data-eligible={item.eligible}>
      <span className="flex min-w-0 flex-wrap items-start gap-2">
        <Checkbox checked={ticked} disabled={!item.eligible} onChange={(e) => onTick(e.target.checked)} aria-label={t("pick", title) as string} />
        <span className="flex min-w-0 flex-1 flex-col gap-0.5">
          <span className="break-words text-sm font-semibold text-ink">{title}</span>
          <SimulatedPill label={item.simulated_label} />
          <span className="text-xs text-muted">
            {t("by", who(item.created_by))} · {summaryText(t, item)}
          </span>
          {impact && <span className="text-xs text-body">{t("impact", impact.quotes, impact.departures, impact.b2b)}</span>}
          {!item.eligible && (
            <span className="flex flex-wrap gap-1">
              {item.reasons.map((r) => (
                <Pill key={r} tone="warning">
                  {t(sheetReasonKey(r)) as string}
                </Pill>
              ))}
            </span>
          )}
        </span>
        <span className="flex flex-wrap gap-2">
          {!ticked && <LinkButton onClick={() => setExpanded(!expanded)}>{t(expanded ? "hideDiff" : "showDiff")}</LinkButton>}
          <LinkButton onClick={onOpen}>{t("openVersion")}</LinkButton>
        </span>
      </span>
      {shown && <DiffView detail={item} />}
    </li>
  );
}

function resultText(t: T, r: BatchRowResult): string {
  if (r.ok) return t("resultOk") as string;
  if (r.code === "diff_changed") return t("resultStale") as string;
  const why = r.reasons?.length ? r.reasons.map((x) => t(sheetReasonKey(x)) as string).join(", ") : r.message ?? r.code ?? "";
  return t("resultRefused", why) as string;
}

function Results({ rows }: { rows: { item: ReviewSheetItem; result: BatchRowResult }[] }) {
  const t = useT(R);
  return (
    <section className="flex flex-col gap-1 rounded-md border border-line bg-bg px-4 py-3" data-testid="review-sheet-results">
      <h3 className="text-sm font-semibold text-ink">{t("resultsTitle")}</h3>
      {rows.map(({ item, result }) => (
        <span key={item.id} className={`break-words text-xs ${result.ok ? "text-body" : "text-danger"}`}>
          {t("version", item.source_id, item.version_no, item.label)}: {resultText(t, result)}
        </span>
      ))}
    </section>
  );
}

function SheetBody({
  items,
  chosen,
  onTick,
  onOpen,
}: {
  items: ReviewSheetItem[];
  chosen: Set<string>;
  onTick: (id: string, on: boolean) => void;
  onOpen: (tourKey: string) => void;
}) {
  const t = useT(R);
  if (items.length === 0) return <p className="text-sm text-muted">{t("empty")}</p>;
  return (
    <ul className="rounded-md border border-line">
      {items.map((item) => (
        <SheetRow key={item.id} item={item} ticked={chosen.has(item.id)} onTick={(on) => onTick(item.id, on)}
          onOpen={() => onOpen(item.source_id)} />
      ))}
    </ul>
  );
}

type Selection = { id: string; diff_sha256: string }[];
type Sent = { rows: { item: ReviewSheetItem; result: BatchRowResult }[]; asked: number; stopped: unknown };

/** Send the selection in chunks, one request after another; keep every row result, and stop at the first request
 *  that fails (its versions may or may not be approved: the sheet reloads to show what is still waiting). */
async function sendInChunks(items: ReviewSheetItem[], selection: Selection, onProgress: (sent: number) => void): Promise<Sent> {
  const byId = new Map(items.map((i) => [i.id, i]));
  const rows: Sent["rows"] = [];
  let sent = 0;
  for (const part of batchChunks(selection)) {
    try {
      const out = await priceVersionsApi.approveBatch(part);
      for (const r of out.items) {
        const item = byId.get(r.id);
        if (item) rows.push({ item, result: r });
      }
    } catch (err) {
      return { rows, asked: selection.length, stopped: err };
    }
    sent += part.length;
    onProgress(sent);
  }
  return { rows, asked: selection.length, stopped: null };
}

function ConfirmList({ rows }: { rows: ReviewSheetItem[] }) {
  const t = useT(R);
  return (
    <div className="flex flex-col gap-2">
      <p className="m-0">{t("confirmBody")}</p>
      <ul className="m-0 flex max-h-60 flex-col gap-0.5 overflow-y-auto pl-4 text-xs" data-testid="review-sheet-confirm-list">
        {rows.map((i) => (
          <li key={i.id} className="list-disc break-words">
            {t("version", i.source_id, i.version_no, i.label)}
          </li>
        ))}
      </ul>
    </div>
  );
}

function Loading({ error }: { error: unknown }) {
  const t = useT(R);
  if (error) return <p className="text-sm text-danger">{errorText(error, t("loadFailed"))}</p>;
  return <p className="text-sm text-muted">{t("loading")}</p>;
}

export function ReviewSheet({ onClose, onOpen }: { onClose: () => void; onOpen: (tourKey: string) => void }) {
  const t = useT(R);
  const toast = useToast();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["price-versions", "review-sheet"], queryFn: () => priceVersionsApi.reviewSheet() });
  const items = q.data?.items ?? [];
  const [ticked, setTicked] = useState<Set<string> | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [progress, setProgress] = useState<{ sent: number; total: number } | null>(null);
  const [results, setResults] = useState<{ item: ReviewSheetItem; result: BatchRowResult }[]>([]);
  const chosen = ticked ?? eligibleIds(items);
  const selection = batchSelection(items, chosen);
  const reload = () => {
    qc.invalidateQueries({ queryKey: ["price-versions"] });
    qc.invalidateQueries({ queryKey: ["price-workbench"] });
  };
  const approve = useMutation({
    mutationFn: ({ sheet, picked }: { sheet: ReviewSheetItem[]; picked: Selection }) => {
      setProgress({ sent: 0, total: picked.length });
      return sendInChunks(sheet, picked, (sent) => setProgress({ sent, total: picked.length }));
    },
    onSuccess: (out) => {
      setResults(out.rows);
      const approved = out.rows.filter((r) => r.result.ok).length;
      if (out.stopped) toast.error(t("stopped", approved, out.asked));
      else if (approved < out.asked) toast.error(t("donePartial", approved, out.asked));
      else toast.success(t("done", approved, out.asked));
    },
    onError: (err) => toast.error(errorText(err, t("stopped", 0, selection.length))),
    onSettled: () => {
      setProgress(null);
      setTicked(null);
      reload();
    },
  });
  const tick = (id: string, on: boolean) => {
    const next = new Set(chosen);
    if (on) next.add(id);
    else next.delete(id);
    setTicked(next);
  };
  const footer = (
    <div className="flex flex-wrap justify-end gap-2">
      <Button variant="secondary" onClick={onClose} disabled={approve.isPending}>
        {t("cancel")}
      </Button>
      <Button variant="primary" disabled={!selection.length || approve.isPending} onClick={() => setConfirming(true)}
        testId="review-sheet-approve">
        {progress ? t("approving", progress.sent, progress.total) : t("approve", selection.length)}
      </Button>
    </div>
  );
  return (
    <Drawer open onClose={approve.isPending ? () => undefined : onClose} title={t("title")} width={880} footer={footer}
      testId="review-sheet">
      <div className="flex flex-col gap-3">
        <p className="text-sm text-body">{t("intro")}</p>
        {results.length > 0 && <Results rows={results} />}
        {q.data ? <SheetBody items={items} chosen={chosen} onTick={tick} onOpen={onOpen} /> : <Loading error={q.error} />}
      </div>
      <ConfirmDialog
        open={confirming}
        onClose={() => setConfirming(false)}
        onConfirm={() => {
          // The confirm closes and the progress shows on the sheet's button ("Approving 20 of 87…").
          setConfirming(false);
          approve.mutate({ sheet: items, picked: selection });
        }}
        title={t("confirmTitle", selection.length) as string}
        body={<ConfirmList rows={selectedRows(items, selection)} />}
        confirmLabel={t("confirm") as string}
        cancelLabel={t("cancel") as string}
        busy={approve.isPending}
        testId="review-sheet-confirm"
      />
    </Drawer>
  );
}
