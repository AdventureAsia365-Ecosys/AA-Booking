// lib/api/agencyPricing.ts
// AA-1030 (bk-043) — typed calls for Pricing → Agency tiers (backend routers/agency_pricing.py, app/b2b/agency_pricing.py).
// Root ADR 0019 b15: every B2B partner has a tier whose approved discount is taken off the agency (b2b) price; an
// optional contract rate card overrides it. Discount rows and rate cards are append-only and maker-checker (a second
// person approves); moving a partner to another tier is audited.
//
//   GET   /booking/pricing/partner-tiers                       tiers + discount in force + margin left  (pricing.read)
//   POST  /booking/pricing/partner-tiers                       new tier                                 (pricing.write)
//   GET   /booking/pricing/partner-tier-discounts?tier_code=   dated discount rows with status          (pricing.read)
//   POST  /booking/pricing/partner-tier-discounts              new pending row                          (pricing.write)
//   POST  /booking/pricing/partner-tier-discounts/{id}/approve approve (403 own_row for the creator, unless the business
//                                                              owner while the switches allow it: flagged, AA-1189 D4)
//   GET   /booking/pricing/partner-rate-cards?partner_id=      contract rate cards with status          (pricing.read)
//   POST  /booking/pricing/partner-rate-cards                  new pending card                         (pricing.write)
//   POST  /booking/pricing/partner-rate-cards/{id}/approve     approve (403 own_row for the creator)    (pricing.write)
//   GET   /booking/pricing/partner-terms                       partners with tier and discount today    (pricing.read)
//   PATCH /booking/pricing/partner-terms/{partner_id}          move a partner to another tier           (pricing.write)
//   GET   /booking/pricing/partner-tariffs/{partner_id}        the agency's tariff (G3), JSON or CSV     (pricing.read)
//   GET   /booking/pricing/partner-assortment?partner_id=      assortment rules with status (AA-1189 D2) (pricing.read)
//   POST  /booking/pricing/partner-assortment                  new pending rule                         (pricing.write)
//   POST  /booking/pricing/partner-assortment/{id}/approve     approve (403 own_row, 409 superseded)    (pricing.approve)
//   GET   /booking/pricing/partner-assortment/{partner_id}/preview  what the agency sees (offered N of M) (pricing.read)
// The reads of one agency (the two lists with ?partner_id=, the tariff, the preview) answer 404 partner_not_found for an
// id that is no B2B partner (S300 audit), never an empty list.

import { ApiError, BFF_BASE, bkGet, bkSend, buildQuery } from "./client";
import type { PolicyPerson } from "./pricingPolicy";
import type { DecimalString, IsoDate, IsoDateTime } from "./types";

const enc = encodeURIComponent;

/** Rate cards add `expired` (approved, its valid_to is over). */
export type AgencyRowStatus = "pending" | "in_force" | "scheduled" | "superseded" | "expired";

interface ApprovedRowBase {
  id: string;
  status: AgencyRowStatus;
  created_by: PolicyPerson | null;
  created_at: IsoDateTime;
  approved_by: PolicyPerson | null;
  approved_at: IsoDateTime | null;
  can_approve: boolean;
  /** AA-1189 D4: the caller's Approve on this pending row would be a business-owner self-approval (flagged). */
  self_approval?: boolean;
  /** AA-1189 D4: approved by the business owner who entered it (listed under Business-owner self-approvals). */
  owner_self_approved?: boolean;
}

export interface PartnerTier {
  code: string;
  label: string;
  sort_order: number;
  partners: number;
  /** Fraction taken off the agency price today ("0.0300" = 3 %). */
  discount_in_force: DecimalString;
  pending: number;
  /** AA's margin on a b2b price after this discount under the b2b rule in force; null without a rule. */
  margin_after_discount: DecimalString | null;
  below_floor: boolean | null;
}

export interface B2bRuleSummary {
  target_margin: DecimalString;
  floor_margin: DecimalString;
  card_fee_pct: DecimalString;
  valid_from: IsoDate;
  rrp_markup_pct: DecimalString | null;
}

export interface TierList {
  items: PartnerTier[];
  b2b_rule: B2bRuleSummary | null;
  today: IsoDate;
}

