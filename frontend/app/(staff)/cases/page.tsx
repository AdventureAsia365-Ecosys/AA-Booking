"use client";
// app/(staff)/cases/page.tsx — Trip case list (W1, UI spec §4.5; Figma TRIP CASES MANAGEMENT).
// GET /booking/trip-cases with server pagination; GET /booking/trip-cases/summary for the tab counts.
// Saved-filter tabs, the FilterBar and the page all live in the URL, so a filtered list is shareable.
// An explicit Status / Sales rep filter overrides the preset of the active tab.
// "To close" (finance, admin: trip_case.approve_close) lists the completed trips not closed yet with what blocks each
// (_parts/CloseQueue.tsx, GET /booking/trip-cases/close-queue).

import Link from "next/link";
import { useRouter } from "next/navigation";
import type { ReactNode } from "react";
import { useQuery, type UseQueryResult } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import { ArrowRight } from "lucide-react";
import { api } from "@/lib/api/client";
import type { TripCaseListItem, TripCaseStatus, TripCaseSummary } from "@/lib/api/types";
import { useOffsetPage, PAGE_SIZES } from "@/lib/useOffsetPage";
import {
  Code,
  DataTable,
  DateText,
  FilterBar,
  PageFrame,
  PersonCell,
  Pill,
  Section,
  Tabs,
  TripCaseStatusBadge,
  useUrlFilters,
  } from "@/ui";
import { LIST_TABS, tabCount as countSlot } from "@/ui/booking/listTabs";
import { CloseQueue, useCloseTab } from "./_parts/CloseQueue";
import { QueryError, isForbidden } from "./_parts/QueryError";
import { StatusMultiSelect, parseStatuses } from "./_parts/StatusMultiSelect";
import { sortStaff, useStaffDirectory } from "./_parts/StaffSelect";
import { casePartyLabel, casePartySub } from "@/ui/booking/caseFacts";
import { daysText } from "@/ui/booking/plural";
import { useT } from "@/ui/core/useI18n";
import { Phrase } from "@/ui/local/Phrase";
import { useTx } from "@/ui/local/useTx";
import { MSG } from "./page.messages";

const PRE_SALE: TripCaseStatus[] = ["new_inquiry", "discovery", "building", "proposal_sent"];
const CLOSED: TripCaseStatus[] = ["completed", "cancelled"];

/** Saved filters (spec §4.5): each sets the status / assignee query. AA-1128: no "Inquiries" tab (customer inquiries
 *  were the retired B2C channel; an old ?tab=inquiries link opens All), and the pre-sale statuses are named
 *  "Pre-sale", not "Active" (confirmed and later cases are open too). */
const CASE_TABS = [
  { key: "all", label: "All" },
  { key: "mine", label: "Mine", assignee: "me" },
  { key: "unassigned", label: "Unassigned", assignee: "none" },
  { key: "active", label: "Pre-sale", status: PRE_SALE },
  { key: "closed", label: "Closed", status: CLOSED },
] as const;

/** The row's open button: its accessible name ("Open TC-000028") in the UI language. */
function OpenCaseLink({ code }: { code: string }) {
  const tr = useT(MSG);
  return (
    <Link
      href={`/cases/${encodeURIComponent(code)}`}
      aria-label={tr("Open {0}", code)}
      onClick={(e) => e.stopPropagation()}
      className="grid h-8 w-8 place-items-center rounded-md border border-line text-muted hover:border-accent-border hover:text-accent-deep"
    >
      <ArrowRight size={15} />
    </Link>
  );
}

/** Tab counts that the summary endpoint answers exactly; Mine / Unassigned have no exact count there. */
function tabCount(key: string, s: TripCaseSummary | undefined): number | undefined {
  if (!s) return undefined;
  const sum = (list: TripCaseStatus[]) => list.reduce((n, st) => n + (s.by_status[st] ?? 0), 0);
  if (key === "all") return Object.values(s.by_status).reduce((a, b) => a + b, 0);
  if (key === "active") return sum(PRE_SALE);
  if (key === "closed") return sum(CLOSED);
  return undefined;
}

