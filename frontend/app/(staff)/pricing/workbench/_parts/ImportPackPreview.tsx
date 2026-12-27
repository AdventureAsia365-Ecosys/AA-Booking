"use client";
// app/(staff)/pricing/workbench/_parts/ImportPackPreview.tsx — AA-1187 tour pack part of the price setup import
// preview: per tour, each commercial detail and departure meeting the file changes, before and after (so a maker who
// only edited prices sees a value the file would replace), meeting changes marked (the agencies are told), and the
// cells a prefilled file carried over while the form has a newer value (kept, not reverted).

import type { ImportResult, ImportTour, PackMeeting, TourPackFact } from "@/lib/api/priceWorkbench";
import { useT } from "@/ui";
import { M, type MessageKey } from "./messages";

type T = ReturnType<typeof useT<typeof M.en>>;

/** One short summary part each for the changes column: details, boards, meetings. */
export function packParts(r: ImportTour, t: T): string[] {
  const out: string[] = [];
  if (r.facts_changed?.length) {
    out.push(`${t("packFacts")}: ${r.facts_changed.map((f) => t(`fact_${f}` as MessageKey)).join(", ")}`);
  }
  if (r.boards_changed) out.push(`${t("packBoards")}: ${r.boards_changed}`);
  if (r.meetings_changed) out.push(`${t("packMeetings")}: ${r.meetings_changed}`);
  return out;
}

export function PackTotals({ totals, line }: { totals: ImportResult["totals"]; line: string }) {
  if (!totals.facts_changed && !totals.boards_changed && !totals.meetings_changed) return null;
  return (
    <p className="text-xs text-muted" data-testid="price-import-pack-totals">
      {line}
    </p>
  );
}

function shown(value: unknown, empty: string): string {
  if (value === null || value === undefined || value === "") return empty;
  if (Array.isArray(value)) return value.length ? value.join("; ") : empty;
  if (typeof value === "object") {
    const ages = value as { child_age_max?: number | null; infant_age_max?: number | null };
    return `${ages.child_age_max ?? empty} / ${ages.infant_age_max ?? empty}`;
  }
  return String(value);
}

function meetingLine(m: PackMeeting, t: T): string {
  const empty = t("packEmpty");
  const parts = (["meeting_point", "meeting_time"] as const)
    .filter((k) => m.before[k] !== m.after[k])
    .map((k) => `${shown(m.before[k], empty)} → ${shown(m.after[k], empty)}`);
  return `${m.start_date}: ${parts.join(", ")}`;
}

function TourPack({ r, t }: { r: ImportTour; t: T }) {
  const facts = Object.entries(r.facts ?? {}) as [TourPackFact, { before: unknown; after: unknown }][];
  const meetings = r.meetings ?? [];
  const kept = r.kept_since_export ?? [];
  const empty = t("packEmpty");
  return (
    <li className="flex min-w-0 flex-col gap-1 text-xs text-body" data-testid="price-import-pack-tour">
      <span className="break-words font-medium text-ink">{r.title ?? r.tour_key}</span>
      {facts.map(([name, d]) => (
        <span key={name} className="break-words">
          {t(`fact_${name}` as MessageKey)}: {shown(d.before, empty)} → {shown(d.after, empty)}
        </span>
      ))}
      {!!meetings.length && (
        <div className="rounded-md border border-warning-border bg-warning-soft px-2 py-1" data-testid="price-import-pack-meetings">
          <p className="font-medium text-ink">{t("packMeetingsTold")}</p>
          {meetings.map((m) => (
            <p key={m.start_date} className="break-words">
              {meetingLine(m, t)}
            </p>
          ))}
        </div>
      )}
      {!!kept.length && (
        <span className="break-words text-muted" data-testid="price-import-pack-kept">
          {t("packKept", kept.map((k) => t(`cell_${k}` as MessageKey)).join(", "))}
        </span>
      )}
    </li>
  );
}

/** The tours whose tour pack changes something, or whose file carried a value over: before → after each. */
export function PackChanges({ tours }: { tours: ImportTour[] }) {
  const t = useT(M);
  const listed = tours.filter(
    (r) => Object.keys(r.facts ?? {}).length || r.meetings?.length || r.kept_since_export?.length,
  );
  if (!listed.length) return null;
  return (
    <div className="flex min-w-0 flex-col gap-2" data-testid="price-import-pack-changes">
      <p className="text-type-small font-medium text-ink">{t("packChangesTitle")}</p>
      <ul className="flex min-w-0 flex-col gap-3">
        {listed.map((r) => (
          <TourPack key={r.tour_key} r={r} t={t} />
        ))}
      </ul>
    </div>
  );
}
