// lib/api/supplierBookings.ts
// AA-682 S1 (bk-026) — typed calls for supplier bookings and operations documents (backend
// routers/supplier_bookings.py, app/ops/supplier_bookings.py, app/ops/files.py). Read ops.read, write ops.write (admin,
// sales, contracting); confirming / declining a booking of an on-request B2B line also needs b2b_desk.write.
//
//   GET   /booking/trip-cases/{ref}/supplier-bookings                 bookings, supply state, items still to book
//   POST  /booking/trip-cases/{ref}/supplier-bookings/generate        one pending booking per approved supply item
//   POST  /booking/trip-cases/{ref}/supplier-bookings                 add one by hand (extra item or replacement)
//   GET   /booking/supplier-bookings?supplier_id&status&from&to       the supplier Bookings tab (open_case=true: the
//                                                                      Today tile's list, /suppliers?bookings=requested)
//   GET   /booking/supplier-bookings/summary                          dashboard tile
//   PATCH /booking/supplier-bookings/{id}                             facts while pending / requested, notes always
//   POST  /booking/supplier-bookings/{id}/request | confirm | decline | cancel | rerequest
//   POST  /booking/supplier-bookings/{id}/reconfirm                   AA-1363: the supplier reconfirmed (T-7)
//   GET   /booking/trip-cases/{ref}/readiness                         AA-1363: what blocks the trip, what to reconfirm
//   POST  /booking/ops-files  ·  GET /booking/ops-files/{id}/download  ·  POST /booking/ops-files/{id}/remove
//
// "Confirmed & Booked" is the supply state `booked` (design D1): a computed badge, never a case status.

import { bkGet, bkSend } from "./client";
import { DECLINE_CODES, DECLINE_LABEL, NEW_DECLINE_CODES, type DeclineCode } from "./b2bDesk";
import type { DecimalString, IsoDate, IsoDateTime } from "./types";
import type { RequestAnswer } from "@/ui/booking/supplierRequestPrefill";

export { DECLINE_CODES, DECLINE_LABEL, NEW_DECLINE_CODES, type DeclineCode };

const enc = encodeURIComponent;

export type SupplierBookingStatus = "pending" | "requested" | "confirmed" | "declined" | "cancelled";
export type SupplyStateName = "none" | "confirming" | "booked";

export interface SupplyState {
  state: SupplyStateName;
  items_to_book: number;
  items_booked: number;
  live: number;
  confirmed: number;
  waiting: number;
  declined: number;
}

export interface OpsFile {
  id: string;
  kind: "supplier_voucher" | "supplier_confirmation" | "payment_evidence" | "supplier_bill" | "payout_evidence";
  entity_type: string;
  entity_id: string;
  content_type: string;
  bytes: number;
  file_name: string;
  status: "active" | "removed";
  uploaded_by: { id: string; name: string | null } | null;
  created_at: IsoDateTime;
}

export interface SupplierBooking {
  id: string;
  code: string;
  trip_case: { id: string; code: string; status: string };
  channel: "b2c" | "b2b";
  version_item_id: string | null;
  item_position: number | null;
  supplier: { id: string; code: string; name: string };
  hotel_room_type_id: string | null;
  service_id: string | null;
  item_description: string;
  service_date: IsoDate | null;
  nights: number | null;
  pax: number | null;
  net_amount: DecimalString | null;
  net_currency: string | null;
  status: SupplierBookingStatus;
  live: boolean;
  requested_at: IsoDateTime | null;
  requested_by: { id: string; name: string | null } | null;
  confirmed_at: IsoDateTime | null;
  confirmed_by: { id: string; name: string | null } | null;
  confirmation_ref: string | null;
  /** AA-1153 (T11): the hotel's own confirmation number the DMC passes on (rooms only). */
  hotel_confirmation_ref?: string | null;
  declined_at: IsoDateTime | null;
  decline_code: DeclineCode | null;
  cancelled_at: IsoDateTime | null;
  cancel_reason: string | null;
  voucher_file_id: string | null;
  b2b_line: { hold_id: string; line_ref: string; status: string } | null;
  notes: string | null;
  // AA-1075 (bk-047): what the agency voucher prints, and the supplier's fee for a cancel (null without pricing.read).
  service_time: string | null;
  pickup_point: string | null;
  dropoff_point: string | null;
  voucher_note: string | null;
  supplier_cancel_fee: DecimalString | null;
  supplier_cancel_fee_currency: string | null;
  /** AA-1149: the sold tour component this booking books (null for a version item or an extra). */
  quote_part_id: string | null;
  /** Rooms, vehicles, people or days booked (tour components). */
  quantity: number | null;
  /** The tour day of a tour component. */
  tour_day: number | null;
  /** AA-1363 (bk-094): when staff recorded the supplier's reconfirmation before travel (cleared by a re-request). */
  reconfirmed_at?: IsoDateTime | null;
  reconfirmed_by?: string | null;
  /** AA-1403: the supplier request's yes behind this booking (its ref to offer on confirm, where the net came from;
   *  the net is null without pricing.read). Null when no confirmed request of this supplier names it. */
  request_answer?: RequestAnswer | null;
  /** AA-1403: a pending / requested booking without a net ("Create orders" skips it). */
  net_missing?: boolean;
  files: OpsFile[];
  created_at: IsoDateTime;
  updated_at: IsoDateTime;
}

