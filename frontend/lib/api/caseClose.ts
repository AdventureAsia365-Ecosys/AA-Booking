// lib/api/caseClose.ts — the case close and settlement of a completed B2B trip (bk-108; Jira PR-33 step 10).
//   GET   /booking/trip-cases/{ref}/close   the stored closure, else what blocks the close and the margin a close stores
//   POST  /booking/trip-cases/{ref}/close   close the trip (trip_case.approve_close: finance, admin); 409
//                                           case_close_blocked lists the open supplier bills and agency invoices
// Reads need profit.read (finance, admin). Money travels as decimal strings.
import { bkGet, bkSend } from "./client";
import type { DecimalString, IsoDate, IsoDateTime } from "./types";

export type CloseReason =
  | "not_a_b2b_booking"
  | "case_not_completed"
  | "supplier_bills_open"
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
  blockers: { reasons: CloseReason[]; open_bills: OpenBill[]; open_invoices: OpenInvoice[]; fx_missing: string[] } | null;
  preview?: Settlement | null;
}

const enc = encodeURIComponent;

export const caseCloseApi = {
  get: (ref: string) => bkGet<CaseClose>(`trip-cases/${enc(ref)}/close`),
  close: (ref: string) => bkSend<CaseClose>(`trip-cases/${enc(ref)}/close`),
};
