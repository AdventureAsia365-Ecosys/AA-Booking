"use client";
// app/(staff)/trip-checks/_parts/ReadinessBoard.tsx — the /trip-checks readiness board (AA-1323, S300 UI audit §3.2
// "Trip checks": a board of the trips leaving soon, one row per case, red only for work that can still be done).
// GET /booking/trip-checks/readiness (ops.read): every upcoming B2B trip on the check board, soonest departure first,
// with its checks counted, the overdue ones (open and due before today: every row is a trip that has not left, so
// these are real), the next due date and whether its suppliers confirmed. Tabs: Needs attention (an open check or the
// suppliers not confirmed; default), Ready, All, with counts under the search. A row opens the case's Checks tab.

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import { ApiError } from "@/lib/api/client";
import { tripChecksApi, type ReadinessState, type TripReadiness } from "@/lib/api/tripChecks";
import { PAGE_SIZES, useOffsetPage } from "@/lib/useOffsetPage";
import { DataTable, DateText, FilterBar, Pill, Section, TripCaseStatusBadge, useUrlFilters } from "@/ui";
import { checkProgress } from "@/ui/booking/caseFacts";
import { daysUntil } from "@/ui/booking/tripReadiness";
import { SavedTabs } from "@/app/(staff)/_parts/SavedTabs";
import { useT } from "@/ui/core/useI18n";
import { MSG } from "./ReadinessBoard.messages";

const STATES: { key: ReadinessState; label: "Needs attention" | "Ready" | "All" }[] = [
  { key: "attention", label: "Needs attention" },
  { key: "ready", label: "Ready" },
  { key: "all", label: "All" },
];

