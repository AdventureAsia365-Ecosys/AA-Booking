// lib/api/suppliers.ts
// AA-822 (S237) — typed calls for Suppliers and supplier contracts (backend routers/suppliers.py, bk-008) and the
// CIS place picker (routers/catalog.py over catalog.v_destination, CIS 225).
//
//   GET   /booking/suppliers?q=&status=&category=&country=&sort=&limit=&offset=   list         (supply.read)
//   GET   /booking/suppliers/summary                                              KPI strip    (supply.read)
//   POST  /booking/suppliers                                                      create       (supply.write)
//   GET   /booking/suppliers/{id|SUP-code}                                        detail       (supply.read)
//   PATCH /booking/suppliers/{id|SUP-code}                                        edit         (supply.write)
//   POST  /booking/suppliers/{ref}/deactivate | activate  {reason?}               409 supplier_has_contracts
//   POST  /booking/suppliers/{ref}/hide {reason, merged_into?} | unhide              AA-1430: old DMCs, never deleted
//   GET   /booking/suppliers/{ref}/contracts                                      contracts    (supply.read)
//   POST  /booking/suppliers/{ref}/contracts                                      new draft    (supply.write)
//   PATCH /booking/contracts/{id}   terms of a draft, or {status: published|expired} on its own
//                                   (publish by a second person: 403 maker_checker)
//   GET   /booking/catalog/destinations?q=&country=&limit=                        CIS places   (any staff)
//   GET   /booking/supplier-profile-options                    contact roles, terms bases / methods (supply.read)
//   POST  /booking/supplier-profile-options                    add a choice                        (staff.admin)
//   PATCH /booking/supplier-profile-options/{kind}/{code}      labels, order, active               (staff.admin)

import type { SupplierReadinessFacts } from "../supplyReadiness";
import { fetchAllPages } from "../pageAll";
import { BFF_BASE, bkGet, bkSend } from "./client";
import type { ReadinessStatus, UnratedComponent } from "./priceReadiness";
import type { IsoDate, IsoDateTime } from "./types";

const enc = encodeURIComponent;

// AA-1148 (bk-073): dmc = a destination management company that runs whole programs for AA.
export const SUPPLIER_CATEGORIES = ["hotel", "transport", "guide", "entrance", "activity", "meal", "dmc"] as const;
export type SupplierCategory = (typeof SUPPLIER_CATEGORIES)[number];
/** AA-1158: every new supplier starts `pending`; a second person activates it. */
export type SupplierStatus = "pending" | "active" | "inactive";

/** What the caller may do about an approval (the API re-checks on write). `self_approval`: it would be the business
 * owner's own (flagged and listed in the audit log). */
export interface ApprovalAction {
  allowed: boolean;
  self_approval: boolean;
  blockers: string[];
  /** AA-1187 (supplier activation): the supplier pack's hotels and services its activation activates too. */
  with_records?: { hotels: number; services: number };
}

export interface SupplierPlace {
  id: string;
  name: string;
  country: string;
}

export interface Supplier {
  id: string;
  code: string;
  company_name: string;
  categories: SupplierCategory[];
  website: string | null;
  internal_notes: string | null;
  contact_name: string | null;
  contact_title: string | null;
  contact_email: string | null;
  contact_phone: string | null;
  address: string | null;
  region: string | null;
  postal_code: string | null;
  destination_id: string | null;
  /** The CIS place (catalog.v_destination); null when unset or the catalog cannot be read right now. */
  destination: SupplierPlace | null;
  country_code: string | null;
  country_name: string | null;
  status: SupplierStatus;
  contracts_in_force: number;
  created_by: string | null;
  updated_by: string | null;
  activated_by?: string | null;
  activated_at?: IsoDateTime | null;
  owner_self_approved?: boolean;
  /** AA-1158 part 2 (bk-067): the supplier profile. */
  legal_entity?: string | null;
  tax_code?: string | null;
  role_contacts?: RoleContact[];
  payment_terms?: PaymentTerms | null;
  /** AA-1430 (bk-100): the real DMC list fields; lead_source / contact_stage are admin-edited codes. */
  countries_served?: string[];
  lead_source?: string | null;
  lead_source_note?: string | null;
  contact_stage?: string | null;
  specialties?: string[];
  contact_channel2?: string | null;
  document_url?: string | null;
  /** AA-1430: a hidden old supplier leaves every picker and keeps its history; merged_into = its replacement. */
  hidden_at?: IsoDateTime | null;
  hidden_by?: string | null;
  hidden_reason?: string | null;
  merged_into?: string | null;
  merged_into_code?: string | null;
  created_at: IsoDateTime;
  updated_at: IsoDateTime;
}

