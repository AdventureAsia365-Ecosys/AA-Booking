"use client";
// app/(staff)/today/_parts/SalesBlock.tsx — the sales block under the Today list (W1, UI spec §4.2; Figma OVERVIEW).
// AA-1318: was the body of the Dashboard (app/(staff)/page.tsx, now the Today page). Its KPI tiles (In progress,
// Proposals sent, Inactive staff, Supplier answers pending) moved to TodayKpis.tsx with the profit tile, at most four,
// under the list; this block keeps the recent cases, the pipeline by phase and "My queue".
//
// Data (all real, no placeholders):
//   GET /booking/trip-cases/summary                       → pipeline by phase
//   GET /booking/trip-cases?sort=-updated_at&limit=5      → "Recent trip cases"
//   GET /booking/trip-cases?assignee=me&status=<open>&…   → "My queue"
// content_creator has no trip case permission, so it gets the catalog card (CIS) instead. Open for the people who
// work trip cases (trip_case.write), folded under "Sales overview" for the others (AA-1190).

import Link from "next/link";
import { useState } from "react";
import { useRouter } from "next/navigation";
import { type UseQueryResult, useQuery } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import { ArrowRight, ChevronDown, ChevronRight, Lock } from "lucide-react";
import { ApiError, api } from "@/lib/api/client";
import type { TripCaseListItem, TripCaseStatus, TripCaseSummary } from "@/lib/api/types";
import { canSeePage } from "@/lib/rbac";
import {
  Button,
  Code,
  DataTable,
  DateText,
  EmptyState,
  ErrorState,
  ManagedInCisLink,
  PersonCell,
  STATUS_PHASES,
  Section,
  SkeletonBar,
  TripCaseStatusBadge,
  useIsPhone,
  useStaff,
} from "@/ui";
import { retryUnlessClientError } from "@/ui/booking/QueryProvider";
import { casePartyLabel, casePartySub } from "@/ui/booking/caseFacts";
import { useT } from "@/ui/core/useI18n";
import { Phrase } from "@/ui/local/Phrase";
import { useTx } from "@/ui/local/useTx";
import { MSG } from "./SalesBlock.messages";

/** Every status that still needs work (the summary's `open` uses the same rule). */
const OPEN_STATUSES = STATUS_PHASES.flatMap((p) => p.statuses).filter((s) => s !== "completed");

const EMPTY_CASES = "Partner agency bookings appear here.";

const casesHref = (statuses: readonly string[]) => `/cases?status=${encodeURIComponent(statuses.join(","))}`;

/** The sales block: the case lists for whoever reads trip cases, the catalog card (CIS) for the others. */
export function SalesBlock() {
  const { permissions, tabs } = useStaff();
  const canCases = canSeePage(permissions, "/cases", tabs);
  return canCases ? <SalesOverview /> : <CatalogDashboard />;
}

/** AA-1190: the sales block, open for the people who work trip cases (trip_case.write), folded for the others. */
function SalesOverview() {
  const tr = useT(MSG);
  // The "sales focus" decides only whether the block starts open (no write is offered here, so no case gate).
  const sales = useStaff().permissions.includes("trip_case.write");
  const [open, setOpen] = useState(false);
  if (sales) return <SalesDashboard />;
  return (
    <>
      <Section
        testId="sales-overview"
        title={tr("Sales overview")}
        description={tr("Trip case counts, recent cases, the pipeline and your queue.")}
        actions={
          <Button size="sm" variant="ghost" onClick={() => setOpen((v) => !v)} aria-expanded={open} testId="sales-overview-toggle">
            <span className="inline-flex items-center gap-1.5">
              {open ? <ChevronDown size={13} /> : <ChevronRight size={13} />} {open ? tr("Hide") : tr("Show")}
            </span>
          </Button>
        }
      />
      {open ? <SalesDashboard /> : null}
    </>
  );
}

function isForbidden(e: unknown): boolean {
  return e instanceof ApiError && e.status === 403;
}

