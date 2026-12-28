"use client";
// app/(staff)/agency-billing/invoices/[ref]/_parts/RemindersSection.tsx — the overdue e-mails the daily job sent (or
// skipped) for an invoice, one per step (AA-1037 extras G4). Moved out of page.tsx by AA-1321, unchanged.

import type { ColumnDef } from "@tanstack/react-table";
import type { InvoiceReminder } from "@/lib/api/agencyBilling";
import { DataTable, DateText, Section } from "@/ui";
import { useT } from "@/ui/core/useI18n";
import { Phrase } from "@/ui/local/Phrase";
import { MSG } from "../page.messages";

const REMINDER_COLUMNS: ColumnDef<InvoiceReminder, unknown>[] = [
  {
    id: "step",
    header: "Step",
    cell: ({ row }) => <Phrase text={row.original.step_kind === "credit_stop" ? `Holds paused (${row.original.step_days} d)` : `Reminder (${row.original.step_days} d)`} />,
  },
  { id: "overdue", header: "Days overdue", cell: ({ row }) => row.original.days_overdue },
  {
    id: "outcome",
    header: "Outcome",
    cell: ({ row }) =>
      row.original.outcome === "sent"
        ? `Sent to ${row.original.sent_to ?? "—"}${row.original.redirected ? " (staff inbox, test environment)" : ""}`
        : "Not sent: no billing e-mail on the invoice",
  },
  { id: "at", header: "When", cell: ({ row }) => <DateText value={row.original.created_at} /> },
];

export function RemindersSection({ reminders }: { reminders: InvoiceReminder[] }) {
  const t = useT(MSG);
  return (
    <Section title={t("Reminders")} description={t("Overdue e-mails sent by the daily job, at most one per step.")}>
      <DataTable<InvoiceReminder>
        searchable={false}
        tableId="agency-invoice-reminders"
        data={reminders}
        columns={REMINDER_COLUMNS}
        getRowId={(r) => String(r.step_days)}
        emptyTitle={t("No reminder")}
      />
    </Section>
  );
}