/** A contact by role; `role` is a code of the admin-edited contact roles (GET /booking/supplier-profile-options). */
export interface RoleContact {
  role: string;
  name: string | null;
  email: string | null;
  phone: string | null;
}
/** The supplier's standard payment terms (a contract may state its own); basis and method are admin-edited codes. */
export interface PaymentTerms {
  basis: string;
  deposit_percent: string | number | null;
  due_days: number | null;
  method: string | null;
  note: string | null;
}
/** The basis whose deposit percentage rule lives in the API (seeded by bk-067). */
export const DEPOSIT_BASIS = "deposit_balance";

/** AA-1158 part 2 (review S289): the choices of the supplier profile, edited by an administrator. */
export type ProfileOptionKind = "contact_role" | "terms_basis" | "terms_method" | "lead_source" | "contact_stage";
export interface ProfileOption {
  id: string;
  kind: ProfileOptionKind;
  code: string;
  label_en: string;
  label_vi: string;
  position: number;
  active: boolean;
  updated_at: IsoDateTime | null;
  updated_by: string | null;
}
export type ProfileOptions = Record<ProfileOptionKind, ProfileOption[]>;
export interface NewProfileOption {
  kind: ProfileOptionKind;
  code: string;
  label_en: string;
  label_vi: string;
  position?: number | null;
}
export type ProfileOptionChange = Partial<Pick<ProfileOption, "label_en" | "label_vi" | "position" | "active">>;

export const profileOptionsApi = {
  list: () => bkGet<{ kinds: ProfileOptions }>("supplier-profile-options"),
  add: (body: NewProfileOption) => bkSend<ProfileOption>("supplier-profile-options", { body }),
  change: (kind: ProfileOptionKind, code: string, body: ProfileOptionChange) =>
    bkSend<ProfileOption>(`supplier-profile-options/${kind}/${enc(code)}`, { method: "PATCH", body }),
};

export interface SupplierActivity {
  id: string;
  at: IsoDateTime;
  action: string;
  entity_type: string;
  entity_label: string | null;
  summary: string | null;
  actor: { id: string | null; name: string | null };
}

export interface SupplierDetail extends Supplier {
  contract_counts: { total: number; drafts: number; in_force: number };
  recent_activity: SupplierActivity[];
  /** AA-1324: the supplier 360 readiness strip (lib/supplyReadiness.ts); absent from an older API. */
  readiness?: SupplierReadinessFacts;
  actions?: { activate: ApprovalAction };
}

export interface SupplierList {
  items: Supplier[];
  total: number;
  limit: number;
  offset: number;
}

export interface SupplierSummary {
  total: number;
  active: number;
  inactive: number;
  pending?: number;
  countries: number;
  contracts_ending_30d: number;
}

/** Fields a form sends; `null` clears an optional field. */
export interface SupplierBody {
  company_name?: string;
  categories?: SupplierCategory[];
  website?: string | null;
  internal_notes?: string | null;
  contact_name?: string | null;
  contact_title?: string | null;
  contact_email?: string | null;
  contact_phone?: string | null;
  address?: string | null;
  region?: string | null;
  postal_code?: string | null;
  destination_id?: string | null;
  country_code?: string | null;
  legal_entity?: string | null;
  tax_code?: string | null;
  role_contacts?: RoleContact[];
  payment_terms?: PaymentTerms | null;
  countries_served?: string[];
  lead_source?: string | null;
  lead_source_note?: string | null;
  contact_stage?: string | null;
  specialties?: string[];
  contact_channel2?: string | null;
  document_url?: string | null;
}

