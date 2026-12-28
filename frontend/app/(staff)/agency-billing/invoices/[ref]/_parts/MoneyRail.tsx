"use client";
// app/(staff)/agency-billing/invoices/[ref]/_parts/MoneyRail.tsx — AA-1321: where the money of an agency invoice
// stands, beside the document (above it on a phone): status, total, approved, waiting, left to pay, who issued it, and
// every payment with who recorded and who approved or rejected it, when. A draft has no money yet: status and total.

import { AGENCY_PAYMENT_METHOD_LABEL, type AgencyInvoiceDetail, type AgencyPayment } from "@/lib/api/agencyBilling";
import { DateText, Fact, FactList, Money, Section } from "@/ui";
import { CurrencyNotEnabled } from "@/ui/core/CurrencySelect";
import { useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { PaymentDecidedBy, PaymentDecision, PaymentRecordedBy, PersonAndTime, usePaymentDecision } from "../../../_parts/PaymentDecision";
import { InvoiceStatusPill, PaymentStatusPill } from "../../../_parts/shared";
import { MSG } from "../page.messages";

function MoneyStatus({ inv }: { inv: AgencyInvoiceDetail }) {
  const t = useT(MSG);
  const draft = inv.status === "draft";
  const money = (amount: string) => <Money amount={amount} currency={inv.currency} />;
  return (
    <Section title={t("Payment status")} testId="invoice-money">
      <FactList layout="rows">
        <Fact label={t("Status")}><InvoiceStatusPill status={inv.status} overdueDays={inv.overdue_days} /></Fact>
        <Fact label={draft ? t("Total before tax") : t("Total")}><Money amount={inv.total} currency={inv.currency} strong /><CurrencyNotEnabled code={inv.currency} /></Fact>
        {!draft && <Fact label={t("Approved")}>{money(inv.paid)}</Fact>}
        {!draft && <Fact label={t("Waiting approval")}>{money(inv.waiting)}</Fact>}
        {/* A void invoice asks for nothing: a dash, not a zero that reads as paid. */}
        {!draft && (
          <Fact label={t("Left to pay")} testId="invoice-left-to-pay">
            {inv.status === "void" ? null : <Money amount={inv.balance} currency={inv.currency} strong />}
          </Fact>
        )}
        {!draft && (
          <Fact label={t("Issued by")} testId="invoice-issued-by">
            {inv.issued_by ? <PersonAndTime person={inv.issued_by} name={inv.issued_by_name} at={inv.issued_at} /> : null}
          </Fact>
        )}
      </FactList>
    </Section>
  );
}

function PaymentItem({ payment: p, on }: { payment: AgencyPayment; on: ReturnType<typeof usePaymentDecision>["decisions"] }) {
  const t = useT(MSG);
  const tx = useTx();
  return (
    <li className="flex flex-col gap-1.5 border-t border-line pt-4 first:border-t-0 first:pt-0" data-testid="invoice-payment">
      <span className="flex flex-wrap items-center justify-between gap-2">
        <Money amount={p.amount} currency={p.currency} strong />
        <PaymentStatusPill status={p.status} />
      </span>
      <span className="text-type-small">
        {t("Received")} <DateText value={p.received_on} /> · {tx(AGENCY_PAYMENT_METHOD_LABEL[p.method])}
      </span>
      {p.reference && (
        <span className="text-type-caption [overflow-wrap:anywhere]"><span className="text-muted">{t("Reference")}</span> {p.reference}</span>
      )}
      <span className="text-type-caption [overflow-wrap:anywhere]"><span className="text-muted">{t("Evidence")}</span> {p.document_ref}</span>
      <span className="text-type-caption" data-testid="payment-recorded-by">
        <span className="text-muted">{t("Recorded by")}</span> <PaymentRecordedBy payment={p} />
      </span>
      <PaymentDecidedBy payment={p} />
      <PaymentDecision payment={p} on={on} />
    </li>
  );
}

function PaymentHistory({ inv }: { inv: AgencyInvoiceDetail }) {
  const t = useT(MSG);
  const { decisions, dialog } = usePaymentDecision();
  const free = inv.status === "paid" && Number(inv.total) === 0;
  return (
    <Section title={t("Payments")} description={t("A payment counts only once it is approved.")} testId="invoice-payments">
      {inv.payments.length > 0 ? (
        <ul className="flex flex-col gap-4">
          {inv.payments.map((p) => <PaymentItem key={p.id} payment={p} on={decisions} />)}
        </ul>
      ) : (
        <p className="text-type-small text-muted">{free ? t("No payment was needed: the total is zero.") : t("No payment recorded")}</p>
      )}
      {dialog}
    </Section>
  );
}

export function MoneyRail({ inv }: { inv: AgencyInvoiceDetail }) {
  return (
    <>
      <MoneyStatus inv={inv} />
      {inv.status !== "draft" && <PaymentHistory inv={inv} />}
    </>
  );
}
