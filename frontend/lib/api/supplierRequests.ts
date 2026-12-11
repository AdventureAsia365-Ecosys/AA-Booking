// lib/api/supplierRequests.ts
// AA-1357 (bk-081) — typed calls for the supplier requests of the B2B desk (backend routers/supplier_requests.py,
// app/b2b/supplier_requests.py). Read b2b_desk.read, write b2b_desk.write.
//
//   GET  /booking/b2b-desk/supplier-requests?status=open|overdue|answered|all   the requests, open ones by due time
//   GET  /booking/b2b-desk/supplier-requests/{ref}                              one request with its items
//   POST /booking/b2b-desk/supplier-requests/{ref}/answer                       confirmed | confirmed_new_net | declined
//   POST /booking/b2b-desk/supplier-requests/{ref}/withdraw | /remind
//   GET  /booking/b2b-desk/supplier-requests/{ref}/preview?new_net_amount&new_net_currency  B2B desk UX: the
//                                                                               price the agency would see (a read)
//   POST /booking/b2b-desk/supplier-requests/remind {refs}                      B2B desk UX: remind several, a
//                                                                               result per request
// B2B desk UX (phase 1): list rows say what is asked, the list carries counts per state filter, and include_test=false
// (default) leaves out synthetic agencies and superseded requests.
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
  // AA-1383 (bk-088): the last three when the agency's hold ends (released, ran out, booking cancelled).
  cancel_reason:
    | "superseded"
    | "quote_expired"
    | "staff_withdrawn"
    | "hold_released"
    | "hold_expired"
    | "booking_cancelled"
    | null;
  created_by: string;
  created_at: IsoDateTime;
  first_quote_id: string;
  /** AA-1411 (bk-096): hours the supplier holds its new net, stated with the answer; the latest answer's note. */
  answer_price_hold_hours?: number | null;
  answer_note?: string | null;
}

/** B2B desk UX: a list row, with what the request asks (the newest quote's items, summarised). */
export interface SupplierRequestRow extends SupplierRequest {
  item_count: number;
  first_item: string | null;
  start_date: IsoDate | null;
  /** Checkout after the last room night; null without a room item. */
  end_date: IsoDate | null;
  nights: number | null;
  party_size: number | null;
  /** The supplier price as priced, when every item has one currency. */
  net_total: string | null;
  net_currency: string | null;
  /** The agency is a synthetic (test) agency. */
  test_data: boolean;
}

export interface SupplierRequestCounts {
  open: number;
  overdue: number;
  answered: number;
  all: number;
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
  final_quotes?: number;
  /** On-request lines of confirmed bookings this answer accepted (desk UX: no second Accept click). */
  auto_accepted?: number;
}

/** S303 (AA-1357): the list with the ops time zone the desk shows the due times in (setting b2b_ops_timezone). */
export interface SupplierRequestList {
  items: SupplierRequestRow[];
  /** IANA zone, e.g. "Asia/Ho_Chi_Minh" */
  time_zone: string;
  counts: SupplierRequestCounts;
}

/** The price the agency would see for one quote (a live hold, or the newest quote when the agency has not held). */
export interface AnswerPreviewQuote {
  hold_id: string | null;
  quote_id: string;
  currency: string;
  current_total: string;
  new_total: string;
  change: string;
  change_pct: string | null;
  direction: "lower" | "higher" | "unchanged";
  /** Another supplier of the quote still has to answer: the price applies once it does. */
  waits_for_others: boolean;
  /** Why the price stays although a new price was typed (a tour priced by hand with no supplier cost). */
  kept: "unpriced_tour" | null;
}

export interface AnswerPreview {
  code: string;
  quotes: AnswerPreviewQuote[];
}

export interface RemindResult {
  ref: string;
  code: string | null;
  outcome: "reminded" | "skipped";
  reason: "closed" | "reminder_limit" | "not_found" | "unavailable" | null;
  message: string | null;
}

export interface RemindMany {
  reminded: number;
  skipped: number;
  results: RemindResult[];
}

export const supplierRequestsApi = {
  /** AA-1362: `q` = the tab's search box (request code, proposal ref, supplier or agency). */
  list: (status: SupplierRequestFilter, includeTest = false, q?: string) =>
    bkGet<SupplierRequestList>("b2b-desk/supplier-requests", { status, include_test: includeTest, ...(q ? { q } : {}) }),
  get: (ref: string) => bkGet<SupplierRequestDetail>(`b2b-desk/supplier-requests/${enc(ref)}`),
  answer: (ref: string, body: SupplierAnswer) =>
    bkSend<SupplierRequestAction>(`b2b-desk/supplier-requests/${enc(ref)}/answer`, { body }),
  withdraw: (ref: string) => bkSend<SupplierRequestAction>(`b2b-desk/supplier-requests/${enc(ref)}/withdraw`),
  remind: (ref: string) => bkSend<SupplierRequestAction>(`b2b-desk/supplier-requests/${enc(ref)}/remind`),
  /** Nothing is written: the final-quote pricing with this answer, as if saved. No new price = confirmed as asked. */
  preview: (ref: string, q: { new_net_amount?: string; new_net_currency?: string }) =>
    bkGet<AnswerPreview>(`b2b-desk/supplier-requests/${enc(ref)}/preview`, q),
  remindMany: (refs: string[]) => bkSend<RemindMany>("b2b-desk/supplier-requests/remind", { body: { refs } }),
};
