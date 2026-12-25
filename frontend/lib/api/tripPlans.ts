// lib/api/tripPlans.ts
// AA-679 (S237 decision D4) — typed calls for Catalog → Trip Plans (backend routers/catalog.py +
// app/catalog/trip_plans.py, bk-009). Tour content (title, days, photos) is the CIS catalog read live
// (catalog.v_tour / v_tour_day / v_tour_photo) and is read-only here; Booking owns only the commercial row.
//
//   GET  /booking/catalog/trip-plans?q=&country=&sellable=&trip_style=&sort=&limit=&offset=   (catalog.read)
//        &stage=ready_to_sell|needs_prices (AA-1327, pricing.read); /facets?stages=true adds their counts
//   GET  /booking/catalog/trip-plans?orphaned=true&q=<source_id>&limit=&offset=  (AA-986 L5, catalog.read)
//   GET  /booking/catalog/trip-plans/facets                                                     (catalog.read)
//   GET  /booking/catalog/trip-plans/{source_id}                                                (catalog.read)
//   PUT  /booking/catalog/trip-plans/{source_id}/commercial                                     (trip_plan.write)
//   GET  /booking/catalog/trip-plans/{source_id}/prices                     (pricing.read; AA-996, bk-032)
//   PUT  /booking/catalog/trip-plans/{source_id}/prices                     retired (409): prices are versions (AA-1091)
//   POST /booking/catalog/trip-plans/{source_id}/trip-cases                (trip_case.write + version.write)
//
// `source_id` is the stable CIS catalog key (contract catalog.tour.v1), never the CIS `tour_id`.

import { bkGet, bkSend } from "./client";
import type { CisCoverUrls, CisPhotoUrls } from "./geo";
import type { Channel } from "./proposals";
import type { CatalogKeyState, DecimalString, IsoDateTime, OffsetPage, TripCaseDetail, VersionWithItems } from "./types";

const enc = encodeURIComponent;

export interface PriceHint {
  amount: DecimalString;
  currency: string;
  basis: "per_person" | "per_group";
}

/** AA-996 (bk-032): the cheapest per-person B2C price covering 2 pax, still valid (ADR 0005 d6 "from" price). */
export interface FromPrice {
  amount: DecimalString;
  currency: string;
  basis: "per_person";
  season: string | null;
}

/** AA-996 (bk-032): the plan's main supplier (null without pricing.read). */
export interface PlanSupplier {
  id: string;
  code: string | null;
  company_name: string | null;
  /** AA-1455: a pending or inactive operating DMC blocks selling (can-operate rule N3). */
  status: "pending" | "active" | "inactive" | null;
}

export interface TripPlanListItem extends CisCoverUrls {
  source_system: "cis";
  source_id: string;
  tour_id: string;
  sku: string | null;
  title: string;
  country: string | null;
  duration_days: number | null;
  cover_photo_path: string | null;
  photo_count: number;
  lifecycle_stage: string | null;
  updated_at: IsoDateTime;
  plan_id: string | null;
  has_commercial_row: boolean;
  sellable: boolean;
  trip_style: string | null;
  /** null for staff without pricing.read (content creators). */
  default_channel: Channel | null;
  price_hint: PriceHint | null;
  /** AA-996: derived from the price matrix; null without pricing.read. */
  from_price: FromPrice | null;
  supplier_id: string | null;
  supplier: PlanSupplier | null;
  /** AA-996: list rows only — the CIS day places, first appearance first (max 8). */
  destinations?: string[];
}

export interface TripPlanDay {
  day_number: number;
  title: string | null;
  body: string | null;
  places: string[];
}

export interface TripPlanPhoto extends CisPhotoUrls {
  photo_id: string;
  path: string;
  place_label: string | null;
  position: number;
}