/** Permission-denied state (the API refused; the shell already hides pages a role cannot open). */
function NoAccess({ what }: { what: string }) {
  const tr = useT(MSG);
  return (
    <EmptyState
      icon={<Lock size={28} />}
      title={tr("You do not have access to this")}
      description={tr("Your Booking role cannot see {0}. Ask a Booking admin if you need it.", what)}
    />
  );
}

function SalesDashboard() {
  const tr = useT(MSG);

  const summary = useQuery({ queryKey: ["trip-cases", "summary"], queryFn: api.tripCases.summary, retry: retryUnlessClientError });
  const recent = useQuery({
    queryKey: ["trip-cases", "recent"],
    queryFn: () => api.tripCases.list({ sort: "-updated_at", limit: 5 }),
    retry: retryUnlessClientError,
  });

  if (isForbidden(summary.error) && isForbidden(recent.error)) {
    return (
      <Section>
        <NoAccess what={tr("trip cases")} />
      </Section>
    );
  }

  const s = summary.data;

  return (
    <>
      {summary.isError && !isForbidden(summary.error) && (
        <Section>
          <ErrorState
            message={tr("The dashboard counts could not load. {0}", (summary.error as Error).message)}
            onRetry={() => summary.refetch()}
          />
        </Section>
      )}

      <RecentCases recent={recent} />

      <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
        <PipelineCard summary={s} loading={summary.isLoading} failed={summary.isError} />
        <MyQueue />
      </div>
    </>
  );
}

/** The five cases updated most recently: cards on a phone, a table elsewhere. */
function RecentCases({ recent }: { recent: UseQueryResult<Awaited<ReturnType<typeof api.tripCases.list>>, unknown> }) {
  const tr = useT(MSG);
  const tx = useTx();
  const router = useRouter();
  const isPhone = useIsPhone();
  return (
    <Section
      title={tr("Recent trip cases")}
      description={tr("The five cases updated most recently.")}
      padded={false}
      actions={
        <Link
          href="/cases"
          className="inline-flex items-center gap-1 rounded-full border border-accent-border px-3.5 py-1.5 text-xs font-semibold text-accent-deep hover:bg-accent-tint"
        >
          {tr("View all cases")} <ArrowRight size={13} />
        </Link>
      }
    >
      {isForbidden(recent.error) ? (
        <NoAccess what={tr("trip cases")} />
      ) : isPhone ? (
        <RecentCards
          items={recent.data?.items}
          loading={recent.isLoading}
          error={recent.isError ? (recent.error as Error).message : null}
          onRetry={() => recent.refetch()}
        />
      ) : (
        <div className="p-5">
          <DataTable<TripCaseListItem>
            searchable={false}
            tableId="dashboard-recent-cases"
            data={recent.data?.items ?? []}
            columns={RECENT_COLUMNS}
            getRowId={(r) => r.id}
            loading={recent.isLoading}
            error={recent.isError ? (recent.error as Error).message : null}
            onRetry={() => recent.refetch()}
            pageSize={5}
            pageSizeOptions={[5]}
            emptyTitle={tr("No trip cases yet")}
            emptyDescription={tx(EMPTY_CASES)}
            onRowClick={(r) => router.push(`/cases/${encodeURIComponent(r.code)}`)}
            tableMinWidth={760}
          />
        </div>
      )}
    </Section>
  );
}