export type ContractStatus = "draft" | "published" | "expired";

/** AA-1145 (bk-060) structured terms of one supplier contract (GET / PUT contracts/{id}/terms; PUT replaces them all,
 * so a form that edits a few fields sends the others back as read). AA-1361 (decision D4c): the payment fields also set
 * the agency's deposit and balance dates of the bookings this contract prices. Percentages 0-100, days 0-365. */
export interface ContractTerms {
  cancellation_tiers: { min_days: number; fee_pct: string }[] | null;
  deposit_pct: string | null;
  deposit_due_days: number | null;
  balance_due_days_before: number | null;
  credit_days_after: number | null;
  child_pct: string | null;
}
/** AA-1355 (root ADR 0024, bk-087): the DMC commercial rules a contract may set over the AA defaults (null = the AA
 * default of Pricing > Policy; the price hold has no default). */
export interface CommercialRules {
  request_answer_hours: number | null;
  auto_accept_full_confirm: boolean | null;
  price_hold_hours: number | null;
  surcharge_notice_days: number | null;
  /** A decimal text, e.g. "8.00". */
  surcharge_free_cancel_pct: string | null;
}
export type CommercialRuleKey = keyof CommercialRules;
export type RuleSource = "contract" | "default" | "not_stated";
export interface ResolvedRule {
  value: number | boolean | string | null;
  source: RuleSource;
  ref: string | null;
  /** The AA default (Pricing > Policy), null when the rule has none. */
  default: number | boolean | string | null;
}
export type RuleWarningCode =
  | "price_hold_not_stated"
  | "price_hold_short"
  | "answer_after_hold"
  | "surcharge_notice_short"
  | "surcharge_free_cancel_above_agency";
export interface RuleWarning {
  code: RuleWarningCode;
  key: CommercialRuleKey;
  message: string;
}
/** The agency-side AA defaults (Pricing > Policy) the back-to-back warnings compare with; null = none in force. */
export interface AgencyDefaults {
  b2b_hold_hours: number | null;
  b2b_hold_after_price_change_hours: number | null;
  surcharge_notice_days: number | null;
  surcharge_free_cancel_pct: number | string | null;
}
export interface ContractRulesAnswer {
  contract_id: string;
  contract_status: ContractStatus;
  rules: CommercialRules;
  resolved: Record<CommercialRuleKey, ResolvedRule>;
  warnings: RuleWarning[];
  agency_defaults: AgencyDefaults;
  updated_by: string | null;
  updated_at: string | null;
}
/** Computed on the UTC day: published contracts are upcoming, in force or ended. */
export type ContractPhase = "draft" | "upcoming" | "in_force" | "ended" | "expired";

export interface SupplierContract {
  id: string;
  supplier_id: string;
  title: string;
  reference: string | null;
  valid_from: IsoDate;
  valid_to: IsoDate | null;
  currency: string;
  payment_terms: string | null;
  cancellation_policy: string | null;
  notes: string | null;
  status: ContractStatus;
  phase: ContractPhase;
  created_by: string;
  created_by_name: string | null;
  updated_by: string | null;
  updated_by_name: string | null;
  published_by: string | null;
  published_by_name: string | null;
  published_at: IsoDateTime | null;
  expired_by: string | null;
  expired_by_name: string | null;
  expired_at: IsoDateTime | null;
  created_at: IsoDateTime;
  updated_at: IsoDateTime;
  /** AA-1158: every staff key that wrote the draft; none of them publishes it (but the business owner, flagged). */
  writers?: string[];
  owner_self_approved?: boolean;
  /** AA-1486 (supplier's contract list only): false = publishing asks for a reason. */
  has_cancellation_tiers?: boolean;
  actions?: { publish: ApprovalAction };
  /** AA-1355 (S307 finding): the contract's structured payment terms (bk-060), on the list only. */
  payment?: ContractPayment;
}

