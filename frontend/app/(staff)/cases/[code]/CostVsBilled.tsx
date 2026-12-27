"use client";
// app/(staff)/cases/[code]/CostVsBilled.tsx
// AA-682 S4 (bk-030, S252 design §2 / §6) — the case's cost vs billed panel on its Suppliers tab: per supplier booking
// the expected net (from the approved version's costs) next to what suppliers billed (lines of bills not cancelled)
// and the variance, totals per currency. Net amounts are commercial: shown only with pricing.read (and bill.read).
// No FX conversion: a bill in another currency than the net is flagged, not converted. "Supplier bills" opens the bill
// list filtered to this case (?case=); "Enter bill" (bill.write) opens the bill form with this case filled in.
// AA-1074 (S277 UAT): with the USD summary (planned / billed / variance / FX difference, best cost) the per-currency
// line is kept only for currencies other than USD, so a USD-only case shows one summary, not two.

import { useState } from "react";
import Link from "next/link";
import { Plus } from "lucide-react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { BillForm } from "@/app/(staff)/billing/_parts/BillDrawer";
import { ApiError } from "@/lib/api/client";
import type { ColumnDef } from "@tanstack/react-table";
import { supplierBillsApi, type CaseCostLine } from "@/lib/api/supplierBills";
import type { TripCaseDetail } from "@/lib/api/types";
import { Button, DataTable, Money, Pill, Section, useCan } from "@/ui";
import { nativeTotals } from "@/ui/booking/financeLabels";
import { useT } from "@/ui/core/useI18n";
import { Phrase } from "@/ui/local/Phrase";
import { MSG } from "./CostVsBilled.messages";
import { useBookingFormat } from "@/ui/local/useBookingFormat";

function tone(variance: string | null): string {
  if (variance === null) return "text-muted";
  const n = Number(variance);
  if (n > 0) return "font-semibold text-danger";
  if (n < 0) return "text-success";
  return "text-body";
}

const COLUMNS: ColumnDef<CaseCostLine, unknown>[] = [
  {
    id: "booking",
    header: "Booking",
    cell: ({ row }) => (
      <span className="flex min-w-0 flex-col">
        <span className="block max-w-[240px] truncate text-type-small text-ink" title={row.original.item_description}>
          {row.original.item_description}
        </span>
        <span className="text-xs text-muted">{row.original.supplier_booking.code}</span>
      </span>
    ),
  },
  {
    id: "supplier",
    header: "Supplier",
    cell: ({ row }) => <span className="block max-w-[180px] truncate text-type-small">{row.original.supplier.name}</span>,
  },
  {
    id: "net",
    header: "Expected net",
    cell: ({ row }) => <Money amount={row.original.net_amount} currency={row.original.net_currency} className="text-type-small" />,
  },
  {
    id: "billed",
    header: "Billed",
    cell: ({ row }) => {
      const l = row.original;
      if (l.billed.length === 0)
        return l.unbilled ? (
          <Pill tone="neutral" dot={false}>
            <Phrase text="Not billed yet" />
          </Pill>
        ) : (
          <span className="text-muted">—</span>
        );
      return (
        <span className="flex flex-col text-type-small">
          {l.billed.map((b) => (
            <span key={b.currency} title={b.bills.join(", ")}>
              <Money amount={b.amount} currency={b.currency} />
            </span>
          ))}
        </span>
      );
    },
  },
  {
    id: "variance",
    header: "Variance",
    cell: ({ row }) => {
      const l = row.original;
      if (l.currency_mismatch)
        return (
          <Pill tone="warning" dot={false}>
            <Phrase text="Other currency" />
          </Pill>
        );
      return <span className={`text-type-small ${tone(l.variance)}`}>{l.variance === null ? "—" : <Money amount={l.variance} currency={l.net_currency} />}</span>;
    },
  },
  {
    // AA-1074 (bk-045): the booking in USD at its snapshot rates; the realised FX difference once billed.
    id: "usd",
    header: "USD",
    cell: ({ row }) => {
      const u = row.original.usd;
      if (!u) return <span className="text-muted">—</span>;
      return (
        <span className="flex flex-col text-type-small">
          <span>{u.cost === null ? "—" : <Money amount={u.cost} currency="USD" />}</span>
          {u.fx_difference !== null && u.fx_difference !== "0.00" && (
            <span className="text-xs text-muted">
              FX <Money amount={u.fx_difference} currency="USD" />
            </span>
          )}
        </span>
      );
    },
  },
];

