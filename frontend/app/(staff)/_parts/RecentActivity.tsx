"use client";
// app/(staff)/_parts/RecentActivity.tsx — the "Recent activity" card of a supply record (supplier 360, hotel page,
// service page; AA-1324 / AA-1325, UI audit S300 §3.2: the supplier's list was unbounded, 3,167 px). Shows the newest
// ACTIVITY_ROWS rows of what the API returns (it keeps its newest 20, shared by every record reader), then "Showing the
// latest 5" and "Open in audit log" for a reader with audit.read (the audit log filtered to the record).

import Link from "next/link";
import { DateText, Section, useCan } from "@/ui";
import { useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { MSG } from "./RecentActivity.messages";

/** technical-constant: the card's row count (the issue's "activity at most 5 rows"), a layout size, not a policy. */
export const ACTIVITY_ROWS = 5;

export interface ActivityRow {
  id: string;
  at: string;
  action: string;
  entity_type: string;
  entity_label: string | null;
  summary: string | null;
  actor: { id: string | null; name: string | null };
}

export function RecentActivity({
  items,
  auditEntityId,
  labelTypes = [],
  icon,
  testId = "recent-activity",
}: {
  items: ActivityRow[];
  /** The record's UUID: "Open in audit log" links to /audit-log?entity_id=… (audit.read only). */
  auditEntityId?: string;
  /** Entity types whose row also names its record (a contract, a rate, a room type). */
  labelTypes?: readonly string[];
  /** An icon per row (the supplier page marks contracts, rates and the supplier itself). */
  icon?: (row: ActivityRow) => React.ReactNode;
  testId?: string;
}) {
  const t = useT(MSG);
  const canAudit = useCan("audit.read");
  const shown = items.slice(0, ACTIVITY_ROWS);
  const more = items.length > shown.length;
  return (
    <Section testId={testId} title={t("Recent activity")}>
      {shown.length === 0 ? (
        <p className="text-type-small text-muted">{t("Nothing recorded yet.")}</p>
      ) : (
        <ol className="flex flex-col" data-testid={`${testId}-rows`}>
          {shown.map((a) => (
            <ActivityItem key={a.id} a={a} showLabel={labelTypes.includes(a.entity_type)} icon={icon?.(a)} />
          ))}
        </ol>
      )}
      <ActivityFooter more={more ? shown.length : 0} auditId={canAudit && auditEntityId && shown.length > 0 ? auditEntityId : null} />
    </Section>
  );
}

function ActivityItem({ a, showLabel, icon }: { a: ActivityRow; showLabel: boolean; icon?: React.ReactNode }) {
  const t = useT(MSG);
  const tx = useTx();
  return (
    <li className="flex gap-3 border-b border-line2 py-2.5 first:pt-0 last:border-b-0 last:pb-0">
      {icon && <span className="grid h-8 w-8 shrink-0 place-items-center rounded-full bg-panel text-muted">{icon}</span>}
      <span className="min-w-0">
        <span className="block text-type-small font-medium text-ink">
          {tx(a.summary ?? a.action)}
          {showLabel && a.entity_label && <span className="font-normal text-muted"> · {tx(a.entity_label)}</span>}
        </span>
        <span className="text-xs text-muted">
          {a.actor.name ?? (a.actor.id ? t("Staff") : t("System"))} · <DateText value={a.at} withTime />
        </span>
      </span>
    </li>
  );
}

/** "Showing the latest 5" when rows were left out, and the audit log link (`auditId`: the record id, or null). */
function ActivityFooter({ more, auditId }: { more: number; auditId: string | null }) {
  const t = useT(MSG);
  if (!more && !auditId) return null;
  return (
    <p className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-line2 pt-3 text-xs text-muted">
      <span>{more ? t("Showing the latest {0}", more) : null}</span>
      {auditId && (
        <Link href={`/audit-log?entity_id=${encodeURIComponent(auditId)}`} className="text-type-small font-semibold text-accent-deep hover:underline">
          {t("Open in audit log")}
        </Link>
      )}
    </p>
  );
}
