"use client";
// app/(staff)/suppliers/_parts/SupplierAnswersPending.tsx
// S309 UAT (Today KPI parity, root ADR 0025) — "Waiting for a supplier's answer": the supplier bookings of every
// supplier that were asked and have no answer yet, of open trip cases (GET /booking/supplier-bookings?status=requested
// &open_case=true, ops.read). The Today tile "Supplier answers pending" counts exactly these rows and opens this list
// with /suppliers?bookings=requested (lib/supplierAnswers.ts), so the tile's number is the total shown here. A row
// waits too long past the Pricing > Policy supplier_answer_days (the tile's own "late" rule, read from the summary).
// Actions stay on the trip case's Suppliers tab, where each row links. Shown only when the URL asks for it.

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import type { ColumnDef } from "@tanstack/react-table";
import { ApiError } from "@/lib/api/client";
import { supplierBookingsApi, type SupplierBooking } from "@/lib/api/supplierBookings";
import { PAGE_SIZES } from "@/lib/useOffsetPage";
import { SUPPLIER_ANSWERS_PARAM, answerLate, showsSupplierAnswers, supplierAnswersQuery } from "@/lib/supplierAnswers";
import { Badge, DataTable, DateText, Section, useCan, useUrlFilters } from "@/ui";
import type { Translator } from "@/ui/core/i18n";
import { useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { supplierHref } from "./shared";
import { MSG } from "./SupplierAnswersPending.messages";

type Tr = Translator<typeof MSG.en>;
type Tx = ReturnType<typeof useTx>;

/** The list when the URL asks for it (/suppliers?bookings=requested) and the viewer reads operations. */
export function SupplierAnswersPending() {
  const { get } = useUrlFilters();
  const canRead = useCan("ops.read");
  return canRead && showsSupplierAnswers(get(SUPPLIER_ANSWERS_PARAM)) ? <AnswersList /> : null;
}

function AnswersList() {
  const t = useT(MSG);
  const tx = useTx();
  const ref = useRef<HTMLDivElement>(null);
  const [page, setPage] = useState({ pageIndex: 0, pageSize: PAGE_SIZES[0] });
  const query = supplierAnswersQuery({ limit: page.pageSize, offset: page.pageIndex * page.pageSize });
  const list = useQuery({
    queryKey: ["supplier-bookings", "answers-pending", query],
    queryFn: () => supplierBookingsApi.list(query),
  });
  // The late rule is the summary's (supplier_answer_days); the same read as the Today tile.
  const summary = useQuery({ queryKey: ["supplier-bookings", "summary"], queryFn: supplierBookingsApi.summary });
  const days = summary.data?.answer_days;
  const [now] = useState(() => Date.now());
  const ready = !!list.data;
  useEffect(() => {
    if (ready) ref.current?.scrollIntoView?.({ block: "start", behavior: "smooth" });
  }, [ready]);

  const columns = answerColumns(t, tx, days, now);
  const total = list.data?.total;
  return (
    <div ref={ref} className="scroll-mt-4">
      <Section
        testId="supplier-answers-pending"
        title={t("Waiting for a supplier's answer")}
        description={
          days === undefined
            ? t("Supplier bookings of open trip cases that were requested and have no answer yet. Answer them on the trip case's Suppliers tab.")
            : t("Supplier bookings of open trip cases that were requested and have no answer yet; late after {0} days (Pricing > Policy). Answer them on the trip case's Suppliers tab.", days)
        }
        actions={total === undefined ? undefined : <span className="text-type-small text-muted" data-testid="supplier-answers-total">{t("{0} waiting", total)}</span>}
      >
        <DataTable<SupplierBooking>
          searchable={false}
          tableId="supplier-answers-pending"
          data={list.data?.items ?? []}
          columns={columns}
          getRowId={(r) => r.id}
          loading={list.isLoading}
          error={list.isError ? (list.error instanceof ApiError ? list.error.message : t("Could not load the bookings")) : null}
          onRetry={() => list.refetch()}
          pageSizeOptions={PAGE_SIZES}
          serverPagination={{
            pageIndex: page.pageIndex,
            pageSize: page.pageSize,
            total: total ?? 0,
            onChange: (pageIndex, pageSize) => setPage({ pageIndex, pageSize }),
          }}
          emptyTitle={t("No supplier answer is pending")}
          emptyDescription={t("Every requested booking has its answer.")}
          tableMinWidth={760}
        />
      </Section>
    </div>
  );
}

/** The columns of the list: case, supplier, booking, service date and when it was asked (late after `days`). */
function answerColumns(t: Tr, tx: Tx, days: number | undefined, now: number): ColumnDef<SupplierBooking, unknown>[] {
  return [
    {
      id: "case",
      header: t("Trip case"),
      accessorFn: (r) => r.trip_case.code,
      cell: ({ row }) => (
        <Link
          href={`/cases/${encodeURIComponent(row.original.trip_case.code)}?tab=suppliers`}
          className="text-type-small font-medium text-accent-deep hover:underline"
        >
          {row.original.trip_case.code}
        </Link>
      ),
    },
    {
      id: "supplier",
      header: t("Supplier"),
      accessorFn: (r) => r.supplier.name,
      cell: ({ row }) => (
        <Link
          href={supplierHref(row.original.supplier, "?tab=bookings&sb_status=requested")}
          className="block truncate text-type-small text-ink hover:underline md:max-w-[220px]"
        >
          {row.original.supplier.name}
        </Link>
      ),
    },
    {
      id: "item",
      header: t("Booking"),
      accessorFn: (r) => r.item_description,
      cell: ({ row }) => (
        <span className="flex min-w-0 flex-col md:max-w-[260px]">
          <span className="truncate text-type-small text-ink" title={tx(row.original.item_description)}>
            {tx(row.original.item_description)}
          </span>
          <span className="text-xs text-muted">{row.original.code}</span>
        </span>
      ),
    },
    {
      id: "date",
      header: t("Service date"),
      accessorFn: (r) => r.service_date ?? "",
      cell: ({ row }) =>
        row.original.service_date ? <DateText value={row.original.service_date} className="text-type-small" /> : <span className="text-muted">—</span>,
    },
    {
      id: "asked",
      header: t("Asked"),
      accessorFn: (r) => r.requested_at ?? "",
      cell: ({ row }) => (
        <span className="flex flex-col items-start gap-1 text-type-small">
          {row.original.requested_at ? <DateText value={row.original.requested_at} relative /> : <span className="text-muted">—</span>}
          {answerLate(row.original.requested_at, days, now) && <Badge tone="danger">{t("Late")}</Badge>}
        </span>
      ),
    },
  ];
}
