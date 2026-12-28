"use client";
// app/(staff)/cases/[code]/CaseActivity.tsx — the Activity tab of the case workspace: status history merged with the audit
// rows of the case and its versions (GET …/activity), newest first. AA-1319: a status row reads "Status: A → B" with the
// status labels, then its note without ids; an audit row reads its summary in words, or its record type and action when it
// has none. No stored key, staff id or record id is shown.

import { useInfiniteQuery } from "@tanstack/react-query";
import { api } from "@/lib/api/client";
import type { ActivityItem, TripCaseDetail, TripCaseStatus } from "@/lib/api/types";
import { DateText, LinkButton, Section, Skeleton, TRIP_CASE_STATUS_META, auditActionLabel, auditEntityLabel } from "@/ui";
import { statusMove } from "@/ui/booking/caseNotes";
import { useCaseText, type CaseText } from "@/ui/booking/useCaseNote";
import { useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { QueryError } from "../_parts/QueryError";
import { MSG } from "./CaseActivity.messages";

function auditText(a: ActivityItem, words: CaseText, tx: (s: string) => string): string {
  const entity = a.action.split(".")[0] ?? "";
  if (a.summary) return words.text(tx(a.summary), entity);
  return `${tx(auditEntityLabel(entity))} · ${tx(auditActionLabel(a.action))}`;
}

/** Who did it: the resolved name, else the name of a staff id on the case ("a staff member" when unknown), else System. */
function actorName(a: ActivityItem, words: CaseText, system: string): string {
  if (a.actor.name) return a.actor.name;
  return a.actor.id?.startsWith("cog:") ? words.text(a.actor.id, "") : system;
}

function StatusRow({ from, to, note }: { from: string | null; to: string; note: string | null }) {
  const t = useT(MSG);
  const tx = useTx();
  const label = (s: string) => tx(TRIP_CASE_STATUS_META[s as TripCaseStatus]?.label ?? s.replace(/_/g, " "));
  return (
    <>
      <p className="text-type-small text-ink">{from ? t("Status: {0} → {1}", label(from), label(to)) : t("Status: {0}", label(to))}</p>
      {note && <p className="break-words text-type-small text-body">{note}</p>}
    </>
  );
}

function Row({ a, words }: { a: ActivityItem; words: CaseText }) {
  const t = useT(MSG);
  const tx = useTx();
  const move = a.kind === "status" ? statusMove(a) : null;
  return (
    <li className="flex gap-3 border-b border-line2 py-3 last:border-b-0">
      <span className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${a.kind === "status" ? "bg-accent" : "bg-muted2"}`} />
      <div className="min-w-0 flex-1">
        {move ? (
          <StatusRow from={move.from} to={move.to} note={words.note(move.note)} />
        ) : (
          <p className="break-words text-type-small text-ink">{auditText(a, words, tx)}</p>
        )}
        <p className="text-xs text-muted">
          {actorName(a, words, t("System"))} · <DateText value={a.at} withTime />
        </p>
      </div>
    </li>
  );
}

export function CaseActivity({ c }: { c: TripCaseDetail }) {
  const t = useT(MSG);
  const words = useCaseText(c);
  const q = useInfiniteQuery({
    queryKey: ["trip-case", c.code, "activity"],
    queryFn: ({ pageParam }) => api.tripCases.activity(c.code, pageParam),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) => last.next_before ?? undefined,
  });
  const items: ActivityItem[] = q.data?.pages.flatMap((p) => p.items) ?? [];
  return (
    <Section title={t("Activity")} description={t("Status changes and every staff edit on this case and its versions.")}>
      {q.isLoading ? (
        <div className="flex flex-col gap-3" aria-busy="true">
          <Skeleton h={14} />
          <Skeleton w="80%" h={14} />
          <Skeleton w="60%" h={14} />
        </div>
      ) : q.isError ? (
        <QueryError error={q.error} onRetry={() => q.refetch()} what={t("the case activity")} />
      ) : items.length === 0 ? (
        <p className="text-type-small text-muted">{t("Nothing recorded yet.")}</p>
      ) : (
        <ol className="flex flex-col">
          {items.map((a) => (
            <Row key={a.id} a={a} words={words} />
          ))}
        </ol>
      )}
      {q.hasNextPage && (
        <LinkButton onClick={() => q.fetchNextPage()} disabled={q.isFetchingNextPage} className="mt-3">
          {q.isFetchingNextPage ? t("Loading…") : t("Show older")}
        </LinkButton>
      )}
    </Section>
  );
}