/** The payment fields of a contract's structured terms (null = the contract leaves it empty). */
export type ContractPayment = Pick<ContractTerms, "deposit_pct" | "deposit_due_days" | "balance_due_days_before" | "credit_days_after">;

/** AA-1355: the AA default an agency booking priced by a contract takes for each payment value the contract leaves
 * empty (the default agency terms and Pricing > Policy agency_deposit_due_business_days); null without default terms. */
export interface AaDefaultPayment {
  deposit_pct: string | null;
  deposit_due_business_days: number | null;
  balance_days_before_departure: number | null;
}

/** AA-1486: a published contract not yet ended without cancellation tiers; `reason` as given at publish (null for one
 * published before a reason was asked). */
export interface ContractWithoutTiers {
  id: string;
  title: string;
  reference: string | null;
  valid_from: IsoDate;
  valid_to: IsoDate | null;
  published_at: IsoDateTime | null;
  supplier_id: string;
  supplier_code: string;
  supplier_name: string;
  reason: string | null;
}

/** A contract's move, sent on its own; `no_tiers_reason` (AA-1486) with a publish only. */
export type ContractMoveBody =
  | { status: "published"; acknowledge_checks?: boolean; no_tiers_reason?: string }
  | { status: "expired" };

export interface ContractBody {
  title?: string;
  reference?: string | null;
  valid_from?: IsoDate;
  valid_to?: IsoDate | null;
  currency?: string;
  payment_terms?: string | null;
  cancellation_policy?: string | null;
  notes?: string | null;
}

export interface CatalogPlace {
  destination_id: string;
  name: string;
  country: string;
  country_code: string | null;
  /** AA-997: the picker never lists a merged place; an unconfirmed point stays pickable. */
  hidden_from_customers?: boolean;
  hidden_reason?: "location_unconfirmed" | "merged" | null;
  merged_into?: string | null;
}

export type Changed<T> = T & { changed: string[] };

/** One problem of an uploaded rate sheet (AA-1029): where it is and what is wrong. */
export interface RateSheetProblem {
  sheet: string;
  row: number | null;
  column: string | null;
  code: string;
  message: string;
}

export interface RateSheetPreviewRow {
  sheet: string;
  row: number;
  hotel_room_type_id: string | null;
  service_id: string | null;
  unit: string;
  season: string | null;
  valid_from: IsoDate | null;
  valid_to: IsoDate | null;
  meal_plan: string | null;
  pax_min: number | null;
  pax_max: number | null;
  net_amount: string;
  notes: string | null;
}

/** AA-1029: the trip plans a rate sheet's items price (dry run only; read, nothing written). */
export interface RateSheetImpactPlan {
  tour_key: string;
  title: string | null;
  country: string | null;
  components: number;
  components_from_sheet: number;
  status: ReadinessStatus;
  /** Every component would have a rate once this draft is published. */
  all_rated_after: boolean;
  status_after: ReadinessStatus;
  moves_to_priced: boolean;
  components_without_rate_after: UnratedComponent[];
  missing_fx_after: string[];
}

export interface RateSheetImpact {
  plans: RateSheetImpactPlan[];
  plans_total: number;
  would_move_to_priced: number;
  truncated: boolean;
  horizon_to: IsoDate;
}