export interface UnbookedItem {
  version_item_id: string;
  position: number;
  title: string;
  supply_label: string | null;
  b2b_line_status: string | null;
  bookable: boolean;
  skip_reason: "booked" | "no_supplier" | "b2b_line_closed" | null;
}

/** AA-1149: a component of a sold tour (the quote's snapshot) without a live booking, or a tour line sold before
 *  tours were split (skip reason sold_before_split, no part). AA-1362: a tour sold at a hand price is one row (no
 *  part; Generate books it whole with its operating DMC, skip reason no_operating_dmc when the plan names none). */
export interface UnbookedPart {
  version_item_id: null;
  quote_part_id: string | null;
  position: number;
  tour_day: number | null;
  title: string;
  supply_label: string | null;
  supplier: { id: string; code: string; name: string } | null;
  b2b_line_status: string | null;
  bookable: boolean;
  skip_reason:
    | "booked"
    | "waived"
    | "b2b_line_closed"
    | "line_not_confirmed"
    | "supplier_not_active"
    | "item_not_active"
    | "sold_before_split"
    | "no_operating_dmc"
    | null;
  waive_reason: string | null;
  /** AA-1363: the itinerary item of a tour line with no components; booking it books the whole line by hand. */
  line_item_id?: string | null;
}

/** AA-1363 (bk-094): what keeps a sold trip from being ready, one row per line or booking. */
export interface SupplyBlocker {
  kind: "desk_open" | "tour_no_parts" | "booking_waiting" | "item_not_booked" | "part_not_booked";
  ref: string;
  label: string | null;
  service_date: IsoDate | null;
  /** The English sentence the backend writes for staff (line refs, booking codes, item positions only). */
  text: string;
  /** An agency line (on the desk, or a tour line without a confirmed booking). */
  line: boolean;
}

export interface TripReadiness {
  trip_case: { id: string; code: string; status: string };
  ready: boolean;
  blockers: SupplyBlocker[];
  reconfirm: { days: number; from_date: IsoDate | null; open: boolean; missing: { id: string; code: string }[] };
  today: IsoDate;
}

export function isPart(row: UnbookedItem | UnbookedPart): row is UnbookedPart {
  return row.version_item_id === null;
}

/** The rooms and services of the approved version without a live booking (not the tour components). */
export function versionItems(data: CaseSupplierBookings): UnbookedItem[] {
  return data.unbooked_items.filter((r): r is UnbookedItem => !isPart(r));
}

export function tourParts(data: CaseSupplierBookings): UnbookedPart[] {
  return data.unbooked_items.filter(isPart);
}

export interface CaseSupplierBookings {
  trip_case: { id: string; code: string; status: string; channel: "b2c" | "b2b" };
  supply: SupplyState;
  items: SupplierBooking[];
  unbooked_items: (UnbookedItem | UnbookedPart)[];
  documents_allowed: boolean;
  created?: number;
}

export interface SupplierBookingPage {
  items: SupplierBooking[];
  total: number;
  limit: number;
  offset: number;
}

export interface SupplierBookingSummary {
  requested: number;
  overdue: number;
  pending: number;
  answer_days: number;
}

