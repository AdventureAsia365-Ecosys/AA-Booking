"use client";
// app/(staff)/trip-checks/page.tsx — Trip checks (AA-682 S2, bk-027; S252 design §6, UI spec §3, Figma TRIP CHECKS (03)).
// Every pre-departure check across the sold, unfinished trip cases (GET /booking/trip-checks, ops.read), soonest due
// first, paged on the server; filters in the URL (search, status, owner, check, due). A row opens the check drawer
// (status, due date, owner, note, emergency contact on a B2C trip). The three standard checks are added by the system
// when a trip is confirmed; custom checks are added on the case's Checks tab. The trip case status moves by itself with
// the travel dates (bk_case_lifecycle, daily); the last runs are listed under the table.
// AA-996 (Figma TRIP CHECKS, audit item 8): status tabs with counts above the list (Open / Overdue / Done / Not
// applicable / All; the counts come with the list, under the same owner / check / search filters, and are hidden while
// a due window narrows the rows) and, in the Trip
// case cell, how far that trip is from ready ("3/9": its done and not-applicable checks of all its checks).
// AA-1323 (S300 UI audit §3.2): the page opens on the readiness board ("By trip": one row per upcoming B2B trip,
// _parts/ReadinessBoard.tsx); "All checks" is the check list below. A link with a check-list filter (the Today overdue
// tiles: ?due=overdue&owner=me) opens the check list (ui/booking/tripReadiness.ts tripChecksView). Overdue counts only
// the B2B trips that have not left: a departed trip and a kept read-only b2c case are nobody's work.

import { useState } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import { ApiError } from "@/lib/api/client";
import { TRIP_CHECK_CODE_LABEL, tripChecksApi, type LifecycleRun, type TripCheck, type TripCheckCounts } from "@/lib/api/tripChecks";
import { PAGE_SIZES, useOffsetPage } from "@/lib/useOffsetPage";
import {
  DataTable,
  DateText,
  FilterBar,
  PageFrame,
  Pill,
  Section,
  SegmentedControl,
  Tabs,
  TripCaseStatusBadge,
  TripCheckStatusBadge,
  useCan,
  useUrlFilters,
} from "@/ui";
import { casePartyLabel, checkProgress, tabCountsShown } from "@/ui/booking/caseFacts";
import { LIST_TABS, tabCount } from "@/ui/booking/listTabs";
import { tripChecksView, type TripChecksView } from "@/ui/booking/tripReadiness";
import { CheckDrawer, checkTitle, isOverdue } from "./_parts/CheckDrawer";
import { ReadinessBoard } from "./_parts/ReadinessBoard";
import { useT } from "@/ui/core/useI18n";
import { Phrase } from "@/ui/local/Phrase";
import { useTx } from "@/ui/local/useTx";
import { MSG } from "./page.messages";

const STATUS_TABS = [
  { key: "open", label: "Open" },
  { key: "overdue", label: "Overdue" },
  { key: "done", label: "Done" },
  { key: "not_applicable", label: "Not applicable" },
  { key: "all", label: "All" },
] as const;
type StatusTab = (typeof STATUS_TABS)[number]["key"];

/** The tab the URL shows: Overdue = open checks with the "overdue" due filter; otherwise the status key. */
function activeTab(status: string, due: string): StatusTab {
  if ((status === "" || status === "open") && due === "overdue") return "overdue";
  return (STATUS_TABS.find((t) => t.key === status)?.key ?? "open") as StatusTab;
}

/** "3/9" and a thin bar: the trip's resolved checks of all its checks (/trip-checks rows only). */
function TripProgress({ checks }: { checks: TripCheck["trip_case"]["checks"] }) {
  const tx = useTx();
  const p = checkProgress(checks);
  if (!p) return null;
  return (
    <span className="flex items-center gap-1.5" title={tx(p.label)} data-testid="trip-progress">
      <span className="block h-1.5 w-14 overflow-hidden rounded-full bg-line2" aria-hidden="true">
        <span className={`block h-full rounded-full ${p.pct === 100 ? "bg-success" : "bg-accent"}`} style={{ width: `${p.pct}%` }} />
      </span>
      <span className="bk-tabular text-type-caption text-muted">
        <span className="sr-only">{tx(p.label)}</span>
        <span aria-hidden="true">
          {p.resolved}/{p.total}
        </span>
      </span>
    </span>
  );
}

const DUE_WINDOWS: Record<string, number> = { overdue: -1, "7d": 7, "14d": 14, "30d": 30 };

