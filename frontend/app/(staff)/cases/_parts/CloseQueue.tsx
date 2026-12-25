"use client";
// app/(staff)/cases/_parts/CloseQueue.tsx — the "To close" tab of the trip case list (Jira PR-33 step 10): every
// completed agency trip that is not closed yet, oldest end date first, with what still blocks its close (the close's
// own check, GET /booking/trip-cases/close-queue): a supplier bill not paid yet (its code), a
// supplier booking without a bill (its code), an agency invoice not paid
// yet (its number), the agency not invoiced for the whole booking, or a missing FX rate or currency, so the final margin
// cannot be recorded. A row with nothing blocking shows "Close trip" (the same close as the case's Suppliers tab card).
// Finance and the administrator only (trip_case.approve_close, the close's own permission).

import { useState } from "react";
import Link from "next/link";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import { Lock } from "lucide-react";
import { ApiError } from "@/lib/api/client";
import { caseCloseApi, type CloseQueueFilter, type CloseQueuePage, type CloseQueueRow, type CloseReason } from "@/lib/api/caseClose";
import { PAGE_SIZES, useOffsetPage } from "@/lib/useOffsetPage";
import { Button, ConfirmDialog, DataTable, DateText, FilterBar, Money, Pill, Section, useCan, useToast, useUrlFilters } from "@/ui";
import { tabCount } from "@/ui/booking/listTabs";
import { useT } from "@/ui/core/useI18n";
import { MSG } from "./CloseQueue.messages";

type Key = keyof typeof MSG.en;

/** The filter options: ready, then each reason of the close rule, in staff words. */
export const FILTER_LABELS: Record<CloseQueueFilter, Key> = {
  ready: "Ready to close",
  supplier_bills_open: "Supplier bill not paid",
  supplier_not_billed: "Supplier bill missing",
  agency_invoices_open: "Agency invoice not paid",
  agency_not_invoiced: "Agency not invoiced",
  agency_not_fully_invoiced: "Balance not invoiced",
  fx_missing: "Margin: no FX rate",
  case_currency_missing: "Margin: no trip currency",
  not_a_b2b_booking: "No confirmed agency booking",
};

/** The sentence of a reason that has no list of its own (bills, bookings, invoices and FX rates are named one by one). */
const REASON_TEXT: Partial<Record<CloseReason, Key>> = {
  agency_not_invoiced: "The agency has not been invoiced for this booking",
  agency_not_fully_invoiced: "The balance is not invoiced yet",
  case_currency_missing: "The trip has no currency, so the margin cannot be recorded",
  not_a_b2b_booking: "No confirmed agency booking: nothing to settle",
};

export const QUEUE_KEY = ["trip-cases", "close-queue"] as const;

function asFilter(value: string): CloseQueueFilter | undefined {
  return value in FILTER_LABELS ? (value as CloseQueueFilter) : undefined;
}

function Blockers({ row }: { row: CloseQueueRow }) {
  const t = useT(MSG);
  if (row.ready) return <Pill tone="success">{t("Ready to close")}</Pill>;
  return (
    <ul className="flex flex-col gap-0.5 text-type-small" data-testid="close-queue-reasons">
      {row.open_bills.map((b) => (
        <li key={b.id} className="flex flex-wrap items-center gap-1.5">
          <span>{t("Supplier bill {0} ({1}) is not paid yet", b.code, b.supplier_name)}</span>
          <Money amount={b.amount} currency={b.currency} className="text-muted" />
        </li>
      ))}
      {row.unbilled_bookings.map((s) => (
        <li key={s.id} className="flex flex-wrap items-center gap-1.5">
          <span>
            {s.status === "cancelled"
              ? t("The cancellation fee of booking {0} ({1}) has no supplier bill yet", s.code, s.supplier_name)
              : t("Supplier booking {0} ({1}) has no supplier bill yet", s.code, s.supplier_name)}
          </span>
          {s.amount !== null && s.currency !== null && <Money amount={s.amount} currency={s.currency} className="text-muted" />}
        </li>
      ))}
      {row.open_invoices.map((i) => (
        <li key={i.id} className="flex flex-wrap items-center gap-1.5">
          <span>{i.number ? t("Agency invoice {0} is not paid yet", i.number) : t("A draft agency invoice is not issued yet")}</span>
          <Money amount={i.amount} currency={i.currency} className="text-muted" />
        </li>
      ))}
      {row.fx_missing.length > 0 && <li>{t("No approved FX rate for {0}, so the margin cannot be recorded", row.fx_missing.join(", "))}</li>}
      {row.reasons
        .filter((r) => REASON_TEXT[r])
        .map((r) => (
          <li key={r}>{t(REASON_TEXT[r] as Key)}</li>
        ))}
    </ul>
  );
}

