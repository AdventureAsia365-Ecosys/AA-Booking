"use client";
// app/(staff)/today/_parts/OwnerBusiness.tsx
// AA-1394 (root ADR 0025 decision 5, Note S308) — the money of the business owner's Today, under her decisions.
// AA-1434 (tech lead S314): she sees only decisions and money, so the B2B funnel, sellable tours and pilot agencies
// parts that were here are gone (the API still answers them; their lists live on the B2B desk, the price setup and CIS
// Tenant 360). What stays:
//   Money this month    four KPI tiles (decision 1: at most four): profit with the costed-only flag (the Today
//                       ProfitTile), revenue and cost of the same read (GET /booking/finance/profit/cases, the Costs &
//                       profit page's), overdue agency invoices (the My work tile, same count as the invoice list)
// Every number links to the list it counts, filtered so the totals agree. USD only.

import { Banknote, FileWarning, Receipt } from "lucide-react";
import type { MyWorkTile } from "@/lib/api/myWork";
import { KpiTile, Money, Section, useStaff } from "@/ui";
import type { Translator } from "@/ui/core/i18n";
import { useT } from "@/ui/core/useI18n";
import { ProfitTile, TileLink, useMonthProfit } from "./TodayKpis";
import { MSG } from "./OwnerToday.messages";

const PROFIT_HREF = "/finance?tab=profit&period=this_month";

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