export default function TripCasesPage() {
  const tr = useT(MSG);
  const tx = useTx();
  const { get, set } = useUrlFilters();
  const paging = useOffsetPage();
  const closeTab = useCloseTab(get("tab"));
  const tab = CASE_TABS.find((t) => t.key === get("tab")) ?? CASE_TABS[0];
  const pickedStatus = parseStatuses(get("status"));
  const status = pickedStatus.length ? pickedStatus : "status" in tab ? [...tab.status] : undefined;
  const assignee = get("sales") || ("assignee" in tab ? tab.assignee : undefined);
  const filters = {
    q: get("q") || undefined,
    status,
    assignee,
    source: get("source") || undefined,
    created_from: get("from") || undefined,
    created_to: get("to") || undefined,
    sort: "-updated_at",
    limit: paging.limit,
    offset: paging.offset,
  };
  const list = useQuery({ queryKey: ["trip-cases", "list", filters], queryFn: () => api.tripCases.list(filters) });
  const summary = useQuery({ queryKey: ["trip-cases", "summary"], queryFn: () => api.tripCases.summary(), staleTime: 60_000 });
  const directory = useStaffDirectory();

  const forbidden = isForbidden(list.error);

  // AA-996 (audit slice 1): drawn in the table toolbar, so the filters and the Columns / CSV tools share one row.
  const filterBar = (
    <FilterBar
      search={{ placeholder: tr("Search case code") }}
      selects={[
        {
          key: "sales",
          label: tr("Sales rep"),
          allLabel: tr("All reps"),
          options: [
            { value: "none", label: tr("Unassigned") },
            ...sortStaff(directory.data?.items ?? []).map((s) => ({ value: s.cis_user_id, label: s.name ?? s.cis_user_id })),
          ],
          // AA-910 (S250): the staff names load after the page; a fixed width keeps the bar from growing and
          // wrapping when they arrive (the /cases CLS of 0.12 on Dev). AA-996: 150, so every filter fits one row at 1440.
          width: 150,
        },
        {
          key: "source",
          label: tr("Source"),
          allLabel: tr("All sources"),
          options: [
            { value: "tripplanner", label: tr("TripPlanner") },
            { value: "manual", label: tr("Manual") },
            { value: "cis", label: tr("CIS trip plan") },
            { value: "crm", label: tr("B2B agency (CRM)") },
          ],
          width: 150,
        },
      ]}
      dateRange={{ fromKey: "from", toKey: "to", label: tr("Created") }}
      extraKeys={["status"]}
    >
      <StatusMultiSelect value={pickedStatus} onChange={(next) => set("status", next.length ? next.join(",") : null)} />
    </FilterBar>
  );

  return (
    <PageFrame
      title={tr("Trip cases")}
      description={tr("Every partner booking in one list, from the first request to the trip itself.")}
      // AA-1046: no "New trip case": a staff-made case was a B2C case; B2B cases come from the partner API.
    >
      {forbidden ? (
        <Section>
          <QueryError error={list.error} what={tr("trip cases")} />
        </Section>
      ) : (
        <>
          <Tabs
            {...LIST_TABS}
            ariaLabel={tx("Saved filters")}
            tabs={[
              ...CASE_TABS.map(({ key, label }) => ({
                key,
                label: tx(label),
                count: countSlot(tabCount(key, summary.data), summary.isPending && key !== "mine" && key !== "unassigned"),
              })),
              ...closeTab.tabs,
            ]}
            active={closeTab.pick(tab.key)}
            onChange={(key) => set("tab", key === CASE_TABS[0].key ? null : key)}
          />
          {closeTab.active ? (
            <CloseQueue />
          ) : (
            <CaseListSection list={list} filterBar={filterBar} pristine={tab.key === "all" && !get("q") && !pickedStatus.length} />
          )}
        </>
      )}
    </PageFrame>
  );
}

/** The case table (or its error), under the saved-filter tabs. ``pristine``: the All tab with no search or status. */
function CaseListSection({
  list,
  filterBar,
  pristine,
}: {
  list: UseQueryResult<{ items: TripCaseListItem[]; total: number }>;
  filterBar: ReactNode;
  pristine: boolean;
}) {
  const tr = useT(MSG);
  const router = useRouter();
  const paging = useOffsetPage();
  return (
    <Section>
      {list.isError ? (
        <>
          <div className="mb-4">{filterBar}</div>
          <QueryError error={list.error} onRetry={() => list.refetch()} what={tr("trip cases")} />
        </>
      ) : (
        <DataTable<TripCaseListItem>
          filters={filterBar}
          searchable={false}
          tableId="trip-cases"
          data={list.data?.items ?? []}
          columns={CASE_COLUMNS}
          getRowId={(r) => r.id}
          loading={list.isLoading}
          pageSizeOptions={PAGE_SIZES}
          serverPagination={{
            pageIndex: paging.pageIndex,
            pageSize: paging.pageSize,
            total: list.data?.total ?? 0,
            onChange: paging.onChange,
          }}
          enableCsv
          csvFilename="trip-cases.csv"
          emptyTitle={pristine ? tr("No trip cases yet") : tr("No trip cases match these filters")}
          emptyDescription={
            pristine
              ? tr("Cases appear here when a partner agency sends a booking through the B2B API.")
              : tr("Change the filters or the tab, or use Reset filters to see every case.")
          }
          onRowClick={(r) => router.push(`/cases/${encodeURIComponent(r.code)}`)}
          tableMinWidth={1000}
        />
      )}
    </Section>
  );
}

