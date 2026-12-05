"use client";
// app/(staff)/billing/_parts/BillKindField.tsx — AA-1362 (bk-086): which part of the supplier's money a bill asks for
// (deposit, balance or the full amount) and the due date the supplier's contract gives for it. The payout of a deposit
// bill waits for the agency's deposit, a balance or full bill for the agency's whole payment (the payout gate). The
// contract's day (GET /booking/supplier-bills/schedule for the picked bookings, else the case) is offered with "Use
// it"; a bill entered with no due date gets it from the API too.

import { useQuery } from "@tanstack/react-query";
import { contractDue } from "@/lib/billSchedule";
import { supplierBillsApi, type BillKind, type SupplierBillDetail } from "@/lib/api/supplierBills";
import { LinkButton, Select } from "@/ui";
import { useT } from "@/ui/core/useI18n";
import { useBookingFormat } from "@/ui/local/useBookingFormat";
import { Field } from "./BillFields";
import { fieldCls } from "./evidence";
import { MSG } from "./PayoutGateNotice.messages";

const KINDS: BillKind[] = ["full", "deposit", "balance"];
const KIND_LABEL = { full: "Full amount", deposit: "Deposit", balance: "Balance" } as const;

export function initialKind(bill?: SupplierBillDetail): BillKind {
  return bill?.bill_kind ?? "full";
}

export function BillKindField({
  kind,
  onKind,
  supplierId,
  caseRef,
  bookingIds,
  onDue,
  disabled,
}: {
  kind: BillKind;
  onKind: (k: BillKind) => void;
  supplierId: string;
  caseRef: string;
  bookingIds: string[];
  onDue: (day: string) => void;
  disabled: boolean;
}) {
  const t = useT(MSG);
  const { formatDay } = useBookingFormat();
  const ids = [...bookingIds].sort();
  const q = useQuery({
    queryKey: ["supplier-bills", "schedule", supplierId, ids.join(","), caseRef],
    queryFn: () => supplierBillsApi.schedule({ supplier_id: supplierId, bookings: ids, case: ids.length ? undefined : caseRef }),
    enabled: !!supplierId && (ids.length > 0 || !!caseRef.trim()),
  });
  const due = contractDue(q.data?.items ?? [], kind);
  return (
    <Field label={t("Bill kind")} hint={t("A deposit payout waits for the agency's deposit; a balance or full payout for its whole payment.")}>
      <Select size="sm" className={fieldCls} value={kind} disabled={disabled} onChange={(e) => onKind(e.target.value as BillKind)}>
        {KINDS.map((k) => (
          <option key={k} value={k}>
            {t(KIND_LABEL[k])}
          </option>
        ))}
      </Select>
      {due && !disabled && (
        <span className="text-xs text-muted" data-testid="contract-due">
          {t("Contract due date: {0}", formatDay(due))}{" "}
          <LinkButton size="sm" onClick={() => onDue(due)}>
            {t("Use it")}
          </LinkButton>
        </span>
      )}
    </Field>
  );
}