/** Today as "YYYY-MM-DD" in the browser (the rows arrive after hydration, so no server / client mismatch). */
function localToday(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

function Departs({ row }: { row: TripReadiness }) {
  const t = useT(MSG);
  const days = daysUntil(row.start_date, localToday());
  if (!row.start_date || days === null) return <span className="text-type-small text-muted">{t("No start date")}</span>;
  return (
    <span className="flex flex-col">
      <DateText value={row.start_date} className="whitespace-nowrap text-type-small text-ink" />
      <span className="text-xs text-muted">
        {days <= 0 ? t("Leaves today") : days === 1 ? t("Leaves tomorrow") : t("Leaves in {0} days", days)}
      </span>
    </span>
  );
}

function Checks({ row }: { row: TripReadiness }) {
  const t = useT(MSG);
  const p = checkProgress(row.checks);
  return (
    <span className="flex flex-col gap-1" data-testid="readiness-checks">
      {p ? (
        <span className="flex items-center gap-1.5">
          <span className="block h-1.5 w-12 overflow-hidden rounded-full bg-line2" aria-hidden="true">
            <span className={`block h-full rounded-full ${p.pct === 100 ? "bg-success" : "bg-accent"}`} style={{ width: `${p.pct}%` }} />
          </span>
          <span className="bk-tabular text-xs text-muted">
            <span className="sr-only">{t("{0} of {1} resolved", p.resolved, p.total)}</span>
            <span aria-hidden="true">
              {p.resolved}/{p.total}
            </span>
          </span>
        </span>
      ) : (
        <span className="text-xs text-muted">{t("No checks")}</span>
      )}
      {row.checks.open > 0 && (
        <span className={`text-xs ${row.checks.overdue > 0 ? "font-semibold text-danger" : "text-body"}`}>
          {row.checks.overdue > 0
            ? t("{0} open, {1} overdue", row.checks.open, row.checks.overdue)
            : t("{0} open", row.checks.open)}
        </span>
      )}
    </span>
  );
}

function NextDue({ row }: { row: TripReadiness }) {
  if (!row.next_due_date) return <span className="text-muted">—</span>;
  return (
    <DateText value={row.next_due_date} className={`whitespace-nowrap text-type-small ${row.checks.overdue > 0 ? "font-semibold text-danger" : ""}`} />
  );
}

function Suppliers({ row }: { row: TripReadiness }) {
  const t = useT(MSG);
  if (!row.suppliers_confirmed) return <Pill tone="warning">{t("Waiting")}</Pill>;
  return <Pill tone="success">{row.supply_state === "none" ? t("Nothing to book") : t("Booked")}</Pill>;
}

function useReadinessColumns(): ColumnDef<TripReadiness, unknown>[] {
  const t = useT(MSG);
  return [
    {
      id: "trip",
      header: t("Trip"),
      accessorFn: (r) => r.code,
      cell: ({ row }) => (
        <span className="flex min-w-0 flex-col gap-1">
          <Link
            href={`/cases/${encodeURIComponent(row.original.code)}?tab=checks`}
            onClick={(e) => e.stopPropagation()}
            className="text-type-small font-medium text-accent-deep hover:underline"
          >
            {row.original.code}
          </Link>
          <span className="block max-w-[160px] truncate text-xs text-muted" title={row.original.agency_name ?? undefined}>
            {row.original.agency_name ?? t("B2B agency")}
          </span>
        </span>
      ),
    },
    { id: "departs", header: t("Departs"), accessorFn: (r) => r.start_date ?? "", cell: ({ row }) => <Departs row={row.original} /> },
    { id: "checks", header: t("Checks"), accessorFn: (r) => r.checks.open, cell: ({ row }) => <Checks row={row.original} /> },
    {
      id: "next",
      header: t("Next due"),
      accessorFn: (r) => r.next_due_date ?? "",
      cell: ({ row }) => <NextDue row={row.original} />,
    },
    {
      id: "suppliers",
      header: t("Suppliers"),
      accessorFn: (r) => (r.suppliers_confirmed ? 1 : 0),
      cell: ({ row }) => <Suppliers row={row.original} />,
    },
    {
      id: "status",
      header: t("Status"),
      meta: { compact: "drawer" },
      accessorFn: (r) => r.status,
      cell: ({ row }) => (
        <span className="flex flex-col items-start gap-1">
          <TripCaseStatusBadge status={row.original.status} />
          {row.original.ready && <Pill tone="success" dot={false}>{t("Ready")}</Pill>}
        </span>
      ),
    },
    {
      id: "sales",
      header: t("Sales"),
      meta: { compact: "drawer" },
      accessorFn: (r) => r.sales_name ?? "",
      enableSorting: false,
      cell: ({ row }) => (
        <span className="block max-w-[110px] truncate text-type-small text-body" title={row.original.sales_name ?? undefined}>
          {row.original.sales_name ?? "—"}
        </span>
      ),
    },
  ];
}

/** The board's tab from the URL (Needs attention by default). */
function useBoardState(): [ReadinessState, (key: string) => void] {
  const { get, set } = useUrlFilters();
  const state = STATES.find((s) => s.key === get("state"))?.key ?? "attention";
  return [state, (key: string) => set("state", key === "attention" ? null : key)];
}

/** The board's error line and empty title. */
function useBoardTexts(error: unknown, state: ReadinessState) {
  const t = useT(MSG);
  return {
    message: error instanceof ApiError ? error.message : t("Could not load the trips"),
    emptyTitle: state === "attention" ? t("Every upcoming trip is ready") : t("No trip matches"),
  };
}

export function ReadinessBoard() {
  const t = useT(MSG);
  const router = useRouter();
  const { get } = useUrlFilters();
  const paging = useOffsetPage();
  const [state, pickState] = useBoardState();
  const query = { state, q: get("q") || undefined, limit: paging.limit, offset: paging.offset };
  const board = useQuery({ queryKey: ["trip-checks", "readiness", query], queryFn: () => tripChecksApi.readiness(query) });
  const counts = board.data?.counts;

  const columns = useReadinessColumns();
  const texts = useBoardTexts(board.error, state);

  return (
    <>
      <SavedTabs
        param="state"
        ariaLabel={t("Trip readiness")}
        active={state}
        onSelect={pickState}
        tabs={STATES.map(({ key, label }) => ({ key, label: t(label), count: counts?.[key], countPending: !counts && board.isPending }))}
      />
      <Section>
        <DataTable<TripReadiness>
          filters={<FilterBar search={{ placeholder: t("Search trip case code") }} />}
          searchable={false}
          tableId="trip-readiness"
          enableCsv
          csvFilename="trip-readiness.csv"
          data={board.data?.items ?? []}
          columns={columns}
          getRowId={(r) => r.id}
          loading={board.isLoading}
          error={board.isError ? texts.message : null}
          onRetry={() => board.refetch()}
          pageSizeOptions={PAGE_SIZES}
          serverPagination={{ pageIndex: paging.pageIndex, pageSize: paging.pageSize, total: board.data?.total ?? 0, onChange: paging.onChange }}
          emptyTitle={texts.emptyTitle}
          emptyDescription={t("Trips appear here once an agency booking is confirmed, until they leave.")}
          onRowClick={(r) => router.push(`/cases/${encodeURIComponent(r.code)}?tab=checks`)}
          tableMinWidth={860}
        />
      </Section>
    </>
  );
}
