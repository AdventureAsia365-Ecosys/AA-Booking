"use client";
// app/(staff)/services/_parts/ServicesView.tsx — Services (W2, AA-823; UI spec §3 / §6.3; Figma ACTIVITY MANAGEMENT
// 07): activities, transfers, guides, entrances and meals Booking buys, at CIS places. GET /booking/services with
// server-side search, type / status / country filters and pagination; a row opens /services/{SVC-code}. Admin and
// contracting add, edit and deactivate (supply.write); sales read.
// AA-1326 (UI audit S300 §3.2: "a service with 0 rates looks sellable"): a Sellable column (active, an active supplier,
// a rate in force today: lib/supplyReadiness.ts) with what stops it, also in the CSV.

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import { Ban, Eye, Plus, Power } from "lucide-react";
import { SERVICE_TYPES, supplyApi, type Service } from "@/lib/api/supply";
import { PAGE_SIZES, useOffsetPage } from "@/lib/useOffsetPage";
import { Button, Code, DataTable, DateText, FilterBar, PageFrame, Section, useUrlFilters, RowMenu, type RowMenuItem } from "@/ui";
import { useCountries } from "@/app/(staff)/cases/_parts/CountryPicker";
import { SERVICE_TYPE_LABEL, UNIT_LABEL } from "@/app/(staff)/_parts/supply";
import { useRecordStatus } from "@/app/(staff)/_parts/useRecordStatus";
import { SellableRatesCell } from "@/app/(staff)/_parts/Sellable";
import { recordSellable } from "@/lib/supplyReadiness";
import { SupplierStatusBadge } from "@/app/(staff)/suppliers/_parts/shared";
import { ServiceFormDrawer } from "./ServiceFormDrawer";
import { useT } from "@/ui/core/useI18n";
import { Phrase } from "@/ui/local/Phrase";
import { useTx } from "@/ui/local/useTx";
import { MSG } from "./ServicesView.messages";

export const serviceHref = (s: Pick<Service, "code">) => `/services/${encodeURIComponent(s.code)}`;

export function ServicesView() {
  const tr = useT(MSG);
  const tx = useTx();
  const router = useRouter();
  const { get } = useUrlFilters();
  const paging = useOffsetPage();
  const countries = useCountries();
  const status = useRecordStatus();
  const [adding, setAdding] = useState(false);

  const filters = {
    q: get("q") || undefined,
    type: get("type") || undefined,
    status: get("status") || undefined,
    country: get("country") || undefined,
    sort: get("sort") || undefined,
  };
  const list = useQuery({
    queryKey: ["services", "list", filters, paging.limit, paging.offset],
    queryFn: () => supplyApi.services({ ...filters, limit: paging.limit, offset: paging.offset }),
  });

  function menuFor(row: Service): RowMenuItem[] {
    const items: RowMenuItem[] = [{ label: tr("View service"), icon: <Eye size={15} />, onSelect: () => router.push(serviceHref(row)) }];
    if (status.canToggle(row.status === "active")) {
      items.push(
        row.status === "active"
          ? { label: tr("Deactivate"), icon: <Ban size={15} />, onSelect: () => status.ask("service", { code: row.code, name: row.title }, false), danger: true, divider: true }
          : { label: tr("Activate"), icon: <Power size={15} />, onSelect: () => status.ask("service", { code: row.code, name: row.title }, true), divider: true },
      );
    }
    return items;
  }

  const columns: ColumnDef<Service, unknown>[] = [
    ...COLUMNS,
    {
      id: "actions",
      header: tr("Actions"),
      enableSorting: false,
      cell: ({ row }) => <RowMenu items={menuFor(row.original)} label={tr("Actions for {0}", row.original.title)} />,
    },
  ];
  const filtered = !!(filters.q || filters.type || filters.status || filters.country);
  return (
    <PageFrame
      title={tr("Services")}
      description={tr("Activities, transfers, guides, entrances and meals Booking buys, at CIS places. Customer-facing text stays in CIS.")}
      actions={
        status.canWrite && (
          <Button variant="primary" onClick={() => setAdding(true)}>
            <Plus size={15} /> {tr("Add service")}
          </Button>
        )
      }
    >
      <Section>
        <div className="bk-dt-sticky-end">
          <DataTable<Service>
            filters={
              <FilterBar
                search={{ placeholder: tr("Search title, SVC- code or supplier") }}
                selects={[
                  { key: "type", label: tr("Type"), allLabel: tr("All types"), options: SERVICE_TYPES.map((t) => ({ value: t, label: tx(SERVICE_TYPE_LABEL[t]) })) },
                  {
                    key: "status",
                    label: tr("Status"),
                    allLabel: tr("All statuses"),
                    options: [
                      { value: "active", label: tr("Active") },
                      { value: "inactive", label: tr("Inactive") },
                    ],
                  },
                  {
                    key: "country",
                    label: tr("Country"),
                    allLabel: tr("All countries"),
                    options: (countries.data?.items ?? []).map((c) => ({ value: c.iso2, label: c.name })),
                    width: 170, // the countries load after the page: a fixed width keeps the bar from shifting (CLS)
                  },
                  {
                    key: "sort",
                    label: tr("Sort"),
                    allLabel: tr("Title A–Z"),
                    options: [
                      { value: "-updated_at", label: tr("Recently updated") },
                      { value: "-created_at", label: tr("Newest first") },
                      { value: "service_type", label: tr("Type") },
                    ],
                  },
                ]}
              />
            }
            searchable={false}
            tableId="services"
            enableCsv
            csv={SERVICE_CSV}
            csvFilename="services.csv"
            data={list.data?.items ?? []}
            columns={columns}
            getRowId={(r) => r.id}
            loading={list.isLoading}
            error={list.isError ? (list.error as Error).message : null}
            onRetry={() => list.refetch()}
            pageSizeOptions={PAGE_SIZES}
            serverPagination={{ pageIndex: paging.pageIndex, pageSize: paging.pageSize, total: list.data?.total ?? 0, onChange: paging.onChange }}
            emptyTitle={filtered ? tr("No services match") : tr("No services yet")}
            emptyDescription={
              filtered
                ? tr("Change the search or the filters, or reset them to see every service.")
                : status.canWrite
                  ? tr("Add the first service with Add service. Its supplier needs the matching category.")
                  : tr("Contracting adds services here; they appear once created.")
            }
            onRowClick={(r) => router.push(serviceHref(r))}
            tableMinWidth={860}
          />
        </div>
      </Section>
      {adding && <ServiceFormDrawer onClose={() => setAdding(false)} onSaved={(s) => router.push(serviceHref(s))} />}
      {status.dialogs}
    </PageFrame>
  );
}

