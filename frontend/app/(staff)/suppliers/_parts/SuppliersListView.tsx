"use client";
// app/(staff)/suppliers/_parts/SuppliersListView.tsx — Supplier directory (W2, AA-822; UI spec §3 / §6.3, module spec
// 08 screen 1). GET /booking/suppliers with server-side search, status / category / country filters and pagination;
// KPI strip from /suppliers/summary (Total, Active, Inactive, contracts ending in 30 days: 08 conflict 8). Admin and
// contracting add, edit and deactivate (supply.write); sales read. Suppliers are never deleted (08 conflict 4).
// AA-910: fits the 1084 px frame at 1440 px (location under the name, text cells with a max width); the row menu
// column stays pinned to the right when a narrower window makes the table scroll inside its frame.
// AA-1177 (Jira PR-31): "Contracts ending soon" lists every kind of published contract ending within the Pricing >
// Policy window (contract_expiry_alert_days); the My work tile of the same name opens it with ?contracts=ending.
// AA-1187: "Import supplier pack" (supply.write) opens the supplier pack drawer: Check, then Import.
// S309 UAT: ?bookings=requested shows "Waiting for a supplier's answer" (every supplier), the list the Today tile
// "Supplier answers pending" counts and opens (lib/supplierAnswers.ts).

import { useState } from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { addonsApi } from "@/lib/api/addons";
import type { ColumnDef } from "@tanstack/react-table";
import { Ban, Eye, FileSpreadsheet, ListChecks, Pencil, Plus, Power } from "lucide-react";
import { SUPPLIER_CATEGORIES, suppliersApi, type Supplier } from "@/lib/api/suppliers";
import { PAGE_SIZES, useOffsetPage } from "@/lib/useOffsetPage";
import { Button, Code, DataTable, DateText, FilterBar, KpiTile, PageFrame, PersonCell, Section, useCan, useUrlFilters, RowMenu, type RowMenuItem } from "@/ui";
import { useCountries } from "@/app/(staff)/cases/_parts/CountryPicker";
import { CATEGORY_LABEL, CategoryChips, SupplierStatusBadge, locationText, supplierHref } from "./shared";
import { useSupplierActions } from "./useSupplierActions";
import { SupplierProfileChoices } from "./SupplierProfileChoices";
import { ExpiringContracts } from "./ExpiringContracts";
import { PublishedWithoutTiers } from "./ContractsWithoutTiers";
import { SupplierAnswersPending } from "./SupplierAnswersPending";
import { SupplierPackDrawer } from "./SupplierPackDrawer";
import { DmcListDrawer } from "./DmcListDrawer";
import { QuickAddDmcButton } from "./QuickAddDmcDrawer";
import { useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { MSG } from "./SuppliersListView.messages";

export function SuppliersListView() {
  const t = useT(MSG);
  const tx = useTx();
  const router = useRouter();
  const { get } = useUrlFilters();
  const paging = useOffsetPage();
  const actions = useSupplierActions();
  const countries = useCountries();

  const filters = {
    q: get("q") || undefined,
    status: get("status") || undefined,
    category: get("category") || undefined,
    country: get("country") || undefined,
    sort: get("sort") || undefined,
    approvable: approvableParam(get("approvable")),
    bank: bankParam(get("bank")), // AA-1158 part 2: My work "Bank account changes to approve"
  };
  const list = useQuery({
    queryKey: ["suppliers", "list", filters, paging.limit, paging.offset],
    queryFn: () => suppliersApi.list({ ...filters, limit: paging.limit, offset: paging.offset }),
  });
  const summary = useQuery({ queryKey: ["suppliers", "summary"], queryFn: suppliersApi.summary, staleTime: 30_000 });
  const s = summary.data;

  function menuFor(row: Supplier): RowMenuItem[] {
    const items: RowMenuItem[] = [{ label: t("View supplier"), icon: <Eye size={15} />, onSelect: () => router.push(supplierHref(row)) }];
    if (actions.canWrite) {
      items.push({ label: t("Edit profile"), icon: <Pencil size={15} />, onSelect: () => router.push(supplierHref(row, "/edit")) });
      if (row.status === "active") {
        items.push({ label: t("Deactivate"), icon: <Ban size={15} />, onSelect: () => actions.deactivate(row), danger: true, divider: true });
      } else if (actions.canActivate) {
        // AA-1150: activating a supplier is an approval (supplier.activate); AA-1158: never by its creator (the API
        // refuses it, but the business owner's own, flagged), so the detail page shows why.
        items.push({ label: t("Activate"), icon: <Power size={15} />, onSelect: () => actions.activate(row), divider: true });
      }
      if (row.status === "pending") {
        items.push({ label: t("Reject"), icon: <Ban size={15} />, onSelect: () => actions.deactivate(row), danger: true });
      }
    }
    return items;
  }

  const columns: ColumnDef<Supplier, unknown>[] = [
    ...COLUMNS,
    {
      id: "actions",
      header: t("Actions"),
      enableSorting: false,
      cell: ({ row }) => <RowMenu items={menuFor(row.original)} label={t("Actions for {0}", row.original.company_name)} />,
    },
  ];

  const filtered = !!(filters.q || filters.status || filters.category || filters.country);
  return (
    <PageFrame
      title={t("Suppliers")}
      description={t("Hotels, transport, guides and other partners Booking buys from, with their contracts.")}
      actions={<ListActions canWrite={actions.canWrite} />}
    >
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <KpiTile label={t("Total suppliers")} value={s?.total} hint={s ? t("Across {0} {1}", s.countries, s.countries === 1 ? t("country") : t("countries")) : undefined} />
        <KpiTile label={t("Active")} value={s?.active} hintTone="success" hint={s ? t("Can take new contracts") : undefined} />
        <KpiTile label={t("Inactive")} value={s?.inactive} hint={s ? t("Kept on record, no new contracts") : undefined} />
        <EndingKpi />
      </div>
      <ExpiringContracts focus={get("contracts") === "ending"} showEmpty={get("contracts") === "ending"} />
      <PublishedWithoutTiers />
      <SupplierAnswersPending />
      <Section>
        <div className="bk-dt-sticky-end">
          <DataTable<Supplier>
            filters={
              <FilterBar
                search={{ placeholder: t("Search name, SUP- code, contact or e-mail") }}
                selects={[
                  {
                    key: "status",
                    label: t("Status"),
                    allLabel: t("All statuses"),
                    options: [
                      { value: "pending", label: t("Pending approval") },
                      { value: "active", label: t("Active") },
                      { value: "inactive", label: t("Inactive") },
                    ],
                  },
                  {
                    key: "category",
                    label: t("Category"),
                    allLabel: t("All categories"),
                    options: SUPPLIER_CATEGORIES.map((c) => ({ value: c, label: tx(CATEGORY_LABEL[c]) })),
                  },
                  {
                    key: "country",
                    label: t("Country"),
                    allLabel: t("All countries"),
                    options: (countries.data?.items ?? []).map((c) => ({ value: c.iso2, label: c.name })),
                    width: 170, // the countries load after the page: a fixed width keeps the bar from shifting (CLS)
                  },
                  {
                    key: "sort",
                    label: t("Sort"),
                    allLabel: t("Name A–Z"),
                    options: [
                      { value: "-updated_at", label: t("Recently updated") },
                      { value: "-created_at", label: t("Newest first") },
                      { value: "-company_name", label: t("Name Z–A") },
                    ],
                  },
                ]}
              />
            }
            searchable={false}
            tableId="suppliers"
            enableCsv
            csvFilename="suppliers.csv"
            data={list.data?.items ?? []}
            columns={columns}
            getRowId={(r) => r.id}
            loading={list.isLoading}
            error={list.isError ? (list.error as Error).message : null}
            onRetry={() => list.refetch()}
            pageSizeOptions={PAGE_SIZES}
            serverPagination={{ pageIndex: paging.pageIndex, pageSize: paging.pageSize, total: list.data?.total ?? 0, onChange: paging.onChange }}
            emptyTitle={filtered ? t("No suppliers match") : t("No suppliers yet")}
            emptyDescription={
              filtered
                ? t("Change the search or the filters, or reset them to see every supplier.")
                : actions.canWrite
                  ? t("Add the first supplier with Add supplier. Contracts are added on its page.")
                  : t("Contracting adds suppliers here; they appear once created.")
            }
            onRowClick={(r) => router.push(supplierHref(r))}
            tableMinWidth={880}
          />
        </div>
      </Section>
      {actions.dialogs}
    </PageFrame>
  );
}

const COLUMNS: ColumnDef<Supplier, unknown>[] = [
  {
    id: "supplier",
    header: "Supplier",
    accessorFn: (r) => r.company_name,
    cell: ({ row }) => {
      const where = locationText(row.original);
      // AA-910: 200 px on desktop (and the contact 180 px) so the list keeps 20 px to spare at 1400 when "Updated" shows
      // a full date ("28 Sept 2026": rows older than 7 days, most of Dev). Full name and e-mail in the tooltips.
      return (
        <span className="flex min-w-0 max-w-[240px] flex-col md:max-w-[200px]">
          <span className="truncate text-type-body font-medium text-ink" title={row.original.company_name}>
            {row.original.company_name}
          </span>
          <span className="flex min-w-0 items-center gap-1.5 text-xs text-muted">
            <Code>{row.original.code}</Code>
            {where && (
              <span className="truncate" title={where}>
                · {where}
              </span>
            )}
          </span>
        </span>
      );
    },
  },
  { id: "categories", header: "Categories", accessorFn: (r) => r.categories.join(" "), enableSorting: false, cell: ({ row }) => <CategoryChips categories={row.original.categories} /> },
  {
    id: "contact",
    header: "Contact",
    accessorFn: (r) => r.contact_name ?? "",
    cell: ({ row }) =>
      row.original.contact_name || row.original.contact_email ? (
        <PersonCell
          className="md:max-w-[180px]"
          name={row.original.contact_name ?? row.original.contact_email}
          sub={row.original.contact_name ? row.original.contact_email : null}
        />
      ) : (
        <span className="text-type-small text-muted">—</span>
      ),
  },
  {
    id: "contracts",
    header: "Contracts",
    meta: { compact: "drawer" }, // AA-996: a count, in the details drawer below 1200 px (with Updated)
    accessorKey: "contracts_in_force",
    cell: ({ row }) => <span className="bk-tabular text-type-small">{row.original.contracts_in_force}</span>,
  },
  { id: "status", header: "Status", accessorKey: "status", cell: ({ row }) => <SupplierStatusBadge status={row.original.status} /> },
  { id: "updated", header: "Updated", meta: { compact: "drawer" }, accessorKey: "updated_at", cell: ({ row }) => <DateText value={row.original.updated_at} relative className="whitespace-nowrap text-type-small text-muted" /> },
];

/** AA-1158 My work "Suppliers to activate": `approvable=me` lists the pending ones the caller may activate now. */
function approvableParam(value: string): "me" | undefined {
  return value === "me" ? "me" : undefined;
}

/** AA-1177: the contracts ending within the Pricing > Policy window (the panel's list; was a fixed 30 days). */
function EndingKpi() {
  const t = useT(MSG);
  const canSupply = useCan("supply.read");
  const q = useQuery({ queryKey: ["contracts-expiring", "all"], queryFn: () => addonsApi.expiring(), enabled: canSupply });
  const n = q.data?.items.length;
  return (
    <KpiTile
      label={q.data ? t("Contracts ending within {0} days", q.data.window_days) : t("Contracts ending soon")}
      value={n}
      hintTone={n ? "warning" : "neutral"}
      hint={q.data ? (n ? t("Renew or plan new terms") : t("Nothing ending soon")) : undefined}
    />
  );
}

/** AA-1158 part 2 My work: `bank=pending` (with `approvable=me`) lists the suppliers whose bank account change waits. */
function bankParam(value: string): "pending" | undefined {
  return value === "pending" ? "pending" : undefined;
}

/** The page actions: Add supplier (supply.write) and, for administrators, the supplier profile choices (AA-1158 part 2,
 * review S289: contact roles and payment terms choices are an administrator's data). */
function ListActions({ canWrite }: { canWrite: boolean }) {
  const t = useT(MSG);
  const canEditChoices = useCan("staff.admin");
  const [choicesOpen, setChoicesOpen] = useState(false);
  const [packOpen, setPackOpen] = useState(false);
  const [listOpen, setListOpen] = useState(false);
  return (
    <>
      {canEditChoices && (
        <Button variant="secondary" onClick={() => setChoicesOpen(true)}>
          <ListChecks size={15} /> {t("Profile choices")}
        </Button>
      )}
      <QuickAddDmcButton />
      {canWrite && (
        <Button variant="secondary" onClick={() => setPackOpen(true)}>
          <FileSpreadsheet size={15} /> {t("Import supplier pack")}
        </Button>
      )}
      {/* AA-1430: a reader may count a DMC list (supply.read); only supply.write applies it. */}
      <Button variant="secondary" onClick={() => setListOpen(true)}>
        <FileSpreadsheet size={15} /> {t("Import DMC list")}
      </Button>
      {canWrite && (
        <Link
          href="/suppliers/new"
          className="inline-flex items-center gap-1.5 rounded-full border border-accent bg-accent px-4 py-2 text-type-small font-semibold uppercase tracking-[0.04em] text-on-accent hover:bg-accent-deep"
        >
          <Plus size={15} /> {t("Add supplier")}
        </Link>
      )}
      {canEditChoices && <SupplierProfileChoices open={choicesOpen} onClose={() => setChoicesOpen(false)} />}
      {packOpen && <SupplierPackDrawer onClose={() => setPackOpen(false)} />}
      {listOpen && <DmcListDrawer canApply={canWrite} onClose={() => setListOpen(false)} />}
    </>
  );
}