function dueBefore(key: string): string | undefined {
  const days = DUE_WINDOWS[key];
  if (days === undefined) return undefined;
  const d = new Date();
  d.setDate(d.getDate() + days);
  return d.toISOString().slice(0, 10);
}

/** The list read of the URL filters. AA-1318: the Overdue tab lists only the trips that have not departed, the rows
 *  its count (and the Today list's overdue checks) counts. */
function listQuery(get: (key: string) => string, status: string, paging: { limit: number; offset: number }) {
  const due = get("due");
  return {
    status,
    q: get("q") || undefined,
    assignee: get("owner") || undefined,
    code: get("check") || undefined,
    due_before: dueBefore(due),
    upcoming: due === "overdue" ? true : undefined,
    limit: paging.limit,
    offset: paging.offset,
  };
}

// AA-996 (Figma audit, deviation 8): the list fits 1440 px with its Status column in view (it was cut at the card edge):
// the free-text cells (check, customer, owner) truncate with the full text in the tooltip.
/** A check's title: a standard check's name in the UI language, a custom check's title as typed. */
function CheckTitle({ check }: { check: TripCheck }) {
  const tx = useTx();
  const title = tx(checkTitle(check));
  return (
    <span className="truncate text-type-body font-medium text-ink" title={title}>
      {title}
    </span>
  );
}

const COLUMNS: ColumnDef<TripCheck, unknown>[] = [
  {
    id: "task",
    header: "Check",
    accessorFn: (r) => checkTitle(r),
    cell: ({ row }) => (
      <span className="flex min-w-0 flex-col md:max-w-[170px]">
        <CheckTitle check={row.original} />
        <span className="text-xs text-muted">
          <Phrase text={row.original.standard ? "Standard" : "Custom"} />
        </span>
      </span>
    ),
  },
  {
    id: "case",
    header: "Trip case",
    accessorFn: (r) => r.trip_case.code,
    cell: ({ row }) => {
      const t = row.original.trip_case;
      return (
        <span className="flex min-w-0 flex-col gap-1">
          <Link
            href={`/cases/${encodeURIComponent(t.code)}?tab=checks`}
            onClick={(e) => e.stopPropagation()}
            className="text-type-small font-medium text-accent-deep hover:underline"
          >
            {t.code}
          </Link>
          <TripCaseStatusBadge status={t.status} />
          <TripProgress checks={t.checks} />
        </span>
      );
    },
  },
  {
    id: "customer",
    header: "For",
    accessorFn: (r) => casePartyLabel(r.trip_case),
    enableSorting: false,
    cell: ({ row }) => {
      const t = row.original.trip_case;
      if (t.channel === "b2b") return <Pill tone="accent" dot={false}><Phrase text="B2B agency" /></Pill>;
      return (
        <span className="block max-w-[180px] truncate text-type-small text-body md:max-w-[96px]" title={casePartyLabel(t)}>
          {casePartyLabel(t)}
        </span>
      );
    },
  },
  {
    id: "start",
    header: "Trip starts",
    accessorFn: (r) => r.trip_case.start_date ?? "",
    cell: ({ row }) =>
      row.original.trip_case.start_date ? <DateText value={row.original.trip_case.start_date} className="whitespace-nowrap text-type-small" /> : <span className="text-muted">—</span>,
  },
  {
    id: "due",
    header: "Due",
    accessorFn: (r) => r.due_date ?? "",
    cell: ({ row }) =>
      row.original.due_date ? (
        <DateText value={row.original.due_date} className={`whitespace-nowrap text-type-small ${isOverdue(row.original) ? "font-semibold text-danger" : ""}`} />
      ) : (
        <span className="text-muted">—</span>
      ),
  },
  {
    id: "owner",
    header: "Owner",
    accessorFn: (r) => (r.assignee ? (r.assignee.name ?? r.assignee.id) : "Anyone"),
    enableSorting: false,
    cell: ({ row }) => {
      const name = row.original.assignee ? (row.original.assignee.name ?? row.original.assignee.id) : "Anyone";
      return (
        <span className="block max-w-[180px] truncate text-type-small text-body md:max-w-[100px]" title={name}>
          {name}
        </span>
      );
    },
  },
  {
    id: "status",
    header: "Status",
    accessorFn: (r) => r.status,
    cell: ({ row }) => <TripCheckStatusBadge status={row.original.status} overdue={isOverdue(row.original)} />,
  },
];

