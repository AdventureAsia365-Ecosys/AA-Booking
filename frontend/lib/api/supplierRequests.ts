// lib/api/supplierRequests.ts
// AA-1357 (bk-081) — typed calls for the supplier requests of the B2B desk (backend routers/supplier_requests.py,
// app/b2b/supplier_requests.py). Read b2b_desk.read, write b2b_desk.write.
//
//   GET  /booking/b2b-desk/supplier-requests?status=open|overdue|answered|all   the requests, open ones by due time
//   GET  /booking/b2b-desk/supplier-requests/{ref}                              one request with its items
//   POST /booking/b2b-desk/supplier-requests/{ref}/answer                       confirmed | confirmed_new_net | declined
//   POST /booking/b2b-desk/supplier-requests/{ref}/withdraw | /remind
//
// Booking sends a request to each supplier when the agency's CRM asks AA for a line; the agency sees "Waiting for
// supplier" with the due time until staff record the supplier's answer here.

import { bkGet, bkSend } from "./client";
import type { IsoDate, IsoDateTime } from "./types";

const enc = encodeURIComponent;

export type SupplierRequestStatus = "open" | "confirmed" | "confirmed_new_net" | "declined" | "cancelled";
export type SupplierRequestFilter = "open" | "overdue" | "answered" | "all";
export const SUPPLIER_DECLINE_CODES = ["sold_out", "supplier_unavailable", "other"] as const;
export type SupplierDeclineCode = (typeof SUPPLIER_DECLINE_CODES)[number];

export interface SupplierRequest {
  id: string;
  code: string;
  partner_id: string;
  agency_name: string | null;
  proposal_ref: string;
  supplier_id: string;
  supplier_name: string;
  status: SupplierRequestStatus;
  sent_at: IsoDateTime;
  due_at: IsoDateTime;
  answer_hours: number;
  next_reminder_at: IsoDateTime | null;
  reminder_count: number;
  last_reminded_at: IsoDateTime | null;
  overdue_notified_at: IsoDateTime | null;
  mail_status: "queued" | "sent" | "failed" | "no_email";
  redirected: boolean;
  mail_error: string | null;
  answered_at: IsoDateTime | null;
  answered_by: string | null;
  supplier_ref: string | null;
  new_net_amount: string | null;
  new_net_currency: string | null;
  decline_code: SupplierDeclineCode | null;
  cancelled_at: IsoDateTime | null;
  cancelled_by: string | null;
  cancel_reason: "superseded" | "quote_expired" | "staff_withdrawn" | null;
  created_by: string;
  created_at: IsoDateTime;
  first_quote_id: string;
}

export interface SupplierRequestItem {
  quote_id: string;
  line_ref: string;
  item_no: number;
  service_date: IsoDate;
  nights: number;
  quantity: number;
  pax: number;
  net_amount: string | null;
  net_currency: string | null;
  description: string;
}

export interface SupplierRequestDetail extends SupplierRequest {
  items: SupplierRequestItem[];
}

export type SupplierAnswer =
  | { outcome: "confirmed"; supplier_ref: string }
  | { outcome: "confirmed_new_net"; supplier_ref: string; new_net_amount: string; new_net_currency: string }
  | { outcome: "declined"; decline_code: SupplierDeclineCode };

export interface SupplierRequestAction {
  code: string;
  status: SupplierRequestStatus;
  events: number;
}

/** S303 (AA-1357): the list with the ops time zone the desk shows the due times in (setting b2b_ops_timezone). */
export interface SupplierRequestList {
  items: SupplierRequest[];
  /** IANA zone, e.g. "Asia/Ho_Chi_Minh" */
  time_zone: string;
}

export const supplierRequestsApi = {
  list: (status: SupplierRequestFilter) =>
    bkGet<SupplierRequestList>("b2b-desk/supplier-requests", { status }),
  get: (ref: string) => bkGet<SupplierRequestDetail>(`b2b-desk/supplier-requests/${enc(ref)}`),
  answer: (ref: string, body: SupplierAnswer) =>
    bkSend<SupplierRequestAction>(`b2b-desk/supplier-requests/${enc(ref)}/answer`, { body }),
  withdraw: (ref: string) => bkSend<SupplierRequestAction>(`b2b-desk/supplier-requests/${enc(ref)}/withdraw`),
  remind: (ref: string) => bkSend<SupplierRequestAction>(`b2b-desk/supplier-requests/${enc(ref)}/remind`),
};
