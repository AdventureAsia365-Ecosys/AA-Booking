"use client";
// app/(staff)/audit-log/AuditLogView.tsx — the audit log list (admin; UI spec §3 `/audit-log`, §5 AuditTimeline).
//
// Data: GET /booking/audit-logs (live since bk-005, permission audit.read = admin). Filters live in the URL and map
// 1:1 to the API: entity_type, actor (CIS user id), from / to (dates, `to` inclusive) and entity_id (set by "Only
// this record" on a row, or by a link such as /audit-log?entity_id=<uuid>). Keyset pages via `before`
// ("Show older"); a keyset page carries no total, so the footer counts loaded rows.
// AA-996 (Figma AUDIT LOGS): free-text search `q` (summary, action, record label or actor name; API since this slice)
// and the action badge colours of UI spec §1.3 (ui/booking/audit.ts). Not built: the server CSV export (`?format=csv`,
// spec §6.3). "Export CSV" downloads the rows loaded on screen.
// AA-1226 (S300 UI/UX audit): no id, raw ISO string or raw key on screen. A record reads by the name the API resolved
// (`names` of each page), else its stored label unless that looks like an id, else its type alone; summaries show
// their dates and times in the viewer's zone and their status keys as labels (kit localizeText); the change grid is the
// kit ChangeDiff with Booking field and status labels.
// AA-1405: a third view "Decided by rules" (auto_decided=true, the target of the Today watch row; ops_days=true reads
// from / to as ICT days, as Today counts them): a line per rule with its count (each opens that rule's rows) and a rule
// chip on every row the system decided on its own.
// AA-1416: a fourth view "Contract mismatches" (action=b2b_cancellation.contract_mismatch, the target of the Today
// watch row of agency cancellations whose supplier fees could not be passed on; replaces the AA-1412 view).