export interface TierDiscountRow extends ApprovedRowBase {
  tier_code: string;
  tier_label: string;
  discount_pct: DecimalString;
  valid_from: IsoDate;
  note: string | null;
}

export interface RateCardRow extends ApprovedRowBase {
  partner_id: string;
  agency_name: string;
  trip_plan_id: string | null;
  /** Catalog tour key of a one-tour card; null = the whole catalogue. */
  source_id: string | null;
  /** null = an end card: from valid_from it ends the contract rate of its scope (back to the tier). */
  discount_pct: DecimalString | null;
  ends_contract_rate: boolean;
  valid_from: IsoDate;
  valid_to: IsoDate | null;
  contract_ref: string | null;
  note: string | null;
}

export interface PartnerTerms {
  id: string;
  /** AA-1189 D2: the agency's CIS tenant (the Tenant 360 link opens the Commercial panel by it). */
  tenant_id?: string;
  agency_name: string;
  status: "active" | "suspended";
  billing_currency: string;
  projected: boolean;
  tier_code: string;
  tier_label: string;
  tier_discount: DecimalString;
  /** The approved whole-catalogue rate card in force, if any (it overrides the tier). */
  card_discount: DecimalString | null;
  plan_cards: number;
  effective_discount: DecimalString;
}

export interface Listed<T> {
  items: T[];
  today: IsoDate;
}

export interface NewTierBody {
  code: string;
  label: string;
  sort_order?: number;
}

export interface NewTierDiscountBody {
  tier_code: string;
  discount_pct: string;
  valid_from: IsoDate;
  note?: string;
}

export interface NewRateCardBody {
  partner_id: string;
  source_id?: string;
  /** Always sent; null = an end card. */
  discount_pct: string | null;
  valid_from: IsoDate;
  valid_to?: IsoDate;
  contract_ref?: string;
  note?: string;
}

/** Money as the API sends it: a decimal string and an ISO currency. */
export interface ApiMoney {
  amount: DecimalString;
  currency: string;
}

/** One price matrix window x pax band of a tour, priced as a B2B quote of the band's smallest party (AA-1030 G3). */
export interface TariffItem {
  /** AA-1471: "simulated - rehearsal" on a simulated price (pilot rehearsal, Dev only); null = a real price. */
  simulated_label?: string | null;
  tour: { source_system: "cis"; source_id: string };
  title: string | null;
  country: string | null;
  duration_days: number | null;
  season: string | null;
  valid_from: IsoDate;
  valid_to: IsoDate;
  pax_min: number;
  /** null = and more. */
  pax_max: number | null;
  priced_for_pax: number;
  priced_for_date: IsoDate;
  /** What a quote of `priced_for_pax` travellers charges (the whole line). */
  price: ApiMoney;
  price_per_person: ApiMoney;
  agency_discount_pct: DecimalString;
  /** The contract rate card behind the discount; null = the tier's discount. */
  rate_card_id: string | null;
  rrp_per_person: ApiMoney | null;
  /** AA-1189 D3 (contract 1.9): the published price list version of a tour without components; null otherwise. */
  price_version_id?: string | null;
  provisional?: boolean;
}

export interface UnpricedTariffRow {
  tour: { source_system: "cis"; source_id: string };
  title: string | null;
  season: string | null;
  valid_from: IsoDate;
  valid_to: IsoDate;
  pax_min: number;
  pax_max: number | null;
  reason: string;
}

export interface PartnerTariff {
  partner: { id: string; agency_name: string; status: string; billing_currency: string; tier_code: string; tier_label: string };
  currency: string;
  priced_on: IsoDate;
  basis: string;
  tier_code: string;
  fx: { base_currency: string; quote_currency: string; rate_per_usd: string; rate_date: IsoDate; source: string };
  items: TariffItem[];
  unpriced: UnpricedTariffRow[];
  truncated: boolean;
}

/** AA-1189 D2 (bk-079): an assortment rule row. A tour rule beats a country rule, a country rule beats the mode. */
export type AssortmentScope = "mode" | "country" | "trip_plan";
export type AssortmentEffect = "all" | "allow_list" | "allow" | "deny" | "inherit";
export type AssortmentStatus = "pending" | "in_force" | "superseded";
export type AssortmentReason = "tour_denied" | "country_denied" | "not_in_allow_list" | "country_unknown";