const RECENT_COLUMNS: ColumnDef<TripCaseListItem, unknown>[] = [
  { id: "code", header: "Case", accessorKey: "code", cell: ({ row }) => <Code>{row.original.code}</Code> },
  {
    id: "customer",
    header: "For",
    accessorFn: (r) => casePartyLabel(r),
    cell: ({ row }) => (
      <PersonCell
        className="md:max-w-[220px]"
        name={casePartyLabel(row.original)}
        sub={casePartySub(row.original)}
      />
    ),
  },
  {
    id: "trip",
    header: "Trip",
    accessorKey: "trip_title",
    cell: ({ row }) => <TripText item={row.original} />,
  },
  { id: "status", header: "Status", accessorKey: "status", cell: ({ row }) => <TripCaseStatusBadge status={row.original.status} /> },
  {
    id: "sales",
    header: "Sales",
    cell: ({ row }) => <span className="text-type-small text-body">{salesOf(row.original) ?? <Phrase text="Unassigned" />}</span>,
  },
  {
    id: "updated",
    header: "Updated",
    accessorKey: "updated_at",
    cell: ({ row }) => <DateText value={row.original.updated_at} relative className="text-type-small text-muted" />,
  },
];

/** The sales rep's name, or null when nobody is assigned (the page shows "Unassigned" in the UI language). */
function salesOf(c: TripCaseListItem): string | null {
  return c.assignees.find((a) => a.role === "sales")?.name ?? null;
}

function TripText({ item }: { item: TripCaseListItem }) {
  const tr = useT(MSG);
  return (
    <span className="text-type-small text-body">
      {item.trip_title ?? tr("Custom trip")}
      {item.leg_count > 1 && <span className="text-muted"> {tr("+{0} legs", item.leg_count - 1)}</span>}
    </span>
  );
}

/** Phone layout of the recent cases (390 px): one card per case instead of a sideways-scrolling table. */
function RecentCards({
  items,
  loading,
  error,
  onRetry,
}: {
  items: TripCaseListItem[] | undefined;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
}) {
  const tr = useT(MSG);
  const tx = useTx();
  if (loading) {
    return (
      <ul aria-busy="true" aria-label={tr("Loading recent trip cases")}>
        {[0, 1, 2].map((i) => (
          <li key={i} className="flex flex-col gap-2 border-b border-line2 px-4 py-3 last:border-b-0">
            <SkeletonBar w="40%" h={12} />
            <SkeletonBar w="75%" h={12} />
          </li>
        ))}
      </ul>
    );
  }
  if (error) return <ErrorState message={tx(error)} onRetry={onRetry} />;
  if (!items?.length) {
    return (
      <EmptyState title={tr("No trip cases yet")} description={tx(EMPTY_CASES)} />
    );
  }
  return (
    <ul>
      {items.map((c) => (
        <li key={c.id} className="border-b border-line2 last:border-b-0">
          <Link href={`/cases/${encodeURIComponent(c.code)}`} className="flex flex-col gap-1.5 px-4 py-3 hover:bg-bg">
            <span className="flex items-center justify-between gap-2">
              <Code>{c.code}</Code>
              <TripCaseStatusBadge status={c.status} />
            </span>
            <span className="truncate text-type-small font-semibold text-ink">{tx(casePartyLabel(c))}</span>
            <TripText item={c} />
            <span className="flex items-center justify-between gap-2 text-xs text-muted">
              <span className="truncate">{salesOf(c) ?? tr("Unassigned")}</span>
              <DateText value={c.updated_at} relative />
            </span>
          </Link>
        </li>
      ))}
    </ul>
  );
}