import { useMemo, useState } from "react";
import Link from "next/link";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { ClipboardList, Download, Lock, X } from "lucide-react";
import { ApiError, api } from "@/lib/api/client";
import type { AuditLogItem } from "@/lib/api/types";
import { auditValueLabel } from "@/ui/booking/auditLabels";
import {
  AUDIT_ENTITY_LABEL,
  AUDIT_FIELD_LABEL,
  Button,
  ChangeDiff,
  DateText,
  EmptyState,
  ErrorState,
  FilterBar,
  PageFrame,
  Pill,
  Section,
  SkeletonBar,
  Tabs,
  auditActionLabel,
  auditActionTone,
  auditEntityHref,
  auditRecordName,
  auditEntityLabel,
  changeRows,
  downloadCsv,
  IconButton,
  LinkButton,
  localizeText,
  looksLikeId,
  toCsv,
  useCan,
  useDiffFormat,
  useUrlFilters,
  type DiffFormat,
  type DiffLabels,
} from "@/ui";
import { LIST_TABS } from "@/ui/booking/listTabs";
import { retryUnlessClientError } from "@/ui/booking/QueryProvider";
import { useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { MSG } from "./AuditLogView.messages";

const PAGE_SIZE = 50;
const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const DATE_RE = /^\d{4}-\d{2}-\d{2}$/;
const RULE_RE = /^[a-z][a-z0-9_]{0,63}$/;
/** The saved views (tabs): every change, owner_self_approved=true, auto_decided=true. */
type AuditView = "all" | "owner_self" | "rules" | "mismatch";
/** AA-1412: the audit action of an agency cancellation that leaves AA paying supplier fees. */
const MISMATCH_ACTION = "b2b_cancellation.contract_mismatch";
const ACTION_RE = /^[a-z][a-z0-9_]*\.[a-z0-9_.]+$/;
/** AA-1405: the rules the system decides by (the API's rule codes) and their labels. */
const RULE_LABEL: Record<string, string> = {
  supplier_full_confirm: "Line accepted on the suppliers' full confirmation",
};

/** The list's filters from the URL (each maps 1:1 to the API; an unreadable value is left out). */
function readFilters(get: (key: string) => string) {
  const valid = (re: RegExp, key: string) => (re.test(get(key)) ? get(key) : undefined);
  return {
    entity_type: get("entity_type") || undefined,
    actor: get("actor") || undefined,
    from: valid(DATE_RE, "from"),
    to: valid(DATE_RE, "to"),
    entity_id: valid(UUID_RE, "entity_id"),
    q: get("q").trim().slice(0, 200) || undefined, // the API caps q at 200 (422 beyond)
    owner_self_approved: ownerSelfParam(get("owner_self_approved")),
    auto_decided: ownerSelfParam(get("auto_decided")),
    auto_rule: valid(RULE_RE, "auto_rule"),
    ops_days: ownerSelfParam(get("ops_days")),
    action: valid(ACTION_RE, "action"),
    limit: PAGE_SIZE,
  };
}

/** The saved view a set of filters is (the tab shown as active). */
function viewOf(filters: ReturnType<typeof readFilters>): AuditView {
  if (filters.action === MISMATCH_ACTION) return "mismatch";
  if (filters.auto_decided || filters.auto_rule) return "rules";
  return filters.owner_self_approved ? "owner_self" : "all";
}

export function AuditLogView() {
  const t = useT(MSG);
  const tx = useTx();
  const canRead = useCan("audit.read");
  const { get, set, setMany } = useUrlFilters();
  const entityId = get("entity_id");
  const entityIdValid = UUID_RE.test(entityId);
  const filters = readFilters(get);
  const view = viewOf(filters);
  const filtered = Object.entries(filters).some(([k, v]) => k !== "limit" && k !== "ops_days" && v !== undefined);

  const feed = useInfiniteQuery({
    queryKey: ["audit", "log", filters],
    queryFn: ({ pageParam }) => api.reference.auditLogs({ ...filters, before: pageParam }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) => last.next_before ?? undefined,
    enabled: canRead,
    retry: retryUnlessClientError,
  });
  const staff = useQuery({
    queryKey: ["staff", "list"],
    queryFn: () => api.staff.list(),
    enabled: canRead,
    retry: retryUnlessClientError,
    staleTime: 5 * 60_000,
  });

  const items = feed.data?.pages.flatMap((p) => p.items) ?? [];
  // AA-1226: the names of every loaded page (each page resolves its own ids).
  const names = useMemo(
    () => Object.assign({}, ...(feed.data?.pages.map((p) => p.names ?? {}) ?? [])) as Record<string, string>,
    [feed.data],
  );
  const forbidden = !canRead || (feed.error instanceof ApiError && feed.error.status === 403);
  const staffOptions = (staff.data?.items ?? [])
    .map((s) => ({ value: s.cis_user_id, label: s.name ?? s.email ?? s.cis_user_id }))
    .sort((a, b) => a.label.localeCompare(b.label));
  const fmt = useDiffFormat();
  const recordLabel = entityIdValid ? filteredRecordLabel(items, entityId, names, tx) : null;
  // A resolved name can carry an ISO day (a departure): put it in words like the rows do.
  const entityLabel = recordLabel ? localizeText(recordLabel, fmt, { names }) : null;

  return (
    <PageFrame
      title={t("Audit log")}
      description={t("Every staff write in Booking, newest first: who did what, when, and the values before and after.")}
      actions={
        <Button variant="secondary" onClick={() => exportCsv(items, names)} disabled={items.length === 0}>
          <Download size={15} /> {t("Export CSV")}
        </Button>
      }
    >
      <AuditViewTabs
        show={canRead}
        active={view}
        onChange={(next) =>
          setMany({
            owner_self_approved: next === "owner_self" ? "true" : null,
            auto_decided: next === "rules" ? "true" : null,
            auto_rule: null,
            action: next === "mismatch" ? MISMATCH_ACTION : null,
          })
        }
      />
      {view === "rules" && !forbidden && (
        <RuleCounts
          byRule={feed.data?.pages[0]?.by_rule}
          active={filters.auto_rule}
          onPick={(rule) => setMany({ auto_decided: "true", auto_rule: rule })}
        />
      )}
      <Section padded={false}>
        <div className="border-b border-line2 px-4 py-4 sm:px-5">
          <FilterBar
            search={{ placeholder: t("Search description, action, record or staff") }}
            selects={[
              {
                key: "entity_type",
                label: t("Record type"),
                allLabel: t("All record types"),
                options: Object.entries(AUDIT_ENTITY_LABEL).map(([value, label]) => ({ value, label: tx(label) })),
              },
              { key: "actor", label: t("Staff member"), allLabel: t("All staff"), options: staffOptions, width: 180 },
            ]}
            dateRange={{ fromKey: "from", toKey: "to", label: t("Date") }}
            extraKeys={["entity_id", "owner_self_approved", "auto_decided", "auto_rule", "ops_days", "action"]}
          >
            {entityId && (
              <span className="inline-flex h-9 max-w-full items-center gap-1.5 rounded-full border border-accent-border bg-accent-tint px-3 text-type-small text-accent-deep">
                <span className="truncate">
                  {entityIdValid ? <>{t("Record:")} {entityLabel ?? t("the selected record")}</> : t("Record id not valid (ignored)")}
                </span>
                <IconButton variant="plain" size="xs" round onClick={() => set("entity_id", null)} label={t("Show every record")}>
                  <X size={13} />
                </IconButton>
              </span>
            )}
          </FilterBar>
        </div>
        {forbidden ? (
          <EmptyState
            icon={<Lock size={28} />}
            title={t("You do not have access to the audit log")}
            description={t("Only Booking admins can read the audit log.")}
          />
        ) : feed.isLoading ? (
          <ListSkeleton />
        ) : feed.isError ? (
          <ErrorState message={tx((feed.error as Error).message)} onRetry={() => feed.refetch()} />
        ) : items.length === 0 ? (
          filtered ? (
            <EmptyState title={t("No entries match these filters")} description={t("Change or reset the filters to see more.")} />
          ) : (
            <EmptyState
              icon={<ClipboardList size={28} />}
              title={t("No audited actions yet")}
              description={t("Every change staff make in Booking (cases, proposals, customers, staff) is recorded here.")}
            />
          )
        ) : (
          <ul aria-label={t("Audit log entries")}>
            {items.map((row) => (
              <AuditRow
                key={row.id}
                row={row}
                names={names}
                filteredByEntity={entityIdValid && row.entity_id === entityId}
                onOnly={(id) => set("entity_id", id)}
              />
            ))}
          </ul>
        )}
        {!forbidden && items.length > 0 && (
          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-line2 px-4 py-3 text-type-small text-muted sm:px-5">
            <span>
              {t("Showing {0} entr{1}{2}", items.length, items.length === 1 ? "y" : "ies", feed.hasNextPage ? t(", newest first") : "")}
            </span>
            {feed.hasNextPage && (
              <Button variant="secondary" size="sm" onClick={() => feed.fetchNextPage()} disabled={feed.isFetchingNextPage}>
                {feed.isFetchingNextPage ? t("Loading…") : t("Show older")}
              </Button>
            )}
          </div>
        )}
      </Section>
    </PageFrame>
  );
}

/** The label of the filtered record, from any loaded row of it (the API filters by id only); never the id itself. */
function filteredRecordLabel(
  items: AuditLogItem[],
  entityId: string,
  names: Record<string, string>,
  tx: (s: string) => string,
): string | null {
  const row = items.find((r) => r.entity_id === entityId);
  if (!row) return names[entityId.toLowerCase()] ?? null;
  return auditRecordName(row, names, looksLikeId) ?? tx(auditEntityLabel(row.entity_type));
}

/** Who did it: the staff name, "System" for a system actor (`system:bk_…`), else "Unknown" (never the id). */
function actorText(row: AuditLogItem): string {
  if (row.actor.name) return row.actor.name;
  if (row.actor.type === "system" || row.actor.id?.startsWith("system:")) return "System";
  return "Unknown";
}

/** The kit ChangeDiff / localizeText labels of one row: Booking field labels and the status labels of its record type,
 *  in the UI language, and the names of the ids on the page. */
function useRowLabels(entityType: string, names: Record<string, string>): DiffLabels {
  const tx = useTx();
  const fieldLabels = useMemo(
    () => Object.fromEntries(Object.entries(AUDIT_FIELD_LABEL).map(([k, v]) => [k, tx(v)])),
    [tx],
  );
  return useMemo(
    () => ({
      fieldLabels,
      names,
      valueLabel: (field: string, value: string) => {
        const label = auditValueLabel(entityType, field, value);
        return label ? tx(label) : null;
      },
    }),
    [entityType, fieldLabels, names, tx],
  );
}

/** The row's sentence: its stored summary with dates, times, ids and status keys in words, else "<type> <verb>". */
function rowSummary(row: AuditLogItem, fmt: DiffFormat, labels: DiffLabels, tx: (s: string) => string): string {
  if (row.summary) return localizeText(row.summary, fmt, labels);
  return `${tx(auditEntityLabel(row.entity_type))} · ${tx(auditActionLabel(row))}`;
}

function AuditRow({
  row,
  names,
  filteredByEntity,
  onOnly,
}: {
  row: AuditLogItem;
  names: Record<string, string>;
  filteredByEntity: boolean;
  onOnly: (entityId: string) => void;
}) {
  const t = useT(MSG);
  const tx = useTx();
  const fmt = useDiffFormat();
  const labels = useRowLabels(row.entity_type, names);
  const [open, setOpen] = useState(false);
  const changes = changeRows(row.before, row.after, fmt, labels).rows;
  const href = auditEntityHref(row);
  const label = auditRecordName(row, names, looksLikeId);
  return (
    <li className="border-b border-line2 px-4 py-3 last:border-b-0 sm:px-5" data-testid="audit-row">
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-1">
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <Pill tone={auditActionTone(row)} dot={false} upper>
            {tx(auditActionLabel(row))}
          </Pill>
          <RuleChip row={row} />
          <span className="text-type-caption text-muted">{tx(auditEntityLabel(row.entity_type))}</span>
          {label &&
            (href ? (
              <Link href={href} className="min-w-0 break-words text-type-small font-medium text-ink hover:underline" data-testid="audit-record">
                {localizeText(label, fmt, labels)}
              </Link>
            ) : (
              <span className="min-w-0 break-words text-type-small font-medium text-ink" data-testid="audit-record">
                {localizeText(label, fmt, labels)}
              </span>
            ))}
        </div>
        <DateText value={row.at} withTime className="shrink-0 text-xs text-muted" />
      </div>
      <p className="mt-1 break-words text-type-small text-ink" data-testid="audit-summary">{rowSummary(row, fmt, labels, tx)}</p>
      <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted">
        <span>
          {t("By")}{" "}
          {row.actor.type === "staff" && row.actor.id ? (
            <Link href={`/staff/${encodeURIComponent(row.actor.id)}`} className="font-medium text-body hover:underline">
              {tx(actorText(row))}
            </Link>
          ) : (
            <span className="font-medium text-body">{tx(actorText(row))}</span>
          )}
        </span>
        {row.entity_id && !filteredByEntity && (
          <LinkButton size="sm" onClick={() => onOnly(row.entity_id as string)}>
            {t("Only this record")}
          </LinkButton>
        )}
        {changes.length > 0 && (
          <LinkButton size="sm" onClick={() => setOpen((o) => !o)} aria-expanded={open}>
            {open ? t("Hide changes") : t("Show changes ({0})", changes.length)}
          </LinkButton>
        )}
      </div>
      {open && (
        <div className="mt-2">
          <ChangeDiff
            before={row.before}
            after={row.after}
            names={labels.names}
            fieldLabels={labels.fieldLabels}
            valueLabel={labels.valueLabel}
            ariaLabel={t("Changes")}
            testId="audit-diff"
          />
        </div>
      )}
    </li>
  );
}

/** Spreadsheet formula guard (CSV injection): staff names, summaries and labels are free text, so a cell that
 *  starts with = + - @ or a tab / CR is prefixed with an apostrophe before export. The kit csv.ts stays
 *  byte-comparable with CIS, so the guard lives here. */
function cell(value: unknown): string {
  if (value == null) return "";
  const s = String(value);
  return /^[=+\-@\t\r]/.test(s) ? `'${s}` : s;
}

function exportCsv(rows: AuditLogItem[], names: Record<string, string>) {
  const csv = toCsv(rows, [
    { header: "At", value: (r) => r.at },
    { header: "Actor", value: (r) => cell(actorText(r)) },
    { header: "Actor id", value: (r) => cell(r.actor.id) },
    { header: "Action", value: (r) => r.action },
    { header: "Record type", value: (r) => r.entity_type },
    { header: "Record", value: (r) => cell(auditRecordName(r, names, looksLikeId)) },
    { header: "Record id", value: (r) => r.entity_id },
    { header: "Summary", value: (r) => cell(r.summary) },
    { header: "Before", value: (r) => (r.before == null ? "" : cell(JSON.stringify(r.before))) },
    { header: "After", value: (r) => (r.after == null ? "" : cell(JSON.stringify(r.after))) },
  ]);
  downloadCsv(`booking-audit-log-${new Date().toISOString().slice(0, 10)}.csv`, csv);
}

function ListSkeleton() {
  const t = useT(MSG);
  return (
    <ul aria-busy="true" aria-label={t("Loading the audit log")}>
      {[0, 1, 2, 3, 4].map((i) => (
        <li key={i} className="flex flex-col gap-2 border-b border-line2 px-5 py-4 last:border-b-0">
          <SkeletonBar w="35%" h={12} />
          <SkeletonBar w="80%" h={12} />
        </li>
      ))}
    </ul>
  );
}

/** A "true" flag of the URL (AA-1158 owner_self_approved; AA-1405 auto_decided, ops_days), else unset. */
function ownerSelfParam(value: string): "true" | undefined {
  return value === "true" ? "true" : undefined;
}

/** AA-1405: the chip of a row the system decided on its own (none on any other row). */
function RuleChip({ row }: { row: AuditLogItem }) {
  const t = useT(MSG);
  const tx = useTx();
  const rule = ruleOf(row);
  if (!rule) return null;
  return (
    <span data-testid="audit-rule">
      <Pill tone="neutral" dot={false}>
        {t("Decided by rule: {0}", tx(RULE_LABEL[rule] ?? rule))}
      </Pill>
    </span>
  );
}

/** AA-1405: the rule a row was decided by (after.auto_rule), if any. */
function ruleOf(row: AuditLogItem): string | null {
  const after = row.after as Record<string, unknown> | null;
  const rule = after && typeof after === "object" ? after.auto_rule : null;
  return typeof rule === "string" && rule ? rule : null;
}

/** The saved views: every change, the business-owner self-approvals (AA-1158) and the decisions the rules made on
 *  their own (AA-1405); each is also the target of a Today row. */
function AuditViewTabs({ show, active, onChange }: { show: boolean; active: AuditView; onChange: (view: AuditView) => void }) {
  const t = useT(MSG);
  if (!show) return null;
  return (
    <Tabs
      {...LIST_TABS}
      ariaLabel={t("Audit log views")}
      active={active}
      onChange={(key) => onChange(key as AuditView)}
      tabs={[
        { key: "all", label: t("All changes") },
        { key: "owner_self", label: t("Business-owner self-approvals") },
        { key: "rules", label: t("Decided by rules") },
        { key: "mismatch", label: t("Contract mismatches") },
      ]}
    />
  );
}

/** AA-1405: one line per rule with its count over every page; a rule opens only its own rows. */
function RuleCounts({
  byRule,
  active,
  onPick,
}: {
  byRule: { rule: string; label: string; count: number }[] | undefined;
  active: string | undefined;
  onPick: (rule: string | null) => void;
}) {
  const t = useT(MSG);
  const tx = useTx();
  if (!byRule || byRule.length === 0) return null;
  return (
    <ul className="mb-3 flex flex-wrap items-center gap-x-4 gap-y-1 text-sm" aria-label={t("Decisions per rule")} data-testid="audit-by-rule">
      {byRule.map((r) => (
        <li key={r.rule}>
          <LinkButton size="sm" onClick={() => onPick(active === r.rule ? null : r.rule)} aria-pressed={active === r.rule}>
            {t("{0}: {1}", tx(RULE_LABEL[r.rule] ?? r.label), r.count)}
          </LinkButton>
        </li>
      ))}
    </ul>
  );
}