export interface AssortmentRule extends Omit<ApprovedRowBase, "status"> {
  status: AssortmentStatus;
  partner_id: string;
  agency_name: string;
  scope: AssortmentScope;
  country_code: string | null;
  trip_plan_id: string | null;
  source_id: string | null;
  effect: AssortmentEffect;
  note: string | null;
}

export interface NewAssortmentRuleBody {
  partner_id: string;
  scope: AssortmentScope;
  effect: AssortmentEffect;
  country_code?: string | null;
  source_id?: string | null;
  note?: string | null;
}

export interface AssortmentPreview {
  partner: { id: string; agency_name: string; status: string };
  mode: "all" | "allow_list";
  restricted: boolean;
  countries: { country_code: string; effect: "allow" | "deny" }[];
  tours: { source_system: "cis"; source_id: string; effect: "allow" | "deny" }[];
  catalog_tours: number;
  offered_tours: number;
  /** Catalog tours whose country does not resolve (hidden while a country is denied). */
  unresolved_country_tours?: number;
  /** `title` = the catalog title of the tour (S300); null when the catalog has none. */
  hidden: { source_id: string; title?: string | null; country_code: string | null; reason: AssortmentReason }[];
  hidden_truncated: boolean;
}

/** The agency's tariff as the CSV file it downloads itself (same columns), with the server's file name. */
async function tariffCsv(partnerId: string, currency: string): Promise<{ blob: Blob; filename: string }> {
  const query = buildQuery({ currency, format: "csv" });
  const res = await fetch(`${BFF_BASE}/pricing/partner-tariffs/${enc(partnerId)}${query}`, { cache: "no-store" });
  if (!res.ok) throw new ApiError("The tariff could not be downloaded.", res.status);
  const named = /filename="([^"]+)"/.exec(res.headers.get("content-disposition") ?? "");
  return { blob: await res.blob(), filename: named?.[1] ?? `aa-tariff-${currency.toLowerCase()}.csv` };
}

export const agencyPricingApi = {
  tiers: () => bkGet<TierList>("pricing/partner-tiers"),
  createTier: (body: NewTierBody) => bkSend<PartnerTier>("pricing/partner-tiers", { body }),
  discounts: (tierCode?: string) => bkGet<Listed<TierDiscountRow>>("pricing/partner-tier-discounts", { tier_code: tierCode }),
  createDiscount: (body: NewTierDiscountBody) => bkSend<TierDiscountRow>("pricing/partner-tier-discounts", { body }),
  approveDiscount: (id: string) => bkSend<TierDiscountRow>(`pricing/partner-tier-discounts/${enc(id)}/approve`),
  rateCards: (partnerId?: string) => bkGet<Listed<RateCardRow>>("pricing/partner-rate-cards", { partner_id: partnerId }),
  createRateCard: (body: NewRateCardBody) => bkSend<RateCardRow>("pricing/partner-rate-cards", { body }),
  approveRateCard: (id: string) => bkSend<RateCardRow>(`pricing/partner-rate-cards/${enc(id)}/approve`),
  partnerTerms: () => bkGet<Listed<PartnerTerms>>("pricing/partner-terms"),
  setPartnerTier: (partnerId: string, tierCode: string) =>
    bkSend<PartnerTerms>(`pricing/partner-terms/${enc(partnerId)}`, { method: "PATCH", body: { tier_code: tierCode } }),
  tariff: (partnerId: string, currency: string) =>
    bkGet<PartnerTariff>(`pricing/partner-tariffs/${enc(partnerId)}`, { currency }),
  tariffCsv,
  assortmentRules: (partnerId: string) =>
    bkGet<{ items: AssortmentRule[] }>("pricing/partner-assortment", { partner_id: partnerId }),
  createAssortmentRule: (body: NewAssortmentRuleBody) => bkSend<AssortmentRule>("pricing/partner-assortment", { body }),
  approveAssortmentRule: (id: string) => bkSend<AssortmentRule>(`pricing/partner-assortment/${enc(id)}/approve`),
  assortmentPreview: (partnerId: string) =>
    bkGet<AssortmentPreview>(`pricing/partner-assortment/${enc(partnerId)}/preview`),
};
