"use client";
// app/(staff)/suppliers/_parts/SupplierReadiness.tsx — the supplier 360 readiness strip (AA-1324; UI audit S300
// §3.2 `/suppliers/[id]`: contract, rates, bank account, bookings to send). Rules: lib/supplyReadiness.ts. The
// contract's "ends soon" is the Pricing > Policy window, read through the same expiring-contracts query the Contracts
// tab shows (same query key, so one request). Each item links to the tab where it is fixed.

import { useQuery } from "@tanstack/react-query";
import { addonsApi } from "@/lib/api/addons";
import type { SupplierDetail } from "@/lib/api/suppliers";
import { supplierReadiness, type ReadinessItem } from "@/lib/supplyReadiness";
import { DateText, useCan } from "@/ui";
import { ReadinessStrip, type StripItem } from "@/app/(staff)/_parts/ReadinessStrip";
import { useT } from "@/ui/core/useI18n";
import { supplierHref } from "./shared";
import { MSG } from "./SupplierReadiness.messages";

const TAB: Record<ReadinessItem["key"], string> = { contract: "contracts", rates: "rates", bank: "bank", bookings: "bookings" };

export function SupplierReadiness({ s }: { s: SupplierDetail }) {
  const t = useT(MSG);
  const canSupply = useCan("supply.read");
  const expiring = useQuery({
    queryKey: ["contracts-expiring", s.id],
    queryFn: () => addonsApi.expiring(s.id),
    enabled: canSupply && s.contract_counts.in_force > 0,
  });
  const ends = expiring.data ? expiring.data.items.map((k) => k.valid_to).filter((d): d is string => !!d) : undefined;
  const label: Record<ReadinessItem["key"], string> = {
    contract: t("Contract"),
    rates: t("Rates"),
    bank: t("Bank account"),
    bookings: t("Bookings to send"),
  };
  const value = (i: ReadinessItem): React.ReactNode => {
    switch (i.code) {
      case "no_contract":
        return t("None in force");
      case "draft_waits":
        return t("{0} draft(s) wait to be published", i.n ?? 0);
      case "open_ended":
        return t("In force, open-ended");
      case "in_force":
        return t("{0} in force", i.n ?? 0);
      case "covered_until":
        return (
          <>
            {t("In force until")} <DateText value={i.date ?? ""} />
          </>
        );
      case "ends_soon":
        return (
          <>
            {t("Ends soon:")} <DateText value={i.date ?? ""} />
          </>
        );
      case "rates_in_force":
        return t("{0} in force today", i.n ?? 0);
      case "no_rate":
        return t("None in force today");
      case "bank_approved":
        return t("Approved");
      case "bank_waits":
        return t("Waits for approval");
      case "bank_change_waits":
        return t("A new account waits for approval");
      case "no_bank":
        return t("None on file");
      case "to_send":
        return t("{0} not yet requested", i.n ?? 0);
      default:
        return t("Nothing to send");
    }
  };
  const items: StripItem[] = supplierReadiness(s, ends).map((i) => ({
    key: i.key,
    label: label[i.key],
    state: i.state,
    value: value(i),
    href: supplierHref(s, `?tab=${TAB[i.key]}`),
  }));
  return <ReadinessStrip title={t("Readiness")} items={items} testId="supplier-readiness" />;
}