// AA-910: the table fits the list frame at 1400 and 1440 px with 20 px to spare (S250: name 190 px, place 130 px). Text cells have a max width (a table cell grows to its
// content, so `truncate` alone never cuts; the CIS marker of the place is in the column header), the pricing unit sits under the type, "Updated" sits under the status pill,
// and the row menu column stays pinned to the right when a narrower window makes the table scroll inside its frame.
const COLUMNS: ColumnDef<Service, unknown>[] = [
  {
    id: "service",
    header: "Service",
    accessorFn: (r) => r.title,
    cell: ({ row }) => (
      <span className="flex min-w-0 max-w-[190px] flex-col">
        <span className="truncate text-type-body font-medium text-ink" title={row.original.title}>
          {row.original.title}
        </span>
        <Code>{row.original.code}</Code>
      </span>
    ),
  },
  {
    id: "type",
    header: "Type",
    accessorKey: "service_type",
    cell: ({ row }) => (
      <span className="flex flex-col whitespace-nowrap text-type-small text-body">
        <Phrase text={SERVICE_TYPE_LABEL[row.original.service_type] ?? row.original.service_type} />
        <span className="max-w-[120px] whitespace-normal text-xs text-muted">
          <Phrase text={UNIT_LABEL[row.original.unit]} />
          {/* AA-1326: the max group size sits under the type (the Max pax column made room for Sellable). */}
          {row.original.max_group_size != null && (
            <>
              {" · "}
              <Phrase text={`Up to ${row.original.max_group_size} pax`} />
            </>
          )}
        </span>
      </span>
    ),
  },
  {
    id: "place",
    header: "Place (CIS)",
    accessorFn: (r) => r.destination?.name ?? r.country_name ?? "",
    cell: ({ row }) => {
      const text = row.original.destination?.name ?? row.original.country_name ?? "—";
      return (
        <span className="flex min-w-0 items-center text-type-small text-body md:max-w-[130px]">
          <span className="md:truncate" title={text}>
            {text}
          </span>
        </span>
      );
    },
  },
  {
    id: "supplier",
    header: "Supplier",
    accessorKey: "supplier_name",
    cell: ({ row }) => (
      <span className="block break-words text-type-small text-body md:max-w-[120px] md:truncate" title={row.original.supplier_name}>
        {row.original.supplier_name}
      </span>
    ),
  },
  // AA-1325 / AA-1326: Sellable takes the place of the Rates column (a sellable row shows its rates in force under the
  // chip; the CSV keeps both).
  {
    id: "sellable",
    header: "Sellable",
    enableSorting: false,
    accessorFn: (r) => (serviceSellable(r).sellable ? "Sellable" : "Not sellable"),
    cell: ({ row }) => <SellableRatesCell {...serviceSellable(row.original)} rates={row.original.rates_in_force} />,
  },
  {
    id: "status",
    header: "Status",
    accessorKey: "status",
    cell: ({ row }) => (
      <span className="flex flex-col items-end gap-1 md:items-start">
        <SupplierStatusBadge status={row.original.status} />
        {/* AA-910: the date never breaks, but it may drop under "Updated" (a row older than 7 days shows the full date, much wider than "3 d ago"). */}
        <span className="text-xs text-muted">
          <Phrase text="Updated" /> <DateText value={row.original.updated_at} relative className="whitespace-nowrap" />
        </span>
      </span>
    ),
  },
];

/** A service sells when it and its supplier are active and a rate is in force today (lib/supplyReadiness.ts). */
export function serviceSellable(s: Pick<Service, "status" | "supplier_status" | "rates_in_force">) {
  return recordSellable({ status: s.status, supplier_status: s.supplier_status, rates_in_force: s.rates_in_force });
}

/** The CSV of the services list: the table's facts plus the rate count the Sellable column folds in. */
const SERVICE_CSV: { header: string; value: (s: Service) => unknown }[] = [
  { header: "Code", value: (s) => s.code },
  { header: "Service", value: (s) => s.title },
  { header: "Type", value: (s) => s.service_type },
  { header: "Unit", value: (s) => s.unit },
  { header: "Place", value: (s) => s.destination?.name ?? s.country_name ?? "" },
  { header: "Supplier", value: (s) => s.supplier_name },
  { header: "Max pax", value: (s) => s.max_group_size ?? "" },
  { header: "Rates in force", value: (s) => s.rates_in_force },
  { header: "Sellable", value: (s) => (serviceSellable(s).sellable ? "yes" : "no") },
  { header: "Status", value: (s) => s.status },
  { header: "Updated", value: (s) => s.updated_at },
];