export function CostVsBilled({ c }: { c: TripCaseDetail }) {
  const tr = useT(MSG);
  const { formatMoney } = useBookingFormat();
  const canBills = useCan("bill.read");
  const canPricing = useCan("pricing.read");
  const canWrite = useCan("bill.write");
  const canSee = canBills && canPricing;
  const qc = useQueryClient();
  const [entering, setEntering] = useState(false);
  const q = useQuery({ queryKey: ["supplier-costs", c.code], queryFn: () => supplierBillsApi.caseCosts(c.code), enabled: canSee });
  if (!canSee) return null;
  const data = q.data;
  // With the USD summary shown, a USD per-currency line only repeats it: keep the native totals of other currencies.
  const totals = data ? nativeTotals(data.totals, !!data.usd) : [];
  const billsHref = `/billing?tab=supplier-bills&case=${encodeURIComponent(c.code)}`;
  return (
    <Section
      title={tr("Cost vs billed")}
      description={tr("Expected supplier net of each booking next to what the suppliers billed (bills not cancelled). A positive variance means a supplier billed more than costed.")}
      actions={
        <div className="flex flex-wrap items-center gap-3">
          <Link href={billsHref} className="text-type-small font-semibold text-accent-deep hover:underline">
            {tr("Bills of this case")}
          </Link>
          {canWrite && (
            <Button size="sm" onClick={() => setEntering(true)}>
              <Plus size={13} /> {tr("Enter bill")}
            </Button>
          )}
        </div>
      }
    >
      {q.isLoading && <p className="text-type-small text-muted">{tr("Loading…")}</p>}
      {q.isError && <p className="text-type-small text-danger">{q.error instanceof ApiError ? q.error.message : tr("Could not load the costs")}</p>}
      {data && data.lines.length === 0 && <p className="text-type-small text-muted">{tr("No supplier booking yet.")}</p>}
      {data && data.lines.length > 0 && (
        <div className="flex flex-col gap-3">
          <DataTable<CaseCostLine>
            searchable={false}
            tableId="case-cost-vs-billed"
            data={data.lines}
            columns={COLUMNS}
            getRowId={(l) => l.supplier_booking.id}
            tableMinWidth={680}
          />
          {data.usd && (
            <div className="flex flex-wrap gap-4 text-type-small" data-testid="case-costs-usd">
              <span>
                <span className="text-muted">USD:</span> {tr("planned {0} · billed {1} ·", formatMoney(data.usd.planned, "USD"), formatMoney(data.usd.billed, "USD"))}
                <span className={tone(data.usd.variance === "0" || data.usd.variance === "0.00" ? null : data.usd.variance)}>
                  {tr("variance {0}", formatMoney(data.usd.variance, "USD"))}
                </span>{" "}
                {tr("· FX difference {0}", formatMoney(data.usd.fx_difference, "USD"))}
              </span>
              <span>
                <span className="text-muted">{tr("Best cost:")}</span> <strong>{formatMoney(data.usd.cost, "USD")}</strong>
                {Number(data.usd.shared) > 0 && tr(" (departure share {0})", formatMoney(data.usd.shared, "USD"))}
              </span>
              {data.usd.fx_missing && (
                <Pill tone="warning" dot={false}>
                  {tr("A currency has no approved FX rate")}
                </Pill>
              )}
            </div>
          )}
          {data.shared_costs && data.shared_costs.length > 0 && (
            <ul className="flex flex-col gap-1 text-type-small text-body">
              {data.shared_costs.map((s) => (
                <li key={s.departure_cost_id}>
                  {tr("Shared: {0} · {1} of {2} seats · {3}", s.item_description, s.seats, s.departure_seats, formatMoney(s.share_net, s.currency))}
                </li>
              ))}
            </ul>
          )}
          {totals.length > 0 && (
            <div className="flex flex-wrap gap-4 text-type-small" data-testid="case-costs-native">
              {totals.map((t) => (
                <span key={t.currency}>
                  <span className="text-muted">{t.currency}:</span> {tr("net {0} · billed {1} ·", formatMoney(t.net, t.currency), formatMoney(t.billed, t.currency))}
                  <span className={tone(t.variance)}>{tr("variance")} {t.variance === null ? "—" : formatMoney(t.variance, t.currency)}</span>
                </span>
              ))}
            </div>
          )}
        </div>
      )}
      {entering && (
        <BillForm
          open
          supplier={null}
          tripCase={c.code}
          onClose={() => setEntering(false)}
          onSaved={() => {
            qc.invalidateQueries({ queryKey: ["supplier-costs", c.code] });
            qc.invalidateQueries({ queryKey: ["supplier-bills"] });
          }}
        />
      )}
    </Section>
  );
}
