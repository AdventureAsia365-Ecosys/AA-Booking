// lib/api/caseClose.ts — the case close and settlement of a completed B2B trip (bk-108; Jira PR-33 step 10).
//   GET   /booking/trip-cases/{ref}/close   the stored closure, else what blocks the close and the margin a close stores
//   POST  /booking/trip-cases/{ref}/close   close the trip (trip_case.approve_close: finance, admin); 409
//                                           case_close_blocked lists the open supplier bills, the supplier bookings without
//                                           a bill and the open agency invoices
//   GET   /booking/trip-cases/close-queue?reason&q&limit&offset   the completed B2B trips not closed yet, each with what
//                                           blocks its close (the close's own check); trip_case.approve_close
// Reads need profit.read (finance, admin). Money travels as decimal strings.
import { bkGet, bkSend } from "./client";
import type { DecimalString, IsoDate, IsoDateTime } from "./types";

export type CloseReason =
  | "not_a_b2b_booking"
  | "case_not_completed"
  | "supplier_bills_open"
  | "supplier_not_billed"
  | "agency_invoices_open"
  | "agency_not_invoiced"
  | "agency_not_fully_invoiced"
  | "case_currency_missing"
  | "fx_missing";

export interface OpenBill {
  id: string;
  code: string;
  status: "received" | "approved";
  supplier_name: string;
  currency: string;
  amount: DecimalString;
  due_date: IsoDate;
}

/** A supplier booking AA owes money for (its net; the recorded fee of a cancelled one) that no supplier bill names. */
export interface UnbilledBooking {
  id: string;
  code: string;
  status: "confirmed" | "cancelled";
  supplier_name: string;
  amount: DecimalString | null;
  currency: string | null;
}

export interface OpenInvoice {
  id: string;
  number: string | null;
  status: "draft" | "issued";
  currency: string;
  amount: DecimalString;
  due_date: IsoDate | null;
}

export interface Settlement {
  currency: string;
  received: DecimalString;
  supplier_cost: DecimalString;
  shared_cost: DecimalString;
  margin: DecimalString;
  margin_pct: DecimalString | null;
}

export interface Closure extends Settlement {
  closed_at: IsoDateTime;
  closed_by: { id: string; name: string | null };
}

export interface CaseClose {
  trip_case: { id: string; code: string; status: string };
  closed: boolean;
  closure: Closure | null;
  can_close: boolean;
  blockers: { reasons: CloseReason[]; open_bills: OpenBill[]; unbilled_bookings: UnbilledBooking[]; open_invoices: OpenInvoice[]; fx_missing: string[] } | null;
  preview?: Settlement | null;
}

/** The close queue filter: a blocking reason, or ``ready`` (nothing blocks). */
export type CloseQueueFilter = "ready" | Exclude<CloseReason, "case_not_completed">;

/** One completed B2B trip waiting to close. */
export interface CloseQueueRow {
  id: string;
  code: string;
  end_date: IsoDate | null;
  currency: string | null;
  agency_name: string | null;
  sales_name: string | null;
  reasons: CloseReason[];
  open_bills: OpenBill[];
  unbilled_bookings: UnbilledBooking[];
  open_invoices: OpenInvoice[];
  fx_missing: string[];
  ready: boolean;
}

export interface CloseQueuePage {
  items: CloseQueueRow[];
  total: number;
  limit: number;
  offset: number;
  counts: Record<"all" | CloseQueueFilter, number>;
}

const enc = encodeURIComponent;

export const caseCloseApi = {
  get: (ref: string) => bkGet<CaseClose>(`trip-cases/${enc(ref)}/close`),
  close: (ref: string) => bkSend<CaseClose>(`trip-cases/${enc(ref)}/close`),
  queue: (q: { reason?: CloseQueueFilter; q?: string; limit?: number; offset?: number }) =>
    bkGet<CloseQueuePage>("trip-cases/close-queue", q),
};
