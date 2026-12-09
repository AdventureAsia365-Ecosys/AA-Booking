"use client";
// app/(staff)/_parts/Sellable.tsx — the Sellable cell of the supply lists and the record headers (AA-1325 hotels,
// AA-1326 services and add-ons; UI audit S300 §3.2: "a service with 0 rates looks sellable"). A green "Sellable" chip,
// or "Not sellable" with what stops it. In the lists it takes the place of the old Rates column: a sellable row says
// how many rates are in force under the chip. The rules: lib/supplyReadiness.ts.

import { Badge } from "@/ui";
import { useT } from "@/ui/core/useI18n";
import { MSG } from "./Sellable.messages";

const REASON: Record<string, keyof typeof MSG.en> = {
  inactive: "Inactive",
  supplier_inactive: "Supplier inactive",
  no_rate: "No rate in force",
  no_room_type: "No room type",
  draft: "Draft",
  retired: "Retired",
  no_place: "No place",
  no_price: "No price in force",
  service_inactive: "Service inactive",
  no_content: "No customer text",
};

/** The list cell: the chip, and under a sellable row how many rates are in force. */
export function SellableRatesCell({ sellable, reasons, rates }: { sellable: boolean; reasons: readonly string[]; rates: number }) {
  const t = useT(MSG);
  return <SellableCell sellable={sellable} reasons={reasons} detail={<span className="bk-tabular">{t("{0} rate(s) in force", rates)}</span>} />;
}

export function SellableCell({
  sellable,
  reasons,
  inline = false,
  detail,
}: {
  sellable: boolean;
  reasons: readonly string[];
  inline?: boolean;
  /** A line under a "Sellable" chip (the lists: how many rates are in force). */
  detail?: React.ReactNode;
}) {
  const t = useT(MSG);
  const why = reasons.map((r) => (REASON[r] ? t(REASON[r]) : r));
  return (
    <span className={`flex min-w-0 gap-1 ${inline ? "flex-row flex-wrap items-center" : "flex-col items-start"}`} data-sellable={sellable ? "yes" : "no"}>
      <Badge tone={sellable ? "success" : "warning"}>{sellable ? t("Sellable") : t("Not sellable")}</Badge>
      {!sellable && why.length > 0 && <span className="max-w-[120px] text-xs text-muted">{why.join(" · ")}</span>}
      {sellable && detail && <span className="max-w-[120px] text-xs text-muted">{detail}</span>}
    </span>
  );
}