export interface TripPlanDetail extends TripPlanListItem {
  /** AA-1471: "simulated - rehearsal" on a simulated price (pilot rehearsal, Dev only); null = a real price. */
  simulated_label?: string | null;
  /** AA-1075 (bk-15): the oldest ages at the child and infant prices; null = the defaults (11 and 1). */
  child_age_max?: number | null;
  infant_age_max?: number | null;
  source_version: number | null;
  slug: string | null;
  subtitle: string | null;
  summary: string | null;
  description: string | null;
  highlights: unknown;
  duration_raw: string | null;
  inclusions: string | null;
  exclusions: string | null;
  best_time_to_go: string | null;
  group_size: string | null;
  itinerary_text: string | null;
  published_at: IsoDateTime;
  content_hash: string | null;
  commercial_notes: string | null;
  days: TripPlanDay[];
  photos: TripPlanPhoto[];
  cases_started: number;
  commercial: {
    created_at: IsoDateTime;
    updated_at: IsoDateTime;
    created_by: { id: string; name: string | null } | null;
    updated_by: { id: string; name: string | null } | null;
  } | null;
  /** Only on a PUT answer: the commercial fields that changed ([] = nothing saved). */
  changed?: string[];
}

/** AA-986 L5 (root ADR 0015): a Booking trip plan whose tour left the CIS catalog. No CIS content is left to show:
 *  the key, the commercial fields, the served state with its reason, and what is still attached (all kept). */
export interface OrphanedPlanItem {
  source_system: "cis";
  source_id: string;
  plan_id: string;
  orphaned: true;
  sellable: boolean;
  trip_style: string | null;
  default_channel: Channel | null;
  price_hint: PriceHint | null;
  updated_at: IsoDateTime;
  catalog: CatalogKeyState;
  open_cases: number;
  future_departures: number;
  confirmed_holds: number;
}

export interface TripPlanFacets {
  total: number;
  sellable: number;
  /** AA-986 L5: trip plans whose tour is no longer in the catalog. */
  orphaned: number;
  countries: { country: string; tours: number; sellable: number }[];
  trip_styles: string[];
  /** AA-1327: the price setup segments (only with `stages=true` and pricing.read). */
  stages?: { ready_to_sell: number; needs_prices: number };
}

export interface CommercialBody {
  sellable: boolean;
  trip_style: string | null;
  default_channel: Channel | null;
  price_hint: { amount: string; currency: string; basis: "per_person" | "per_group" } | null;
  commercial_notes: string | null;
  /** AA-996: left out = kept; null clears it. */
  supplier_id?: string | null;
}

/** One row of the price matrix (AA-996, bk-032): the selling price per person for a channel, a season / validity, a
 *  pax band and a currency. `priced` rows were priced from `net_amount` with the pricing rule and FX of `priced_on`. */
export interface PriceRow {
  position: number;
  channel: Channel;
  season: string | null;
  peak: boolean;
  valid_from: string;
  valid_to: string;
  pax_min: number;
  pax_max: number | null;
  currency: string;
  amount: DecimalString;
  net_amount: DecimalString | null;
  net_currency: string | null;
  effective_margin: DecimalString | null;
  priced_on: string | null;
  priced: boolean;
  /** A priced row whose amount is a sales override of the computed price. */
  overridden: boolean;
  /** Written by the cost sheet from the plan's components and the supplier rates in force (AA-1029). A recompute
   *  replaces it unless it is overridden. */
  computed: boolean;
  /** b2b rows: the suggested retail price per person (the agency price + the b2b rule's RRP markup). */
  rrp_amount: DecimalString | null;
  /** AA-1075 (bk-15): per child / infant and the single supplement, per person (null = not set), and their nets. */
  child_amount?: DecimalString | null;
  infant_amount?: DecimalString | null;
  single_supplement_amount?: DecimalString | null;
  child_net_amount?: DecimalString | null;
  infant_net_amount?: DecimalString | null;
  single_supplement_net_amount?: DecimalString | null;
  /** AA-1091 (bk-054): the published price version a hand row comes from; null on a cost sheet row. */
  version_id?: string | null;
  /** AA-1091 (bk-055): the season of the plan's season calendar on the row's dates (it decides `peak`). */
  season_code?: "low" | "high" | "peak" | "festive" | null;
}