export interface RateSheetResult {
  dry_run: boolean;
  supplier: { id: string; code: string };
  contract: { id?: string; status?: string; title: string | null; valid_from?: IsoDate | null; valid_to?: IsoDate | null; currency?: string | null };
  rates: RateSheetPreviewRow[];
  ignored_sheets: string[];
  imported?: number;
  impact?: RateSheetImpact;
  /** AA-1153: the business checks of the sheet and the diff against the supplier's previous contract. */
  checks?: RateCheck[];
  diff?: RateDiff;
  /** AA-1153 part 2: the Inventory sheet's terms (allotment, free sale, on request) the import writes. */
  inventory?: InventoryPreviewRow[];
  /** AA-1360: one entry per tour of the Package sheet (a DMC's net price of a whole tour). */
  packages?: RateSheetPackage[];
  /** AA-1379: the DMC's draft a Package grid import replaces (same Title and Valid from), null when it makes a new one. */
  replaces_draft_id?: string | null;
}

/** One `packages` entry of a rate-sheet dry run (backend app/supply/rate_sheet_package.preview). */
export interface RateSheetPackage {
  tour_key: string;
  /** the tour's catalog title; null when the catalog could not be read */
  title?: string | null;
  /** true when the import creates the DMC's package service for this tour */
  package_new: boolean;
  /** the status the package service has (or a new one will get): inactive waits for an approver */
  package_status: "active" | "inactive" | string;
  /** another DMC's package this tour uses today, replaced once this one is published and active */
  replaces_supplier_id: string | null;
  /** AA-1380: the package waits for its first approval, which the contract's publish gives (it goes live then) */
  activates_on_publish?: boolean;
  /** AA-1379: the tour is priced by hotels and services today; the package replaces them once it is ready */
  replaces_components?: boolean;
  rates: number;
}

/** AA-1153 part 2: one Inventory row of a rate sheet as the import will write it. */
export interface InventoryPreviewRow {
  row: number;
  component_id: string;
  hotel_code: string | null;
  room_type: string | null;
  service_code: string | null;
  inventory_kind: "allotment" | "free_sale" | "on_request";
  date_from: IsoDate;
  date_to: IsoDate;
  units: number | null;
  release_days: number | null;
  /** true when the row gave no release days and the pricing policy default fills them */
  release_days_default: boolean;
  max_pax: number | null;
  note: string | null;
}

/** AA-1153: one business check of a rate sheet (an error blocks the import, a warning is acknowledged at publish). */
export interface RateCheck {
  code: "board_order" | "season_gap" | "season_overlap" | "price_jump" | string;
  severity: "error" | "warning";
  message: string;
  sheet?: string;
  row?: number;
}

export interface RateDiffRow {
  label: string | null;
  meal_plan: string | null;
  season: string | null;
  valid_from: string | null;
  valid_to: string | null;
  old_net?: string;
  new_net?: string;
  change_pct?: string | null;
}

/** S291: the kind and numbers of one allotment / free-sale / on-request term in a rate review's diff. */
export interface InventoryTermValues {
  kind: "allotment" | "free_sale" | "on_request" | string;
  units: number | null;
  release_days: number | null;
  max_pax: number | null;
}

export interface InventoryDiffRow extends InventoryTermValues {
  label: string | null;
  component_id: string;
  date_from: IsoDate;
  date_to: IsoDate;
}

export interface InventoryDiffChange {
  label: string | null;
  component_id: string;
  date_from: IsoDate;
  date_to: IsoDate;
  old: InventoryTermValues;
  new: InventoryTermValues;
  /** The new term sells less (fewer rooms, released sooner, on request, a lower max pax). */
  narrowed: boolean;
}

/** S291: the Inventory terms against the contract the draft replaces; `narrowed` = changes that sell less + removed. */
export interface InventoryDiff {
  added: InventoryDiffRow[];
  changed: InventoryDiffChange[];
  removed: InventoryDiffRow[];
  narrowed: number;
}

export interface RateDiff {
  added: RateDiffRow[];
  changed: RateDiffRow[];
  removed: RateDiffRow[];
  /** S291: absent on a diff stored before the Inventory part existed. */
  inventory?: InventoryDiff;
  previous_contract?: { id: string; title: string; valid_from: IsoDate; valid_to: IsoDate | null } | null;
}

