"use client";
// app/(staff)/agency-billing/invoices/[ref]/_parts/InvoiceDocument.tsx — AA-1321: the invoice as the agency reads it:
// issuer, bill-to, number, dates, what it covers, the lines, the totals, the tax and footer wording and the payment
// instructions. Everything comes from the copies stored when it was issued and the stored wording is shown word for
// word (never translated or rebuilt from today's settings). A draft has no copies yet, and says so. Staff-only facts
// (payment terms basis, e-invoice number, reminders, the void reason) stay outside this block.

import { useMemo, type ReactNode } from "react";
import type { ColumnDef } from "@tanstack/react-table";
import { LINE_ROLE_LABEL, invoiceScope, type AgencyInvoiceDetail, type AgencyInvoiceLine } from "@/lib/api/agencyBilling";
import { Button, DataTable, DateText, Fact, FactList, Money, Section } from "@/ui";
import { useLang, useT } from "@/ui/core/useI18n";
import { useTx } from "@/ui/local/useTx";
import { MSG } from "../page.messages";

function Party({ label, name, lines, testId }: { label: string; name: string | null | undefined; lines: ReactNode[]; testId: string }) {
  return (
    <div className="min-w-0 text-type-small [overflow-wrap:anywhere]" data-testid={testId}>
      <p className="text-type-caption text-muted">{label}</p>
      <p className="font-semibold text-ink">{name || "—"}</p>
      {lines.filter(Boolean).map((l, i) => <p key={i}>{l}</p>)}
    </div>
  );
}

type Snapshot = NonNullable<AgencyInvoiceDetail["issuer"]>;

function Issuer({ issuer }: { issuer: Snapshot }) {
  const t = useT(MSG);
  const taxCode = issuer.tax_code && t("Tax code {0}", issuer.tax_code);
  return <Party label={t("Issuer")} name={issuer.legal_entity} lines={[issuer.registered_office, taxCode]} testId="invoice-issuer" />;
}

function BillTo({ billTo, agency }: { billTo: Snapshot; agency: string }) {
  const t = useT(MSG);
  const taxId = billTo.tax_id && t("Tax ID {0}", billTo.tax_id);
  return (
    <Party
      label={t("Bill to")}
      name={billTo.legal_entity_name ?? billTo.agency_name ?? agency}
      lines={[billTo.billing_address, billTo.billing_country, taxId]}
      testId="invoice-bill-to"
    />
  );
}

function Parties({ inv }: { inv: AgencyInvoiceDetail }) {
  const t = useT(MSG);
  if (inv.status === "draft") {
    return (
      <div className="flex flex-col gap-3">
        <Party label={t("Bill to")} name={inv.agency_name} lines={[]} testId="invoice-bill-to" />
        <p className="text-type-small text-muted">{t("The issuer, the bill-to details and the tax are set when this draft is issued.")}</p>
      </div>
    );
  }
  return (
    <div className="grid gap-5 sm:grid-cols-2">
      <Issuer issuer={inv.issuer ?? {}} />
      <BillTo billTo={inv.bill_to ?? {}} agency={inv.agency_name} />
    </div>
  );
}

function TotalRow({ label, note, strong, children }: { label: string; note?: string | null; strong?: boolean; children: ReactNode }) {
  return (
    <div className={`flex items-baseline justify-between gap-4 ${strong ? "border-t border-line pt-2 font-semibold text-ink" : ""}`}>
      <dt className="min-w-0 [overflow-wrap:anywhere]">
        {label}
        {note && <span className="block text-type-caption text-muted">{note}</span>}
      </dt>
      <dd className="shrink-0">{children}</dd>
    </div>
  );
}

