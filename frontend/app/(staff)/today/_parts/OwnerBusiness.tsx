"use client";
// app/(staff)/today/_parts/OwnerBusiness.tsx
// AA-1394 (root ADR 0025 decision 5, Note S308) — the business half of the business owner's Today, under her lists:
//   Money this month    four KPI tiles (decision 1: at most four): profit with the costed-only flag (the Today
//                       ProfitTile), revenue and cost of the same read (GET /booking/finance/profit/cases, the Costs &
//                       profit page's), overdue agency invoices (the My work tile, same count as the invoice list)
//   B2B funnel          quotes priced, holds placed, booked (GET /booking/today/owner `funnel`); booked opens the
//                       agency trip cases of the month, quotes and holds the B2B desk tabs "Quotes" / "Holds" of the
//                       month (AA-1394 live check 09/12/2026: every number has its list, same total)
//   Sellable tours      per country, each sellable count opening the price setup on that country and step "done", each
//                       served count the price setup on that country's served tours; the totals likewise
//   Pilot agencies      Booking's own data per pilot agency (holds, bookings, invoices) and a link to CIS Tenant 360
// Every number links to the list it counts, filtered so the totals agree. USD only.

import Link from "next/link";
import type { ReactNode } from "react";
import { Banknote, FileWarning, Receipt } from "lucide-react";
import type { MyWorkTile } from "@/lib/api/myWork";
import type { OwnerFunnel, OwnerSellable, PilotAgency, SellableCountry } from "@/lib/api/ownerToday";
import { CIS_ADMIN_URL, cisTenantPath } from "@/lib/config";
import { DataTable, KpiTile, Money, Section, useStaff, type ColumnDef } from "@/ui";
import type { Translator } from "@/ui/core/i18n";
import { useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { ProfitTile, TileLink, useMonthProfit } from "./TodayKpis";
import { MSG } from "./OwnerToday.messages";

const PROFIT_HREF = "/finance?tab=profit&period=this_month";
const LINK = "font-semibold text-accent-deep hover:underline";

type Tr = Translator<typeof MSG.en>;

/** The cost tile's hint: how many cases still have no cost (the profit leaves them out), or a load error. */
function costHint(tr: Tr, uncosted: number | undefined, failed: boolean): { hint?: string; tone: "danger" | "warning" | "neutral" } {
  if (failed) return { hint: tr("Could not load"), tone: "danger" };
  if (uncosted === undefined) return { tone: "neutral" };
  return uncosted > 0 ? { hint: tr("{0} cases with no cost yet", uncosted), tone: "warning" } : { hint: tr("Every case has a cost"), tone: "neutral" };
}

function RevenueCostTiles() {
  const tr = useT(MSG);
  const q = useMonthProfit();
  const t = q.data?.totals;
  const value = (v: string | null | undefined) => (t ? <Money amount={v ?? "0"} currency="USD" /> : q.isError ? null : undefined);
  const cost = costHint(tr, t ? (t.uncosted ?? 0) : undefined, q.isError);
  const revenueHint = q.isError ? costHint(tr, undefined, true) : { tone: "neutral" as const };
  return (
    <>
      <TileLink href={PROFIT_HREF} label={tr("Revenue, trips this month: open the profit by case")}>
        <KpiTile testId="owner-kpi-revenue" label={tr("Revenue, trips this month")} icon={<Banknote size={16} />} value={value(t?.revenue_usd)} hint={revenueHint.hint} hintTone={revenueHint.tone} reserveHint />
      </TileLink>
      <TileLink href={PROFIT_HREF} label={tr("Cost, trips this month: open the profit by case")}>
        <KpiTile testId="owner-kpi-cost" label={tr("Cost, trips this month")} icon={<Receipt size={16} />} value={value(t?.cost_usd)} hint={cost.hint} hintTone={cost.tone} reserveHint />
      </TileLink>
    </>
  );
}

function OverdueInvoicesTile({ tile, href }: { tile: MyWorkTile | undefined; href: string }) {
  const tr = useT(MSG);
  const n = tile?.available ? tile.count : null;
  const hint = !tile ? undefined : !tile.available ? tr("Could not count this queue") : n ? tr("Agencies to remind") : tr("Nothing overdue");
  return (
    <TileLink href={href} label={tr("Overdue agency invoices: open them")}>
      <KpiTile
        testId="owner-kpi-overdue-invoices"
        label={tr("Overdue agency invoices")}
        icon={<FileWarning size={16} />}
        value={tile ? n : undefined}
        hint={hint}
        hintTone={n || (tile && !tile.available) ? "danger" : "neutral"}
        reserveHint
      />
    </TileLink>
  );
}

export function OwnerMoney({ invoices, invoicesHref }: { invoices: MyWorkTile | undefined; invoicesHref: string }) {
  const tr = useT(MSG);
  const perms = useStaff().permissions;
  const profit = perms.includes("profit.read");
  const billing = perms.includes("agency_billing.read");
  if (!profit && !billing) return null;
  return (
    <Section testId="owner-money" title={tr("Money this month")} description={tr("Trips travelling this month, in USD. Each number opens the list it counts.")}>
      <div className="aa-kpi-grid aa-kpi-grid--money grid grid-cols-1 gap-3 sm:grid-cols-2 sm:gap-4 lg:grid-cols-4">
        {profit && <ProfitTile />}
        {profit && <RevenueCostTiles />}
        {billing && <OverdueInvoicesTile tile={invoices} href={invoicesHref} />}
      </div>
    </Section>
  );
}

function Stat({ label, value, children, testId }: { label: string; value: ReactNode; children?: ReactNode; testId?: string }) {
  return (
    <div className="flex min-w-[120px] flex-1 flex-col gap-1 rounded-lg border border-line bg-card p-3" data-testid={testId}>
      <span className="text-type-caption text-muted">{label}</span>
      <span className="text-type-h2 font-semibold tabular-nums text-ink">{value}</span>
      {children}
    </div>
  );
}

/** A number as a link to the list it counts; the accessible name starts with the visible number (WCAG 2.5.3 label in
 *  name), then what it opens. Without a list (an older API) the number stays plain. */
function NumberLink({ n, href, opens }: { n: number; href: string | undefined; opens: string }) {
  if (!href) return <>{n}</>;
  return (
    <Link href={href} className={LINK} aria-label={`${n}, ${opens}`}>
      {n}
    </Link>
  );
}

export function OwnerFunnelCard({ funnel }: { funnel: OwnerFunnel }) {
  const tr = useT(MSG);
  const quotes = funnel.quotes ?? 0;
  const booked = funnel.booked ?? 0;
  const rate = quotes > 0 ? `${Math.round((booked / quotes) * 100)} %` : null;
  return (
    <Section testId="owner-funnel" title={tr("B2B funnel this month")} description={tr("Agency quotes, holds and bookings from {0} to {1}. Each number opens the list it counts.", funnel.from, funnel.to)}>
      {funnel.available ? (
        <div className="flex flex-wrap gap-3">
          <Stat testId="owner-funnel-quotes" label={tr("Quotes priced")} value={<NumberLink n={quotes} href={funnel.quotes_href} opens={tr("Quotes priced: open the agency quotes of this month")} />} />
          <Stat testId="owner-funnel-holds" label={tr("Holds placed")} value={<NumberLink n={funnel.holds ?? 0} href={funnel.holds_href} opens={tr("Holds placed: open the agency holds of this month")} />} />
          <Stat testId="owner-funnel-booked" label={tr("Booked")} value={<NumberLink n={booked} href={funnel.booked_href ?? "/cases"} opens={tr("Booked: open the agency trip cases of this month")} />}>
            {rate && <span className="text-type-caption text-muted">{tr("{0} of quotes", rate)}</span>}
          </Stat>
        </div>
      ) : (
        <p className="text-type-small text-danger">{tr("The funnel could not load.")}</p>
      )}
    </Section>
  );
}

const SELLABLE_COLUMNS: ColumnDef<SellableCountry, unknown>[] = [
  { id: "country", header: "Country", accessorKey: "country" },
  {
    id: "sellable",
    header: "Sellable",
    accessorKey: "sellable",
    cell: ({ row }) => <SellableLink c={row.original} />,
  },
  { id: "served", header: "Served", accessorKey: "served", cell: ({ row }) => <ServedLink c={row.original} /> },
];

function ServedLink({ c }: { c: SellableCountry }) {
  const tr = useT(MSG);
  const tx = useTx();
  return <NumberLink n={c.served} href={c.served_href} opens={tr("{0}: open its served tours", tx(c.country))} />;
}

function SellableLink({ c }: { c: SellableCountry }) {
  const tr = useT(MSG);
  const tx = useTx();
  return (
    // The name starts with the visible number (WCAG 2.5.3 label in name), then what it opens.
    <Link href={c.href} className={LINK} aria-label={`${c.sellable}, ${tr("{0}: open its sellable tours", tx(c.country))}`}>
      {c.sellable}
    </Link>
  );
}

function SellableTable({ s }: { s: OwnerSellable }) {
  const tr = useT(MSG);
  return (
    <DataTable<SellableCountry>
      searchable={false}
      tableId="owner-sellable-countries"
      data={s.countries}
      columns={SELLABLE_COLUMNS}
      getRowId={(r) => r.country}
      pageSize={10}
      pageSizeOptions={[10, 25]}
      emptyTitle={tr("No tour is served to agencies yet.")}
    />
  );
}

/** "41 sellable of 63 served tours", each number opening the price setup on the tours it counts. */
function SellableHead({ s }: { s: OwnerSellable }) {
  const tr = useT(MSG);
  const sellable = <NumberLink n={s.sellable ?? 0} href={s.sellable_href} opens={tr("Sellable tours: open them in the price setup")} />;
  const served = <NumberLink n={s.served ?? 0} href={s.served_href} opens={tr("Served tours: open them in the price setup")} />;
  return (
    <span data-testid="owner-sellable-head">
      {sellable} {tr("sellable of")} {served} {tr("served tours")}
    </span>
  );
}

export function OwnerSellableCard({ sellable }: { sellable: OwnerSellable }) {
  const tr = useT(MSG);
  const head = sellable.available ? <SellableHead s={sellable} /> : undefined;
  return (
    <Section testId="owner-sellable" title={tr("Sellable tours by country")} description={head}>
      {!sellable.available ? (
        <p className="text-type-small text-danger">{tr("The sellable tours could not load.")}</p>
      ) : (
        <>
          {sellable.degraded && <p className="mb-2 text-type-caption text-warning">{tr("Some price facts could not be read; the numbers may be low.")}</p>}
          <SellableTable s={sellable} />
        </>
      )}
    </Section>
  );
}

function AgencyCell({ a }: { a: PilotAgency }) {
  const tr = useT(MSG);
  return (
    <span>
      <span className="font-semibold text-ink">{a.agency_name}</span>{" "}
      <a href={`${CIS_ADMIN_URL}${cisTenantPath(a.tenant_id)}`} target="_blank" rel="noopener noreferrer" className={`text-type-caption ${LINK}`}>
        {tr("Tenant 360")}
      </a>
    </span>
  );
}

function CountLink({ v, danger = false }: { v: { count: number; href: string }; danger?: boolean }) {
  return (
    <Link href={v.href} className={danger && v.count ? `${LINK} text-danger` : LINK}>
      {v.count}
    </Link>
  );
}

const PILOT_COLUMNS: ColumnDef<PilotAgency, unknown>[] = [
  { id: "agency", header: "Agency", accessorKey: "agency_name", cell: ({ row }) => <AgencyCell a={row.original} /> },
  { id: "holds", header: "Holds active", accessorKey: "holds_active" },
  { id: "bookings", header: "Bookings", accessorKey: "bookings" },
  {
    id: "open",
    header: "Invoices open",
    accessorFn: (r) => r.invoices_open.count,
    cell: ({ row }) => <CountLink v={row.original.invoices_open} />,
  },
  {
    id: "overdue",
    header: "Invoices overdue",
    accessorFn: (r) => r.invoices_overdue.count,
    cell: ({ row }) => <CountLink v={row.original.invoices_overdue} danger />,
  },
];

export function OwnerPilots({ pilots }: { pilots: { available: boolean; agencies: PilotAgency[] } }) {
  const tr = useT(MSG);
  return (
    <Section testId="owner-pilots" title={tr("Pilot agencies")} description={tr("The agencies in the pilot: their holds, bookings and invoices in Booking. Agency activity in the CRM is on Tenant 360 in CIS.")}>
      {!pilots.available ? (
        <p className="text-type-small text-danger">{tr("The pilot agency could not be read.")}</p>
      ) : !pilots.agencies.length ? (
        <p className="text-type-small text-muted">{tr("No pilot agency yet.")}</p>
      ) : (
        <DataTable<PilotAgency>
          searchable={false}
          tableId="owner-pilot-agencies"
          data={pilots.agencies}
          columns={PILOT_COLUMNS}
          getRowId={(r) => r.partner_id}
          pageSize={10}
          pageSizeOptions={[10]}
          emptyTitle={tr("No pilot agency yet.")}
          tableMinWidth={560}
        />
      )}
    </Section>
  );
}