/** AA-1153: what the publisher of a draft reviews (live), and whether publishing needs the warnings acknowledged. */
export interface ContractReview {
  contract: { id: string; title: string; status: ContractStatus; currency: string };
  checks: RateCheck[];
  diff: RateDiff;
  seasons: { name: string; date_from: IsoDate; date_to: IsoDate }[];
  child_prices: { id: string; hotel_code: string; hotel_name: string; age_min: number; age_max: number; basis: string; meal_plan: string | null; net_amount: string }[];
  import: { file_name: string | null; imported_by: string; imported_at: IsoDateTime } | null;
  acknowledge: boolean;
  /** AA-1380: the DMC packages of the contract; `activates_on_publish` = the publish switches it on. */
  packages?: { service_id: string; code: string; title: string; tour_key: string; status: string; activates_on_publish: boolean }[];
}

/** AA-1380: what a publish did to the contract's DMC packages (PATCH contracts/{id} with status published). */
export interface PublishedPackages {
  activated: number;
  linked: number;
  waiting: number;
  recomputed: number;
}

/** The empty AA rate-sheet workbook, as a Blob to save. */
async function rateSheetTemplate(): Promise<Blob> {
  const res = await fetch(`${BFF_BASE}/rate-sheets/template`, { cache: "no-store" });
  if (!res.ok) throw new Error("The template could not be downloaded.");
  return res.blob();
}

/** AA-1153 part 2: a contract exported as a filled rate sheet (edit it, then import it back as a new draft). */
async function contractRateSheet(id: string): Promise<{ blob: Blob; filename: string }> {
  const res = await fetch(`${BFF_BASE}/contracts/${enc(id)}/rate-sheet`, { cache: "no-store" });
  if (!res.ok) {
    const body = (await res.json().catch(() => null)) as { message?: string } | null;
    throw new Error(body?.message ?? "The rate sheet could not be downloaded.");
  }
  const named = /filename="([^"]+)"/.exec(res.headers.get("content-disposition") ?? "");
  return { blob: await res.blob(), filename: named?.[1] ?? "aa-rate-sheet.xlsx" };
}

/** AA-1379: the DMC's package grid (one tour per row, prefilled with its tours), as a Blob with the server's file name. */
async function packageGrid(ref: string): Promise<{ blob: Blob; filename: string }> {
  const res = await fetch(`${BFF_BASE}/suppliers/${enc(ref)}/package-grid`, { cache: "no-store" });
  if (!res.ok) {
    const body = (await res.json().catch(() => null)) as { message?: string } | null;
    throw new Error(body?.message ?? "The package grid could not be downloaded.");
  }
  const named = /filename="([^"]+)"/.exec(res.headers.get("content-disposition") ?? "");
  return { blob: await res.blob(), filename: named?.[1] ?? "aa-package-grid.xlsx" };
}

/** AA-1214: the API cap of GET /booking/suppliers `limit` (routers/suppliers.py `le=100`); above it the API answers 422.
 * lib/pageAll.test.mjs checks this value against the backend source. */
export const SUPPLIER_LIST_MAX = 100;

export type SupplierListQuery = {
  q?: string;
  status?: string;
  category?: string;
  country?: string;
  sort?: string;
  limit?: number;
  offset?: number;
  approvable?: "me";
  bank?: "pending";
  /** AA-1430: hidden old suppliers are left out unless asked. */
  hidden?: "exclude" | "include" | "only";
  serves?: string;
};

