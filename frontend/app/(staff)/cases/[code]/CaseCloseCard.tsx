"use client";
// app/(staff)/cases/[code]/CaseCloseCard.tsx — bk-108 (Jira PR-33 step 10): the close and settlement of a completed B2B
// trip on its Suppliers tab. Before the close: what still blocks it (supplier bills and agency invoices not paid yet, supplier
// bookings without a bill, a missing FX rate) and the margin a close would store; finance and the administrator (trip_case.approve_close) close
// it once nothing blocks. After the close: the stored final margin (received from the agency, paid to suppliers, the
// share of departure costs) and who closed it. Shown only with profit.read (finance, admin). Kept out of
// SuppliersTab.tsx (file size limit).

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Lock } from "lucide-react";
import { ApiError } from "@/lib/api/client";
import { caseCloseApi, type CaseClose, type CloseReason, type Settlement } from "@/lib/api/caseClose";
import type { TripCaseDetail } from "@/lib/api/types";
import { Button, ConfirmDialog, DateText, Money, Pill, Section, useCan, useToast } from "@/ui";
import { useT } from "@/ui/core/useI18n";
import { MSG } from "./CaseCloseCard.messages";

// The sentence of each reason that has no list of its own (bills, bookings and invoices are listed one by one).
const REASON_KEY: Partial<Record<CloseReason, keyof typeof MSG.en>> = {
  not_a_b2b_booking: "This trip is not a confirmed agency booking: it has nothing to settle.",
  agency_not_invoiced: "The agency has not been invoiced for this booking",
  agency_not_fully_invoiced: "The agency has not been invoiced for the whole booking yet (the balance is not billed)",
  case_currency_missing: "The trip has no currency",
};

function errorText(e: unknown, fallback: string): string {
  return e instanceof ApiError || e instanceof Error ? e.message : fallback;
}

function Figures({ s, marginLabel }: { s: Settlement; marginLabel: string }) {
  const t = useT(MSG);
  const rows: [string, string][] = [
    [t("Received from the agency"), s.received],
    [t("Paid to suppliers"), s.supplier_cost],
    ...(Number(s.shared_cost) ? ([[t("Share of departure costs"), s.shared_cost]] as [string, string][]) : []),
  ];
  const loss = Number(s.margin) < 0;
  return (
    <dl className="grid grid-cols-[1fr_auto] gap-x-6 gap-y-1 text-type-small">
      {rows.map(([label, amount]) => (
        <div key={label} className="contents">
          <dt className="text-muted">{label}</dt>
          <dd className="text-right">
            <Money amount={amount} currency={s.currency} />
          </dd>
        </div>
      ))}
      <dt className="font-medium text-ink">{marginLabel}</dt>
      <dd className={`text-right font-semibold ${loss ? "text-danger" : "text-ink"}`}>
        <Money amount={s.margin} currency={s.currency} strong />
        {s.margin_pct !== null && <span className="ml-1 text-muted">({s.margin_pct} %)</span>}
      </dd>
    </dl>
  );
}

function ClosedCard({ d }: { d: CaseClose & { closure: NonNullable<CaseClose["closure"]> } }) {
  const t = useT(MSG);
  return (
    <Section
      testId="case-close-card"
      title={
        <span className="flex flex-wrap items-center gap-2">
          {t("Closed and settled")}
          <Pill tone="success">{t("Closed")}</Pill>
        </span>
      }
      description={t("The final margin of this trip, stored when it was closed.")}
    >
      <div className="flex flex-col gap-3">
        <Figures s={d.closure} marginLabel={t("Margin")} />
        <p className="text-type-small text-muted">
          {t("Closed by {0}", d.closure.closed_by.name ?? d.closure.closed_by.id)} · <DateText value={d.closure.closed_at} />
        </p>
      </div>
    </Section>
  );
}

type Blockers = NonNullable<CaseClose["blockers"]>;

/** How many things block the close: each open bill and invoice, each unbilled booking, a missing FX rate, each other reason. */
function openCount(b: Blockers | null): number {
  if (!b) return 0;
  const others = b.reasons.filter((r) => REASON_KEY[r]).length;
  return b.open_bills.length + b.unbilled_bookings.length + b.open_invoices.length + (b.fx_missing.length ? 1 : 0) + others;
}