export default function TripChecksPage() {
  const tr = useT(MSG);
  const canRead = useCan("ops.read");
  const { get, setMany } = useUrlFilters();
  const view = tripChecksView(get);
  // Switching view drops the other view's filters and the page (a clean list each time).
  const pickView = (next: TripChecksView) =>
    setMany({ view: next === "trips" ? null : next, status: null, due: null, owner: null, check: null, state: null, q: null, page: null });
  return (
    <PageFrame
      title={tr("Trip checks")}
      description={tr("Is every trip ready before it leaves? Open checks, overdue ones and supplier confirmations of the agency trips still to depart.")}
      actions={
        canRead ? (
          <SegmentedControl<TripChecksView>
            label={tr("Show")}
            size="sm"
            value={view}
            onChange={pickView}
            testId="trip-checks-view"
            options={[
              { value: "trips", label: tr("By trip") },
              { value: "checks", label: tr("All checks") },
            ]}
          />
        ) : undefined
      }
    >
      {canRead && view === "trips" ? <ReadinessBoard /> : <CheckList canRead={canRead} />}
      {canRead && <LifecycleRuns />}
    </PageFrame>
  );
}

/** The check list's filters (search, status, due window, owner, check). */
function CheckFilters() {
  const tr = useT(MSG);
  const tx = useTx();
  return (
    <FilterBar
      search={{ placeholder: tr("Search case code or check") }}
      selects={[
        {
          key: "status",
          label: tr("Status"),
          allLabel: tr("Open"),
          options: [
            { value: "done", label: tr("Done") },
            { value: "not_applicable", label: tr("Not applicable") },
            { value: "all", label: tr("All statuses") },
          ],
          width: 150,
        },
        {
          key: "due",
          label: tr("Due"),
          allLabel: tr("Any time"),
          options: [
            { value: "overdue", label: tr("Overdue") },
            { value: "7d", label: tr("Within 7 days") },
            { value: "14d", label: tr("Within 14 days") },
            { value: "30d", label: tr("Within 30 days") },
          ],
          width: 150,
        },
        {
          key: "owner",
          label: tr("Owner"),
          allLabel: tr("Anyone"),
          options: [
            { value: "me", label: tr("Mine") },
            { value: "none", label: tr("No owner") },
          ],
          width: 130,
        },
        {
          key: "check",
          label: tr("Check"),
          allLabel: tr("All checks"),
          options: Object.entries(TRIP_CHECK_CODE_LABEL).map(([value, label]) => ({ value, label: tx(label) })),
          width: 170,
        },
      ]}
    />
  );
}

/** The status tabs of the check list: the active tab from the URL, its switch and the tabs with their counts. The counts
 *  arrive with the list; the last ones are kept while a new page / filter loads (no flicker), and they show only when
 *  each badge equals what its tab lists (they ignore the due filter: tabCountsShown). */
function useCheckTabs(fresh: TripCheckCounts | null, pending: boolean) {
  const tx = useTx();
  const { get, setMany } = useUrlFilters();
  const tab = activeTab(get("status"), get("due"));
  const pickTab = (key: string) => {
    // Overdue is the open list with the "overdue" due filter; leaving it clears that filter (other due windows stay).
    const due = get("due") === "overdue" ? null : get("due") || null;
    if (key === "overdue") setMany({ status: null, due: "overdue" });
    else setMany({ status: key === "open" ? null : key, due });
  };
  const [counts, setCounts] = useState<TripCheckCounts | null>(null);
  if (fresh && JSON.stringify(fresh) !== JSON.stringify(counts)) setCounts(fresh);
  const shown = tabCountsShown(tab, get("due"));
  const tabs = STATUS_TABS.map(({ key, label }) => ({
    key,
    label: tx(label),
    count: tabCount(shown ? counts?.[key] : undefined, shown && !counts && pending),
  }));
  return { tab, pickTab, tabs };
}

/** The check the drawer shows (a row of the current page), and its setter. */
function useOpenCheck(items: TripCheck[]): [TripCheck | null, (id: string | null) => void] {
  const [openId, setOpenId] = useState<string | null>(null);
  return [items.find((c) => c.id === openId) ?? null, setOpenId];
}

/** The list's error line and empty state. */
function useListTexts(error: unknown, canRead: boolean, status: string) {
  const tr = useT(MSG);
  const message = error instanceof ApiError ? error.message : tr("Could not load the checks");
  let emptyTitle = tr("Trip checks need the operations role");
  if (canRead) emptyTitle = status === "open" ? tr("No open check") : tr("No check matches");
  return { message, emptyTitle, emptyDescription: tr("Checks appear when a trip is confirmed. Change the filters to widen the list.") };
}