export interface NewSupplierBooking {
  supplier_id: string;
  version_item_id?: string | null;
  /** AA-1149: book a sold tour component. */
  quote_part_id?: string | null;
  hotel_room_type_id?: string | null;
  service_id?: string | null;
  item_description?: string | null;
  service_date?: IsoDate | null;
  nights?: number | null;
  pax?: number | null;
  net_amount?: string | null;
  net_currency?: string | null;
  notes?: string | null;
  service_time?: string | null;
  pickup_point?: string | null;
  dropoff_point?: string | null;
  voucher_note?: string | null;
}

export const SUPPLIER_BOOKING_STATUSES: SupplierBookingStatus[] = ["pending", "requested", "confirmed", "declined", "cancelled"];

export const supplierBookingsApi = {
  forCase: (ref: string) => bkGet<CaseSupplierBookings>(`trip-cases/${enc(ref)}/supplier-bookings`),
  generate: (ref: string) => bkSend<CaseSupplierBookings>(`trip-cases/${enc(ref)}/supplier-bookings/generate`),
  create: (ref: string, body: NewSupplierBooking) =>
    bkSend<SupplierBooking>(`trip-cases/${enc(ref)}/supplier-bookings`, { body }),
  /** `open_case`: only bookings of open trip cases (S309: the summary's rows; the Today tile's list). */
  list: (q: {
    supplier_id?: string;
    status?: string;
    from?: string;
    to?: string;
    open_case?: boolean;
    limit?: number;
    offset?: number;
  }) =>
    bkGet<SupplierBookingPage>("supplier-bookings", q),
  summary: () => bkGet<SupplierBookingSummary>("supplier-bookings/summary"),
  update: (id: string, body: Partial<NewSupplierBooking>) =>
    bkSend<SupplierBooking & { changed: string[] }>(`supplier-bookings/${enc(id)}`, { method: "PATCH", body }),
  /** AA-1149: a sold tour component that needs no supplier booking (reason 20-500 characters). */
  waivePart: (ref: string, partId: string, reason: string) =>
    bkSend<CaseSupplierBookings>(`trip-cases/${enc(ref)}/supplier-bookings/parts/${enc(partId)}/waive`, { body: { reason } }),
  request: (id: string) => bkSend<SupplierBooking>(`supplier-bookings/${enc(id)}/request`),
  confirm: (id: string, confirmation_ref: string, voucher_file_id?: string | null, hotel_confirmation_ref?: string | null) =>
    bkSend<SupplierBooking>(`supplier-bookings/${enc(id)}/confirm`, {
      body: {
        confirmation_ref,
        ...(voucher_file_id ? { voucher_file_id } : {}),
        ...(hotel_confirmation_ref ? { hotel_confirmation_ref } : {}),
      },
    }),
  decline: (id: string, decline_code: DeclineCode) =>
    bkSend<SupplierBooking>(`supplier-bookings/${enc(id)}/decline`, { body: { decline_code } }),
  cancel: (id: string, reason: string) => bkSend<SupplierBooking>(`supplier-bookings/${enc(id)}/cancel`, { body: { reason } }),
  /** AA-1363: the supplier reconfirmed a confirmed booking close to travel (audited; again later moves the time). */
  reconfirm: (id: string) => bkSend<SupplierBooking>(`supplier-bookings/${enc(id)}/reconfirm`),
  readiness: (ref: string) => bkGet<TripReadiness>(`trip-cases/${enc(ref)}/readiness`),
  rerequest: (id: string, reason: string) =>
    bkSend<SupplierBooking>(`supplier-bookings/${enc(id)}/rerequest`, { body: { reason } }),
  upload: (body: {
    kind: "supplier_voucher" | "supplier_confirmation";
    entity_id: string;
    file_name: string;
    content_type: string;
    data_base64: string;
  }) => bkSend<OpsFile>("ops-files", { body: { ...body, entity_type: "supplier_booking" } }),
  download: (fileId: string) => bkGet<{ url: string; expires_in: number }>(`ops-files/${enc(fileId)}/download`),
  removeFile: (fileId: string, reason: string) => bkSend<OpsFile>(`ops-files/${enc(fileId)}/remove`, { body: { reason } }),
};