/** The 13 statuses grouped into the 4 phases of the case stepper (Nghiệp S236 decision 4), plus Cancelled. */
function PipelineCard({ summary, loading, failed }: { summary: TripCaseSummary | undefined; loading: boolean; failed: boolean }) {
  const tr = useT(MSG);
  const tx = useTx();
  const phases = STATUS_PHASES.map((p) => ({
    ...p,
    count: summary ? p.statuses.reduce((t, k) => t + (summary.by_status[k] ?? 0), 0) : 0,
  }));
  const cancelled = summary?.by_status.cancelled ?? 0;
  const max = Math.max(1, ...phases.map((p) => p.count), cancelled);
  return (
    <Section
      title={tr("Pipeline by phase")}
      description={tr("All trip cases, grouped like the case stepper.")}
      actions={
        summary ? (
          <span className="text-right text-xs text-muted">
            <span className="font-semibold text-ink">{summary.open}</span> {tr("open ·")}
            <span className="font-semibold text-ink">{summary.mom_delta.created_this_month}</span> {tr("opened so far this month · {0} in all of last month", summary.mom_delta.created_last_month)}
          </span>
        ) : undefined
      }
    >
      {loading ? (
        <div className="flex flex-col gap-3" aria-busy="true">
          {[0, 1, 2, 3].map((i) => (
            <SkeletonBar key={i} h={14} />
          ))}
        </div>
      ) : failed || !summary ? (
        <p className="text-type-small text-muted">{tr("Counts unavailable.")}</p>
      ) : (
        <ul className="flex flex-col gap-3">
          {[...phases, { key: "cancelled", label: tr("Cancelled"), statuses: ["cancelled" as TripCaseStatus], count: cancelled }].map((p) => (
            <li key={p.key}>
              <Link href={casesHref(p.statuses)} className="group grid grid-cols-[96px_minmax(0,1fr)_40px] items-center gap-3">
                <span className="text-type-small text-body group-hover:text-ink">{tx(p.label)}</span>
                <span className="h-2 overflow-hidden rounded-full bg-line2">
                  <span
                    className={`block h-full rounded-full ${p.key === "cancelled" ? "bg-muted2" : "bg-accent"}`}
                    style={{ width: `${(p.count / max) * 100}%` }}
                  />
                </span>
                <span className="bk-tabular text-right text-type-small font-semibold text-ink">{p.count}</span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </Section>
  );
}

/** "My queue" (spec §3): open cases assigned to the signed-in staff member, most recently touched first. */
function MyQueue() {
  const tr = useT(MSG);
  const tx = useTx();
  const q = useQuery({
    queryKey: ["trip-cases", "my-queue"],
    queryFn: () => api.tripCases.list({ assignee: "me", status: OPEN_STATUSES, sort: "-updated_at", limit: 5 }),
    retry: retryUnlessClientError,
  });
  return (
    <Section
      title={tr("My queue")}
      description={tr("Open cases assigned to you.")}
      padded={false}
      actions={
        <Link href="/cases?tab=mine" className="text-xs font-semibold text-accent-deep hover:underline">
          {tr("All my cases")}
        </Link>
      }
    >
      {q.isLoading ? (
        <div className="flex flex-col gap-3 p-5" aria-busy="true">
          {[0, 1, 2].map((i) => (
            <SkeletonBar key={i} h={14} />
          ))}
        </div>
      ) : isForbidden(q.error) ? (
        <NoAccess what={tr("trip cases")} />
      ) : q.isError ? (
        <ErrorState message={tx((q.error as Error).message)} onRetry={() => q.refetch()} />
      ) : !q.data?.items.length ? (
        <EmptyState title={tr("Nothing assigned to you")} description={tr("Cases you are assigned to appear here.")} />
      ) : (
        <ul>
          {q.data.items.map((c) => (
            <li key={c.id} className="border-b border-line2 last:border-b-0">
              <Link
                href={`/cases/${encodeURIComponent(c.code)}`}
                className="flex flex-wrap items-center justify-between gap-2 px-5 py-3 hover:bg-bg"
              >
                <span className="flex min-w-0 items-center gap-2">
                  <Code>{c.code}</Code>
                  <span className="truncate text-type-small text-ink">{tx(casePartyLabel(c))}</span>
                </span>
                <TripCaseStatusBadge status={c.status} />
              </Link>
            </li>
          ))}
        </ul>
      )}
    </Section>
  );
}

function CatalogDashboard() {
  const tr = useT(MSG);
  return (
    <Section title={tr("Catalog")} description={tr("Tours, destinations and countries are written in CIS and read here.")}>
      <div className="flex flex-col gap-3 text-type-small text-body">
        <p>
          {tr("Your role works on catalog content. Booking shows that content read-only. Edit tours, places and photos in the CIS admin.")}
        </p>
        <ManagedInCisLink label={tr("Open CIS admin")} />
      </div>
    </Section>
  );
}
