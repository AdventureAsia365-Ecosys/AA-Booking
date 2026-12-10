"use client";
// app/(staff)/finance/_parts/FinanceView.tsx
// AA-1074 (bk-045) — Costs & profit: three tabs, each shown only with its permission.
//   profit      profit per trip case, departure and agency month (profit.read: admin, finance)
//   departures  departure shared costs, planned against actual (bill.read + pricing.read)
//   orders      supplier purchase orders (ops.read + pricing.read)
// Every figure is net cost: commercial data, never shown to agencies.

import { EmptyState, PageFrame, Tabs, useCan, useUrlFilters } from "@/ui";
import { LIST_TABS } from "@/ui/booking/listTabs";
import { DeparturesTab } from "./DeparturesTab";
import { OrdersTab } from "./OrdersTab";
import { ProfitTab } from "./ProfitTab";
import { useT } from "@/ui/core/useI18n";
import { MSG } from "./FinanceView.messages";

export function FinanceView() {
  const tr = useT(MSG);
  const { get, set } = useUrlFilters();
  const canProfit = useCan("profit.read");
  const canPricing = useCan("pricing.read");
  const canCosts = useCan("bill.read") && canPricing;
  const canOrders = useCan("ops.read") && canPricing;
  const tabs = [
    ...(canProfit ? [{ key: "profit", label: tr("Profit") }] : []),
    ...(canCosts ? [{ key: "departures", label: tr("Departure costs") }] : []),
    ...(canOrders ? [{ key: "orders", label: tr("Purchase orders") }] : []),
  ];
  const tab = tabs.some((t) => t.key === get("tab")) ? get("tab") : (tabs[0]?.key ?? "");
  return (
    <PageFrame
      title={tr("Costs & profit")}
      description={tr("Supplier costs normalised to USD at the approved rates, shared costs of each departure, purchase orders to suppliers and the profit of every trip case, departure and agency.")}
    >
      {tabs.length === 0 ? (
        <EmptyState title={tr("No access")} description={tr("Costs need the pricing reader permission; profit needs the finance or admin role.")} />
      ) : (
        <>
          <Tabs
            {...LIST_TABS}
            ariaLabel={tr("Costs and profit")}
            tabs={tabs}
            active={tab}
            onChange={(key) => set("tab", key === tabs[0]?.key ? null : key)}
          />
          {tab === "profit" && <ProfitTab />}
          {tab === "departures" && <DeparturesTab />}
          {tab === "orders" && <OrdersTab />}
        </>
      )}
    </PageFrame>
  );
}
