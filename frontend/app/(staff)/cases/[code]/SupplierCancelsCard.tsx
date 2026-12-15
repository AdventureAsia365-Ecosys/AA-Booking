"use client";
// app/(staff)/cases/[code]/SupplierCancelsCard.tsx — AA-1416: after an agency cancels, every supplier (DMC) of the
// booking is asked to cancel (its request's cancellation e-mail, or the desk tells it). One row per DMC: asked or
// confirmed, how it was told, and (pricing.read) its contract fee, the part charged on to the agency and the fee it
// confirmed. Staff with ops.write and pricing.read record a DMC's confirmation and fee from its reply; a fee above its
// contract becomes a contract mismatch for the business owner and the tech lead.
// AA-1426: a confirmed fee moves the agency's charge; the row says what was billed or credited to the agency, and the
// last line the case after it: the charge in all, the supplier fees and AA's net.

import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { ApiError } from "@/lib/api/client";
import { agencyOpsApi, type CancelAaSide, type CancellationRead, type SupplierCancel } from "@/lib/api/agencyOps";
import { Button, DateText, Input, Pill, useCan, useToast } from "@/ui";
import { useT } from "@/ui/core/useI18n";
import { useBookingFormat } from "@/ui/local/useBookingFormat";
import { MSG } from "./SupplierCancelsCard.messages";

const TOLD_KEY = {
  request_mail: "Told by e-mail",
  staff: "Tell the supplier by hand",
} as const;

function ConfirmForm({ code, row, onDone }: { code: string; row: SupplierCancel; onDone: () => void }) {
  const t = useT(MSG);
  const toast = useToast();
  const [fee, setFee] = useState(row.contract_fee?.amount ?? "0");
  const [currency, setCurrency] = useState(row.contract_fee?.currency ?? row.passed_on?.currency ?? "USD");
  const save = useMutation({
    mutationFn: () => agencyOpsApi.confirmSupplierCancel(code, row.id, { fee: fee.trim(), currency: currency.trim().toUpperCase() }),
    onSuccess: () => {
      toast.success(t("{0}: cancellation recorded", row.supplier));
      onDone();
    },
    onError: (e) => toast.error(e instanceof ApiError || e instanceof Error ? e.message : t("Something went wrong")),
  });
  return (
    <span className="flex flex-wrap items-center gap-2">
      <Input aria-label={t("Supplier's fee")} inputMode="decimal" className="w-28" value={fee} onChange={(e) => setFee(e.target.value)} />
      <Input aria-label={t("Currency")} className="w-20" maxLength={3} value={currency} onChange={(e) => setCurrency(e.target.value)} />
      <Button size="sm" variant="ghost" disabled={save.isPending || !fee.trim()} onClick={() => save.mutate()}>
        {t("Record the supplier's confirmation")}
      </Button>
    </span>
  );
}

type MoneyText = { amount: string; currency: string };

/** What a supplier's confirmation did to the agency's charge. */
function AdjustedPill({ value }: { value: MoneyText | null | undefined }) {
  const t = useT(MSG);
  const { formatMoney } = useBookingFormat();
  const amount = Number(value?.amount ?? 0);
  if (!value || amount === 0) return null;
  return (
    <span data-testid="supplier-cancel-adjusted">
      <Pill tone="info">
        {amount > 0
          ? t("Billed to the agency {0}", formatMoney(value.amount, value.currency))
          : t("Credited to the agency {0}", formatMoney(value.amount.replace(/^-/, ""), value.currency))}
      </Pill>
    </span>
  );
}

/** The case after the confirmations: the agency's charge in all, the supplier fees and AA's net. */
function AaSide({ side }: { side: CancelAaSide }) {
  const t = useT(MSG);
  const { formatMoney } = useBookingFormat();
  const m = (x: MoneyText) => formatMoney(x.amount, x.currency);
  return (
    <div className="flex flex-col gap-1 text-type-small text-body" data-testid="cancel-aa-side">
      <p className="flex flex-wrap items-center gap-2">
        {side.aa_net ? (
          <Pill tone={Number(side.aa_net.amount) < 0 ? "danger" : "success"}>{t("AA net {0}", m(side.aa_net))}</Pill>
        ) : (
          <span className="text-muted">{t("AA's net is open until every supplier fee is known.")}</span>
        )}
        <span className="text-xs text-muted">{t("Agency charged {0} in all · supplier fees {1}", m(side.charged), m(side.supplier_fees))}</span>
      </p>
      {side.not_billed && <p className="text-xs text-muted">{t("Not billed: {0} above the booking total. Fix the terms.", m(side.not_billed))}</p>}
      {side.waived && <p className="text-xs text-muted">{t("Not billed: {0}, under the limit set in Pricing > Policy", m(side.waived))}</p>}
    </div>
  );
}

export function SupplierCancelsCard({ code, data, onChange }: { code: string; data: CancellationRead | undefined; onChange: () => void }) {
  const t = useT(MSG);
  const rows = data?.supplier_cancels ?? [];
  const { formatMoney } = useBookingFormat();
  const canWrite = useCan("ops.write");
  const canNets = useCan("pricing.read");
  const canRecord = canWrite && canNets;
  const m = (x: MoneyText | null) => (x ? formatMoney(x.amount, x.currency) : "-");
  if (rows.length === 0) return null;
  return (
    <div className="mt-4 flex flex-col gap-2" data-testid="supplier-cancels">
      <p className="text-xs font-medium uppercase tracking-wide text-muted">{t("Supplier cancellations")}</p>
      <ul className="flex flex-col gap-2">
        {rows.map((r) => (
          <li key={r.id} className="flex flex-col gap-1 text-type-small text-body">
            <span className="flex flex-wrap items-center gap-2">
              <span>
                {r.supplier} · {r.ref}
              </span>
              <Pill tone={r.status === "confirmed" ? "success" : "warning"}>{r.status === "confirmed" ? t("Confirmed") : t("Asked")}</Pill>
              <span className="text-xs text-muted">{t(TOLD_KEY[r.told_via])}</span>
              <AdjustedPill value={r.adjusted} />
            </span>
            {(r.contract_fee || r.passed_on || r.dmc_fee) && (
              <span className="text-xs text-muted">
                {t("Contract fee {0} · passed on to the agency {1} · supplier's fee {2}", m(r.contract_fee), m(r.passed_on), m(r.dmc_fee))}
              </span>
            )}
            {r.confirmed_at && (
              <span className="text-xs text-muted">
                {t("Confirmed")} <DateText value={r.confirmed_at} withTime />
              </span>
            )}
            {canRecord && r.status === "asked" && <ConfirmForm code={code} row={r} onDone={onChange} />}
          </li>
        ))}
      </ul>
      {data?.aa_side && <AaSide side={data.aa_side} />}
    </div>
  );
}
