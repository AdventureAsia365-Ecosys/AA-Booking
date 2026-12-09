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
  const date = (lead: string, d?: string) => (
    <>
      {lead} <DateText value={d ?? ""} />
    </>
  );
  // One sentence per readiness code (lib/supplyReadiness.ts); the last one is the "nothing to send" default.
  const VALUE: Record<string, (i: ReadinessItem) => React.ReactNode> = {
    no_contract: () => t("None in force"),
    draft_waits: (i) => t("{0} draft(s) wait to be published", i.n ?? 0),
    open_ended: () => t("In force, open-ended"),
    in_force: (i) => t("{0} in force", i.n ?? 0),
    covered_until: (i) => date(t("In force until"), i.date),
    ends_soon: (i) => date(t("Ends soon:"), i.date),
    rates_in_force: (i) => t("{0} in force today", i.n ?? 0),
    no_rate: () => t("None in force today"),
    bank_approved: () => t("Approved"),
    bank_waits: () => t("Waits for approval"),
    bank_change_waits: () => t("A new account waits for approval"),
    no_bank: () => t("None on file"),
    to_send: (i) => t("{0} not yet requested", i.n ?? 0),
    nothing_to_send: () => t("Nothing to send"),
  };
  const items: StripItem[] = supplierReadiness(s, ends).map((i) => ({
    key: i.key,
    label: label[i.key],
    state: i.state,
    value: VALUE[i.code]?.(i) ?? i.code,
    href: supplierHref(s, `?tab=${TAB[i.key]}`),
  }));
  return <ReadinessStrip title={t("Readiness")} items={items} testId="supplier-readiness" />;
}
