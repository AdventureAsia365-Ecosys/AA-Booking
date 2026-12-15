"use client";
// app/(staff)/cases/[code]/AaViewCard.tsx — AA-1365 scope 1, AA-1416: AA's side of a cancel in the staff dry run. The
// agency fee (and whose schedule set it: the agency's own, the tour's or the default), each supplier's fee from its
// contract cancellation tiers and the part of it charged on to the agency, and AA's net (never below zero by design).
// A supplier fee that could not be passed on is a contract mismatch to fix the terms. Staff with pricing.read only
// (nets); the agency never sees it.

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

const RULE_KEY = {
  max_policy_or_supplier: "the higher of the policy fee and the supplier fees",
  supplier_plus_policy: "the supplier fees plus the policy fee",
} as const;

type Money = (amount: string, c: string) => string;

function feeText(f: SupplierFee, t: Translator<typeof MSG.en>, money: Money) {
  if (f.basis === "not_confirmed") return t("Not confirmed by the supplier: no fee");
  if (f.basis === "no_net") return t("No net on file: a contract mismatch to fix");
  if (f.basis === "no_tiers") return t("No cancellation tiers on the contract: a contract mismatch to fix");
  const fee = t("{0} ({1} %, {2} days before)", f.fee ? money(f.fee.amount, f.fee.currency) : "-", f.fee_pct ?? "-", f.days_before ?? 0);
  if (f.passed_on) return t("{0}, passed on {1}", fee, money(f.passed_on.amount, f.passed_on.currency));
  return fee;
}

function RuleLine({ view, t, money }: { view: AaView; t: Translator<typeof MSG.en>; money: Money }) {
  const passed = view.supplier_fees_passed_on;
  if (!passed || Number(passed.amount) <= 0 || !view.policy_fee || !view.fee_rule) return null;
  return (
    <p className="text-muted" data-testid="aa-view-rule">
      {t("Policy fee {0}, supplier fees passed on {1}: {2}", money(view.policy_fee.amount, view.policy_fee.currency), money(passed.amount, passed.currency), t(RULE_KEY[view.fee_rule]))}
    </p>
  );
}

function NetLine({ view, t, money }: { view: AaView; t: Translator<typeof MSG.en>; money: Money }) {
  if (!view.complete || !view.aa_net) return <p className="text-muted">{t("AA's net is open until every supplier fee is known.")}</p>;
  return (
    <p className="flex flex-wrap items-center gap-2">
      <Pill tone="success">{t("AA keeps {0}", money(view.aa_net.amount, view.aa_net.currency))}</Pill>
      <span className="text-muted">{t("{0} USD after the supplier fees", view.aa_net_usd ?? "-")}</span>
    </p>
  );
}

function MismatchLine({ view, t, money }: { view: AaView; t: Translator<typeof MSG.en>; money: Money }) {
  if (!view.contract_mismatch) return null;
  return (
    <p className="flex flex-wrap items-center gap-2" data-testid="aa-view-mismatch">
      <Pill tone="warning">{t("Contract mismatch")}</Pill>
      <span className="text-muted">
        {view.gap
          ? t("Supplier fees exceed the booking total by {0}: fix the agency or supplier terms.", money(view.gap.amount, view.gap.currency))
          : t("A supplier fee cannot be passed on to the agency: fix the supplier's contract terms.")}
      </span>
    </p>
  );
}

function FeeList({ view, t, money }: { view: AaView; t: Translator<typeof MSG.en>; money: Money }) {
  if (view.supplier_fees.length === 0) return <p className="text-muted">{t("No supplier holds anything for this booking yet.")}</p>;
  return (
    <ul className="flex flex-col gap-1">
      {view.supplier_fees.map((f) => (
        <li key={`${f.source}-${f.ref}`}>
          <span className="text-body">
            {f.supplier} · {f.ref}:
          </span>{" "}
          <span className="text-muted">{feeText(f, t, money)}</span>
        </li>
      ))}
    </ul>
  );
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
      <RuleLine view={view} t={t} money={formatMoney} />
      <FeeList view={view} t={t} money={formatMoney} />
      <NetLine view={view} t={t} money={formatMoney} />
      <MismatchLine view={view} t={t} money={formatMoney} />
    </div>
  );
}