function useColumns(onClose: (row: CloseQueueRow) => void): ColumnDef<CloseQueueRow, unknown>[] {
  const t = useT(MSG);
  return [
    {
      id: "trip",
      header: t("Trip"),
      accessorFn: (r) => r.code,
      cell: ({ row }) => (
        <span className="flex min-w-0 flex-col gap-1">
          <Link
            href={`/cases/${encodeURIComponent(row.original.code)}?tab=suppliers`}
            className="text-type-small font-medium text-accent-deep hover:underline"
          >
            {row.original.code}
          </Link>
          <span className="block max-w-[180px] truncate text-xs text-muted" title={row.original.agency_name ?? undefined}>
            {row.original.agency_name ?? t("B2B agency")}
          </span>
        </span>
      ),
    },
    {
      id: "ended",
      header: t("Ended"),
      accessorFn: (r) => r.end_date ?? "",
      cell: ({ row }) =>
        row.original.end_date ? (
          <DateText value={row.original.end_date} className="whitespace-nowrap text-type-small" />
        ) : (
          <span className="text-muted">—</span>
        ),
    },
    { id: "blocks", header: t("What blocks the close"), enableSorting: false, cell: ({ row }) => <Blockers row={row.original} /> },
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
    {
      id: "action",
      header: "",
      enableSorting: false,
      cell: ({ row }) =>
        row.original.ready ? (
          <Button size="sm" onClick={() => onClose(row.original)}>
            <Lock size={14} /> {t("Close trip")}
          </Button>
        ) : null,
    },
  ];
}

const TO_CLOSE = "to-close";

/** The "To close" tab of /cases for finance and the administrator: ``tabs`` (none without the permission) with the
 *  count of every completed trip not closed yet, ``active`` when the URL's tab is it, ``pick`` the active tab key. */
export function useCloseTab(tabParam: string) {
  const t = useT(MSG);
  const canClose = useCan("trip_case.approve_close");
  const q = useQuery({
    queryKey: [...QUEUE_KEY, "count"],
    queryFn: () => caseCloseApi.queue({ limit: 1 }),
    enabled: canClose,
    staleTime: 60_000,
  });
  const active = canClose && tabParam === TO_CLOSE;
  const tab = { key: TO_CLOSE, label: t("To close"), count: tabCount(q.data?.counts.all, canClose && q.isPending) };
  return { active, tabs: canClose ? [tab] : [], pick: (fallback: string) => (active ? TO_CLOSE : fallback) };
}

/** The reason filter's options, each with its count when the counts are in. */
function useFilterOptions(counts: CloseQueuePage["counts"] | undefined) {
  const t = useT(MSG);
  return (Object.keys(FILTER_LABELS) as CloseQueueFilter[]).map((key) => ({
    value: key,
    label: counts ? `${t(FILTER_LABELS[key])} (${counts[key]})` : t(FILTER_LABELS[key]),
  }));
}

function errorText(e: unknown, fallback: string): string {
  return e instanceof ApiError || e instanceof Error ? e.message : fallback;
}

/** The confirm step of a row's "Close trip": the same POST .../close as the case's Suppliers tab card. */
function CloseDialog({ row, onDone }: { row: CloseQueueRow | null; onDone: () => void }) {
  const t = useT(MSG);
  const qc = useQueryClient();
  const toast = useToast();
  const close = useMutation({
    mutationFn: (code: string) => caseCloseApi.close(code),
    onSuccess: (_, code) => {
      onDone();
      toast.success(t("Trip {0} closed", code));
    },
    onSettled: () => qc.invalidateQueries({ queryKey: QUEUE_KEY }),
  });
  return (
    <ConfirmDialog
      open={row !== null}
      onClose={() => {
        onDone();
        close.reset();
      }}
      onConfirm={() => row && close.mutate(row.code)}
      title={t("Close trip {0}", row?.code ?? "")}
      confirmLabel={t("Close trip")}
      busy={close.isPending}
      error={close.isError ? errorText(close.error, t("Something went wrong")) : null}
      message={t(
        "The final margin is stored and every supplier bill of the trip stays as it was paid. A closed trip cannot be reopened.",
      )}
    />
  );
}

export function CloseQueue() {
  const t = useT(MSG);
  const { get } = useUrlFilters();
  const paging = useOffsetPage();
  const [closing, setClosing] = useState<CloseQueueRow | null>(null);
  const reason = asFilter(get("reason"));
  const query = { reason, q: get("q") || undefined, limit: paging.limit, offset: paging.offset };
  const list = useQuery({ queryKey: [...QUEUE_KEY, query], queryFn: () => caseCloseApi.queue(query) });
  const columns = useColumns(setClosing);
  const options = useFilterOptions(list.data?.counts);
  const filtered = Boolean(reason || get("q"));

  return (
    <Section
      description={t(
        "Completed agency trips not closed yet, oldest first. A trip closes once every supplier bill and agency invoice of it is paid; closing records the final margin.",
      )}
    >
      <DataTable<CloseQueueRow>
        filters={
          <FilterBar
            search={{ placeholder: t("Search trip case code") }}
            selects={[{ key: "reason", label: t("Blocked by"), allLabel: t("Every trip to close"), options, width: 220 }]}
          />
        }
        searchable={false}
        tableId="trip-close-queue"
        enableCsv
        csvFilename="trips-to-close.csv"
        data={list.data?.items ?? []}
        columns={columns}
        getRowId={(r) => r.id}
        loading={list.isLoading}
        error={list.isError ? errorText(list.error, t("Could not load the trips to close")) : null}
        onRetry={() => list.refetch()}
        pageSizeOptions={PAGE_SIZES}
        serverPagination={{ pageIndex: paging.pageIndex, pageSize: paging.pageSize, total: list.data?.total ?? 0, onChange: paging.onChange }}
        emptyTitle={filtered ? t("No trip matches") : t("Every completed trip is closed")}
        emptyDescription={t("A trip appears here the day after it ends, until it is closed.")}
        tableMinWidth={860}
      />
      <CloseDialog row={closing} onDone={() => setClosing(null)} />
    </Section>
  );
}
