"use client";
// app/(staff)/cases/[code]/BookingTermsNote.tsx — AA-1361 (decision D4c): in the case's Agency booking section, the
// payment terms the booking's agency invoices follow (deposit % and due day, balance date; "DMC terms: <supplier>" or
// "AA default", GET /booking/b2b-desk/bookings/{code}/payment-terms) and its per-booking invoices with a link to each
// (finance pages; the list only for agency_billing.read, which the API also enforces). Nothing before AA confirmed the
// booking or without billing terms.

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { LINE_ROLE_LABEL } from "@/lib/api/agencyBilling";
import { agencyOpsApi } from "@/lib/api/agencyOps";
import { TermsBasisNote } from "@/app/(staff)/agency-billing/_parts/TermsBasisNote";
import { InvoiceStatusPill } from "@/app/(staff)/agency-billing/_parts/shared";
import { useCan } from "@/ui";
import { useT } from "@/ui/core/useI18n";
import { useBookingFormat } from "@/ui/local/useBookingFormat";
import { useTx } from "@/ui/local/useTx";
import { MSG } from "./BookingTermsNote.messages";

export function BookingTermsNote({ code }: { code: string }) {
  const t = useT(MSG);
  const tx = useTx();
  const { formatDay, formatMoney } = useBookingFormat();
  const canSeeInvoices = useCan("agency_billing.read");
  const q = useQuery({
    queryKey: ["agency-booking", code, "payment-terms"],
    queryFn: () => agencyOpsApi.paymentTerms(code),
    retry: false,
  });
  const terms = q.data?.terms;
  if (!terms) return null;
  return (
    <div className="mb-4">
      <TermsBasisNote basis={terms} />
      {canSeeInvoices && terms.invoices.length > 0 && (
        <ul className="mt-2 flex flex-col gap-0.5 text-type-small text-body" data-testid="booking-invoices">
          {terms.invoices.map((inv) => {
            const label = `${tx(LINE_ROLE_LABEL[inv.role ?? ""] ?? t("Invoice"))} ${inv.number ?? t("(draft)")}`;
            return (
              <li key={inv.id}>
                <Link className="text-accent underline" href={`/agency-billing/invoices/${encodeURIComponent(inv.id)}`}>{label}</Link>
                <span className="text-muted">
                  {" · "}
                  {formatMoney(inv.total, inv.currency)}
                  {inv.due_date ? ` · ${t("due {0}", formatDay(inv.due_date))}` : ""}{" "}
                </span>
                <InvoiceStatusPill status={inv.status} />
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
