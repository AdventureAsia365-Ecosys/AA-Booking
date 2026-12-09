"use client";
// app/(staff)/b2b-desk/_parts/FunnelListsTab.tsx — B2B desk → "Quotes" and "Holds" (AA-1394, live check of 09/12/2026).
//
// The business owner's Today counts the agency quotes priced and the holds placed this month (B2B funnel); each number
// opens one of these tabs on the same period (`?tab=quotes|holds&from&to&test=1`), whose total is the number she
// clicked (the API counts both with one condition, backend app/b2b/funnel_lists.py). The period is the "Created" date
// filter; "Show test data" (the desk switch) adds the synthetic E2E agencies, as the funnel counts every agency.
// Read-only lists: a quote shows its agency, proposal, price and whether a hold was placed on it; a hold its state,
// end and the trip case it became.

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import { b2bDeskApi, type FunnelHold, type FunnelHoldStatus, type FunnelPage, type FunnelQuote } from "@/lib/api/b2bDesk";
import { PAGE_SIZES, useOffsetPage } from "@/lib/useOffsetPage";
import { DataTable, DateText, FilterBar, Money, Pill, useUrlFilters, type BookingTone } from "@/ui";
import { useT } from "@/ui/core/useI18n";
import { MSG } from "./FunnelListsTab.messages";

const LINK = "font-semibold text-accent-deep hover:underline";

const HOLD_STATUS: Record<FunnelHoldStatus, { label: "Active" | "Booked" | "Expired" | "Released"; tone: BookingTone }> = {
  active: { label: "Active", tone: "warning" },
  confirmed: { label: "Booked", tone: "success" },
  expired: { label: "Expired", tone: "neutral" },
  released: { label: "Released", tone: "neutral" },
};

/** The period and test switch of the URL, and the page of the list. */
function useFunnelQuery() {
  const { get } = useUrlFilters();
  const paging = useOffsetPage();
  const query = {
    from: get("from") || undefined,
    to: get("to") || undefined,
    include_test: get("test") === "1",
    limit: paging.limit,
    offset: paging.offset,
  };
  return { query, paging };
}

function Agency({ name, test }: { name: string; test: boolean }) {
  const t = useT(MSG);
  return (
    <span className="flex min-w-0 flex-col gap-1">
      <span className="break-words font-medium text-ink">{name}</span>
      {test && (
        <span>
          <Pill tone="neutral" dot={false}>{t("Test data")}</Pill>
        </span>
      )}
    </span>
  );
}

function Proposal({ ref_, version }: { ref_: string; version: number }) {
  const t = useT(MSG);
  return (
    <span className="break-all text-type-small text-body" title={ref_}>
      {t("{0}, version {1}", ref_, version)}
    </span>
  );
}

/** "N quotes" / "N holds" over the table: the number the business owner clicked. */
function Total({ what, page }: { what: "quotes" | "holds"; page: FunnelPage<unknown> | undefined }) {
  const t = useT(MSG);
  if (!page) return null;
  const period = page.from && page.to ? t("created {0} to {1}", page.from, page.to) : t("all time");
  return (
    <p className="mb-3 text-type-small text-muted" data-testid={`desk-${what}-total`} data-total={page.total}>
      <span className="font-semibold tabular-nums text-ink">{page.total}</span>{" "}
      {what === "quotes" ? t("quotes priced, {0}", period) : t("holds placed, {0}", period)}
    </p>
  );
}

function PeriodFilter() {
  const t = useT(MSG);
  return <FilterBar dateRange={{ fromKey: "from", toKey: "to", label: t("Created") }} />;
}