/** The CIS source price text of the tour, kept as a reference only (never a selling price). */
export interface ReferencePrice {
  raw: string;
  amount: DecimalString | null;
  currency: string | null;
  reviewed_by: string | null;
  reviewed_at: string | null;
}

/** One change of the matrix in the dated price history. */
export interface PriceChange {
  at: string;
  change_source: "staff" | "cost_sheet";
  changed_by: string;
  rows: number;
}

export interface PriceMatrix {
  source_id: string;
  items: PriceRow[];
  from_price: FromPrice | null;
  reference: ReferencePrice | null;
  changes: PriceChange[];
}

export interface RecomputeResult extends PriceMatrix {
  recompute: { outcome: string; computed?: number; kept?: number; reason?: string | null; unpriced_cells?: number };
}

export interface PriceRowInput {
  channel: Channel;
  season: string | null;
  peak: boolean;
  valid_from: string;
  valid_to: string;
  pax_min: number;
  pax_max: number | null;
  currency: string;
  /** With a net cost: an override of the computed price (null = use the computed price). */
  amount: string | null;
  net_amount: string | null;
  net_currency: string | null;
  /** A cost sheet row sent back as read; with an amount it becomes an override the next recompute keeps. */
  computed?: boolean;
  child_amount?: string | null;
  infant_amount?: string | null;
  single_supplement_amount?: string | null;
  child_net_amount?: string | null;
  infant_net_amount?: string | null;
  single_supplement_net_amount?: string | null;
}

export interface PricesBody {
  items: PriceRowInput[];
  below_floor_reason?: string | null;
}

export interface UseForTripCaseResult {
  mode: "new_case" | "new_version";
  trip_case: TripCaseDetail;
  version: VersionWithItems;
}

export type TripPlanQuery = {
  q?: string;
  country?: string;
  sellable?: boolean;
  trip_style?: string;
  sort?: string;
  limit?: number;
  offset?: number;
  /** AA-1327: a price setup segment (pricing.read). */
  stage?: "ready_to_sell" | "needs_prices";
};

export const tripPlansApi = {
  list: (q: TripPlanQuery = {}) => bkGet<OffsetPage<TripPlanListItem>>("catalog/trip-plans", q),
  orphaned: (q: { q?: string; limit?: number; offset?: number } = {}) =>
    bkGet<OffsetPage<OrphanedPlanItem>>("catalog/trip-plans", { ...q, orphaned: true }),
  /** `stages` (AA-1327): add the price setup segment counts (pricing.read). */
  facets: (stages = false) => bkGet<TripPlanFacets>("catalog/trip-plans/facets", stages ? { stages: true } : undefined),
  get: (sourceId: string) => bkGet<TripPlanDetail>(`catalog/trip-plans/${enc(sourceId)}`),
  saveCommercial: (sourceId: string, body: CommercialBody) =>
    bkSend<TripPlanDetail>(`catalog/trip-plans/${enc(sourceId)}/commercial`, { method: "PUT", body }),
  prices: (sourceId: string) => bkGet<PriceMatrix>(`catalog/trip-plans/${enc(sourceId)}/prices`),
  savePrices: (sourceId: string, body: PricesBody) =>
    bkSend<PriceMatrix>(`catalog/trip-plans/${enc(sourceId)}/prices`, { method: "PUT", body }),
  recomputePrices: (sourceId: string) =>
    bkSend<RecomputeResult>(`catalog/trip-plans/${enc(sourceId)}/prices/recompute`, { body: {} }),
  reviewReference: (sourceId: string) =>
    bkSend<PriceMatrix>(`catalog/trip-plans/${enc(sourceId)}/reference/review`, { body: {} }),
  useForTripCase: (sourceId: string, body: Record<string, unknown>) =>
    bkSend<UseForTripCaseResult>(`catalog/trip-plans/${enc(sourceId)}/trip-cases`, { body }),
};
