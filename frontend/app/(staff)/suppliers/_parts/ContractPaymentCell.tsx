"use client";
// app/(staff)/suppliers/_parts/ContractPaymentCell.tsx — AA-1355 (S307 finding): the "Payment terms" cell of the
// Contracts tab. A contract's free-text payment terms are the supplier's wording; a DMC added by Quick add has none,
// only structured terms (bk-060), so the cell showed "—". It now reads, when the free text is empty, the payment
// terms an agency booking priced by this contract takes: the contract's own values, and for each value it leaves
// empty the AA default (the default agency terms and Pricing > Policy), marked "AA default"
// (lib/contractPaymentTerms.ts paymentParts; GET suppliers/{ref}/contracts `payment` + `aa_default_payment`).

import type { AaDefaultPayment, SupplierContract } from "@/lib/api/suppliers";
import { paymentParts, type PaymentPart } from "@/lib/contractPaymentTerms";
import { Pill } from "@/ui";
import { useT } from "@/ui/core/useI18n";
import { MSG } from "./ContractPaymentCell.messages";

const useCellT = () => useT(MSG);
type T = ReturnType<typeof useCellT>; // keeps each message's arguments typed

function partText(t: T, p: PaymentPart): string {
  if (p.kind === "credit") return t("paid {0} days after the service", p.days);
  if (p.kind === "balance") return t("balance {0} days before the service", p.days);
  if (p.days === null) return t("deposit {0}%", p.pct);
  return p.source === "contract"
    ? t("deposit {0}% due {1} days after the supplier confirms", p.pct, p.days)
    : t("deposit {0}% due {1} business days after AA confirms", p.pct, p.days);
}

export function ContractPaymentCell({ contract, aaDefault }: { contract: SupplierContract; aaDefault: AaDefaultPayment | null | undefined }) {
  const t = useCellT();
  const free = contract.payment_terms;
  if (free) {
    return (
      <span className="block break-words text-type-small text-body md:max-w-[160px] md:truncate" title={free}>
        {free}
      </span>
    );
  }
  const parts = paymentParts(contract.payment, aaDefault);
  if (parts.length === 0) return <span className="text-type-small text-muted">—</span>;
  const text = parts.map((p) => partText(t, p)).join(" · ");
  const byDefault = parts.some((p) => p.source === "aa_default");
  return (
    <span className="flex min-w-0 flex-col items-start gap-1" data-testid="contract-payment-summary">
      <span className="block break-words text-type-small text-body md:max-w-[200px]" title={text}>
        {text.charAt(0).toUpperCase() + text.slice(1)}
      </span>
      {byDefault && (
        <span title={t("The contract leaves these values empty, so a booking it prices takes the AA default (agency terms and Pricing > Policy).")}>
          <Pill tone="neutral">{t("AA default")}</Pill>
        </span>
      )}
    </span>
  );
}