// AA-910 (S250): fits the list frame at 1400 and 1440 px with 20 px to spare: customer 180 px, trip 170 px, sales 90 px
// on desktop (full text in the tooltips); a date never breaks inside itself, and the status pill never shrinks.
// AA-996: compact density (768-1199 px, ui/booking/DataTable.tsx): customer 140 px, trip 120 px, and Sales opens in the
// row's details drawer, so the list fits a 960 px window (a 1440 px laptop at 150 % zoom) with 20 px to spare.
// AA-1236 (S300 UI audit P2-03): a phone card (< 768 px) shows the case code as its title, then at most four labelled
// fields by `meta.priority` (status 1, trip 2, dates 3, customer 4) and the unlabelled open button; Sales has no
// priority, so it stays on the wide table only (the case page shows the team).
const CASE_COLUMNS: ColumnDef<TripCaseListItem, unknown>[] = [
  { id: "code", header: "Case", accessorKey: "code", cell: ({ row }) => <Code>{row.original.code}</Code> },
  {
    id: "customer",
    header: "For",
    meta: { priority: 4 },
    accessorFn: (r) => casePartyLabel(r),
    cell: ({ row }) => (
      <PersonCell
        className="md:max-w-[140px] min-[1200px]:max-w-[180px]"
        name={casePartyLabel(row.original)}
        sub={casePartySub(row.original)}
        chips={row.original.channel === "b2b" ? <Pill tone="accent" dot={false}>B2B</Pill> : null}
      />
    ),
  },
  {
    id: "trip",
    header: "Trip",
    meta: { priority: 2 },
    accessorKey: "trip_title",
    cell: ({ row }) => (
      <span className="block max-w-[280px] text-type-small text-body md:max-w-[120px] min-[1200px]:max-w-[170px]">
        <span className="block truncate" title={row.original.trip_title ?? undefined}>
          {row.original.trip_title ?? <Phrase text="Custom trip" />}
        </span>
        {row.original.leg_count > 1 && <span className="text-xs text-muted"><Phrase text={`+${row.original.leg_count - 1} more legs`} /></span>}
        {row.original.source_system === "tripplanner" && row.original.leg_count <= 1 && (
          <span className="text-xs text-muted"><Phrase text="From TripPlanner" /></span>
        )}
      </span>
    ),
  },
  {
    // AA-910: pax shares this cell (line 2, "20 days · 6 pax") so the list fits 1440 px. The accessor stays the plain
    // start date: sorting is by date (no-date rows together, as before) and the CSV column holds the date only. The kit
    // CSV exports one value per visible column, so the list CSV no longer has a Pax column (the case page has it).
    id: "dates",
    header: "Dates / pax",
    meta: { priority: 3 },
    accessorKey: "start_date",
    cell: ({ row }) => {
      const r = row.original;
      const sub = [r.duration_days ? daysText(r.duration_days) : null, r.pax ? `${r.pax} pax` : null].filter(Boolean).join(" · ");
      if (!r.start_date) {
        return (
          <span className="text-type-small text-muted">
            {r.duration_days ? <span className="whitespace-nowrap"><Phrase text={daysText(r.duration_days)} /></span> : "—"}
            {r.duration_days ? <span className="block text-xs"><Phrase text="no date yet" /></span> : null}
            {r.pax ? <span className="block text-xs"><Phrase text={`${r.pax} pax`} /></span> : null}
          </span>
        );
      }
      return (
        <span className="text-type-small text-body">
          <DateText value={r.start_date} className="whitespace-nowrap" />
          {r.trip_end_date && (
            <>
              {" "}
              – <DateText value={r.trip_end_date} className="whitespace-nowrap" />
            </>
          )}
          {sub && <span className="block text-xs text-muted"><Phrase text={sub} /></span>}
        </span>
      );
    },
  },
  {
    // AA-910: "Updated" sits under the status pill (as on /hotels and /services) so the list fits 1440 px. The
    // accessor stays the plain status (sorting and the CSV column are the status only, as on those lists).
    id: "status",
    header: "Status",
    meta: { priority: 1 },
    accessorKey: "status",
    cell: ({ row }) => (
      <span className="flex flex-col items-start gap-1">
        <TripCaseStatusBadge status={row.original.status} />
        {/* AA-910: the date never breaks, but it may drop under "Updated" (a row older than 7 days shows the full date, much wider than "3 d ago"). */}
        <span className="text-xs text-muted">
          <Phrase text="Updated" /> <DateText value={row.original.updated_at} relative className="whitespace-nowrap" />
        </span>
      </span>
    ),
  },
  {
    id: "sales",
    header: "Sales",
    meta: { compact: "drawer" },
    accessorFn: (r) => r.assignees.find((a) => a.role === "sales")?.name ?? "",
    cell: ({ row }) => {
      const sales = row.original.assignees.find((a) => a.role === "sales");
      if (!sales) return <span className="text-type-small text-muted"><Phrase text="Unassigned" /></span>;
      const name = sales.name ?? sales.cis_user_id;
      return (
        <span className="block text-type-small text-body md:max-w-[90px] md:truncate" title={name}>
          {name}
        </span>
      );
    },
  },
  {
    id: "open",
    header: "",
    enableSorting: false,
    meta: { hideLabelOnCard: true },
    cell: ({ row }) => <OpenCaseLink code={row.original.code} />,
  },
];
