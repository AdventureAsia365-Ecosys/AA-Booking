"use client";
// app/(staff)/agency-billing/_parts/TermsBasisNote.tsx — AA-1361 (business owner decision D4c: the deposit deadline
// follows the DMC and AA applies it again to the agency): which terms an agency booking is billed on and who set them.
// Two lines: the deposit (% and due day) and the balance (due day, days before departure), each "DMC terms: <supplier>"
// when a supplier contract that priced the booking set it, else "AA default" (the agency's terms and Pricing > Policy).
// Shown on a per-booking invoice and on the booking's Agency booking section. Staff only: supplier names are commercial
// (the API sends them only to supply.read; without it the note says "DMC terms" alone).

import type { TermsBasis } from "@/lib/api/agencyBilling";
import { termsSuppliers } from "@/lib/api/agencyBilling";
import { useT } from "@/ui/core/useI18n";
import { useBookingFormat } from "@/ui/local/useBookingFormat";
import { MSG } from "./TermsBasisNote.messages";

/** "DMC terms: A, B", "DMC terms" (names hidden from this reader) or "AA default" for one part of the terms. */
function useSourceText(): (by: { dmc: boolean; suppliers: string[] }) => string {
  const t = useT(MSG);
  return ({ dmc, suppliers }) =>
    !dmc ? t("AA default") : suppliers.length ? t("DMC terms: {0}", suppliers.join(", ")) : t("DMC terms");
}

export function TermsBasisNote({ basis, className = "" }: { basis: TermsBasis | null | undefined; className?: string }) {
  const t = useT(MSG);
  const { formatDay } = useBookingFormat();
  const source = useSourceText();
  if (!basis) return null;
  const balance = basis.balance_due_on
    ? t("Balance due {0} ({1} days before departure)", formatDay(basis.balance_due_on), basis.balance_days_before_departure)
    : t("Balance due {0} days before departure", basis.balance_days_before_departure);
  return (
    <div className={`text-type-small text-body ${className}`} data-testid="terms-basis">
      <p className="text-xs font-medium uppercase tracking-wide text-muted">{t("Payment terms")}</p>
      <ul className="mt-1 flex flex-col gap-0.5">
        <li>
          {t("Deposit {0} %, due {1}", basis.deposit_pct, formatDay(basis.deposit_due_on))}
          <span className="text-muted"> · {source(termsSuppliers(basis, "deposit"))}</span>
        </li>
        <li>
          {balance}
          <span className="text-muted"> · {source(termsSuppliers(basis, "balance"))}</span>
        </li>
      </ul>
    </div>
  );
}
