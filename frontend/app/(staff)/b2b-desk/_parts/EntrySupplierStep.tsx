"use client";
// app/(staff)/b2b-desk/_parts/EntrySupplierStep.tsx — AA-1358: the supplier step of "New agency booking".
//
// AA books only once every supplier of the booking said yes (PR-33). Staff ask the suppliers first ("Ask suppliers
// first": a price check of the agency reference, no hold), record their answers on the Supplier requests tab, then
// press Book with the same agency reference: the booking reuses those requests. Until then Book is refused with the
// lines that wait. An administrator may book before, with a reason (kept in the audit log).

import { useMutation } from "@tanstack/react-query";
import { ApiError } from "@/lib/api/client";
import { agencyOpsApi, type AskSuppliersAnswer, type AskSuppliersBody, type SupplierLineState } from "@/lib/api/agencyOps";
import { Button, DateText, Pill, type BookingTone } from "@/ui";
import { useT } from "@/ui/core/useI18n";
import { SupplierOverrideField } from "./SupplierOverrideField";
import { MSG } from "./EntrySupplierStep.messages";

type T = ReturnType<typeof useT>;
type Line = AskSuppliersAnswer["lines"][number];

const TONE: Record<SupplierLineState, BookingTone> = {
  waiting: "warning",
  confirmed: "success",
  price_changed: "info",
  declined: "danger",
  not_requested: "neutral",
};

function errorText(e: unknown): string {
  return e instanceof ApiError || e instanceof Error ? e.message : "Something went wrong";
}

/** A line's pill: the supplier's state, or "no supplier to ask" (AA's own space, pure). */
export function stepPill(t: T, line: Line): { tone: BookingTone; label: string } {
  const labels: Record<SupplierLineState, string> = {
    waiting: t("Waiting for supplier"),
    confirmed: t("Supplier confirmed"),
    price_changed: t("Confirmed at a new net"),
    declined: t("Supplier declined"),
    not_requested: t("Supplier not asked"),
  };
  if (!line.supplier_request) return { tone: "neutral", label: t("No supplier to ask") };
  return { tone: TONE[line.supplier_request.state], label: labels[line.supplier_request.state] };
}

function AskedLines({ answer }: { answer: AskSuppliersAnswer }) {
  const t = useT(MSG);
  return (
    <ul className="mt-2 flex flex-col gap-1">
      {answer.lines.map((line) => {
        const pill = stepPill(t, line);
        return (
          <li key={line.line_ref} className="flex flex-wrap items-center gap-2 text-type-small text-body">
            <span className="font-medium text-ink">{t("Line {0}", line.line_ref)}</span>
            <Pill tone={pill.tone}>{pill.label}</Pill>
            {line.supplier_request?.due_at && (
              <span className="text-xs text-muted">
                {t("due")} <DateText value={line.supplier_request.due_at} withTime />
              </span>
            )}
          </li>
        );
      })}
    </ul>
  );
}

export function EntrySupplierStep({ ready, body, reason, onReason }: {
  ready: boolean;
  body: () => AskSuppliersBody;
  reason: string;
  onReason: (v: string) => void;
}) {
  const t = useT(MSG);
  const ask = useMutation({ mutationFn: () => agencyOpsApi.askSuppliers(body()) });
  return (
    <div className="flex flex-col gap-3 rounded-md border border-line p-3">
      <p className="text-type-small text-body">
        {t("AA books only once every supplier of the booking confirmed. Ask them first, record their answers on the Supplier requests tab, then book with the same agency reference.")}
      </p>
      <div>
        <Button size="sm" disabled={!ready || ask.isPending} onClick={() => ask.mutate()}>
          {t("Ask suppliers first")}
        </Button>
        {ask.data && <AskedLines answer={ask.data} />}
        {ask.isError && <p className="mt-2 text-type-small text-danger">{errorText(ask.error)}</p>}
      </div>
      <SupplierOverrideField value={reason} onChange={onReason} action="book" />
    </div>
  );
}