export function QuotesTab() {
  const t = useT(MSG);
  const { query, paging } = useFunnelQuery();
  const list = useQuery({ queryKey: ["b2b-desk", "quotes", query], queryFn: () => b2bDeskApi.quotes(query) });
  const columns: ColumnDef<FunnelQuote, unknown>[] = [
    { id: "created", header: t("Priced"), accessorKey: "created_at", cell: ({ row }) => <DateText value={row.original.created_at} withTime /> },
    { id: "agency", header: t("Agency"), accessorKey: "agency_name", cell: ({ row }) => <Agency name={row.original.agency_name} test={row.original.test_data} /> },
    { id: "proposal", header: t("Proposal"), accessorKey: "proposal_ref", cell: ({ row }) => <Proposal ref_={row.original.proposal_ref} version={row.original.proposal_version} /> },
    {
      id: "price",
      header: t("Agency price"),
      accessorKey: "total_b2b_price",
      cell: ({ row }) => <Money amount={row.original.total_b2b_price} currency={row.original.currency} />,
    },
    { id: "valid", header: t("Valid until"), accessorKey: "valid_until", cell: ({ row }) => <DateText value={row.original.valid_until} withTime /> },
    {
      id: "held",
      header: t("Hold"),
      accessorKey: "held",
      cell: ({ row }) => (row.original.held ? <Pill tone="success">{t("Hold placed")}</Pill> : <Pill tone="neutral" dot={false}>{t("No hold")}</Pill>),
    },
  ];
  return (
    <>
      <Total what="quotes" page={list.data} />
      <DataTable<FunnelQuote>
        filters={<PeriodFilter />}
        searchable={false}
        tableId="b2b-desk-quotes"
        data={list.data?.items ?? []}
        columns={columns}
        getRowId={(r) => r.id}
        loading={list.isLoading}
        error={list.isError ? (list.error as Error).message : null}
        onRetry={() => list.refetch()}
        pageSizeOptions={PAGE_SIZES}
        serverPagination={{ pageIndex: paging.pageIndex, pageSize: paging.pageSize, total: list.data?.total ?? 0, onChange: paging.onChange }}
        emptyTitle={t("No quote in this period")}
        emptyDescription={t("A quote comes here when an agency prices a trip in its CRM.")}
        tableMinWidth={860}
      />
    </>
  );
}

export function HoldsTab() {
  const t = useT(MSG);
  const { query, paging } = useFunnelQuery();
  const list = useQuery({ queryKey: ["b2b-desk", "holds", query], queryFn: () => b2bDeskApi.holds(query) });
  const columns: ColumnDef<FunnelHold, unknown>[] = [
    { id: "created", header: t("Placed"), accessorKey: "created_at", cell: ({ row }) => <DateText value={row.original.created_at} withTime /> },
    { id: "agency", header: t("Agency"), accessorKey: "agency_name", cell: ({ row }) => <Agency name={row.original.agency_name} test={row.original.test_data} /> },
    { id: "proposal", header: t("Proposal"), accessorKey: "proposal_ref", cell: ({ row }) => <Proposal ref_={row.original.proposal_ref} version={row.original.proposal_version} /> },
    {
      id: "status",
      header: t("Status"),
      accessorKey: "status",
      cell: ({ row }) => {
        const meta = HOLD_STATUS[row.original.status] ?? { label: row.original.status, tone: "neutral" as const };
        return <Pill tone={meta.tone}>{t(meta.label)}</Pill>;
      },
    },
    { id: "ends", header: t("Hold ends"), accessorKey: "expires_at", cell: ({ row }) => <DateText value={row.original.expires_at} withTime /> },
    {
      id: "case",
      header: t("Trip case"),
      accessorKey: "case_code",
      cell: ({ row }) =>
        row.original.case_code ? (
          <Link href={`/cases/${encodeURIComponent(row.original.case_code)}`} className={LINK}>
            {row.original.case_code}
          </Link>
        ) : (
          <span className="text-muted">—</span>
        ),
    },
  ];
  return (
    <>
      <Total what="holds" page={list.data} />
      <DataTable<FunnelHold>
        filters={<PeriodFilter />}
        searchable={false}
        tableId="b2b-desk-holds"
        data={list.data?.items ?? []}
        columns={columns}
        getRowId={(r) => r.id}
        loading={list.isLoading}
        error={list.isError ? (list.error as Error).message : null}
        onRetry={() => list.refetch()}
        pageSizeOptions={PAGE_SIZES}
        serverPagination={{ pageIndex: paging.pageIndex, pageSize: paging.pageSize, total: list.data?.total ?? 0, onChange: paging.onChange }}
        emptyTitle={t("No hold in this period")}
        emptyDescription={t("A hold comes here when an agency holds a priced trip in its CRM.")}
        tableMinWidth={860}
      />
    </>
  );
}
