// lib/api/ownerToday.ts
// AA-1394 — the business owner's part of the Today page (backend app/owner_today, routers/owner_today.py).
//
//   GET /booking/today/owner[?preview=true]   viewer = "business_owner" (the CIS is_business_owner marker, read
//                                             server side), "preview" (the tech lead with ?preview=true) or null (the
//                                             ordinary Today; nothing else in the answer)

import { bkGet } from "./client";
import type { IsoDate, IsoDateTime } from "./types";

export type OwnerViewer = "business_owner" | "preview";

export type DecisionKind =
  | "price_version"
  | "bill_pay"
  | "bill_approve"
  | "bank"
  | "terms_clause"
  | "tier_discount"
  | "rate_card"
  | "assortment";

/** A tour price version in numbers, from the diff frozen when it was submitted. */
export interface PriceChange {
  travel_from: IsoDate;
  /** Inclusive. */
  travel_to: IsoDate;
  /** Prices per kind of change; null when the version has no readable diff. */
  added: number | null;
  up: number | null;
  down: number | null;
  removed: number | null;
  /** Only when exactly one price changes: the price in force (null for a new price) and the new one. */
  before: string | null;
  after: string | null;
  currency: string | null;
}

/** One decision: amount, how long it has waited and the change. The drawer approves it, never the row. */
export interface Decision {
  /** `<kind>:<ref>`, unique on the page. */
  id: string;
  kind: DecisionKind;
  /** What the drawer opens: a bill code, a supplier code, a clause code, a price row or price version id. */
  ref: string;
  label: string;
  href: string;
  detail: string | null;
  /** A bill: in its own currency and in USD (`usd` null without an FX rate on the bill). */
  amount: { value: string; currency: string; usd: string | null } | null;
  /** In words: a bank by name and last 4 digits, a discount as a percentage, a clause by heading and version. */
  change: { before: string | null; after: string | null } | null;
  /** A tour price version only. */
  price_change?: PriceChange | null;
  /** A terms clause: the version the approver read, and its text. A tour price version: its number. */
  version: number | null;
  text: string | null;
  since: IsoDateTime | null;
  due_at: IsoDate | IsoDateTime | null;
}

export type DecisionQueueKey =
  | "price_versions_to_approve"
  | "supplier_bills_to_pay"
  | "supplier_bills_to_approve"
  | "supplier_bank_to_approve"
  | "terms_clauses_to_approve"
  | "agency_prices_to_approve"
  | "billing_changes_to_approve";

export interface DecisionQueue {
  key: DecisionQueueKey;
  capability: string;
  /** false: the count could not be read (null count). */
  available: boolean;
  count: number | null;
  oldest_at: IsoDateTime | null;
  /** The list page, filtered on exactly the counted items. */
  href: string;
  /** The first five, oldest first. */
  items: Decision[];
}

export interface OwnerFunnel {
  available: boolean;
  from: IsoDate;
  to: IsoDate;
  quotes?: number;
  /** AA-1394: the B2B desk "Quotes" tab of the month (test data on), same total. */
  quotes_href?: string;
  holds?: number;
  /** AA-1394: the B2B desk "Holds" tab of the month (test data on), same total. */
  holds_href?: string;
  booked?: number;
  booked_href?: string;
}

export interface SellableCountry {
  country: string;
  served: number;
  sellable: number;
  href: string;
  /** AA-1394: the price workbench on this country's served tours. */
  served_href?: string;
}

export interface OwnerSellable {
  available: boolean;
  degraded?: boolean;
  sellable?: number;
  served?: number;
  /** AA-1394: the price workbench on every sellable / served tour. */
  sellable_href?: string;
  served_href?: string;
  countries: SellableCountry[];
}

export interface PilotAgency {
  partner_id: string;
  tenant_id: string;
  agency_name: string;
  status: string;
  tier_code: string;
  holds_active: number;
  bookings: number;
  invoices_open: { count: number; href: string };
  invoices_overdue: { count: number; href: string };
}

export interface OwnerToday {
  contract: "owner_today.v1";
  viewer: OwnerViewer | null;
  as_of: IsoDateTime;
  month?: { from: IsoDate; to: IsoDate };
  decide?: DecisionQueue[];
  /** null: the caller lacks the part's capability. */
  funnel?: OwnerFunnel | null;
  sellable?: OwnerSellable | null;
  pilots?: { available: boolean; agencies: PilotAgency[] } | null;
}

export const ownerTodayApi = {
  get: (preview = false) => bkGet<OwnerToday>("today/owner", preview ? { preview: "true" } : undefined),
};

/** The My work keys the decision band shows, so the ordinary list does not show them twice. */
export function decisionKeys(d: OwnerToday | undefined): Set<string> {
  return new Set((d?.decide ?? []).map((q) => q.key));
}