export const suppliersApi = {
  list: (q: SupplierListQuery = {}) => bkGet<SupplierList>("suppliers", q),
  /** AA-1214: every supplier matching the filters, for a picker: pages at the API cap (never asks for more than
   * SUPPLIER_LIST_MAX per request), at most 20 pages. */
  listAll: async (q: Omit<SupplierListQuery, "limit" | "offset"> = {}): Promise<SupplierList & { truncated: boolean }> => {
    const all = await fetchAllPages((limit, offset) => bkGet<SupplierList>("suppliers", { ...q, limit, offset }), {
      pageSize: SUPPLIER_LIST_MAX,
    });
    return { items: all.items, total: all.total, limit: all.items.length, offset: 0, truncated: all.truncated };
  },
  summary: () => bkGet<SupplierSummary>("suppliers/summary"),
  get: (ref: string) => bkGet<SupplierDetail>(`suppliers/${enc(ref)}`),
  create: (body: SupplierBody) => bkSend<SupplierDetail>("suppliers", { body }),
  update: (ref: string, body: SupplierBody) => bkSend<Changed<Supplier>>(`suppliers/${enc(ref)}`, { method: "PATCH", body }),
  deactivate: (ref: string, reason?: string) =>
    bkSend<Changed<Supplier>>(`suppliers/${enc(ref)}/deactivate`, { body: { reason: reason || undefined } }),
  activate: (ref: string) => bkSend<Changed<Supplier>>(`suppliers/${enc(ref)}/activate`, { body: {} }),
  hide: (ref: string, reason: string, mergedInto?: string) =>
    bkSend<Changed<Supplier>>(`suppliers/${enc(ref)}/hide`, { body: { reason, merged_into: mergedInto || undefined } }),
  unhide: (ref: string) => bkSend<Changed<Supplier>>(`suppliers/${enc(ref)}/unhide`, { body: {} }),
  contracts: (ref: string) =>
    bkGet<{ items: SupplierContract[]; aa_default_payment?: AaDefaultPayment | null }>(`suppliers/${enc(ref)}/contracts`),
  createContract: (ref: string, body: ContractBody) => bkSend<SupplierContract>(`suppliers/${enc(ref)}/contracts`, { body }),
  updateContract: (id: string, body: ContractBody | ContractMoveBody) =>
    bkSend<Changed<SupplierContract> & { packages?: PublishedPackages }>(`contracts/${enc(id)}`, { method: "PATCH", body }),
  /** AA-1486: `supplier` (UUID or code) narrows the list to one supplier's contracts. */
  contractsWithoutTiers: (supplier?: string) =>
    bkGet<{ items: ContractWithoutTiers[] }>("contracts/without-cancellation-tiers", supplier ? { supplier } : {}),
  contractTerms: (id: string) => bkGet<{ contract_id: string; contract_status: ContractStatus; terms: ContractTerms }>(`contracts/${enc(id)}/terms`),
  putContractTerms: (id: string, body: ContractTerms) =>
    bkSend<{ contract_id: string; terms: ContractTerms }>(`contracts/${enc(id)}/terms`, { method: "PUT", body }),
  /** AA-1355: the DMC commercial rules of a contract (as set, as resolved, back-to-back warnings). */
  contractRules: (id: string) => bkGet<ContractRulesAnswer>(`contracts/${enc(id)}/commercial-rules`),
  putContractRules: (id: string, body: CommercialRules) =>
    bkSend<ContractRulesAnswer>(`contracts/${enc(id)}/commercial-rules`, { method: "PUT", body }),
  places: (q: { q?: string; country?: string; limit?: number }) => bkGet<{ items: CatalogPlace[] }>("catalog/destinations", q),
  rateSheetTemplate,
  contractRateSheet,
  packageGrid,
  /** AA-1153: the checks and diff of a draft before a second person publishes it. */
  review: (id: string) => bkGet<ContractReview>(`contracts/${enc(id)}/review`),
  /** AA-1029: check (dryRun) or import a filled rate sheet into a draft contract of this supplier. */
  importRateSheet: (ref: string, dataBase64: string, filename: string, dryRun: boolean) =>
    bkSend<RateSheetResult>(`suppliers/${enc(ref)}/rate-sheets${dryRun ? "?dry_run=true" : ""}`, {
      body: { data_base64: dataBase64, filename },
    }),
};
