// ui/booking/auditStatusLabels.ts
// AA-1328 (S300 UI audit J-15: the audit diff of a supplier read `pending → inactive`): the status words of the record
// types whose badges live in their own page folders, for the audit log's ChangeDiff and summaries
// (ui/booking/auditLabels.ts merges them with the StatusBadge ones). Each label is the one the record's own page
// shows; keep them in step with:
//   supplier        app/(staff)/suppliers/_parts/shared.tsx STATUS_META
//   departure       app/(staff)/departures/_parts/shared.tsx STATUS_META
//   agency_invoice  app/(staff)/agency-billing/_parts/shared.tsx INVOICE_STATUS
//   agency_payment  app/(staff)/agency-billing/_parts/shared.tsx PAYMENT_STATUS
//
// Import-free on purpose: audit.test.mjs loads this file with Node's type stripping (`npm run test:unit`).

export const AUDIT_STATUS_LABELS: Readonly<Record<string, Readonly<Record<string, { label: string }>>>> = {
  supplier: {
    pending: { label: "Pending approval" },
    active: { label: "Active" },
    inactive: { label: "Inactive" },
  },
  departure: {
    scheduled: { label: "Scheduled" },
    guaranteed: { label: "Guaranteed" },
    cancelled: { label: "Cancelled" },
  },
  agency_invoice: {
    draft: { label: "Draft" },
    issued: { label: "Issued" },
    paid: { label: "Paid" },
    void: { label: "Void" },
  },
  agency_payment: {
    recorded: { label: "Waiting for approval" },
    approved: { label: "Approved" },
    rejected: { label: "Rejected" },
  },
};