/** "All checks": every check across the open sold cases, soonest due first (the list before AA-1323). */
function CheckList({ canRead }: { canRead: boolean }) {
  const tx = useTx();
  const { get } = useUrlFilters();
  const paging = useOffsetPage();
  const status = get("status") || "open";
  const query = listQuery(get, status, paging);
  const list = useQuery({ queryKey: ["trip-checks", "list", query], queryFn: () => tripChecksApi.list(query), enabled: canRead });
  const items = list.data?.items ?? [];
  const [open, setOpenId] = useOpenCheck(items);
  const { tab, pickTab, tabs } = useCheckTabs(list.data?.counts ?? null, list.isPending);
  const texts = useListTexts(list.error, canRead, status);

  return (
    <>
      {canRead && <Tabs {...LIST_TABS} ariaLabel={tx("Saved filters")} active={tab} onChange={pickTab} tabs={tabs} />}
      <Section>
        <DataTable<TripCheck>
          filters={<CheckFilters />}
          searchable={false}
          tableId="trip-checks"
          enableCsv
          csvFilename="trip-checks.csv"
          data={items}
          columns={COLUMNS}
          getRowId={(r) => r.id}
          loading={list.isLoading}
          error={list.isError ? texts.message : null}
          onRetry={() => list.refetch()}
          pageSizeOptions={PAGE_SIZES}
          serverPagination={{ pageIndex: paging.pageIndex, pageSize: paging.pageSize, total: list.data?.total ?? 0, onChange: paging.onChange }}
          emptyTitle={texts.emptyTitle}
          emptyDescription={texts.emptyDescription}
          onRowClick={(r) => setOpenId(r.id)}
          tableMinWidth={980}
        />
      </Section>
      <CheckDrawer check={open} open={!!open} onClose={() => setOpenId(null)} showCase />
    </>
  );
}

/** The latest daily runs: what the case lifecycle moved (or, in a DRY RUN, would move) and the reminders it wrote. */
function LifecycleRuns() {
  const tr = useT(MSG);
  const tx = useTx();
  const runs = useQuery({ queryKey: ["trip-checks", "runs"], queryFn: () => tripChecksApi.runs(6), staleTime: 60_000 });
  const items = runs.data?.items ?? [];
  return (
    <Section
      title={tr("Automatic updates")}
      description={
        runs.data
          ? tr("Once a day the trip status follows the travel dates (Pre-departure, On trip, Completed){0}, and owners are reminded of checks due soon.", runs.data.scheduled_mode === "dry_run" ? "; the daily run is still a dry run (it only reports)" : "")
          : tr("Once a day the trip status follows the travel dates and owners are reminded of checks due soon.")
      }
    >
      {runs.isLoading ? (
        <p className="text-type-small text-muted">{tr("Loading…")}</p>
      ) : runs.isError ? (
        <p className="text-type-small text-danger">{tr("Could not load the runs.")}</p>
      ) : items.length === 0 ? (
        <p className="text-type-small text-muted">{tr("No run yet.")}</p>
      ) : (
        <ul className="flex flex-col divide-y divide-line2 text-type-small">
          {items.map((r) => (
            <li key={r.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
              <span className="min-w-0 text-body">{tx(runSummary(r))}</span>
              <span className="flex items-center gap-2 text-xs text-muted">
                <Pill tone={r.status === "succeeded" ? "success" : r.status === "failed" ? "danger" : "neutral"} dot={false}>
                  {r.status}
                </Pill>
                <DateText value={r.finished_at ?? r.created_at} withTime />
              </span>
            </li>
          ))}
        </ul>
      )}
    </Section>
  );
}

function runSummary(r: LifecycleRun): string {
  const res = (r.result ?? {}) as Record<string, unknown>;
  if (r.kind === "bk_ops_reminders") {
    return `Reminders: ${Number(res.checks_due_notified ?? 0)} check(s) due, ${Number(res.supplier_waiting_notified ?? 0)} supplier answer(s) waiting, ${Number(res.payments_notified ?? 0)} payment(s) due or overdue`;
  }
  const moves = (res.moves ?? {}) as Record<string, number>;
  const total = Object.values(moves).reduce((a, b) => a + Number(b || 0), 0);
  const dry = res.mode === "dry_run";
  return `Trip status${dry ? " (dry run)" : ""}: ${total} move(s)${dry ? " would be made" : ""}, ${Number(res.blocked ?? 0)} blocked${
    res.scoped ? " · one case" : ""
  }`;
}