function BlockerList({ b }: { b: Blockers }) {
  const t = useT(MSG);
  return (
    <ul className="flex flex-col divide-y divide-line2" aria-label={t("What still blocks the close")}>
      {b.open_bills.map((bill) => (
        <li key={bill.id} className="flex flex-wrap items-center justify-between gap-2 py-1.5">
          <span>{t("Supplier bill {0} ({1}) is not paid yet", bill.code, bill.supplier_name)}</span>
          <span className="flex items-center gap-2 text-muted">
            <Money amount={bill.amount} currency={bill.currency} />
            <span>
              {t("due")} <DateText value={bill.due_date} />
            </span>
          </span>
        </li>
      ))}
      {b.unbilled_bookings.map((s) => (
        <li key={s.id} className="flex flex-wrap items-center justify-between gap-2 py-1.5">
          <span>
            {s.status === "cancelled"
              ? t("The cancellation fee of booking {0} ({1}) has no supplier bill yet", s.code, s.supplier_name)
              : t("Supplier booking {0} ({1}) has no supplier bill yet", s.code, s.supplier_name)}
          </span>
          {s.amount !== null && s.currency !== null && <Money amount={s.amount} currency={s.currency} className="text-muted" />}
        </li>
      ))}
      {b.open_invoices.map((inv) => (
        <li key={inv.id} className="flex flex-wrap items-center justify-between gap-2 py-1.5">
          <span>{inv.number ? t("Agency invoice {0} is not paid yet", inv.number) : t("A draft agency invoice is not issued yet")}</span>
          <Money amount={inv.amount} currency={inv.currency} className="text-muted" />
        </li>
      ))}
      {b.fx_missing.length > 0 && <li className="py-1.5">{t("No approved FX rate for {0}", b.fx_missing.join(", "))}</li>}
      {b.reasons
        .filter((r) => REASON_KEY[r])
        .map((r) => (
          <li key={r} className="py-1.5">
            {t(REASON_KEY[r] as keyof typeof MSG.en)}
          </li>
        ))}
    </ul>
  );
}

function OpenCard({ c, d, canClose }: { c: TripCaseDetail; d: CaseClose; canClose: boolean }) {
  const t = useT(MSG);
  const qc = useQueryClient();
  const toast = useToast();
  const [confirming, setConfirming] = useState(false);
  const key = ["case-close", c.code];
  const close = useMutation({
    mutationFn: () => caseCloseApi.close(c.code),
    onSuccess: (data) => {
      qc.setQueryData(key, data);
      setConfirming(false);
      toast.success(t("Trip {0} closed", c.code));
    },
    onError: () => qc.invalidateQueries({ queryKey: key }),
  });
  const count = openCount(d.blockers);
  return (
    <Section
      testId="case-close-card"
      title={
        <span className="flex flex-wrap items-center gap-2">
          {t("Close and settle")}
          <Pill tone={count ? "warning" : "success"}>{count ? t("{0} open", count) : t("Ready to close")}</Pill>
        </span>
      }
      description={t(
        "A completed trip is closed once every supplier bill and every agency invoice of it is paid. Closing stores the final margin; it cannot be undone.",
      )}
      actions={
        canClose && d.can_close ? (
          <Button size="sm" onClick={() => setConfirming(true)}>
            <Lock size={14} /> {t("Close trip")}
          </Button>
        ) : undefined
      }
    >
      <div className="flex flex-col gap-3 text-type-small">
        {count > 0 && d.blockers && <BlockerList b={d.blockers} />}
        {d.preview && <Figures s={d.preview} marginLabel={t("Margin if closed now")} />}
      </div>
      <ConfirmDialog
        open={confirming}
        onClose={() => {
          setConfirming(false);
          close.reset();
        }}
        onConfirm={() => close.mutate()}
        title={t("Close trip {0}", c.code)}
        confirmLabel={t("Close trip")}
        busy={close.isPending}
        error={close.isError ? errorText(close.error, t("Something went wrong")) : null}
        message={t(
          "The margin is stored as shown and every supplier bill of the trip stays as it was paid. A closed trip cannot be reopened.",
        )}
      />
    </Section>
  );
}

export function CaseCloseCard({ c }: { c: TripCaseDetail }) {
  const canRead = useCan("profit.read");
  const canClose = useCan("trip_case.approve_close");
  const shown = canRead && c.channel === "b2b" && c.status === "completed";
  const q = useQuery({ queryKey: ["case-close", c.code], queryFn: () => caseCloseApi.get(c.code), enabled: shown });
  if (!shown || !q.data) return null;
  const d = q.data;
  if (d.closed && d.closure) return <ClosedCard d={{ ...d, closure: d.closure }} />;
  return <OpenCard c={c} d={d} canClose={canClose} />;
}
