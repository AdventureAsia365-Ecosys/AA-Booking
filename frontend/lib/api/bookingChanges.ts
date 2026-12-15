// lib/api/bookingChanges.ts
// AA-1365 — typed calls for the changes after AA confirmed an agency booking (backend routers/b2b_desk_changes.py,
// app/b2b/booking_amend.py, alternatives.py, cancel_costs.py).
//
//   POST /booking/b2b-desk/bookings/{ref}/amendments?dry_run         new dates and/or party (b2b_desk.book)
//   GET  /booking/b2b-desk/bookings/{ref}/amendments                 the booking's amendments (b2b_desk.read)
//   POST /booking/b2b-desk/bookings/{ref}/amendments/{code}/apply | /withdraw
//   GET  /booking/b2b-desk/supplier-requests/{ref}/alternatives      same-class alternatives after a decline
//   POST /booking/b2b-desk/supplier-requests/{ref}/alternatives/offer   the alternatives offered to the agency
//   GET  /booking/supplier-bookings/{id}/cancel-fee-estimate          the supplier's fee from its contract tiers
//
// Travellers are counts only. Nets (supplier fees, alternative rates) come only with pricing.read.

import { bkGet, bkSend } from "./client";
import type { IsoDate, IsoDateTime } from "./types";

const enc = encodeURIComponent;

export interface MoneyText {
  amount: string;
  currency: string;
}

/** One supplier's fee if the booking were cancelled now (cancel dry run, staff with pricing.read). */
export interface SupplierFee {
  source: "supplier_booking" | "supplier_request";
  ref: string;
  supplier: string;
  status: string;
  service_date: IsoDate | null;
  net: MoneyText | null;
  contract_id: string | null;
  basis: "contract_tiers" | "not_confirmed" | "no_net" | "no_tiers";
  days_before: number | null;
  fee_pct: string | null;
  fee: MoneyText | null;
  fee_usd: string | null;
  /** AA-1416: the part of this fee charged on to the agency (its currency); null = could not be passed on. */
  passed_on?: MoneyText | null;
}

/** AA's side of a cancel (AA-1416): the agency fee covers the supplier fees, so AA's net is zero or more; a supplier
 * fee that could not be passed on is a contract mismatch to fix the terms. */
export interface AaView {
  agency_fee: MoneyText;
  agency_fee_usd: string;
  supplier_fees: SupplierFee[];
  supplier_fee_total_usd: string;
  complete: boolean;
  aa_net_usd: string | null;
  aa_net: MoneyText | null;
  contract_mismatch: boolean;
  fee_rule: "max_policy_or_supplier" | "supplier_plus_policy" | null;
  policy_fee: MoneyText | null;
  supplier_fees_passed_on: MoneyText | null;
  gap: MoneyText | null;
  policy_scope: "agency" | "tour" | "default" | null;
}

export interface PartyCount {
  adults: number;
  children: number;
  infants: number;
}

export interface AmendmentLine {
  line_ref: string;
  supplier_state: string;
  due_at: IsoDateTime | null;
  basis: string;
  blocking: boolean;
}

export type AmendReason = "client_request" | "agency_request" | "other";
export const AMEND_REASONS: AmendReason[] = ["client_request", "agency_request", "other"];
export const AMEND_REASON_LABEL: Record<AmendReason, string> = {
  client_request: "The client asked",
  agency_request: "The agency asked",
  other: "Other",
};

export interface Amendment {
  code: string;
  status: "waiting_suppliers" | "applied" | "withdrawn";
  reason_code: AmendReason;
  request_ref: string;
  old_start_date: IsoDate;
  new_start_date: IsoDate;
  old_party: PartyCount;
  new_party: PartyCount;
  old_total: MoneyText | null;
  quoted_total: MoneyText | null;
  final_total: MoneyText | null;
  quote_valid_until: IsoDateTime;
  requested_at: IsoDateTime;
  decided_at: IsoDateTime | null;
  lines: AmendmentLine[] | null;
  ready: boolean;
}

export interface AmendPreview {
  dry_run: true;
  new_start_date: IsoDate;
  old_total: MoneyText;
  quoted_total: MoneyText;
  lines: { line_ref: string; availability: string }[];
}

export interface AmendBody {
  start_date?: IsoDate | null;
  party?: { adult: number; child: number; infant: number } | null;
  reason_code: AmendReason;
  note?: string | null;
  /** One age per child of the new party; needed when a hotel of the booking priced children by age. */
  child_ages?: number[] | null;
}

export interface AlternativeCandidate {
  component_id: string;
  title: string;
  star_rating: number | null;
  supplier: string;
  has_rate: boolean;
  unit: string | null;
  net: MoneyText | null;
}

export interface AlternativeItem {
  item_no: number;
  line_ref: string;
  kind: "hotel_room" | "service" | "tour";
  description: string;
  service_date: IsoDate;
  nights: number | null;
  pax: number;
  declined_net_per_unit: MoneyText | null;
  candidates: AlternativeCandidate[];
}

export interface Alternatives {
  code: string;
  supplier: string;
  decline_code: string | null;
  proposal_ref: string;
  agency_name: string | null;
  items: AlternativeItem[];
}

export const bookingChangesApi = {
  amendments: (ref: string) =>
    bkGet<{ trip_case_code: string; items: Amendment[] }>(`b2b-desk/bookings/${enc(ref)}/amendments`),
  previewAmendment: (ref: string, body: AmendBody) =>
    bkSend<AmendPreview>(`b2b-desk/bookings/${enc(ref)}/amendments?dry_run=true`, { body }),
  requestAmendment: (ref: string, body: AmendBody) =>
    bkSend<Amendment>(`b2b-desk/bookings/${enc(ref)}/amendments`, { body }),
  applyAmendment: (ref: string, code: string) =>
    bkSend<Amendment>(`b2b-desk/bookings/${enc(ref)}/amendments/${enc(code)}/apply`),
  withdrawAmendment: (ref: string, code: string) =>
    bkSend<Amendment>(`b2b-desk/bookings/${enc(ref)}/amendments/${enc(code)}/withdraw`),
  alternatives: (ref: string) => bkGet<Alternatives>(`b2b-desk/supplier-requests/${enc(ref)}/alternatives`),
  offer: (ref: string, componentIds: string[]) =>
    bkSend<{ code: string; offered: string[]; text: string }>(
      `b2b-desk/supplier-requests/${enc(ref)}/alternatives/offer`,
      { body: { component_ids: componentIds } },
    ),
  cancelFeeEstimate: (id: string) => bkGet<SupplierFee>(`supplier-bookings/${enc(id)}/cancel-fee-estimate`),
};