function Totals({ inv }: { inv: AgencyInvoiceDetail }) {
  const t = useT(MSG);
  const draft = inv.status === "draft";
  return (
    <dl className="ml-auto mt-4 flex w-full max-w-sm flex-col gap-2 text-type-small" data-testid="invoice-totals">
      <TotalRow label={t("Subtotal")}><Money amount={inv.subtotal} currency={inv.currency} /></TotalRow>
      {!draft && (
        <TotalRow label={t("Tax")} note={inv.issuer?.tax_line}><Money amount={inv.tax_amount} currency={inv.currency} /></TotalRow>
      )}
      <TotalRow label={draft ? t("Total before tax") : t("Total")} strong>
        <Money amount={draft ? inv.subtotal : inv.total} currency={inv.currency} strong />
      </TotalRow>
    </dl>
  );
}

function useLineColumns(currency: string, onRemove: ((l: AgencyInvoiceLine) => void) | null): ColumnDef<AgencyInvoiceLine, unknown>[] {
  const t = useT(MSG);
  const tx = useTx();
  return useMemo(() => {
    const columns: ColumnDef<AgencyInvoiceLine, unknown>[] = [
      { id: "no", header: "#", cell: ({ row }) => row.original.line_no },
      { id: "role", header: t("Type"), cell: ({ row }) => tx(LINE_ROLE_LABEL[row.original.line_role]) ?? row.original.line_role },
      { id: "description", header: t("Description"), cell: ({ row }) => row.original.description },
      { id: "qty", header: t("Qty"), cell: ({ row }) => Number(row.original.quantity) },
      { id: "unit", header: t("Unit price"), cell: ({ row }) => <Money amount={row.original.unit_price} currency={currency} /> },
      { id: "amount", header: t("Amount"), cell: ({ row }) => <Money amount={row.original.amount} currency={currency} strong /> },
    ];
    if (!onRemove) return columns;
    return [...columns, {
      id: "actions",
      header: "",
      cell: ({ row }) => (
        <Button size="sm" variant="ghost" onClick={() => onRemove(row.original)} ariaLabel={t("Remove line {0}", row.original.line_no)}>{t("Remove")}</Button>
      ),
    }];
  }, [t, tx, currency, onRemove]);
}

/** `onRemoveLine`: asks to remove a line (a draft, for a person who may write); null = no such button. */
export function InvoiceDocument({ inv, onRemoveLine }: { inv: AgencyInvoiceDetail; onRemoveLine: ((l: AgencyInvoiceLine) => void) | null }) {
  const t = useT(MSG);
  const tx = useTx();
  const lang = useLang();
  const columns = useLineColumns(inv.currency, onRemoveLine);
  const issued = inv.status !== "draft";
  return (
    <Section title={t("Invoice")} testId="invoice-document">
      <Parties inv={inv} />
      <div className="my-4">
        <FactList minColumn={130}>
          <Fact label={t("Invoice no.")}>{inv.number}</Fact>
          <Fact label={t("Issue date")}>{inv.issued_on ? <DateText value={inv.issued_on} /> : null}</Fact>
          <Fact label={t("Due")}>{inv.due_date ? <DateText value={inv.due_date} /> : null}</Fact>
          <Fact label={t("Covers")}>{invoiceScope(inv, tx, lang)}</Fact>
        </FactList>
      </div>
      <DataTable<AgencyInvoiceLine>
        searchable={false}
        tableId="agency-invoice-lines"
        data={inv.lines}
        columns={columns}
        getRowId={(r) => String(r.line_no)}
        emptyTitle={t("No lines")}
        tableMinWidth={640}
      />
      <Totals inv={inv} />
      {issued && inv.footer_wording && (
        <p className="mt-4 whitespace-pre-line text-type-caption text-muted" data-testid="invoice-footer">{inv.footer_wording}</p>
      )}
      {issued && inv.issuer?.payment_instructions && (
        <div className="mt-4 text-type-small [overflow-wrap:anywhere]" data-testid="invoice-payment-instructions">
          <p className="text-type-caption text-muted">{t("How to pay")}</p>
          <p className="whitespace-pre-line">{inv.issuer.payment_instructions}</p>
        </div>
      )}
    </Section>
  );
}
