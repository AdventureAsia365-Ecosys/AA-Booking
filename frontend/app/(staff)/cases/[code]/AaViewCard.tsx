"use client";
// app/(staff)/cases/[code]/AaViewCard.tsx — AA-1365 scope 1: AA's side of a cancel in the staff dry run. The agency
// fee (and whose schedule set it: the agency's own, the tour's or the default), each supplier's fee from its contract
// cancellation tiers, and what AA keeps or loses. Staff with pricing.read only (nets); the agency never sees it.

import type { AaView, SupplierFee } from "@/lib/api/bookingChanges";
import { Pill } from "@/ui";
import type { Translator } from "@/ui/core/i18n";
import { useT } from "@/ui/core/useI18n";
import { useBookingFormat } from "@/ui/local/useBookingFormat";
import { MSG } from "./AaViewCard.messages";

const SCOPE_KEY = {
  agency: "the agency's own policy",
  tour: "the tour's policy",
  default: "the default policy",
} as const;

function feeText(f: SupplierFee, t: Translator<typeof MSG.en>, money: (amount: string, c: string) => string) {
  if (f.basis === "not_confirmed") return t("Not confirmed by the supplier: no fee");
  if (f.basis === "no_net") return t("No net on file: enter the supplier's fee by hand");
  if (f.basis === "no_tiers") return t("No cancellation tiers on the contract: enter the supplier's fee by hand");
  return t("{0} ({1} %, {2} days before)", f.fee ? money(f.fee.amount, f.fee.currency) : "-", f.fee_pct ?? "-", f.days_before ?? 0);
}

export function AaViewCard({ view }: { view: AaView }) {
  const t = useT(MSG);
  const { formatMoney } = useBookingFormat();
  return (
    <div className="flex flex-col gap-2 rounded-lg border border-line2 p-3 text-type-small" data-testid="aa-view">
      <p className="font-medium text-ink">{t("What this cancel means for AA")}</p>
      <p>
        {t("Agency fee {0}", formatMoney(view.agency_fee.amount, view.agency_fee.currency))}
        {view.policy_scope && <span className="text-muted"> · {t(SCOPE_KEY[view.policy_scope])}</span>}
      </p>
      {view.supplier_fees.length === 0 ? (
        <p className="text-muted">{t("No supplier holds anything for this booking yet.")}</p>
      ) : (
        <ul className="flex flex-col gap-1">
          {view.supplier_fees.map((f) => (
            <li key={`${f.source}-${f.ref}`}>
              <span className="text-body">
                {f.supplier} · {f.ref}:
              </span>{" "}
              <span className="text-muted">{feeText(f, t, formatMoney)}</span>
            </li>
          ))}
        </ul>
      )}
      {view.complete && view.aa_net ? (
        <p className="flex flex-wrap items-center gap-2">
          <Pill tone={view.aa_loses ? "danger" : "success"}>
            {view.aa_loses ? t("AA loses {0}", formatMoney(view.aa_net.amount.replace("-", ""), view.aa_net.currency)) : t("AA keeps {0}", formatMoney(view.aa_net.amount, view.aa_net.currency))}
          </Pill>
          <span className="text-muted">{t("{0} USD after the supplier fees", view.aa_net_usd ?? "-")}</span>
        </p>
      ) : (
        <p className="text-muted">{t("AA's net is open until every supplier fee is known.")}</p>
      )}
    </div>
  );
}
